import os
import tempfile
from pathlib import Path

# Base temporaire dediee aux tests pour ne pas toucher la base MySQL locale
_tmp_db = Path(tempfile.gettempdir()) / "codecheck_test_suite.db"
if _tmp_db.exists():
    _tmp_db.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db}"
os.environ["TEACHER_PIN"] = "2026"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from tests.conftest import make_student_headers  # noqa: E402


def test_full_student_and_teacher_workflow():
    with TestClient(app) as client:
        # 1. Verifie que l'API repond et que TP1 est charge
        assert client.get("/health").status_code == 200
        assignments = client.get("/api/assignments").json()
        assert any(a["id"] == "tp1" and a["class_code"] == "L3GL-ISI" for a in assignments)

        # Soumission anonyme strictement refusee (401)
        anon_res = client.post(
            "/api/submissions",
            json={
                "assignment_id": "tp1",
                "repo_url": "local://copie_ia",
                "student_name": "Anonyme",
            },
        )
        assert anon_res.status_code == 401

        student_headers = make_student_headers("Amadou Test")

        # 2. L'etudiant connecte soumet un depot de demo local (en mode mock, les URL GitHub externes sont refusees)
        create_res = client.post(
            "/api/submissions",
            headers=student_headers,
            json={
                "assignment_id": "tp1",
                "repo_url": "local://copie_ia",
                "student_name": "Amadou Test",
            },
        )
        assert create_res.status_code == 200
        sub_id = create_res.json()["submission_id"]

        # 3. Verification du statut apres traitement
        state = client.get(f"/api/submissions/{sub_id}", headers=student_headers).json()
        assert state["status"] == "ready"
        assert state["tests_passed"] == 4

        # 4. Recuperation des 3 questions (on verifie que correct_answer est bien masquee et que le snippet code est present)
        questions = client.get(f"/api/submissions/{sub_id}/questions", headers=student_headers).json()
        assert len(questions) == 3
        for q in questions:
            assert "correct_answer" not in q
            assert "def " in q["code_snippet"]
            assert q["start_lineno"] >= 1

        # 5. Envoi des reponses de l'etudiant (puis verification du verrouillage definitif)
        ans_res = client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": "MAUVAISE_REPONSE"} for q in questions]},
        )
        assert ans_res.status_code == 200
        assert ans_res.json()["correct"] == 0

        # Toute tentative de modifier les reponses apres soumission doit etre refusee (409)
        retry_ans = client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=student_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": "AUTRE"} for q in questions]},
        )
        assert retry_ans.status_code == 409
        assert client.get(f"/api/submissions/{sub_id}", headers=student_headers).json()["answers_locked"] is True

        # 6. Defi de modification (code de depart + chrono serveur + soumission)
        challenge = client.get(f"/api/submissions/{sub_id}/challenge", headers=student_headers).json()
        assert "def moyenne" in challenge["starter_code"]
        assert challenge["time_limit_seconds"] > 0
        assert 0 < challenge["remaining_seconds"] <= challenge["time_limit_seconds"]
        assert challenge["expired"] is False

        ch_res = client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=student_headers,
            json={"code": challenge["starter_code"]},
        )
        assert ch_res.status_code == 200
        assert ch_res.json()["passed"] is False

        # 7. Generation du rapport (scores en placeholder sur main, preuves presentes)
        report = client.get(f"/api/submissions/{sub_id}/report", headers=student_headers).json()
        assert "scores" in report
        assert all(d["evidence"] for d in report["details"])

        # 8. Vue enseignant : acces refuse sans JWT, puis liste filtree + validation via JWT enseignant
        assert client.get("/api/submissions?assignment_id=tp1").status_code == 401
        login_res = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": "CodeCheck2026!"},
        )
        assert login_res.status_code == 200
        teacher_headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

        teacher_list = client.get("/api/submissions?assignment_id=tp1", headers=teacher_headers).json()
        assert any(item["submission_id"] == sub_id for item in teacher_list)

        # Le PIN 2026 ne suffit plus : un appel sans JWT prof est refuse (401)
        no_jwt = client.post(
            f"/api/reports/{report['report_id']}/validate",
            json={"decision": "oral_review_needed", "teacher_note": "A revoir"},
            headers={"X-Teacher-Pin": "2026"},
        )
        assert no_jwt.status_code == 401

        ok_jwt = client.post(
            f"/api/reports/{report['report_id']}/validate",
            json={"decision": "oral_review_needed", "teacher_note": "Convoquer 2 min a l'oral"},
            headers=teacher_headers,
        )
        assert ok_jwt.status_code == 200
        assert ok_jwt.json()["teacher_validation"] == "oral_review_needed"


def test_broken_repo_graceful_failure():
    with TestClient(app) as client:
        student_headers = make_student_headers("Moussa Casse")
        # Verifie qu'un repo casse passe proprement en statut failed sans crash
        res = client.post(
            "/api/submissions",
            headers=student_headers,
            json={
                "assignment_id": "tp1",
                "repo_url": "local://casse",
                "student_name": "Moussa Casse",
            },
        )
        assert res.status_code == 200
        sub_id = res.json()["submission_id"]

        state = client.get(f"/api/submissions/{sub_id}", headers=student_headers).json()
        assert state["status"] == "failed"
        assert "boucle infinie" in (state["error"] or "").lower()
