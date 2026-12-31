"""Suite de tests de non-regression couvrant l'audit exhaustif B01-B62."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app import config
from app.agents.sandbox_agent import _validate_pytest_code_ast
from app.agents.security_audit_agent import SecurityAuditAgent
from app.agents.trace_emitter import redact_trace_event
from app.analysis.coverage import build_requirement_coverage
from app.db.database import SessionLocal
from app.db.models import Assignment, AuditFingerprint, FixProof, Submission
from app.llm.router import MultiLLMRouter
from app.main import app
from app.reports.builder import is_evaluation_complete
from app.sandbox.case_evaluator import values_match
from app.sandbox.docker_runner import PYTEST_MARKER, DockerSandboxRunner
from app.sandbox.upload_handler import UploadSecurityError, collect_safe_uploaded_files
from app.scoring.engine import compute_scores
from app.services.anomaly_grouping import group_test_anomalies
from mcp_server.server import handle_jsonrpc_message
from tests.conftest import make_student_headers


def _get_teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _make_zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_b01_http_mcp_rejects_server_env_token(monkeypatch):
    """B01 : /api/mcp over HTTP ne doit JAMAIS retomber sur CODECHECK_MCP_TOKEN."""
    with TestClient(app) as client:
        teacher_headers = _get_teacher_headers(client)
        teacher_token = teacher_headers["Authorization"].split(" ", 1)[1]
        monkeypatch.setenv("CODECHECK_MCP_TOKEN", teacher_token)

        # Appel HTTP sans Bearer -> doit echouer (401) malgre CODECHECK_MCP_TOKEN defini cote serveur
        res = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 101,
                "method": "tools/call",
                "params": {"name": "get_class_analytics", "arguments": {}},
            },
        )
        assert res.status_code == 200
        payload = res.json()["result"]
        assert payload["isError"] is True
        assert payload["structuredContent"]["status_code"] == 401


def test_b02_llm_health_requires_auth_and_strips_last_call_text():
    """B02 : GET /api/system/llm-health exige auth et ne renvoie jamais last_call.text."""
    with TestClient(app) as client:
        assert client.get("/api/system/llm-health").status_code == 401
        st_headers = make_student_headers("B02 Student")
        res = client.get("/api/system/llm-health", headers=st_headers)
        assert res.status_code == 200
        last_call = res.json().get("last_call") or {}
        assert "text" not in last_call


def test_b04_single_failing_challenge_does_not_unlock_tp_and_queued_is_incomplete():
    """B04 : 1 essai defi rate (sur 3) ne debloque pas le post-TP, et status=queued reste incomplet."""
    sub_queued = Submission(
        id="sub-queued-b04",
        assignment_id="tp1",
        student_name="Test",
        repo_url="local://bon",
        status="queued",
        challenge_passed=4,
        challenge_total=4,
        challenge_attempts=1,
    )
    assert is_evaluation_complete(sub_queued) is False

    with TestClient(app) as client:
        st_headers = make_student_headers("B04 AntiCheat")
        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "B04 AntiCheat", "repo_url": "local://bon"},
        ).json()["submission_id"]
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=st_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=st_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in qs]},
        )
        client.get(f"/api/submissions/{sub_id}/challenge", headers=st_headers)
        # 1 seul essai volontairement rate -> evaluation toujours en cours, Tuteur bloque !
        client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=st_headers,
            json={"code": "def moyenne(x):\n    return 0\n"},
        )
        rep = client.get(f"/api/submissions/{sub_id}/report", headers=st_headers).json()
        assert rep["evaluation_complete"] is False
        st_tutor = client.get(f"/api/tutor/status/{sub_id}", headers=st_headers).json()
        assert st_tutor["allowed"] is False


def test_b05_bughunt_blocked_after_classic_challenge_started():
    """B05 : Impossible de basculer vers Bug Hunt apres avoir ouvert le defi classique."""
    with TestClient(app) as client:
        st_headers = make_student_headers("B05 Switch")
        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "B05 Switch", "repo_url": "local://bon"},
        ).json()["submission_id"]
        assert client.get(f"/api/submissions/{sub_id}/challenge", headers=st_headers).status_code == 200
        r_bh = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=st_headers)
        assert r_bh.status_code == 409


def test_b06_docker_runner_rejects_forged_static_marker_and_ignores_student_stdout_errors(tmp_path: Path):
    """B06 : Un faux PYTEST_MARKER dans stdout ou un faux ModuleNotFoundError en stdout sont ignores."""
    runner = DockerSandboxRunner()
    forged_report = json.dumps({"summary": {"passed": 99, "total": 99}})
    fake_proc = MagicMock(
        stdout=f"ModuleNotFoundError: No module named 'fake_pkg'\n{PYTEST_MARKER}\n{forged_report}",
        stderr="",
    )
    with patch("app.sandbox.docker_runner.subprocess.run", return_value=fake_proc):
        res = runner.run_public_tests(config.DEMO_REPOS_DIR / "bon", tmp_path)

    assert res["status"] == "error"
    assert res["passed"] == 0
    assert "fake_pkg" not in (res.get("error") or "")


def test_b07_validate_pytest_code_ast_blocks_dangerous_constructs():
    """B07 : L'AST validator bloque import os as x, open(), getattr() et __subclasses__."""
    dangerous_snippets = [
        "import os as o\ndef test_a(): assert o.listdir('.')\n",
        "def test_open(): assert open('/etc/passwd').read()\n",
        "def test_getattr(): assert getattr(__builtins__, 'eval')\n",
        "def test_dunder(): assert ().__class__.__base__.__subclasses__()\n",
        "def test_import_call(): assert __import__('subprocess')\n",
    ]
    for code in dangerous_snippets:
        ok, _ = _validate_pytest_code_ast(code)
        assert ok is False, f"Should have blocked: {code}"

    safe_code = "import pytest\nimport math\ndef test_ok():\n    assert math.isclose(1.0, 1.0)\n"
    ok_safe, _ = _validate_pytest_code_ast(safe_code)
    assert ok_safe is True


