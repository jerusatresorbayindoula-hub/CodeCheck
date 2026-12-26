import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app import config
from app.agents.sandbox_agent import capture_repo_files
from app.languages.docker_python import PythonDockerAdapter
from app.main import app
from app.reports.builder import extract_test_errors
from tests.conftest import make_student_headers


def _login_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


# --- ETAPE 1 : Mode simulation strict ---


def test_mock_mode_rejects_external_github_urls():
    """En mode mock, un depot GitHub inexistant ne doit JAMAIS recevoir 4/4."""
    with TestClient(app) as client:
        student_headers = make_student_headers("Test Faux Repo")
        res = client.post(
            "/api/submissions",
            headers=student_headers,
            json={
                "assignment_id": "tp1",
                "repo_url": "https://github.com/compte-inexistant/faux-repo",
                "student_name": "Test Faux Repo",
            },
        )
        assert res.status_code == 200
        sub_id = res.json()["submission_id"]

        state = client.get(f"/api/submissions/{sub_id}", headers=student_headers).json()
        assert state["status"] == "failed"
        assert state["tests_passed"] == 0
        assert "mode simulation" in (state["error"] or "").lower()


# --- ETAPE 2 : Corriges masques, acces fermes, PIN supprime, symlinks bloques ---


def test_le_corrige_reste_cache_avant_la_reponse():
    """Test exact du dossier d'audit (page 8) : aucune reponse attendue ni preuve avant reponse."""
    with TestClient(app) as client:
        student_headers = make_student_headers("Test")
        soumission = client.post(
            "/api/submissions",
            headers=student_headers,
            json={
                "assignment_id": "tp1",
                "repo_url": "local://bon",
                "student_name": "Test",
            },
        ).json()["submission_id"]

        rapport = client.get(f"/api/submissions/{soumission}/report", headers=student_headers).json()
        assert len(rapport["details"]) == 3
        assert all(not d["expected"] and not d["evidence"] for d in rapport["details"])
        assert rapport["agent_trace"] == []


def test_access_controls_pin_removed_and_register_protected():
    with TestClient(app) as client:
        # 1. Liste des soumissions interdite sans authentification
        assert client.get("/api/submissions").status_code == 401

        # 2. Inscription enseignant refusee sans code d'invitation valide
        bad_reg = client.post(
            "/api/auth/register",
            json={
                "full_name": "Etudiant Malin",
                "email": "malin@isi.sn",
                "password": "Password123!",
                "invite_code": "FAUX-CODE",
            },
        )
        assert bad_reg.status_code == 403

        # 3. Validation par ancien PIN 2026 strictement refusee
        student_headers = make_student_headers("Eleve")
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Eleve"},
        ).json()["submission_id"]
        rep_id = client.get(f"/api/submissions/{sub_id}/report", headers=student_headers).json()["report_id"]
        pin_res = client.post(
            f"/api/reports/{rep_id}/validate",
            json={"decision": "approved", "teacher_note": "Bypass PIN"},
            headers={"X-Teacher-Pin": "2026"},
        )
        assert pin_res.status_code == 401


def test_symlinks_and_path_traversal_are_blocked():
    """Bloque les liens symboliques visant des fichiers hors du depot (ex. backend/.env)."""
    adapter = PythonDockerAdapter()
    with tempfile.TemporaryDirectory() as tmp_parent:
        parent = Path(tmp_parent)
        secret_file = parent / ".env"
        secret_file.write_text("GEMINI_API_KEY=SUPER_SECRET_KEY\n", encoding="utf-8")

        repo_dir = parent / "repo"
        repo_dir.mkdir()
        (repo_dir / "legit.py").write_text("def ok(): return 1\n", encoding="utf-8")
        target = repo_dir / "stats.py"
        target.write_text("def moyenne(x): return 1\n", encoding="utf-8")

        # 1. Chemin traversal direct refuse
        with pytest.raises(PermissionError):
            adapter.fetch_source_snapshot(repo_dir, "../.env")

        # 2. Lien symbolique refuse meme sur Windows sans droits admin (via mock is_symlink)
        original_is_symlink = Path.is_symlink

        def fake_is_symlink(self: Path) -> bool:
            if self.name == "stats.py":
                return True
            return original_is_symlink(self)

        with patch.object(Path, "is_symlink", fake_is_symlink):
            with pytest.raises(PermissionError):
                adapter.fetch_source_snapshot(repo_dir, "stats.py")

            captured = capture_repo_files(repo_dir)
            paths = [f["path"] for f in captured]
            assert "stats.py" not in paths
            assert "legit.py" in paths


