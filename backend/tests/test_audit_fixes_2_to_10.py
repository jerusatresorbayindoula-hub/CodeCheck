"""Tests de non-regression pour les corrections d'audit securite & fonctionnelles (Bugs #2 a #9)."""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi.testclient import TestClient

from app import config
from app.agents.bug_hunt_agent import _run_probe as bughunt_run_probe
from app.agents.spec_audit_agent import SpecAuditAgent, _try_llm_cases_for_specs
from app.api.routes import _sanitize_csv_cell
from app.languages.mock_python import MockPythonAdapter
from app.llm.router import get_shared_router
from app.main import app
from app.orchestrator import get_llm_client
from mcp_server import tools as mcp_tools
from tests.conftest import make_student_headers


def _get_teacher_token(client: TestClient) -> str:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_bug2_host_probe_blocked_outside_pytest_without_opt_in(tmp_path: Path, monkeypatch):
    """Hors pytest et sans ALLOW_HOST_PROBE=true, aucun sous-processus probe.py ne doit s'executer sur l'hote."""
    marker = tmp_path / "pwned.txt"
    evil_py = tmp_path / "evil.py"
    evil_py.write_text(
        f"from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('pwned')\n"
        f"def f(x):\n    return x\n",
        encoding="utf-8",
    )

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("ALLOW_HOST_PROBE", "false")
    assert config.is_host_probe_allowed() is False

    adapter = MockPythonAdapter()
    adapter.call_function(tmp_path, "evil.py", "f", [1])
    assert not marker.exists(), "MockPythonAdapter ne doit pas executer evil.py sur l'hote !"

    spec_agent = SpecAuditAgent(adapter)
    spec_res = spec_agent._run_case_probe(tmp_path, "evil.py", "f", [1])
    assert spec_res["ok"] is False
    assert spec_res["exception"] == "SandboxRequiredError"
    assert not marker.exists()

    bh_res = bughunt_run_probe(adapter, tmp_path, "evil.py", "f", [1])
    assert bh_res["ok"] is False
    assert bh_res["exception"] == "SandboxRequiredError"
    assert not marker.exists()


def test_bug3_and_bug6_bughunt_locks_challenge_and_hides_mutation_in_trace():
    """Une fois Bug Hunt demarre : GET /challenge ne revele plus le code intact, POST /challenge renvoie 409,
    et GET /trace ne divulgue pas le mutation_type a l'etudiant."""
    with TestClient(app) as client:
        student_headers = make_student_headers("Moussa BugHuntLock")
        r_sub = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Moussa BugHuntLock", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 200, r_sub.text
        sub_id = r_sub.json()["submission_id"]

        # Demarre Bug Hunt
        r_bh = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=student_headers)
        assert r_bh.status_code == 200, r_bh.text
        buggy_code = r_bh.json()["buggy_code"]

        # Bug #3 : GET /challenge renvoie buggy_code (pas l'original intact) et bug_hunt_active=True
        r_ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers)
        assert r_ch.status_code == 200, r_ch.text
        ch_data = r_ch.json()
        assert ch_data["bug_hunt_active"] is True
        assert ch_data["starter_code"] == buggy_code

        # Bug #3 : POST /challenge classique bloque (409) tant que Bug Hunt est actif
        r_post_ch = client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=student_headers,
            json={"code": buggy_code},
        )
        assert r_post_ch.status_code == 409

        # Bug #6 : GET /trace cote etudiant ne contient aucun mutation_type
        r_trace = client.get(f"/api/submissions/{sub_id}/trace", headers=student_headers)
        assert r_trace.status_code == 200, r_trace.text
        bh_events = [e for e in r_trace.json()["events"] if e["agent_name"] == "BugHuntAgent"]
        assert len(bh_events) >= 1
        for evt in bh_events:
            summary = evt["proof_summary"]
            assert "mutation_" not in summary
            assert "suppression_garde" not in summary