def test_b12_partial_qcm_answers_rejected_400():
    """B12 : Soumettre seulement une partie des questions QCM doit renvoyer 400."""
    with TestClient(app) as client:
        st_headers = make_student_headers("B12 Partial")
        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "B12 Partial", "repo_url": "local://bon"},
        ).json()["submission_id"]
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=st_headers).json()
        assert len(qs) >= 2
        res = client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=st_headers,
            json={"answers": [{"question_id": qs[0]["question_id"], "answer": qs[0]["choices"][0]}]},
        )
        assert res.status_code == 400


def test_b13_student_never_sees_audit_correlation_signal_in_list_or_trace():
    """B13 : list_submissions et redact_trace_event masquent audit_correlation_signal aux etudiants."""
    redacted_corr = redact_trace_event(
        {
            "agent_name": "AuditCorrelationAgent",
            "proof_summary": "Signal audit_correlation_signal detecte (corrélation Audit -> TP)",
        },
        include_sensitive=False,
    )
    assert "audit_correlation_signal" not in json.dumps(redacted_corr)
    assert "corrélation" not in json.dumps(redacted_corr).lower()

    redacted_bh = redact_trace_event(
        {
            "agent_name": "BugHuntAgent",
            "proof_summary": "Bug injecté dans moyenne() (mutation_operateur) — 1 symptôme",
        },
        include_sensitive=False,
    )
    assert "mutation_operateur" not in json.dumps(redacted_bh)


def test_b14_and_b19_fix_proofs_isolated_and_payload_bounded():
    """B14 & B19 : Les FixProofs prof sont masques aux etudiants et patched_files est borne."""
    with TestClient(app) as client:
        st_headers = make_student_headers("B14 Student")
        t_headers = _get_teacher_headers(client)
        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "B14 Student", "repo_url": "local://bon"},
        ).json()["submission_id"]

        # Seed un FixProof enseignant
        with SessionLocal() as db:
            db.add(
                FixProof(
                    id="fp-teacher-b14",
                    submission_id=sub_id,
                    author_user_id="teacher-demo-b14",
                    author_role="teacher",
                    patched_files_json=json.dumps({"stats.py": "def moyenne(x): return 0\n"}),
                    unified_diff="--- a\n+++ b\n",
                    before_passed=2,
                    before_total=4,
                    after_passed=4,
                    after_total=4,
                    is_proven_green=True,
                )
            )
            db.commit()

        # Pendant TP actif -> liste vide pour etudiant, visible pour prof
        stu_body = client.get(f"/api/submissions/{sub_id}/fix-proofs", headers=st_headers).json()
        assert stu_body["fix_proofs"] == []
        prof_body = client.get(f"/api/submissions/{sub_id}/fix-proofs", headers=t_headers).json()
        assert len(prof_body["fix_proofs"]) == 1

        # B19 : payload > 20 fichiers rejete (422)
        too_many_files = {f"f{i}.py": "x = 1\n" for i in range(25)}
        r_big = client.post(
            f"/api/submissions/{sub_id}/prove-fix",
            headers=t_headers,
            json={"patched_files": too_many_files},
        )
        assert r_big.status_code == 422


