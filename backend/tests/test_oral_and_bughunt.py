"""Tests complets Partie 2 : Soutenance Orale Vocale (AI Viva Voce) + Injection de Bug AST (Bug Hunt)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext

from fastapi.testclient import TestClient

from app import config
from app.agents.examiner_agent import load_examiner_state, save_examiner_state
from app.api import oral_bughunt_routes
from app.db.database import SessionLocal
from app.db.models import Submission
from app.agents.bug_hunt_agent import BugHuntAgent
from app.languages.mock_python import MockPythonAdapter
from app.main import app
from tests.conftest import make_student_headers

SAMPLE_STATS_CODE = (
    "def moyenne(notes):\n"
    "    if not notes:\n"
    "        raise ValueError('liste vide')\n"
    "    return sum(notes) / len(notes)\n\n"
    "def filtrer_valides(notes):\n"
    "    return [n for n in notes if 0 <= n <= 20]\n"
)


def _create_ready_submission(client: TestClient, headers: dict[str, str]) -> str:
    res = client.post(
        "/api/submissions",
        headers=headers,
        json={
            "assignment_id": "tp1",
            "student_name": "Fatou OralBug",
            "repo_url": "local://bon",
        },
    )
    assert res.status_code == 200, res.text
    sub_id = res.json()["submission_id"]
    state = client.get(f"/api/submissions/{sub_id}", headers=headers).json()
    assert state["status"] == "ready", state
    return sub_id


def _login_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_examiner_history_hides_expected_from_student_but_shows_it_to_owner():
    with TestClient(app) as client:
        student_headers = make_student_headers("Examiner Expected Privacy")
        teacher_headers = _login_teacher(client)
        sub_id = _create_ready_submission(client, student_headers)

        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            sub.examiner_state_json = json.dumps(
                {
                    "status": "in_progress",
                    "step_count": 1,
                    "journal": [],
                    "history": [
                        {
                            "id": "question-1",
                            "function": "moyenne",
                            "file": "stats.py",
                            "question": "Quelle valeur retourne la fonction ?",
                            "given": "10",
                            "expected": "15",
                        }
                    ],
                }
            )
            db.commit()

        student_state = client.get(
            f"/api/submissions/{sub_id}/examiner", headers=student_headers
        )
        teacher_state = client.get(
            f"/api/submissions/{sub_id}/examiner", headers=teacher_headers
        )

        assert student_state.status_code == 200, student_state.text
        assert student_state.json()["history"][0]["expected"] == ""
        assert teacher_state.status_code == 200, teacher_state.text
        assert teacher_state.json()["history"][0]["expected"] == "15"


def test_bughunt_agent_injects_verified_ast_bug_and_evaluates_repair():
    agent = BugHuntAgent(MockPythonAdapter())
    hunt, trace = agent.generate_bug_hunt(
        source_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
    )
    assert trace.status == "ok"
    assert hunt["buggy_code"] != SAMPLE_STATS_CODE
    assert len(hunt["broken_symptoms"]) >= 1

    # Soumettre le code bugge tel quel -> doit echouer
    bad_eval, _ = agent.evaluate_fix(
        buggy_code=hunt["buggy_code"],
        repaired_code=hunt["buggy_code"],
        target_file="stats.py",
        verification_cases=hunt["verification_cases"],
    )
    assert bad_eval["fixed"] is False

    # Soumettre le code repare (original) -> doit passer avec diff !
    good_eval, _ = agent.evaluate_fix(
        buggy_code=hunt["buggy_code"],
        repaired_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
        verification_cases=hunt["verification_cases"],
    )
    assert good_eval["fixed"] is True
    assert good_eval["tests_passed"] == good_eval["tests_total"] > 0
    assert "bugge/stats.py" in good_eval["diff"]


def test_concurrent_bughunt_submissions_cannot_exceed_attempt_limit(monkeypatch):
    from app.config import MAX_CHALLENGE_ATTEMPTS

    with TestClient(app) as client:
        headers = make_student_headers("BugHunt Concurrent Attempts")
        sub_id = _create_ready_submission(client, headers)
        started = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=headers)
        assert started.status_code == 200, started.text
        buggy_code = started.json()["buggy_code"]

        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            sub.challenge_attempts = MAX_CHALLENGE_ATTEMPTS - 1
            state = load_examiner_state(sub)
            state["bug_hunt"]["attempts_used"] = MAX_CHALLENGE_ATTEMPTS - 1
            save_examiner_state(sub, state)
            db.commit()

        # Simule deux workers : ils ne partagent pas le verrou local au processus.
        monkeypatch.setattr(
            oral_bughunt_routes,
            "_get_submission_lock",
            lambda _submission_id: nullcontext(),
        )
        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [
                workers.submit(
                    client.post,
                    f"/api/submissions/{sub_id}/bug-hunt/submit",
                    headers=headers,
                    json={"code": buggy_code},
                )
                for _ in range(2)
            ]
            responses = [future.result() for future in futures]

        assert sorted(response.status_code for response in responses) == [200, 409]
        accepted = next(response for response in responses if response.status_code == 200)
        assert accepted.json()["attempts_used"] == MAX_CHALLENGE_ATTEMPTS
        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            assert sub.challenge_attempts == MAX_CHALLENGE_ATTEMPTS


def test_bughunt_api_end_to_end():
    from app.config import DEMO_REPOS_DIR

    with TestClient(app) as client:
        headers = make_student_headers("Ousmane BugHunt")
        sub_id = _create_ready_submission(client, headers)

        original_code = (DEMO_REPOS_DIR / "bon" / "stats.py").read_text(encoding="utf-8")

        r_start = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=headers)
        assert r_start.status_code == 200, r_start.text
        hunt = r_start.json()
        assert hunt["buggy_code"]
        assert len(hunt["broken_symptoms"]) >= 1

        # 1. Envoi sans correction -> fixed == False
        r_bad = client.post(
            f"/api/submissions/{sub_id}/bug-hunt/submit",
            headers=headers,
            json={"code": hunt["buggy_code"]},
        )
        assert r_bad.status_code == 200, r_bad.text
        assert r_bad.json()["fixed"] is False

        # 2. Soumet la vraie reparation (code original fonctionnel)
        r_ok = client.post(
            f"/api/submissions/{sub_id}/bug-hunt/submit",
            headers=headers,
            json={"code": original_code},
        )
        assert r_ok.status_code == 200, r_ok.text
        assert r_ok.json()["fixed"] is True
        assert r_ok.json()["diff"]


def test_oral_defense_adaptive_followup_and_teacher_oral_sheet():
    with TestClient(app) as client:
        headers = make_student_headers("Mariama VivaVoce")
        sub_id = _create_ready_submission(client, headers)

        # 1. Demarrage soutenance orale
        r_start = client.post(
            f"/api/submissions/{sub_id}/oral/start",
            headers=headers,
            json={"language": "fr"},
        )
        assert r_start.status_code == 200, r_start.text
        oral = r_start.json()
        assert oral["status"] == "in_progress"
        assert oral["total_questions"] >= 1
        assert oral["current_question"] is not None

        # 2. Reponse trop courte/floue -> declenche une relance adaptative !
        r_vague = client.post(
            f"/api/submissions/{sub_id}/oral/answer",
            headers=headers,
            json={"transcript": "ca marche bien", "input_mode": "voice", "duration_seconds": 3},
        )
        assert r_vague.status_code == 200, r_vague.text
        vague_body = r_vague.json()
        assert vague_body["awaiting_followup"] is True
        assert vague_body["needs_followup"] is True

        # 3. Repond clairement a toutes les questions restantes jusqu'a conclusion
        cur = vague_body
        safety = 0
        while cur["status"] != "completed" and safety < 10:
            safety += 1
            fn = (cur["current_question"] or {}).get("function", "fonction")
            resp = client.post(
                f"/api/submissions/{sub_id}/oral/answer",
                headers=headers,
                json={
                    "transcript": (
                        f"Dans ma fonction {fn}, je verifie d'abord si la liste de notes est vide pour lever "
                        "une ValueError, puis je calcule le resultat sur les valeurs valides entre 0 et 20."
                    ),
                    "input_mode": "voice",
                    "duration_seconds": 18,
                },
            )
            assert resp.status_code == 200, resp.text
            cur = resp.json()

        assert cur["status"] == "completed"
        assert len(cur["transcript"]) >= cur["total_questions"] + 1

        # 4. Le prof voit la transcription vocale dans la Fiche d'oral 2 min !
        login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        assert login.status_code == 200
        teacher_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        rep = client.get(f"/api/submissions/{sub_id}/report", headers=teacher_headers)
        assert rep.status_code == 200, rep.text
        free_answers = rep.json()["oral_sheet"]["free_text_answers"]
        assert any("[Soutenance orale" in item["question"] for item in free_answers)
