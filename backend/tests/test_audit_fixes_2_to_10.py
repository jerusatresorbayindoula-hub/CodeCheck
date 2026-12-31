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