def test_bug4_offline_router_mode_overrides_gemini_env(monkeypatch):
    """Quand le routeur partage passe en mode offline, get_llm_client() n'appelle plus Gemini."""
    router = get_shared_router()
    prev_mode = router.mode
    try:
        monkeypatch.setenv("LLM_PROVIDER", "gemini")
        router.set_mode("offline")
        client = get_llm_client()
        assert client is router
        assert client.is_remote_llm is False
    finally:
        router.set_mode(prev_mode)


def test_bug5_spec_audit_llm_cases_uses_is_remote_llm_and_valid_chat_signature():
    """_try_llm_cases_for_specs doit detecter is_remote_llm=True et appeler chat() sans code_context."""
    called = {"count": 0}

    class _StrictRemoteLLM:
        is_remote_llm = True

        def chat(self, message: str, history: list[dict], language: str = "fr", tp_context: dict | None = None) -> str:
            called["count"] += 1
            return '{"EX-01": [{"function": "doubler", "args": [5], "expected": 10, "description": "doubler(5)==10"}]}'

    cases = _try_llm_cases_for_specs(
        _StrictRemoteLLM(),  # type: ignore[arg-type]
        requirements=[{"id": "EX-01", "text": "La fonction doubler renvoie le double"}],
        functions=[{"file": "calc.py", "name": "doubler", "args": ["x"]}],
    )
    assert called["count"] == 1
    assert "EX-01" in cases
    assert cases["EX-01"][0]["function"] == "doubler"
    assert cases["EX-01"][0]["expected"] == 10


def test_bug7_oversized_upload_returns_413_before_full_buffering():
    """Un upload depassant 5 Mo renvoie immediatement HTTP 413."""
    oversized = b"a" * (5 * 1024 * 1024 + 128)
    with TestClient(app) as client:
        student_headers = make_student_headers("Fatou Oversize")
        r_sub = client.post(
            "/api/submissions/upload",
            headers=student_headers,
            data={"assignment_id": "tp1", "student_name": "Fatou Oversize"},
            files=[("files", ("big.py", oversized, "text/x-python"))],
        )
        assert r_sub.status_code == 413, r_sub.text

        r_audit = client.post(
            "/api/audit/run",
            headers=student_headers,
            data={"project_name": "Oversize", "specs_text": "EX-01: test"},
            files=[("files", ("big.py", oversized, "text/x-python"))],
        )
        assert r_audit.status_code == 413, r_audit.text


def test_bug8_mcp_create_tp_with_dependencies_triggers_image_build(monkeypatch):
    """create_tp_with_sandbox avec dependances doit lancer build_assignment_image en arriere-plan."""
    built_event = threading.Event()
    captured: dict = {}

    def _fake_build(assignment_id: str, dependencies: list[str], **_kwargs):
        captured["assignment_id"] = assignment_id
        captured["dependencies"] = list(dependencies)
        built_event.set()
        return {"status": "ready"}

    monkeypatch.setattr(mcp_tools, "build_assignment_image", _fake_build)

    with TestClient(app) as client:
        teacher_token = _get_teacher_token(client)
        result = mcp_tools.tool_create_tp_with_sandbox(
            title="TP Numpy MCP Build",
            class_code="L3-MCP-BUILD",
            dependencies=["numpy"],
            auth_token=teacher_token,
        )
        assert result["image_status"] == "building"
        assert built_event.wait(timeout=3.0), "build_assignment_image n'a pas ete declenche !"
        assert captured["assignment_id"] == result["assignment_id"]
        assert captured["dependencies"] == ["numpy"]


def test_bug9_sanitize_csv_cell_handles_leading_whitespace():
    """Les cellules commencant par des espaces/tabs suivis de =, +, -, @ doivent etre neutralisees."""
    assert _sanitize_csv_cell("=SUM(A1:A2)").startswith("'")
    assert _sanitize_csv_cell(" =CMD|' /C calc'!A0").startswith("'")
    assert _sanitize_csv_cell("   +1+1").startswith("'")
    assert _sanitize_csv_cell("\t@HYPERLINK").startswith("'")
    assert _sanitize_csv_cell("   -2+3").startswith("'")
    assert _sanitize_csv_cell("Awa Diop") == "Awa Diop"


