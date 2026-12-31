import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

_tmp_db = Path(tempfile.gettempdir()) / "codecheck_test_suite.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp_db}")
os.environ.setdefault("TEACHER_PIN", "2026")
os.environ.setdefault("LANGUAGE_ADAPTER", "mock")
os.environ.setdefault("LLM_PROVIDER", "fallback")

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.sandbox.image_builder import (  # noqa: E402
    DependencyValidationError,
    MAX_DEPENDENCIES,
    make_tp_image_tag,
    validate_dependencies,
)
from tests.conftest import make_student_headers  # noqa: E402


def _login_demo_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": "CodeCheck2026!"},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_validate_dependencies_accepts_valid_and_blocks_dangerous():
    cleaned = validate_dependencies(["numpy==2.1.3", " pandas>=2.0 ", "numpy==2.1.3", ""])
    assert cleaned == ["numpy==2.1.3", "pandas>=2.0"]

    dangerous_inputs = [
        ["--index-url=https://evil.example/simple"],
        ["-r requirements.txt"],
        ["git+https://github.com/evil/pkg.git"],
        ["http://evil.example/pkg.whl"],
        ["../local_pkg"],
        ["numpy; rm -rf /"],
        ["pkg with spaces"],
    ]
    for bad in dangerous_inputs:
        with pytest.raises(DependencyValidationError):
            validate_dependencies(bad)

    with pytest.raises(DependencyValidationError):
        validate_dependencies([f"pkg{i}" for i in range(MAX_DEPENDENCIES + 1)])


def test_multiagent_trace_and_teacher_code_inspector_ready_and_failed():
    with TestClient(app) as client:
        teacher_headers = _login_demo_teacher(client)
        student_headers = make_student_headers("Fatou MultiAgent")

        # 1. Soumission reussie
        sub_res = client.post(
            "/api/submissions",
            headers=student_headers,
            json={
                "assignment_id": "tp1",
                "repo_url": "local://bon",
                "student_name": "Fatou MultiAgent",
            },
        )
        assert sub_res.status_code == 200
        sub_id = sub_res.json()["submission_id"]

        # Repondre aux QCM + soumettre le defi
        questions = client.get(f"/api/submissions/{sub_id}/questions", headers=student_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in questions]},
        )
        challenge = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers).json()
        modified = challenge["starter_code"] + "\n# modifie par etudiant\n"
        client.post(f"/api/submissions/{sub_id}/challenge", headers=student_headers, json={"code": modified})

        # Rapport (en tant qu'enseignant pour consulter le journal multi-agent)
        report = client.get(
            f"/api/submissions/{sub_id}/report", headers=teacher_headers
        ).json()
        agents_seen = [step["agent"] for step in report["agent_trace"]]
        assert "SandboxTestAgent" in agents_seen
        assert "ASTQuestionAgent" in agents_seen
        assert "ChallengeEvaluatorAgent" in agents_seen
        assert "DiagnosticScoringAgent" in agents_seen

        # Verification de la separation stricte des privileges (zero LLM pour sandbox & defi, et fallback -> False)
        for step in report["agent_trace"]:
            if step["agent"] in {"SandboxTestAgent", "ChallengeEvaluatorAgent"}:
                assert step["uses_llm"] is False

        # Inspection de code : refusee sans auth enseignant (401)
        anon_files = client.get(f"/api/submissions/{sub_id}/files")
        assert anon_files.status_code == 401

        # Inspection de code : autorisee pour l'enseignant proprietaire (JWT)
        ok_files = client.get(f"/api/submissions/{sub_id}/files", headers=teacher_headers)
        assert ok_files.status_code == 200
        payload = ok_files.json()
        assert payload["status"] == "ready"
        assert len(payload["files"]) >= 1
        assert payload["files"][0]["path"].endswith("stats.py")
        assert "def moyenne" in payload["files"][0]["content"]
        assert "# modifie par etudiant" in (payload["challenge_submitted_code"] or "")

        # Verification multi-fichiers avec sous-dossiers via capture_repo_files + endpoint /files
        from app.agents.sandbox_agent import capture_repo_files
        from app.db.database import SessionLocal
        from app.db.models import Submission as SubmissionModel
        import json as _json

        with tempfile.TemporaryDirectory() as tmp_repo:
            root = Path(tmp_repo)
            (root / "stats.py").write_text("def moyenne(x): return sum(x)/len(x)\n", encoding="utf-8")
            (root / "README.md").write_text("# Mon TP\n", encoding="utf-8")
            (root / "utils").mkdir()
            (root / "utils" / "helpers.py").write_text("def clean(x): return x\n", encoding="utf-8")
            captured = capture_repo_files(root)
            assert len(captured) == 3

            with SessionLocal() as db:
                db_sub = db.get(SubmissionModel, sub_id)
                db_sub.files_snapshot_json = _json.dumps(captured, ensure_ascii=False)
                db.commit()

        multi_res = client.get(f"/api/submissions/{sub_id}/files", headers=teacher_headers)
        assert multi_res.status_code == 200
        paths = [f["path"] for f in multi_res.json()["files"]]
        assert paths[0] == "stats.py"
        assert "README.md" in paths
        assert "utils/helpers.py" in paths

        # 2. Soumission en echec (boucle infinie / timeout) : code TOUJOURS inspectable par le prof !
        broken_student_headers = make_student_headers("Ibrahima Timeout")
        broken_res = client.post(
            "/api/submissions",
            headers=broken_student_headers,
            json={
                "assignment_id": "tp1",
                "repo_url": "local://casse",
                "student_name": "Ibrahima Timeout",
            },
        )
        assert broken_res.status_code == 200
        broken_id = broken_res.json()["submission_id"]

        broken_state = client.get(f"/api/submissions/{broken_id}", headers=broken_student_headers).json()
        assert broken_state["status"] == "failed"

        broken_files_res = client.get(f"/api/submissions/{broken_id}/files", headers=teacher_headers)
        assert broken_files_res.status_code == 200
        broken_files = broken_files_res.json()
        assert broken_files["status"] == "failed"
        assert broken_files["error"]
        assert len(broken_files["files"]) >= 1
        assert "while True" in broken_files["files"][0]["content"]

        # Le rapport reste accessible pour permettre au prof de valider/ajuster la note manuellement
        broken_report = client.get(f"/api/submissions/{broken_id}/report", headers=teacher_headers).json()
        assert broken_report["status"] == "failed"
        val_res = client.post(
            f"/api/reports/{broken_report['report_id']}/validate",
            json={"decision": "adjusted", "teacher_note": "Code inspecté manuellement malgré boucle infinie."},
            headers=teacher_headers,
        )
        assert val_res.status_code == 200
        assert val_res.json()["teacher_validation"] == "adjusted"


