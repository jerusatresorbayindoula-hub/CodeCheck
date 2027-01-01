import os
import tempfile
import urllib.parse
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

# Base SQLite isolee pour la suite de tests
_tmp_db = Path(tempfile.gettempdir()) / "codecheck_test_suite.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp_db}")
os.environ.setdefault("TEACHER_PIN", "2026")

from fastapi.testclient import TestClient  # noqa: E402
from app import config  # noqa: E402
from app.auth.security import create_oauth_state  # noqa: E402
from app.main import DEMO_TEACHER_EMAIL, DEMO_TEACHER_PASSWORD, app  # noqa: E402


def _make_student_headers(full_name: str) -> dict[str, str]:
    from app.auth.security import create_access_token
    from app.db.database import SessionLocal
    from app.db.models import User

    uid = str(uuid.uuid4())
    login = f"gh-{uid[:8]}"
    with SessionLocal() as db:
        db.add(
            User(
                id=uid,
                role="student",
                full_name=full_name,
                github_id=f"id-{uid[:10]}",
                github_login=login,
            )
        )
        db.commit()
    token = create_access_token(uid, "student", {"github_login": login})
    return {"Authorization": f"Bearer {token}"}


def test_teacher_login_and_isolation_and_assignment_creation():
    with TestClient(app) as client:
        # 1. Connexion du prof de demo seede au demarrage
        login_res = client.post(
            "/api/auth/login",
            json={"email": DEMO_TEACHER_EMAIL, "password": DEMO_TEACHER_PASSWORD},
        )
        assert login_res.status_code == 200
        demo_token = login_res.json()["access_token"]
        assert login_res.json()["user"]["role"] == "teacher"

        # 2. Mauvais mot de passe refuse
        bad_login = client.post(
            "/api/auth/login",
            json={"email": DEMO_TEACHER_EMAIL, "password": "wrong"},
        )
        assert bad_login.status_code == 401

        # 3. Inscription d'un second enseignant avec code d'invitation valide
        reg_res = client.post(
            "/api/auth/register",
            json={
                "full_name": "Prof. Ndiaye",
                "email": "ndiaye@isi.sn",
                "password": "SuperPassword123",
                "invite_code": config.TEACHER_INVITE_CODE,
                "class_code": "M1GL-ISI",
                "class_name": "Master 1 Genie Logiciel",
            },
        )
        assert reg_res.status_code == 200
        teacher2_token = reg_res.json()["access_token"]
        headers_t1 = {"Authorization": f"Bearer {demo_token}"}
        headers_t2 = {"Authorization": f"Bearer {teacher2_token}"}

        # 4. Prof 2 cree son propre TP
        tp_res = client.post(
            "/api/assignments",
            headers=headers_t2,
            json={
                "id": "tp2-m1",
                "class_code": "M1GL-ISI",
                "title": "TP2 — Analyse de donnees",
                "description": "Manipulation de listes Python",
                "instructions": "Implementez moyenne et filtrer_valides",
                "language": "python",
                "challenge_target_file": "stats.py",
                "challenge_prompt": "Ignorez les None dans moyenne(notes).",
            },
        )
        assert tp_res.status_code == 201
        assert tp_res.json()["id"] == "tp2-m1"

        # 5. Soumission sur tp1 (Prof 1) et tp2-m1 (Prof 2) par des etudiants connectes
        headers_s1 = _make_student_headers("Fatou L3")
        headers_s2 = _make_student_headers("Ibrahima M1")
        s1 = client.post(
            "/api/submissions",
            headers=headers_s1,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Fatou L3"},
        ).json()["submission_id"]
        s2 = client.post(
            "/api/submissions",
            headers=headers_s2,
            json={"assignment_id": "tp2-m1", "repo_url": "local://copie_ia", "student_name": "Ibrahima M1"},
        ).json()["submission_id"]

        # 6. Isolation : Prof 1 voit s1 mais PAS s2 ; Prof 2 voit s2 mais PAS s1
        list_t1 = client.get("/api/submissions", headers=headers_t1).json()
        list_t2 = client.get("/api/submissions", headers=headers_t2).json()
        ids_t1 = {item["submission_id"] for item in list_t1}
        ids_t2 = {item["submission_id"] for item in list_t2}
        assert s1 in ids_t1 and s2 not in ids_t1
        assert s2 in ids_t2 and s1 not in ids_t2

        # 7. Validation croisee interdite (Prof 2 ne peut pas valider un rapport de Prof 1)
        rep1 = client.get(f"/api/submissions/{s1}/report", headers=headers_t1).json()
        forbidden = client.post(
            f"/api/reports/{rep1['report_id']}/validate",
            headers=headers_t2,
            json={"decision": "approved", "teacher_note": "Tentative croisee"},
        )
        assert forbidden.status_code == 403

        # Prof 1 peut valider son propre rapport avec son JWT (sans X-Teacher-Pin)
        allowed = client.post(
            f"/api/reports/{rep1['report_id']}/validate",
            headers=headers_t1,
            json={"decision": "approved", "teacher_note": "Valide par JWT prof"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["teacher_validation"] == "approved"


def test_github_oauth_callback_and_student_role(monkeypatch):
    monkeypatch.setattr(config, "GITHUB_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(config, "GITHUB_CLIENT_SECRET", "test-client-secret")

    with TestClient(app) as client:
        # 1. Redirection OAuth vers GitHub
        login_resp = client.get("/api/auth/github/login", follow_redirects=False)
        assert login_resp.status_code == 302
        assert "github.com/login/oauth/authorize" in login_resp.headers["location"]

        # 2. Callback GitHub simule (state lie au cookie HttpOnly cc_oauth_state — A50)
        login_loc = urllib.parse.urlparse(login_resp.headers["location"])
        state = urllib.parse.parse_qs(login_loc.query)["state"][0]
        mock_token_resp = MagicMock()
        mock_token_resp.json.return_value = {"access_token": "gho_fake_token_123"}

        mock_user_resp = MagicMock(status_code=200)
        mock_user_resp.json.return_value = {
            "id": 987654,
            "login": "awa-dev",
            "name": "Awa Diallo",
            "avatar_url": "https://avatars.githubusercontent.com/u/987654",
        }

        with (
            patch("app.auth.routes.httpx.post", return_value=mock_token_resp),
            patch("app.auth.routes.httpx.get", return_value=mock_user_resp),
        ):
            cb_resp = client.get(
                f"/api/auth/github/callback?code=fake_code&state={state}",
                follow_redirects=False,
            )

        assert cb_resp.status_code == 302

        # A50 : rejouer le meme state ou appeler le callback sans cookie doit etre bloque (400)
        replay_resp = client.get(
            f"/api/auth/github/callback?code=fake_code&state={state}",
            follow_redirects=False,
        )
        assert replay_resp.status_code == 400
        location = cb_resp.headers["location"]
        parsed = urllib.parse.urlparse(location)
        # B37 : le JWT OAuth est passe via le fragment #token= (jamais dans la query string)
        assert "token" not in urllib.parse.parse_qs(parsed.query)
        token = urllib.parse.parse_qs(parsed.fragment)["token"][0]

        # 3. Verification du profil etudiant avec le JWT genere
        me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_resp.status_code == 200
        me = me_resp.json()
        assert me["role"] == "student"
        assert me["github_login"] == "awa-dev"
        assert me["full_name"] == "Awa Diallo"

        # 4. Un etudiant ne peut pas creer de TP (403)
        denied_tp = client.post(
            "/api/assignments",
            headers={"Authorization": f"Bearer {token}"},
            json={"title": "TP Pirate", "class_code": "L3GL-ISI"},
        )
        assert denied_tp.status_code == 403

        # 5. Quand OAuth est configure, la route demo doit etre bloquee (403)
        blocked_demo = client.post(
            "/api/auth/github/demo",
            json={"github_login": "papi343"},
        )
        assert blocked_demo.status_code == 403


def test_github_demo_verifies_account_exists_on_github(monkeypatch):
    monkeypatch.setattr(config, "GITHUB_CLIENT_ID", "")
    monkeypatch.setattr(config, "GITHUB_CLIENT_SECRET", "")
    monkeypatch.setattr(config, "ALLOW_DEMO_AUTH", True)

    with TestClient(app) as client:
        # Compte inexistant sur GitHub -> 404 rejete
        fake_404 = MagicMock(status_code=404)
        with patch("app.auth.routes.httpx.get", return_value=fake_404):
            res_missing = client.post(
                "/api/auth/github/demo",
                json={"github_login": "compte-qui-nexiste-pas-999999"},
            )
        assert res_missing.status_code == 404
        assert "n'existe pas" in res_missing.json()["detail"]

        # Compte reel verifie sur GitHub -> 200 avec vrai id/login
        real_200 = MagicMock(status_code=200)
        real_200.json.return_value = {
            "id": 1234567,
            "login": "papi343",
            "name": "Yaya Dabo",
            "avatar_url": "https://avatars.githubusercontent.com/u/1234567",
        }
        with patch("app.auth.routes.httpx.get", return_value=real_200):
            res_ok = client.post(
                "/api/auth/github/demo",
                json={"github_login": "papi343"},
            )
        assert res_ok.status_code == 200
        assert res_ok.json()["user"]["github_login"] == "papi343"
        assert res_ok.json()["user"]["full_name"] == "Yaya Dabo"


def test_logout_revokes_current_jwt():
    headers = _make_student_headers("JWT Revocation")
    with TestClient(app) as client:
        assert client.get("/api/auth/me", headers=headers).status_code == 200
        assert client.post("/api/auth/logout", headers=headers).status_code == 200
        assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_login_rate_limit_returns_429_after_five_attempts():
    from app.auth.rate_limit import limiter

    limiter.enabled = True
    limiter.reset()
    try:
        with TestClient(app) as client:
            for _ in range(5):
                response = client.post(
                    "/api/auth/login",
                    json={"email": "unknown@example.com", "password": "wrong"},
                )
                assert response.status_code == 401
            assert client.post(
                "/api/auth/login",
                json={"email": "unknown@example.com", "password": "wrong"},
            ).status_code == 429
    finally:
        limiter.reset()
        limiter.enabled = False