def test_b15_malformed_test_cases_json_does_not_crash_assignments_list():
    """B15 : Un public_test_cases_json corrompu ne fait pas planter GET /api/assignments en 500."""
    with TestClient(app) as client:
        with SessionLocal() as db:
            db.add(
                Assignment(
                    id="tp-corrupt-b15",
                    class_code="L3GL-ISI",
                    teacher_name="Prof Test",
                    title="TP Corrompu",
                    language="python",
                    public_tests_path="assignments/tp1/tests_publics",
                    hidden_tests_path="assignments/tp1/tests_caches",
                    challenge_prompt="Defi",
                    challenge_target_file="stats.py",
                    public_test_cases_json=json.dumps([{"function": "", "bad": 1}, "not-a-dict"]),
                )
            )
            db.commit()
        try:
            res = client.get("/api/assignments")
            assert res.status_code == 200
            found = [a for a in res.json() if a["id"] == "tp-corrupt-b15"]
            assert len(found) == 1
            assert found[0]["public_test_cases"] == []
        finally:
            with SessionLocal() as db:
                obj = db.get(Assignment, "tp-corrupt-b15")
                if obj:
                    db.delete(obj)
                    db.commit()


def test_b18_mcp_invalid_arguments_type_returns_jsonrpc_error():
    """B18 : tools/call avec arguments != dict retourne une erreur JSON-RPC propre."""
    resp = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "get_class_overview", "arguments": ["bad"]},
        },
        allow_env_token=False,
    )
    assert "error" in resp
    assert resp["error"]["code"] == -32602


def test_b22_and_b23_router_failover_triggers_on_provider_error():
    """B22 & B23 : Un echec provider ou contenu vide declenche bien le circuit breaker et le failover."""
    from app.llm.providers.groq_client import GroqProvider

    class FailingProvider:
        name = "gemini"
        model = "fake"
        is_cloud = True
        configured = True

        def complete(self, prompt: str, *, system: str = "", timeout: float = 5.0) -> tuple[str, int, int]:
            raise RuntimeError("HTTP 429 quota")

    class HealthyProvider:
        name = "groq"
        model = "llama-3.3"
        is_cloud = True
        configured = True

        def complete(self, prompt: str, *, system: str = "", timeout: float = 5.0) -> tuple[str, int, int]:
            return "OK from groq", 50, 20

    router = MultiLLMRouter(
        providers={"gemini": FailingProvider(), "groq": HealthyProvider()},
        mode="auto",
    )
    res = router.complete("Bonjour", task_type="default")
    assert res.provider == "groq"
    assert res.text == "OK from groq"
    assert router._failures["gemini"] >= 1

    # B23 : GroqProvider rejette un payload OpenAI-compatible avec content=None au lieu de renvoyer "None"
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"choices": [{"message": {"content": None}}], "usage": {}}
    groq = GroqProvider(api_key="test-key")
    with patch("app.llm.providers.groq_client.httpx.post", return_value=fake_resp):
        with pytest.raises(RuntimeError):
            groq.complete("hello")


def test_b25_invalid_upload_filename_raises_upload_security_error():
    """B25 : Un nom de fichier invalide ou ZipSlip via dossier ignore leve UploadSecurityError (400)."""
    with pytest.raises(UploadSecurityError):
        collect_safe_uploaded_files([("..\\..\\etc\\passwd", b"root")])
    with pytest.raises(UploadSecurityError):
        collect_safe_uploaded_files([("node_modules/../../evil.py", b"x = 1")])