def test_pass2_audit_correlation_ignores_audits_created_after_submission():
    """Un audit lance APRES le rendu d'un TP ne doit jamais remonter comme signal pre-rendu."""
    import uuid
    from datetime import timedelta

    from app.db.database import SessionLocal
    from app.db.models import AuditFingerprint, Submission

    with TestClient(app) as client:
        teacher_headers = {"Authorization": f"Bearer {_get_teacher_token(client)}"}
        student_headers = make_student_headers("Ibrahima Chrono")

        # 1. Soumission d'abord
        r_sub = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Ibrahima Chrono", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 200, r_sub.text
        sub_id = r_sub.json()["submission_id"]

        # 2a. A04 : Pendant que le TP est actif (non termine), le Mode Audit est strictement verrouille (403)
        code = (config.DEMO_REPOS_DIR / "bon" / "stats.py").read_text(encoding="utf-8")
        r_aud_blocked = client.post(
            "/api/audit/run",
            headers=student_headers,
            data={"project_name": "DuringTP", "specs_text": "EX-01: moyenne([10, 14, 16]) == 13.33"},
            files=[("files", ("stats.py", code.encode("utf-8"), "text/x-python"))],
        )
        assert r_aud_blocked.status_code == 403, r_aud_blocked.text

        # 2b. On termine le TP (questions + defi) puis on lance l'audit APRES le rendu
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=student_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in qs]},
        )
        ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=student_headers,
            json={
                "code": ch["starter_code"]
                + "\ndef _filter_none(x):\n    if not x:\n        raise ValueError('empty')\n    return [v for v in x if v is not None]\n"
            },
        )

        r_aud = client.post(
            "/api/audit/run",
            headers=student_headers,
            data={"project_name": "PostSubmit", "specs_text": "EX-01: moyenne([10, 14, 16]) == 13.33"},
            files=[("files", ("stats.py", code.encode("utf-8"), "text/x-python"))],
        )
        assert r_aud.status_code == 200, r_aud.text
        aud_id = r_aud.json()["audit_id"]

        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            fp = db.query(AuditFingerprint).filter(AuditFingerprint.audit_id == aud_id).first()
            assert fp is not None
            fp.created_at = sub.created_at + timedelta(minutes=5)
            db.commit()

        r_sig = client.get(f"/api/submissions/{sub_id}/audit-signals", headers=teacher_headers)
        assert r_sig.status_code == 200, r_sig.text
        sig_ids = [s["audit_id"] for s in r_sig.json()["signals"]]
        assert aud_id not in sig_ids


def test_pass2_bughunt_blocked_after_classic_attempts_exhausted():
    """Un etudiant ayant epuise 3/3 essais classiques ne peut pas contourner via Bug Hunt."""
    with TestClient(app) as client:
        student_headers = make_student_headers("Oumar Attempts")
        r_sub = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Oumar Attempts", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 200
        sub_id = r_sub.json()["submission_id"]

        r_get = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers)
        assert r_get.status_code == 200
        for _ in range(config.MAX_CHALLENGE_ATTEMPTS):
            r_try = client.post(
                f"/api/submissions/{sub_id}/challenge",
                headers=student_headers,
                json={"code": "# tentative ratee"},
            )
            assert r_try.status_code == 200

        r_bh = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=student_headers)
        assert r_bh.status_code == 409


