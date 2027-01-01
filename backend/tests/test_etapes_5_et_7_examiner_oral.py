"""Tests Etapes 5 & 7 : Agent Examinateur adaptatif (outils + garde-fous), fiche d'oral 2 min et vue classe."""

from fastapi.testclient import TestClient

from app import config
from app.agents.examiner_agent import INTENTION_QUESTION, ExaminerAgent, load_examiner_state
from app.db.database import SessionLocal
from app.db.models import Assignment, Submission
from app.languages.mock_python import MockPythonAdapter
from app.main import app
from tests.conftest import make_student_headers


def _login_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_examiner_guardrails_block_unknown_tool_missing_function_missing_proof_and_early_conclude():
    """Verifie tous les garde-fous de l'Examinateur (page 9 & 14) + secours JSON invalide."""

    class MisbehavingLLM:
        is_remote_llm = False

        def __init__(self):
            self.calls = 0

        def decide_examiner_step(self, **_kwargs):
            self.calls += 1
            script = [
                {"outil": "outil_pirate"},
                {"outil": "executer", "fonction": "fonction_qui_nexiste_pas", "args": []},
                {"outil": "interroger", "preuve": "p99", "question": "Sans preuve ?"},
                {"outil": "conclure", "bilan": "Trop tot !"},
                "REPONSE_NON_JSON_INVALIDE",
            ]
            if self.calls <= len(script):
                return script[self.calls - 1]
            raise RuntimeError("Erreur LLM simulee")

    with TestClient(app) as client:
        student_headers = make_student_headers("Guardrail Test")
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Guardrail Test"},
        ).json()["submission_id"]

    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        tp = db.get(Assignment, sub.assignment_id)
        examiner = ExaminerAgent(adapter=MockPythonAdapter(), llm=MisbehavingLLM())
        state = examiner.advance_until_question_or_done(db, sub, tp)
        assert state["intention"]["answer"] is None
        state = examiner.submit_answer(
            db, sub, tp, given_answer="J'ai séparé les calculs pour mieux traiter les cas limites."
        )

        # Les 4 mauvaises decisions ont ete refusees, puis le fallback a repris proprement !
        results = [entry["resultat"] for entry in state["journal"]]
        assert "outil inconnu" in results
        assert "fonction absente du code" in results
        assert any("pas de question sans preuve" in str(r) for r in results)
        # Grace au secours automatique, l'agent a fini par executer une vraie preuve et poser une question
        assert len(state["proofs"]) >= 1
        assert state["pending_question"] is not None or state["status"] == "concluded"


def test_examiner_adapts_on_wrong_answer_and_varies_between_students():
    """Deux etudiants recoivent des cas differents, et une mauvaise reponse provoque une relance plus simple."""
    with TestClient(app) as client:
        teacher_headers = _login_teacher(client)
        headers_a = make_student_headers("Etudiant A")
        headers_b = make_student_headers("Etudiant B")

        s1 = client.post(
            "/api/submissions",
            headers=headers_a,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Etudiant A"},
        ).json()["submission_id"]
        not_started_answer = client.post(
            f"/api/submissions/{s1}/examiner/answer",
            headers=headers_a,
            json={"answer": "Réponse envoyée trop tôt."},
        )
        assert not_started_answer.status_code == 409
        s2 = client.post(
            "/api/submissions",
            headers=headers_b,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Etudiant B"},
        ).json()["submission_id"]

        st1 = client.post(f"/api/submissions/{s1}/examiner/start", headers=headers_a).json()
        st2 = client.post(f"/api/submissions/{s2}/examiner/start", headers=headers_b).json()
        assert st1["status"] == "in_progress"
        assert st1["intention_question"]
        assert st1["intention_question"] == INTENTION_QUESTION
        assert st1["pending_question"] is None
        assert st1["questions_answered"] == 0
        assert st1["intention_answered"] is False
        assert st2["intention_question"] == st1["intention_question"]

        blank_intention = client.post(
            f"/api/submissions/{s1}/examiner/answer",
            headers=headers_a,
            json={"answer": "   "},
        )
        assert blank_intention.status_code == 400

        intention_answer = "J'ai choisi de traiter les cas limites avant de calculer le résultat."
        st1 = client.post(
            f"/api/submissions/{s1}/examiner/answer",
            headers=headers_a,
            json={"answer": intention_answer},
        ).json()
        assert st1["intention_question"] is None
        assert st1["intention_answered"] is True
        assert st1["questions_answered"] == 0
        assert st1["history"] == []
        assert st1["pending_question"] is not None
        assert st1["pending_question"]["served_at"] is not None

        st2 = client.post(
            f"/api/submissions/{s2}/examiner/answer",
            headers=headers_b,
            json={"answer": "J'ai découpé le problème en étapes pour rendre le code lisible."},
        ).json()
        assert st2["pending_question"] is not None

        first_fn_s1 = st1["pending_question"]["function"]

        # Etudiant A repond FAUX a la 1re question (avec note libre pour le prof)
        st1_after_wrong = client.post(
            f"/api/submissions/{s1}/examiner/answer",
            headers=headers_a,
            json={
                "answer": "REPONSE_VOLONTAIREMENT_FAUSSE",
                "free_text_note": "Je pense que la fonction renvoie toujours 0.",
            },
        ).json()
        assert st1_after_wrong["questions_answered"] == 1
        assert st1_after_wrong["history"][0]["is_correct"] is False
        # Adaptation : l'examinateur relance sur la meme fonction avec un cas plus simple !
        assert st1_after_wrong["pending_question"] is not None
        assert st1_after_wrong["pending_question"]["function"] == first_fn_s1
        assert "plus simple" in st1_after_wrong["pending_question"]["reason"].lower()

        # Etudiant A termine l'entretien (au moins 3 questions)
        current = st1_after_wrong
        guard = 0
        while current["status"] != "concluded" and guard < 6:
            guard += 1
            choice = current["pending_question"]["choices"][0]
            current = client.post(
                f"/api/submissions/{s1}/examiner/answer",
                headers=headers_a,
                json={"answer": choice},
            ).json()

        assert current["status"] == "concluded"
        assert current["questions_answered"] >= 3
        assert current["bilan"]

        # Fiche d'oral 2 min + reponses libres presentes pour l'enseignant (masquees pour l'etudiant)
        student_rep = client.get(f"/api/submissions/{s1}/report", headers=headers_a).json()
        assert student_rep["oral_sheet"] is None

        prof_rep = client.get(f"/api/submissions/{s1}/report", headers=teacher_headers).json()
        assert prof_rep["oral_sheet"] is not None
        assert prof_rep["oral_sheet"]["duration_minutes"] == 2
        assert len(prof_rep["oral_sheet"]["points"]) >= 1
        assert len(prof_rep["oral_sheet"]["free_text_answers"]) >= 1
        free_text_answers = prof_rep["oral_sheet"]["free_text_answers"]
        assert any(item["answer"] == intention_answer for item in free_text_answers)
        assert any("toujours 0" in item["note"] for item in free_text_answers)

        # Vue classe enseignant (401 sans JWT, 200 avec JWT + cas les plus rates)
        assert client.get("/api/analytics/class").status_code == 401
        analytics = client.get("/api/analytics/class?assignment_id=tp1", headers=teacher_headers).json()
        assert analytics["total_submissions"] >= 2
        assert len(analytics["most_missed_cases"]) >= 1
