"""Tests du chronometre par question (mode Examinateur uniquement, 90 secondes)."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import config
from app.agents.examiner_agent import load_examiner_state, save_examiner_state
from app.db.database import SessionLocal
from app.db.models import Submission
from app.main import app
from tests.conftest import make_student_headers


def _login_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _create_submission(client: TestClient, headers: dict[str, str], name: str) -> str:
    res = client.post(
        "/api/submissions",
        headers=headers,
        json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": name},
    )
    assert res.status_code == 200, res.text
    return res.json()["submission_id"]


def _start_with_intention_answered(
    client: TestClient,
    sub_id: str,
    headers: dict[str, str],
) -> dict:
    state = client.post(f"/api/submissions/{sub_id}/examiner/start", headers=headers).json()
    if state.get("intention_question"):
        response = client.post(
            f"/api/submissions/{sub_id}/examiner/answer",
            headers=headers,
            json={"answer": "J'ai choisi cette organisation pour clarifier le code."},
        )
        assert response.status_code == 200, response.text
        state = response.json()
    return state


def _shift_pending_served_at(sub_id: str, seconds_ago: int) -> str:
    shifted = (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()
    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        assert sub is not None
        state = load_examiner_state(sub)
        assert state["pending_question"] is not None
        state["pending_question"]["served_at"] = shifted
        save_examiner_state(sub, state)
        db.commit()
    return shifted


def _get_pending_expected_answer(sub_id: str) -> str:
    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        assert sub is not None
        state = load_examiner_state(sub)
        pending = state["pending_question"]
        assert pending is not None
        return str(state["proofs"][pending["proof_key"]]["result"])


def test_examiner_timer_starts_only_for_student_and_persists_on_reload():
    with TestClient(app) as client:
        teacher_headers = _login_teacher(client)
        student_headers = make_student_headers("Timer Persist")
        sub_id = _create_submission(client, student_headers, "Timer Persist")

        # Un appel par l'enseignant ne demarre PAS le chrono
        t_start = client.post(f"/api/submissions/{sub_id}/examiner/start", headers=teacher_headers)
        assert t_start.status_code == 200
        assert t_start.json()["intention_question"]
        assert t_start.json()["pending_question"] is None

        t_get = client.get(f"/api/submissions/{sub_id}/examiner", headers=teacher_headers)
        assert t_get.status_code == 200
        assert t_get.json()["intention_question"]
        assert t_get.json()["pending_question"] is None

        # La question d'intention ne demarre pas le chrono technique
        s_get = client.get(f"/api/submissions/{sub_id}/examiner", headers=student_headers)
        assert s_get.status_code == 200
        assert s_get.json()["intention_question"]
        assert s_get.json()["pending_question"] is None

        # Le chrono demarre quand la reponse d'intention fait apparaitre la premiere question notee
        s_start = client.post(
            f"/api/submissions/{sub_id}/examiner/answer",
            headers=student_headers,
            json={"answer": "J'ai choisi cette organisation pour clarifier le code."},
        )
        assert s_start.status_code == 200
        s_pending = s_start.json()["pending_question"]
        assert s_pending["served_at"] is not None
        assert s_pending["time_limit_seconds"] == 90
        assert 85 <= s_pending["remaining_seconds"] <= 90

        # Simule 40s ecoulees puis un rechargement (GET + POST start)
        shifted = _shift_pending_served_at(sub_id, 40)

        reload_get = client.get(f"/api/submissions/{sub_id}/examiner", headers=student_headers)
        assert reload_get.status_code == 200
        assert reload_get.json()["pending_question"]["served_at"] == shifted
        assert 45 <= reload_get.json()["pending_question"]["remaining_seconds"] <= 52

        reload_start = client.post(f"/api/submissions/{sub_id}/examiner/start", headers=student_headers)
        assert reload_start.status_code == 200
        assert reload_start.json()["pending_question"]["served_at"] == shifted
        assert 45 <= reload_start.json()["pending_question"]["remaining_seconds"] <= 52


def test_legacy_examiner_state_requires_intention_before_pending_question_timer():
    with TestClient(app) as client:
        student_headers = make_student_headers("Timer Legacy State")
        sub_id = _create_submission(client, student_headers, "Timer Legacy State")
        _start_with_intention_answered(client, sub_id, student_headers)

        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            old_state = load_examiner_state(sub)
            old_state.pop("intention")
            old_state["history"] = []
            old_state["status"] = "in_progress"
            old_state["pending_question"]["served_at"] = (
                datetime.now(timezone.utc) - timedelta(seconds=30)
            ).isoformat()
            save_examiner_state(sub, old_state)
            db.commit()

        migrated = client.post(
            f"/api/submissions/{sub_id}/examiner/start", headers=student_headers
        )
        assert migrated.status_code == 200
        assert migrated.json()["intention_question"]
        assert migrated.json()["pending_question"] is None

        intention_response = client.post(
            f"/api/submissions/{sub_id}/examiner/answer",
            headers=student_headers,
            json={"answer": "Je commencerais par repérer les cas limites."},
        )
        assert intention_response.status_code == 200
        pending = intention_response.json()["pending_question"]
        assert pending is not None
        assert pending["served_at"] is not None
        assert 85 <= pending["remaining_seconds"] <= 90


def test_examiner_late_answer_accepted_hidden_from_student_and_visible_to_teacher():
    with TestClient(app) as client:
        teacher_headers = _login_teacher(client)
        student_headers = make_student_headers("Timer Late")
        sub_id = _create_submission(client, student_headers, "Timer Late")

        start_res = _start_with_intention_answered(client, sub_id, student_headers)
        first_served_at = start_res["pending_question"]["served_at"]
        assert first_served_at is not None

        # Question 1 : dans les temps (20s ecoulees)
        _shift_pending_served_at(sub_id, 20)
        ans1 = _get_pending_expected_answer(sub_id)
        r1 = client.post(
            f"/api/submissions/{sub_id}/examiner/answer",
            headers=student_headers,
            json={"answer": ans1},
        )
        assert r1.status_code == 200
        data1 = r1.json()
        assert data1["history"][0]["is_late"] is None
        assert data1["history"][0]["elapsed_seconds"] is None

        # Question 2 : un nouveau chrono frais (~90s) demarre
        pending2 = data1["pending_question"]
        assert pending2 is not None
        assert pending2["served_at"] != first_served_at
        assert 85 <= pending2["remaining_seconds"] <= 90

        # Simule 120s ecoulees sur la Question 2 (> 90s)
        _shift_pending_served_at(sub_id, 120)
        expired_get = client.get(f"/api/submissions/{sub_id}/examiner", headers=student_headers)
        assert expired_get.status_code == 200
        assert expired_get.json()["pending_question"]["remaining_seconds"] == 0

        ans2 = _get_pending_expected_answer(sub_id)
        r2 = client.post(
            f"/api/submissions/{sub_id}/examiner/answer",
            headers=student_headers,
            json={"answer": ans2},
        )
        assert r2.status_code == 200
        data2 = r2.json()
        assert data2["questions_answered"] == 2
        # Jamais expose a l'etudiant
        for item in data2["history"]:
            assert item["is_late"] is None
            assert item["elapsed_seconds"] is None

        # L'etudiant ne voit pas is_late meme via GET /examiner
        s_state = client.get(f"/api/submissions/{sub_id}/examiner", headers=student_headers).json()
        for item in s_state["history"]:
            assert item["is_late"] is None
            assert item["elapsed_seconds"] is None

        # L'enseignant voit bien elapsed_seconds et is_late
        t_state = client.get(f"/api/submissions/{sub_id}/examiner", headers=teacher_headers).json()
        assert t_state["history"][0]["is_late"] is False
        assert 15 <= t_state["history"][0]["elapsed_seconds"] <= 30
        assert t_state["history"][1]["is_late"] is True
        assert t_state["history"][1]["elapsed_seconds"] >= 115

        # Verifie la persistance exacte en base
        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            raw_state = load_examiner_state(sub)
            assert raw_state["history"][0]["is_late"] is False
            assert raw_state["history"][1]["is_late"] is True
            assert raw_state["history"][1]["elapsed_seconds"] >= 115


def test_examiner_late_answer_does_not_change_score_or_challenge_timer():
    with TestClient(app) as client:
        student_on_time = make_student_headers("Score OnTime")
        student_late = make_student_headers("Score Late")
        s_ok = _create_submission(client, student_on_time, "Score OnTime")
        s_late = _create_submission(client, student_late, "Score Late")

        # Parcours complet avec reponses correctes dans les temps
        st_ok = _start_with_intention_answered(client, s_ok, student_on_time)
        guard = 0
        while st_ok["status"] != "concluded" and guard < 8:
            guard += 1
            ans = _get_pending_expected_answer(s_ok)
            st_ok = client.post(
                f"/api/submissions/{s_ok}/examiner/answer",
                headers=student_on_time,
                json={"answer": ans},
            ).json()
        assert st_ok["status"] == "concluded"

        # Parcours complet avec reponses correctes TOUTES hors delai (120s)
        st_late = _start_with_intention_answered(client, s_late, student_late)
        guard = 0
        while st_late["status"] != "concluded" and guard < 8:
            guard += 1
            _shift_pending_served_at(s_late, 120)
            ans = _get_pending_expected_answer(s_late)
            st_late = client.post(
                f"/api/submissions/{s_late}/examiner/answer",
                headers=student_late,
                json={"answer": ans},
            ).json()
        assert st_late["status"] == "concluded"

        rep_ok = client.get(f"/api/submissions/{s_ok}/report", headers=student_on_time).json()
        rep_late = client.get(f"/api/submissions/{s_late}/report", headers=student_late).json()
        assert rep_late["scores"]["questions"] == rep_ok["scores"]["questions"]
        assert rep_late["scores"]["total"] == rep_ok["scores"]["total"]

        # Le chrono du Defi reste totalement independant
        assert config.CHALLENGE_TIME_LIMIT_SECONDS == 60
        with SessionLocal() as db:
            sub = db.get(Submission, s_late)
            assert sub is not None
            assert sub.challenge_started_at is None