def test_pass2_audit_strict_owner_isolation_across_teachers():
    """Un autre enseignant (Prof B) ne doit ni lister ni lire les audits prives d'un autre utilisateur."""
    import uuid

    with TestClient(app) as client:
        student_headers = make_student_headers("Ndeye PrivateAudit")
        r_aud = client.post(
            "/api/audit/run",
            headers=student_headers,
            data={"project_name": "ProjetPrive", "specs_text": "", "use_demo": "true"},
        )
        assert r_aud.status_code == 200
        aud_id = r_aud.json()["audit_id"]

        suffix = uuid.uuid4().hex[:6]
        r_reg = client.post(
            "/api/auth/register",
            json={
                "full_name": "Prof Isolation",
                "email": f"prof-iso-{suffix}@isi.sn",
                "password": "Password123!",
                "invite_code": config.TEACHER_INVITE_CODE,
                "class_code": f"ISO-{suffix.upper()}",
            },
        )
        assert r_reg.status_code == 200, r_reg.text
        prof_b_headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

        r_mine = client.get("/api/audit/mine", headers=prof_b_headers)
        assert r_mine.status_code == 200
        assert all(a["audit_id"] != aud_id for a in r_mine.json())
        assert client.get(f"/api/audit/{aud_id}", headers=prof_b_headers).status_code == 403
        assert client.get(f"/api/audit/{aud_id}/trace", headers=prof_b_headers).status_code == 403
        assert (
            client.post(
                f"/api/audit/{aud_id}/prove-fix",
                headers=prof_b_headers,
                json={"target_file": "facturation.py", "proposed_code": "x = 1"},
            ).status_code
            == 403
        )


def test_pass2_mcp_endpoint_handles_malformed_and_non_dict_json_without_500():
    """POST /api/mcp doit retourner une erreur JSON-RPC propre (-32700 / -32600), jamais 500."""
    with TestClient(app) as client:
        r_bad = client.post("/api/mcp", content="not-json", headers={"Content-Type": "application/json"})
        assert r_bad.status_code == 200
        assert r_bad.json()["error"]["code"] == -32700

        r_arr = client.post("/api/mcp", json=[1, 2, 3])
        assert r_arr.status_code == 200
        assert r_arr.json()["error"]["code"] == -32600


def test_pass3_student_report_hides_audit_correlation_signal_while_teacher_sees_it():
    """Le signal de correlation Mode Audit est visible par l'enseignant proprietaire mais JAMAIS par l'etudiant."""
    with TestClient(app) as client:
        teacher_headers = {"Authorization": f"Bearer {_get_teacher_token(client)}"}
        student_headers = make_student_headers("Mariama ReportSignal")
        code = (config.DEMO_REPOS_DIR / "bon" / "stats.py").read_text(encoding="utf-8")

        # 1. Audit AVANT rendu
        r_aud = client.post(
            "/api/audit/run",
            headers=student_headers,
            data={"project_name": "PreAuditSignal", "specs_text": "EX-01: moyenne([10, 14, 16]) == 13.33"},
            files=[("files", ("stats.py", code.encode("utf-8"), "text/x-python"))],
        )
        assert r_aud.status_code == 200

        # 2. Soumission + QCM + Defi
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Mariama ReportSignal", "repo_url": "local://bon"},
        ).json()["submission_id"]
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=student_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": "WRONG"} for q in qs]},
        )
        client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers)
        passing_challenge = (
            code
            + "\ndef _filter_none(x):\n    if not x:\n        raise ValueError('empty')\n    return [v for v in x if v is not None]\n"
        )
        client.post(f"/api/submissions/{sub_id}/challenge", headers=student_headers, json={"code": passing_challenge})

        # 3. Etudiant : aucun flag ni texte audit_correlation_signal
        rep_stu = client.get(f"/api/submissions/{sub_id}/report", headers=student_headers).json()
        assert "audit_correlation_signal" not in rep_stu["flags"]
        assert "Signal contextuel (Mode Audit)" not in rep_stu["explanation"]

        # 4. Enseignant proprietaire : voit le flag et le signal
        rep_prof = client.get(f"/api/submissions/{sub_id}/report", headers=teacher_headers).json()
        assert "audit_correlation_signal" in rep_prof["flags"]


