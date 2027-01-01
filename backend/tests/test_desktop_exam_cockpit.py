"""Tests complets pour l'Application Desktop 'Salle d'Examen & Cockpit Prof' (PDF #2 & #20).

Couvre :
- Telemetrie Salle d'Examen (blur, Alt+Tab, sortie plein ecran, collage > 80 car.) via API
- Confidentialite : `GET /api/desktop/submissions/{id}/exam-events` et `ReportResponse.exam_telemetry`
  strictement reserves a l'enseignant proprietaire (403 / None cote etudiant)
- Cockpit Prof Local : `GET /api/desktop/cockpit/status` (Docker + 6 images, LLM/Ollama, stats classe)
- Modules Desktop Python purs (`desktop.proctoring.ExamProctoringSession`, `desktop.cockpit_bridge.DesktopJSBridge`,
  `collect_local_folder_safe`, `desktop.app.parse_args`, `build_launcher_html`)
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import config
from app.main import app
from tests.conftest import make_student_headers

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from desktop.app import build_launcher_html, parse_args
from desktop.cockpit_bridge import DesktopJSBridge, collect_local_folder_safe
from desktop.proctoring import ExamProctoringSession


def _get_teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_desktop_exam_telemetry_api_and_teacher_only_visibility():
    with TestClient(app) as client:
        st_headers = make_student_headers("Oumar ExamDesktop")
        t_headers = _get_teacher_headers(client)

        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "Oumar ExamDesktop", "repo_url": "local://bon"},
        ).json()["submission_id"]

        # 1. Envoi d'evenements Salle d'Examen Desktop (Alt+Tab, perte focus, collage massif)
        r_post = client.post(
            f"/api/desktop/submissions/{sub_id}/exam-events",
            headers=st_headers,
            json={
                "events": [
                    {"event_type": "exam_started", "source": "desktop_pywebview", "phase": "general"},
                    {"event_type": "alt_tab", "source": "desktop_pywebview", "phase": "challenge", "detail": "Alt+Tab"},
                    {"event_type": "fullscreen_exit", "source": "desktop_pywebview", "phase": "challenge"},
                    {
                        "event_type": "large_paste",
                        "source": "desktop_pywebview",
                        "phase": "challenge",
                        "pasted_chars": 145,
                    },
                    {"event_type": "focus_restored", "source": "desktop_pywebview", "phase": "challenge", "duration_ms": 4200},
                ]
            },
        )
        assert r_post.status_code == 200, r_post.text
        assert r_post.json()["recorded"] == 5

        # 2. Etudiant bloque sur la lecture prof (403) et ne voit pas exam_telemetry dans son rapport
        assert client.get(f"/api/desktop/submissions/{sub_id}/exam-events", headers=st_headers).status_code == 403
        rep_stu = client.get(f"/api/submissions/{sub_id}/report", headers=st_headers).json()
        assert rep_stu["exam_telemetry"] is None

        # 3. Enseignant proprietaire voit la telemetrie neutre complete (API dediee + Rapport)
        r_prof_tel = client.get(f"/api/desktop/submissions/{sub_id}/exam-events", headers=t_headers)
        assert r_prof_tel.status_code == 200, r_prof_tel.text
        tel = r_prof_tel.json()["exam_telemetry"]
        assert tel["desktop_exam_mode"] is True
        assert tel["alt_tab_count"] == 1
        assert tel["fullscreen_exit_count"] == 1
        assert tel["large_paste_count"] == 1
        assert tel["total_pasted_chars"] == 145
        assert tel["total_unfocused_ms"] == 4200
        assert "Salle d'Examen Desktop" in tel["summary_fr"]

        rep_prof = client.get(f"/api/submissions/{sub_id}/report", headers=t_headers).json()
        assert rep_prof["exam_telemetry"] is not None
        assert rep_prof["exam_telemetry"]["alt_tab_count"] == 1


def test_desktop_cockpit_local_status_endpoint_is_teacher_only():
    with TestClient(app) as client:
        st_headers = make_student_headers("Eleve Cockpit")
        t_headers = _get_teacher_headers(client)

        assert client.get("/api/desktop/cockpit/status").status_code == 401
        assert client.get("/api/desktop/cockpit/status", headers=st_headers).status_code == 403

        fake_info = MagicMock(returncode=0, stdout="27.3.1\n", stderr="")
        fake_imgs = MagicMock(
            returncode=0,
            stdout="codecheck-runner:latest\ncodecheck-runner-node:latest\ncodecheck-runner-rust:latest\n",
            stderr="",
        )
        with patch("app.api.desktop_routes.subprocess.run", side_effect=[fake_info, fake_imgs]):
            res = client.get("/api/desktop/cockpit/status", headers=t_headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["docker"]["docker_available"] is True
        assert body["docker"]["images"]["python"]["installed"] is True
        assert body["docker"]["images"]["javascript"]["installed"] is True
        assert body["docker"]["images"]["rust"]["installed"] is True
        assert body["docker"]["images"]["java"]["installed"] is False
        assert "assignments_count" in body["class_summary"]
        assert body["exports"]["class_csv_endpoint"] == "/api/analytics/class/export.csv"


def test_desktop_proctoring_session_bridge_and_local_folder_collector(tmp_path: Path):
    sent_batches: list[tuple[str, dict, dict]] = []

    def _fake_transport(url: str, payload: dict, headers: dict) -> None:
        sent_batches.append((url, payload, headers))

    session = ExamProctoringSession(
        api_base_url="http://localhost:8000",
        submission_id="sub-desktop-123",
        auth_token="jwt-test-token",
        transport=_fake_transport,
    )
    session.start(start_os_watcher=False)
    session.record_event("alt_tab", detail="Alt+Tab test")
    session.record_event("large_paste", pasted_chars=120)
    session.stop()

    snap = session.get_snapshot()
    assert snap["active"] is False
    assert snap["alt_tab_count"] == 1
    assert snap["large_paste_count"] == 1
    assert len(sent_batches) >= 2
    assert sent_batches[0][0].endswith("/api/desktop/submissions/sub-desktop-123/exam-events")
    assert sent_batches[0][2]["Authorization"] == "Bearer jwt-test-token"

    # Collecteur de dossier local hors-ligne (multi-langages + ignore node_modules / .git)
    (tmp_path / "stats.py").write_text("def moyenne(x): return 1\n", encoding="utf-8")
    (tmp_path / "stats.rs").write_text("pub fn doubler(x: i32) -> i32 { x * 2 }\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "ignored.js").write_text("console.log(1);\n", encoding="utf-8")

    collected = collect_local_folder_safe(tmp_path)
    paths = {f["path"] for f in collected}
    assert paths == {"stats.py", "stats.rs"}

    # Bridge JS + CLI parser + HTML launcher
    bridge = DesktopJSBridge(
        mode="cockpit",
        api_base_url="http://localhost:8000",
        web_base_url="http://localhost:5173",
        proctoring=session,
    )
    info = bridge.get_desktop_info()
    assert info["is_desktop"] is True
    assert info["mode"] == "cockpit"

    args = parse_args(["--mode", "exam", "--submission", "sub-42", "--no-fullscreen"])
    assert args.mode == "exam" and args.submission == "sub-42" and args.no_fullscreen is True

    launcher_html = build_launcher_html(
        "http://localhost:8000",
        "http://localhost:5173",
        {"docker_available": True, "docker_version": "27.0", "images": {"python": {"installed": True}}},
    )
    assert "Mode Salle d'Examen Verrouillée" in launcher_html
    assert "Mode Cockpit Prof Local" in launcher_html