def test_dynamic_docker_image_creation_and_validation():
    with TestClient(app) as client:
        teacher_headers = _login_demo_teacher(client)

        # Dependance malveillante refusee (400)
        bad_res = client.post(
            "/api/assignments",
            headers=teacher_headers,
            json={
                "class_code": "L3GL-ISI",
                "title": "TP Injection Test",
                "description": "Test",
                "instructions": "Test",
                "dependencies": ["--index-url=http://evil.local"],
            },
        )
        assert bad_res.status_code == 400

        # Creation d'un TP avec dependances valides (docker build mocke)
        fake_proc = subprocess.CompletedProcess(
            args=["docker", "build"], returncode=0, stdout="Successfully built", stderr=""
        )
        with patch("app.sandbox.image_builder.subprocess.run", return_value=fake_proc) as mock_run:
            ok_res = client.post(
                "/api/assignments",
                headers=teacher_headers,
                json={
                    "id": "tp-numpy-test",
                    "class_code": "L3GL-ISI",
                    "title": "TP NumPy Dynamique",
                    "description": "Calcul matriciel",
                    "instructions": "Implémentez les opérations demandées.",
                    "dependencies": ["numpy==2.1.3", "scipy"],
                },
            )
            assert ok_res.status_code == 201
            created = ok_res.json()
            assert created["dependencies"] == ["numpy==2.1.3", "scipy"]
            assert created["docker_image"] == make_tp_image_tag("tp-numpy-test")
            assert mock_run.called

        # Apres execution de la tache de fond, l'image doit etre marquee "ready"
        # B40 : le log de build est masque pour les visiteurs anonymes et visible pour l'enseignant proprietaire
        fetched_anon = client.get("/api/assignments/tp-numpy-test").json()
        assert fetched_anon["image_status"] == "ready"
        assert fetched_anon["docker_image"] == make_tp_image_tag("tp-numpy-test")
        assert fetched_anon["image_build_log"] is None

        fetched = client.get("/api/assignments/tp-numpy-test", headers=teacher_headers).json()
        assert fetched["image_status"] == "ready"
        assert "numpy==2.1.3" in (fetched["image_build_log"] or "")