def test_pass3_answers_rejects_empty_and_duplicate_ids_and_locks_mutually_with_examiner():
    """POST /answers rejette [] et doublons (400), et QCM <-> Examinateur sont mutuellement verrouilles (409)."""
    with TestClient(app) as client:
        student_headers = make_student_headers("Pape MutualLock")

        # 1. Vide + doublons -> 400 (jamais 500)
        sub1 = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Pape MutualLock", "repo_url": "local://bon"},
        ).json()["submission_id"]
        qs1 = client.get(f"/api/submissions/{sub1}/questions", headers=student_headers).json()
        assert client.post(f"/api/submissions/{sub1}/answers", headers=student_headers, json={"answers": []}).status_code == 400
        q0 = qs1[0]["question_id"]
        assert (
            client.post(
                f"/api/submissions/{sub1}/answers",
                headers=student_headers,
                json={"answers": [{"question_id": q0, "answer": "a"}, {"question_id": q0, "answer": "b"}]},
            ).status_code
            == 400
        )

        # 2. QCM soumis -> Examinateur bloque (409)
        r_ok = client.post(
            f"/api/submissions/{sub1}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": "WRONG"} for q in qs1]},
        )
        assert r_ok.status_code == 200
        assert client.post(f"/api/submissions/{sub1}/examiner/start", headers=student_headers).status_code == 409

        # 3. Examinateur repondu -> QCM classique bloque (409)
        sub2 = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Pape MutualLock", "repo_url": "local://bon"},
        ).json()["submission_id"]
        ex_state = client.post(f"/api/submissions/{sub2}/examiner/start", headers=student_headers).json()
        pq = ex_state["pending_question"]
        assert pq is not None
        client.post(
            f"/api/submissions/{sub2}/examiner/answer",
            headers=student_headers,
            json={"answer": pq["choices"][0] if pq["choices"] else "test"},
        )
        qs2 = client.get(f"/api/submissions/{sub2}/questions", headers=student_headers).json()
        assert (
            client.post(
                f"/api/submissions/{sub2}/answers",
                headers=student_headers,
                json={"answers": [{"question_id": q["question_id"], "answer": "x"} for q in qs2]},
            ).status_code
            == 409
        )


def test_pass3_docker_run_probe_handles_forged_marker_and_malformed_json(tmp_path: Path, monkeypatch):
    """run_probe exige nonce_marker (rejette PROBE_MARKER forge) et ne crashe pas sur JSON tronque."""
    from app.sandbox.docker_runner import PROBE_MARKER, DockerSandboxRunner

    runner = DockerSandboxRunner()
    (tmp_path / "stats.py").write_text("def moyenne(x): return 1\n", encoding="utf-8")

    # 1. Code etudiant qui forge PROBE_MARKER statique -> doit retourner SandboxError
    monkeypatch.setattr(
        runner,
        "_run_docker",
        lambda *_args, **_kwargs: (f"{PROBE_MARKER}\n{{\"ok\": true, \"value\": \"999\"}}\n", "", None),
    )
    res_forged = runner.run_probe(tmp_path, "stats.py", "moyenne", [[1, 2]])
    assert res_forged["ok"] is False
    assert res_forged["exception"] == "SandboxError"

    # 2. Sortie tronquee apres nonce_marker -> doit retourner SandboxError proprement sans IndexError/JSONDecodeError
    def _fake_truncated(cmd, _container_name, timeout=None):
        nonce = next(x.split("=", 1)[1] for x in cmd if isinstance(x, str) and x.startswith("CODECHECK_PROBE_MARKER="))
        return f"{nonce}\nnot-valid-json", "", None

    monkeypatch.setattr(runner, "_run_docker", _fake_truncated)
    res_trunc = runner.run_probe(tmp_path, "stats.py", "moyenne", [[1, 2]])
    assert res_trunc["ok"] is False
    assert res_trunc["exception"] == "SandboxError"


