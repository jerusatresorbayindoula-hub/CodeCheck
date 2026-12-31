"""Tests complets Spec 04 : Graphe Multi-Agent Live (SSE /stream, Snapshot /trace, Replay & Cas attaque)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import make_student_headers


def test_submission_trace_snapshot_and_sse_stream():
    with TestClient(app) as client:
        headers = make_student_headers("Ndeye TraceLive")
        other_headers = make_student_headers("Autre Eleve")

        r_sub = client.post(
            "/api/submissions",
            headers=headers,
            json={"assignment_id": "tp1", "student_name": "Ndeye TraceLive", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 200
        sub_id = r_sub.json()["submission_id"]

        # 1. Securite : anonyme 401, autre etudiant 403
        assert client.get(f"/api/submissions/{sub_id}/trace").status_code == 401
        assert client.get(f"/api/submissions/{sub_id}/trace", headers=other_headers).status_code == 403

        # 2. Snapshot JSON complet (Replay + fallback polling)
        r_trace = client.get(f"/api/submissions/{sub_id}/trace", headers=headers)
        assert r_trace.status_code == 200, r_trace.text
        body = r_trace.json()
        assert body["run_id"] == sub_id
        assert body["status"] == "ready"
        assert len(body["events"]) >= 3
        assert any(e["category"] == "deterministic" for e in body["events"])
        assert all(bool(e["proof_summary"]) for e in body["events"])
        assert body["summary"]["deterministic_steps"] >= 2

        # 3. Flux SSE text/event-stream (rejoue le snapshot et termine proprement)
        r_sse = client.get(f"/api/submissions/{sub_id}/stream", headers=headers)
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers["content-type"]
        assert "event: snapshot" in r_sse.text
        assert "event: complete" in r_sse.text


def test_trace_on_cheating_repo_shows_sandbox_proof():
    with TestClient(app) as client:
        headers = make_student_headers("Triche Trace")
        r_sub = client.post(
            "/api/submissions",
            headers=headers,
            json={"assignment_id": "tp1", "student_name": "Triche Trace", "repo_url": "local://triche"},
        )
        assert r_sub.status_code == 200
        sub_id = r_sub.json()["submission_id"]

        r_trace = client.get(f"/api/submissions/{sub_id}/trace", headers=headers)
        assert r_trace.status_code == 200
        events = r_trace.json()["events"]
        sandbox_steps = [e for e in events if e["agent_name"] == "SandboxTestAgent"]
        assert len(sandbox_steps) >= 1
        assert any("0/4" in e["proof_summary"] for e in sandbox_steps)


def test_audit_trace_and_stream():
    with TestClient(app) as client:
        headers = make_student_headers("Audit Stream")
        r_audit = client.post(
            "/api/audit/run",
            headers=headers,
            data={"project_name": "demo_trace", "specs_text": "", "use_demo": "true"},
        )
        assert r_audit.status_code == 200
        audit_id = r_audit.json()["audit_id"]

        r_trace = client.get(f"/api/audit/{audit_id}/trace", headers=headers)
        assert r_trace.status_code == 200
        assert len(r_trace.json()["events"]) >= 2

        r_sse = client.get(f"/api/audit/{audit_id}/stream", headers=headers)
        assert r_sse.status_code == 200
        assert "event: snapshot" in r_sse.text
