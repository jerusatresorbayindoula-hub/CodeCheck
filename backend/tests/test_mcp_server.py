"""Tests complets Partie 3 : Serveur MCP CodeCheck (7 outils + verrou anti-triche 403 + JSON-RPC stdio & HTTP)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import config
from app.main import app
from mcp_server.server import handle_jsonrpc_message
from tests.conftest import make_student_headers


def _get_teacher_token(client: TestClient) -> str:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_mcp_handshake_and_tools_list():
    init = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["serverInfo"]["name"] == "codecheck-mcp"

    listed = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert listed is not None
    names = {t["name"] for t in listed["result"]["tools"]}
    expected = {
        "list_flagged_submissions",
        "inspect_submission_code",
        "get_oral_sheet",
        "create_tp_with_sandbox",
        "get_class_analytics",
        "get_my_tp_feedback",
        "run_practice_sandbox",
    }
    assert expected.issubset(names)


def test_mcp_teacher_tools_and_student_rbac():
    with TestClient(app) as client:
        teacher_token = _get_teacher_token(client)
        student_headers = make_student_headers("Aissatou MCP")
        student_token = student_headers["Authorization"].removeprefix("Bearer ")

        # 1. Cree une soumission TP1
        r_sub = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Aissatou MCP", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 200, r_sub.text
        sub_id = r_sub.json()["submission_id"]

        # 2. Etudiant bloque sur les outils enseignant (403)
        denied = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "inspect_submission_code",
                    "arguments": {"submission_id": sub_id, "auth_token": student_token},
                },
            }
        )
        assert denied is not None
        assert denied["result"]["isError"] is True
        assert denied["result"]["structuredContent"]["status_code"] == 403

        # 3. Enseignant : create_tp_with_sandbox via POST /api/mcp
        r_create = client.post(
            "/api/mcp",
            headers={"Authorization": f"Bearer {teacher_token}"},
            json={
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "create_tp_with_sandbox",
                    "arguments": {
                        "title": "TP Tri MCP",
                        "class_code": "L3-MCP-TEST",
                        "description": "Algorithme de tri",
                        "challenge_target_file": "auto",
                    },
                },
            },
        )
        assert r_create.status_code == 200
        create_res = r_create.json()["result"]
        assert create_res["isError"] is False
        assert create_res["structuredContent"]["class_code"] == "L3-MCP-TEST"

        # 4. Enseignant : inspect_submission_code + get_oral_sheet + get_class_analytics + list_flagged_submissions
        for tool_name, args in [
            ("inspect_submission_code", {"submission_id": sub_id}),
            ("get_oral_sheet", {"submission_id": sub_id}),
            ("get_class_analytics", {"assignment_id": "tp1"}),
            ("list_flagged_submissions", {"assignment_id": "tp1", "include_all": True}),
        ]:
            resp = handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 20,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": args},
                },
                default_auth_token=teacher_token,
            )
            assert resp is not None
            assert resp["result"]["isError"] is False, resp

        # Verifie qu'inspect_submission_code renvoie bien des fichiers
        inspect_resp = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {"name": "inspect_submission_code", "arguments": {"submission_id": sub_id}},
            },
            default_auth_token=teacher_token,
        )
        assert inspect_resp["result"]["structuredContent"]["files_count"] >= 1


def test_mcp_student_post_tp_tools_enforce_403_anticheat_lock():
    with TestClient(app) as client:
        student_headers = make_student_headers("Cheikh AntiCheatMCP")
        student_token = student_headers["Authorization"].removeprefix("Bearer ")

        r_sub = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "student_name": "Cheikh AntiCheatMCP", "repo_url": "local://bon"},
        )
        assert r_sub.status_code == 200
        sub_id = r_sub.json()["submission_id"]

        # 1. PENDANT le TP actif -> get_my_tp_feedback & run_practice_sandbox STRICTEMENT verrouilles (403)
        locked_fb = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 30,
                "method": "tools/call",
                "params": {"name": "get_my_tp_feedback", "arguments": {"submission_id": sub_id}},
            },
            default_auth_token=student_token,
        )
        assert locked_fb["result"]["isError"] is True
        assert locked_fb["result"]["structuredContent"]["status_code"] == 403

        locked_prac = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 31,
                "method": "tools/call",
                "params": {
                    "name": "run_practice_sandbox",
                    "arguments": {"submission_id": sub_id, "code": "def f(x): return x + 1\n"},
                },
            },
            default_auth_token=student_token,
        )
        assert locked_prac["result"]["isError"] is True
        assert locked_prac["result"]["structuredContent"]["status_code"] == 403

        # 2. Termine QCM + Defi
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=student_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in qs]},
        )
        ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers).json()
        passing_defi = (
            ch["starter_code"]
            + "\ndef _filter_none(x):\n    if not x:\n        raise ValueError('empty')\n    return [v for v in x if v is not None]\n"
        )
        client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=student_headers,
            json={"code": passing_defi},
        )

        # 3. APRES la fin du TP -> les 2 outils post-TP se debloquent !
        unlocked_fb = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 32,
                "method": "tools/call",
                "params": {"name": "get_my_tp_feedback", "arguments": {"submission_id": sub_id}},
            },
            default_auth_token=student_token,
        )
        assert unlocked_fb["result"]["isError"] is False, unlocked_fb
        assert "scores" in unlocked_fb["result"]["structuredContent"]

        unlocked_prac = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 33,
                "method": "tools/call",
                "params": {
                    "name": "run_practice_sandbox",
                    "arguments": {
                        "submission_id": sub_id,
                        "code": "def double(n):\n    return n * 2\n",
                        "target_file": "practice.py",
                        "function_name": "double",
                        "args": [21],
                    },
                },
            },
            default_auth_token=student_token,
        )
        assert unlocked_prac["result"]["isError"] is False, unlocked_prac
        assert unlocked_prac["result"]["structuredContent"]["ok"] is True
        assert str(unlocked_prac["result"]["structuredContent"]["value"]) == "42"