def test_pass4_multi_zip_upload_enforces_global_file_limit():
    """Plusieurs petits .zip combines ne peuvent plus contourner la limite globale de 50 fichiers."""
    import io
    import zipfile

    import pytest
    from app.sandbox.upload_handler import UploadSecurityError, collect_safe_uploaded_files

    def _make_zip(prefix: str, count: int) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for i in range(count):
                zf.writestr(f"{prefix}_{i}.py", "x = 1\n")
        return buf.getvalue()

    with pytest.raises(UploadSecurityError, match="Trop de fichiers"):
        collect_safe_uploaded_files(
            [("a.zip", _make_zip("a", 30)), ("b.zip", _make_zip("b", 30))]
        )


def test_pass4_teacher_cannot_submit_to_another_teachers_tp_and_invalid_tp_id_rejected():
    """Un prof B ne peut pas soumettre sur le TP du prof A (403) et un ID de TP malforme est rejete (400)."""
    import uuid

    with TestClient(app) as client:
        suffix = uuid.uuid4().hex[:6]
        r_reg = client.post(
            "/api/auth/register",
            json={
                "full_name": "Prof B Submit",
                "email": f"profb-sub-{suffix}@isi.sn",
                "password": "Password123!",
                "invite_code": config.TEACHER_INVITE_CODE,
                "class_code": f"PB-{suffix.upper()}",
            },
        )
        assert r_reg.status_code == 200
        prof_b = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

        # 1. Prof B bloque sur TP1 (appartient a prof@isi.sn)
        r_sub = client.post(
            "/api/submissions",
            headers=prof_b,
            json={"assignment_id": "tp1", "student_name": "Fake", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 403

        r_up = client.post(
            "/api/submissions/upload",
            headers=prof_b,
            data={"assignment_id": "tp1", "student_name": "Fake"},
            files=[("files", ("stats.py", b"def moyenne(x): return 1\n", "text/x-python"))],
        )
        assert r_up.status_code == 403

        # 2. ID personnalise invalide -> 400
        r_bad_id = client.post(
            "/api/assignments",
            headers=prof_b,
            json={
                "id": "../bad/id",
                "class_code": f"PB-{suffix.upper()}",
                "title": "TP Mauvais ID",
                "challenge_target_file": "stats.py",
            },
        )
        assert r_bad_id.status_code == 400


def test_pass4_sandbox_agent_cleans_upload_temp_dir_even_under_mock():
    """SandboxTestAgent.cleanup supprime le dossier temporaire upload:// meme sous MockPythonAdapter."""
    import json

    from app.agents.sandbox_agent import SandboxTestAgent

    agent = SandboxTestAgent(MockPythonAdapter())
    preloaded = json.dumps([{"path": "stats.py", "content": "def moyenne(x): return sum(x)/len(x)\n"}])
    repo_dir, _files, _snap, _target, _trace = agent.checkout_and_capture(
        "upload://test.zip",
        "stats.py",
        preloaded_files_json=preloaded,
    )
    temp_parent = repo_dir.parent
    assert temp_parent.exists()
    agent.cleanup(repo_dir)
    assert not temp_parent.exists()


def test_pass4_spec_audit_picks_first_failed_diagnosis_when_first_test_passes():
    """Si le 1er test d'une exigence passe et le 2e echoue, reason_fr affiche le diagnostic du 2e test."""
    spec_agent = SpecAuditAgent(MockPythonAdapter())
    files = [
        {
            "path": "calc.py",
            "content": "def doubler(x):\n    return 2 if x == 1 else 999\n",
        }
    ]
    specs = "EX-01 : doubler(1) == 2 et doubler(5) == 10"
    report, _ = spec_agent.audit_project(files=files, specs_text=specs)
    req = report["requirements"][0]
    assert req["status"] == "en_echec"
    assert req["tests_passed"] == 1
    assert req["tests_total"] == 2
    assert "999" in req["reason_fr"]