def test_b27_values_match_distinguishes_bool_and_int():
    """B27 : values_match ne confond plus True==1 ni False==0."""
    assert values_match({"ok": True, "value": True}, 1) is False
    assert values_match({"ok": True, "value": False}, 0) is False
    assert values_match({"ok": True, "value": True}, True) is True
    assert values_match({"ok": True, "value": 1}, 1.0) is True


def test_b28_security_audit_detects_aliased_os_system_and_nested_sql_concat():
    """B28 : SecurityAuditAgent detecte import os as o -> o.system() et concat SQL imbriquee."""
    code = (
        "import os as operating_sys\n"
        "def run_cmd(x):\n"
        "    operating_sys.system(x)\n"
        "def query(cursor, user_id):\n"
        "    cursor.execute('SELECT * FROM users WHERE id=' + str(user_id) + ' LIMIT 1')\n"
    )
    agent = SecurityAuditAgent()
    result, _ = agent.analyze_files([{"path": "vuln.py", "content": code}])
    rules = {f["rule_id"] for f in result["findings"]}
    assert "SEC-CMD-001" in rules
    assert "SEC-SQLI-001" in rules


def test_b35_teacher_opening_challenge_does_not_start_student_timer():
    """B35 : Un enseignant qui consulte GET /challenge ne demarre pas le chrono de l'etudiant."""
    with TestClient(app) as client:
        st_headers = make_student_headers("B35 Timer")
        t_headers = _get_teacher_headers(client)
        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "B35 Timer", "repo_url": "local://bon"},
        ).json()["submission_id"]

        r_prof = client.get(f"/api/submissions/{sub_id}/challenge", headers=t_headers)
        assert r_prof.status_code == 200
        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            assert sub.challenge_started_at is None


def test_b39_audit_prove_fix_records_fingerprint():
    """B39 : POST /api/audit/prove-fix enregistre une empreinte AuditFingerprint sur les fichiers corriges."""
    with TestClient(app) as client:
        st_headers = make_student_headers("B39 Fingerprint")
        proj_zip = _make_zip_bytes(
            {
                "calc.py": (
                    "def add(a, b):\n"
                    "    return a - b\n"
                )
            }
        )
        r_run = client.post(
            "/api/audit/run",
            headers=st_headers,
            data={"project_name": "ProjB39", "specs_text": "EX-01: add(2, 3) == 5"},
            files=[("files", ("proj.zip", proj_zip, "application/zip"))],
        )
        assert r_run.status_code == 200, r_run.text
        audit_id = r_run.json()["audit_id"]

        r_fix = client.post(
            f"/api/audit/{audit_id}/prove-fix",
            headers=st_headers,
            json={"target_file": "calc.py", "proposed_code": "def add(a, b):\n    return a + b\n"},
        )
        assert r_fix.status_code == 200, r_fix.text
        with SessionLocal() as db:
            fps = db.query(AuditFingerprint).filter(AuditFingerprint.audit_id == audit_id).all()
            assert len(fps) >= 2  # empreinte initiale + empreinte apres correctif


def test_b45_scoring_clamping_parametrized_coverage_and_anomaly_grouping():
    """B45 : compute_scores borne les compteurs, coverage gere [param] et anomaly_grouping priorise 'obtenu'."""
    scored = compute_scores(10, 4, -2, 3, 9, 4)
    assert scored["scores"]["tests"] == 40.0
    assert scored["scores"]["questions"] == 0.0
    assert scored["scores"]["challenge"] == 30.0
    assert scored["scores"]["total"] == 70.0

    cov = build_requirement_coverage(
        requirements=[{"id": "EX-01", "title": "Moyenne", "verifiable": True, "expected_tests": ["test_moy"]}],
        test_results=[{"test": "test_moy[case1]", "outcome": "passed", "requirement_id": "EX-01"}],
        execution_status="ok",
        test_suite_status="validated",
    )
    assert cov["requirements"][0]["status"] == "verified"

    grouped = group_test_anomalies(
        [
            {
                "test": "test_vide",
                "file": "stats.py",
                "line": 5,
                "error": "attendu ValueError, obtenu ZeroDivisionError",
            }
        ]
    )
    assert grouped[0]["exception_type"] == "ZeroDivisionError"
