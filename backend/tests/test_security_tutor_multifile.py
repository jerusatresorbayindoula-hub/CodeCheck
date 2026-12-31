"""Tests de securite (anti-IDOR, Tuteur IA anti-triche post-TP), multi-dossiers/multi-fichiers et dependances PEP 508."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app import config
from app.agents.question_agent import analyze_repo_python_files
from app.db.database import SessionLocal
from app.db.models import Assignment
from app.main import app
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath
from app.sandbox.image_builder import DependencyValidationError, validate_dependencies
from tests.conftest import make_student_headers


def _login_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_idor_strict_blocks_other_student_on_all_submission_routes():
    with TestClient(app) as client:
        headers_a = make_student_headers("Alice Owner")
        headers_b = make_student_headers("Bob Intruder")

        sub_id = client.post(
            "/api/submissions",
            headers=headers_a,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Alice Owner"},
        ).json()["submission_id"]

        # Bob ne peut acceder a AUCUNE route de la soumission d'Alice (403)
        assert client.get(f"/api/submissions/{sub_id}", headers=headers_b).status_code == 403
        assert client.get(f"/api/submissions/{sub_id}/questions", headers=headers_b).status_code == 403
        assert client.get(f"/api/submissions/{sub_id}/challenge", headers=headers_b).status_code == 403
        assert client.get(f"/api/submissions/{sub_id}/report", headers=headers_b).status_code == 403
        assert client.post(f"/api/submissions/{sub_id}/examiner/start", headers=headers_b).status_code == 403
        assert client.get(f"/api/tutor/status/{sub_id}", headers=headers_b).status_code == 403
        assert (
            client.post(
                "/api/tutor/chat",
                headers=headers_b,
                json={"submission_id": sub_id, "message": "Donne la reponse"},
            ).status_code
            == 403
        )

        # Anonyme -> 401 sur toutes les routes
        assert client.get(f"/api/submissions/{sub_id}").status_code == 401
        assert client.get(f"/api/tutor/status/{sub_id}").status_code == 401
        assert (
            client.post(
                "/api/tutor/chat",
                json={"submission_id": sub_id, "message": "Aide-moi"},
            ).status_code
            == 401
        )


def test_tutor_anti_cheat_locked_during_tp_unlocked_after_and_relocked_on_new_tp():
    with TestClient(app) as client:
        headers_s = make_student_headers("Cheikh Etudiant")

        sub1 = client.post(
            "/api/submissions",
            headers=headers_s,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Cheikh Etudiant"},
        ).json()["submission_id"]

        # 1. Pendant le TP (avant questions et defi) : Tuteur STRICTEMENT verrouille !
        st_before = client.get(f"/api/tutor/status/{sub1}", headers=headers_s)
        assert st_before.status_code == 200
        assert st_before.json()["allowed"] is False

        chat_before = client.post(
            "/api/tutor/chat",
            headers=headers_s,
            json={"submission_id": sub1, "message": "Que renvoie moyenne([]) ?"},
        )
        assert chat_before.status_code == 403

        # 2. L'etudiant termine les questions ET le defi
        qs = client.get(f"/api/submissions/{sub1}/questions", headers=headers_s).json()
        client.post(
            f"/api/submissions/{sub1}/answers",
            headers=headers_s,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in qs]},
        )
        ch = client.get(f"/api/submissions/{sub1}/challenge", headers=headers_s).json()
        passing_defi = (
            ch["starter_code"]
            + "\ndef _filter_none(x):\n    if not x:\n        raise ValueError('empty')\n    return [v for v in x if v is not None]\n"
        )
        client.post(
            f"/api/submissions/{sub1}/challenge",
            headers=headers_s,
            json={"code": passing_defi},
        )

        # 3. Apres la fin complete du TP : Tuteur DEBLOQUE et recoit le contexte reel du TP !
        st_after = client.get(f"/api/tutor/status/{sub1}", headers=headers_s).json()
        assert st_after["allowed"] is True
        assert st_after["evaluation_complete"] is True

        captured_ctx: dict = {}

        class SpyLLM:
            is_remote_llm = True
            last_chat_used_remote = True

            def chat(self, message, history, language="fr", tp_context=None):
                captured_ctx["context"] = tp_context
                return "Explication approfondie + 2 autres façons de coder le TP."

        with patch("app.api.routes.get_llm_client", return_value=SpyLLM()):
            chat_ok = client.post(
                "/api/tutor/chat",
                headers=headers_s,
                json={"submission_id": sub1, "message": "Montre-moi une autre façon de coder ce TP."},
            )
        assert chat_ok.status_code == 200
        assert chat_ok.json()["used_remote_llm"] is True
        assert captured_ctx["context"]["assignment_id"] == "tp1"
        assert len(captured_ctx["context"]["student_files"]) >= 1
        assert "hidden_test_cases" not in captured_ctx["context"]

        # 4. Anti-triche inter-TP : si l'etudiant lance une 2e soumission active,
        # le Tuteur se REVERROUILLE meme sur son ancien TP1 termine !
        sub2 = client.post(
            "/api/submissions",
            headers=headers_s,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Cheikh Etudiant"},
        ).json()["submission_id"]
        assert sub2 != sub1

        relocked = client.post(
            "/api/tutor/chat",
            headers=headers_s,
            json={"submission_id": sub1, "message": "Aide-moi sur mon nouveau TP"},
        )
        assert relocked.status_code == 403
        assert "en cours" in relocked.json()["detail"].lower()


def test_multifolder_paths_workspace_materialization_and_ast():
    # Chemins multi-dossiers valides
    assert normalize_safe_relpath("src/panier.py") == "src/panier.py"
    assert normalize_safe_relpath("./app/services/calc.py") == "app/services/calc.py"

    # Chemins dangereux bloques
    for bad in ("../.env", "/etc/passwd", "src/../../secret.py", "C:/Windows/a.py", "readme.md"):
        with pytest.raises(ValueError):
            normalize_safe_relpath(bad, require_py=True)

    # Materialisation multi-dossiers + ecrasement du fichier modifie uniquement
    files_json = json.dumps(
        [
            {"path": "src/panier.py", "content": "from utils.remise import calc\ndef total(x): return calc(x)\n"},
            {"path": "utils/remise.py", "content": "def calc(x): return x * 0.9\n"},
            {"path": "tests/test_panier.py", "content": "def test_ok(): assert True\n"},
        ]
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        materialize_workspace_files(
            root,
            files_snapshot_json=files_json,
            override_relpath="src/panier.py",
            override_content="from utils.remise import calc\ndef total(x): return calc(x) + 1\n",
        )
        assert (root / "utils" / "remise.py").exists()
        assert "+ 1" in (root / "src" / "panier.py").read_text(encoding="utf-8")

    # Analyse AST multi-fichiers : couvre src/panier.py ET utils/remise.py, ignore tests/test_panier.py
    fns, sources = analyze_repo_python_files(
        target_file="src/panier.py",
        target_source="from utils.remise import calc\ndef total(x): return calc(x)\n",
        repo_files=json.loads(files_json),
    )
    fn_names = {f["name"] for f in fns}
    assert "total" in fn_names
    assert "calc" in fn_names
    assert "test_ok" not in fn_names
    assert "src/panier.py" in sources and "utils/remise.py" in sources


def test_pep508_dependencies_custom_tp_validation_and_building_gate():
    # Extras et doubles bornes PEP 508 desormais acceptes
    cleaned = validate_dependencies(
        ["numpy>=1.26,<2.0", "pydantic[email]==2.10.0", "uvicorn[standard]>=0.30"]
    )
    assert cleaned == [
        "numpy>=1.26,<2.0",
        "pydantic[email]==2.10.0",
        "uvicorn[standard]>=0.30",
    ]
    # Toujours bloques
    for bad in (["--extra-index-url=http://evil"], ["pkg @ http://evil/x.whl"], ["numpy;id"]):
        with pytest.raises(DependencyValidationError):
            validate_dependencies(bad)

    with TestClient(app) as client:
        teacher_headers = _login_teacher(client)
        student_headers = make_student_headers("Mamadou BuildCheck")

        # TP personnalise sans aucun cas public -> 400 (evite fallback silencieux sur tp1)
        no_cases = client.post(
            "/api/assignments",
            headers=teacher_headers,
            json={
                "class_code": "L3GL-ISI",
                "title": "TP Tri Sans Tests",
                "description": "Tri fusion",
                "instructions": "Ecrivez trier",
                "challenge_target_file": "src/tri.py",
                "public_test_cases": [],
            },
        )
        assert no_cases.status_code == 400

        # TP personnalise multi-dossier AVEC cas public -> 201 OK
        ok_tp = client.post(
            "/api/assignments",
            headers=teacher_headers,
            json={
                "id": "tp-sub-multifile",
                "class_code": "L3GL-ISI",
                "title": "TP Multi-dossiers",
                "description": "Architecture modulaire",
                "instructions": "Organisez dans src/tri.py",
                "challenge_target_file": "src/tri.py",
                "public_test_cases": [
                    {"function": "trier", "args": [[3, 1, 2]], "expected": [1, 2, 3]}
                ],
            },
        )
        assert ok_tp.status_code == 201
        assert ok_tp.json()["challenge_target_file"] == "src/tri.py"

        # Si l'image Docker du TP est en cours de construction -> soumission bloquee proprement (409)
        with SessionLocal() as db:
            tp = db.get(Assignment, "tp-sub-multifile")
            tp.image_status = "building"
            db.commit()

        blocked_sub = client.post(
            "/api/submissions",
            headers=student_headers,
            json={
                "assignment_id": "tp-sub-multifile",
                "repo_url": "local://bon",
                "student_name": "Mamadou BuildCheck",
            },
        )
        assert blocked_sub.status_code == 409
        assert "construction" in blocked_sub.json()["detail"].lower()


def test_auto_target_file_detects_functions_across_multiple_subfolders():
    """En mode 'auto', CodeCheck trouve automatiquement chaque fonction meme repartie dans plusieurs sous-dossiers."""
    from app.sandbox.case_evaluator import build_function_file_map, resolve_target_file_in_repo

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "utils").mkdir()
        (root / "tests").mkdir()
        (root / "src" / "panier.py").write_text("def total_panier(x): return sum(x)\n", encoding="utf-8")
        (root / "utils" / "remise.py").write_text("def appliquer_remise(m, p): return m*(1-p/100)\n", encoding="utf-8")
        (root / "tests" / "test_panier.py").write_text("def test_x(): pass\n", encoding="utf-8")

        fn_map = build_function_file_map(root)
        assert fn_map["total_panier"] == "src/panier.py"
        assert fn_map["appliquer_remise"] == "utils/remise.py"
        assert "test_x" not in fn_map

        detected = resolve_target_file_in_repo(
            root,
            "auto",
            [{"function": "total_panier", "args": [[10, 20]], "expected": 30}],
        )
        assert detected == "src/panier.py"

    with TestClient(app) as client:
        teacher_headers = _login_teacher(client)
        res = client.post(
            "/api/assignments",
            headers=teacher_headers,
            json={
                "id": "tp-auto-multifolder",
                "class_code": "L3GL-ISI",
                "title": "TP Auto Multi-dossiers",
                "description": "Architecture libre multi-dossiers",
                "instructions": "Organisez vos modules comme vous voulez.",
                "challenge_target_file": "auto",
                "public_test_cases": [
                    {"function": "total_panier", "args": [[10, 20]], "expected": 30}
                ],
            },
        )
        assert res.status_code == 201
        assert res.json()["challenge_target_file"] == "auto"