# --- ETAPE 3 : Rapport juste ("evaluation en cours"), chrono defi obligatoire + essais limites, erreurs Docker + uses_llm ---


def test_incomplete_report_shows_evaluation_in_progress_without_false_accusation():
    with TestClient(app) as client:
        student_headers = make_student_headers("Eleve En Cours")
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Eleve En Cours"},
        ).json()["submission_id"]

        # Avant QCM et defi : JAMAIS d'accusation "tests_ok_but_low_understanding"
        rep = client.get(f"/api/submissions/{sub_id}/report", headers=student_headers).json()
        assert rep["evaluation_complete"] is False
        assert "evaluation_in_progress" in rep["flags"]
        assert "tests_ok_but_low_understanding" not in rep["flags"]
        assert "en cours" in rep["explanation"].lower()


def test_challenge_requires_open_before_submit_and_enforces_max_attempts():
    with TestClient(app) as client:
        student_headers = make_student_headers("Eleve Chrono")
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Eleve Chrono"},
        ).json()["submission_id"]

        # 1. Soumission du defi SANS l'avoir ouvert d'abord -> 409 refuse !
        early = client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=student_headers,
            json={"code": "def moyenne(notes): return 0"},
        )
        assert early.status_code == 409

        # 2. Ouverture officielle du defi (demarre le chrono serveur)
        ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers).json()
        assert ch["attempts_used"] == 0
        assert ch["max_attempts"] == config.MAX_CHALLENGE_ATTEMPTS

        # 3. Essais autorises jusqu'a MAX_CHALLENGE_ATTEMPTS, puis 409
        for _ in range(config.MAX_CHALLENGE_ATTEMPTS):
            attempt = client.post(
                f"/api/submissions/{sub_id}/challenge",
                headers=student_headers,
                json={"code": ch["starter_code"]},
            )
            assert attempt.status_code == 200

        too_many = client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=student_headers,
            json={"code": ch["starter_code"]},
        )
        assert too_many.status_code == 409


def test_extract_test_errors_supports_docker_runner_format_and_uses_llm_reflects_fallback():
    docker_payload = json.dumps(
        {
            "status": "ok",
            "passed": 2,
            "failed": 1,
            "total": 3,
            "test_errors": [
                {
                    "test": "test_moyenne_vide",
                    "file": "/tmp/sandbox/stats.py",
                    "line": 4,
                    "error": "ZeroDivisionError: division by zero",
                }
            ],
        }
    )
    extracted = extract_test_errors(docker_payload)
    assert len(extracted) == 1
    assert extracted[0]["test"] == "test_moyenne_vide"
    assert extracted[0]["file"] == "stats.py"
    assert "ZeroDivisionError" in extracted[0]["error"]

    # En mode fallback (tests), uses_llm dans agent_trace doit etre False (pas True a tort !)
    with TestClient(app) as client:
        teacher_headers = _login_teacher(client)
        student_headers = make_student_headers("Trace Check")
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Trace Check"},
        ).json()["submission_id"]
        rep = client.get(f"/api/submissions/{sub_id}/report", headers=teacher_headers).json()
        assert len(rep["agent_trace"]) >= 3
        assert all(step["uses_llm"] is False for step in rep["agent_trace"])
