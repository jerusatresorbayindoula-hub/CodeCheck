"""Tests Etapes 5 & 7 : Agent Examinateur adaptatif (outils + garde-fous), fiche d'oral 2 min et vue classe."""

from fastapi.testclient import TestClient

from app import config
from app.agents.examiner_agent import ExaminerAgent, load_examiner_state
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
        s2 = client.post(
            "/api/submissions",
            headers=headers_b,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Etudiant B"},
        ).json()["submission_id"]

        st1 = client.post(f"/api/submissions/{s1}/examiner/start", headers=headers_a).json()
        st2 = client.post(f"/api/submissions/{s2}/examiner/start", headers=headers_b).json()
        assert st1["status"] == "in_progress"
        assert st1["pending_question"] is not None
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
        assert "toujours 0" in prof_rep["oral_sheet"]["free_text_answers"][0]["note"]

        # Vue classe enseignant (401 sans JWT, 200 avec JWT + cas les plus rates)
        assert client.get("/api/analytics/class").status_code == 401
        analytics = client.get("/api/analytics/class?assignment_id=tp1", headers=teacher_headers).json()
        assert analytics["total_submissions"] >= 2
        assert len(analytics["most_missed_cases"]) >= 1


def test_examiner_handles_error_kind_student_timeout_and_technical_abort():
    """Verifie : rejet infra/timeout, conservation TimeoutError metier et arret technique distinct."""

    class _AlwaysInfraAdapter(MockPythonAdapter):
        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "timeout"}

    class _StudentTimeoutAdapter(MockPythonAdapter):
        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return {
                "ok": False,
                "value": None,
                "exception": "TimeoutError",
                "error_kind": "student",
                "evidence": "moyenne([1]) -> TimeoutError",
            }

    class _FallbackOnlyLLM:
        is_remote_llm = False

        def decide_examiner_step(self, proofs=None, journal=None, **_kwargs):
            if proofs and "p1" in proofs:
                asked = any(
                    isinstance(e.get("choix"), dict)
                    and e["choix"].get("outil") == "interroger"
                    and e["choix"].get("preuve") == "p1"
                    for e in (journal or [])
                )
                if not asked:
                    return {
                        "outil": "interroger",
                        "preuve": "p1",
                        "question": "Que lève moyenne([1]) ?",
                        "choices": ["TimeoutError", "0", "None", "1"],
                        "free_text": False,
                        "raison": "test",
                    }
            return {"outil": "executer", "fonction": "moyenne", "args": [[1]], "raison": "test"}

    with TestClient(app) as client:
        headers_a = make_student_headers("Exam Infra Abort")
        sub_abort = client.post(
            "/api/submissions",
            headers=headers_a,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Exam Infra Abort"},
        ).json()["submission_id"]

        headers_b = make_student_headers("Exam Student Timeout")
        sub_student = client.post(
            "/api/submissions",
            headers=headers_b,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Exam Student Timeout"},
        ).json()["submission_id"]

    import json as _json

    with SessionLocal() as db:
        s_a = db.get(Submission, sub_abort)
        tp_a = db.get(Assignment, s_a.assignment_id)
        st_abort = ExaminerAgent(adapter=_AlwaysInfraAdapter(), llm=_FallbackOnlyLLM()).advance_until_question_or_done(
            db, s_a, tp_a
        )
        assert st_abort["status"] == "concluded"
        assert st_abort.get("technical_failure") is True
        assert st_abort["proofs"] == {}
        assert "erreur technique" in st_abort["bilan"].lower()
        traces = _json.loads(s_a.agent_trace_json or "[]")
        assert traces[-1]["status"] == "error"

        # TimeoutError metier (error_kind="student") accepte, error_kind persiste, note juste dans submit_answer
        s_b = db.get(Submission, sub_student)
        tp_b = db.get(Assignment, s_b.assignment_id)
        ex_b = ExaminerAgent(adapter=_StudentTimeoutAdapter(), llm=_FallbackOnlyLLM())
        st_b = ex_b.advance_until_question_or_done(db, s_b, tp_b)
        assert st_b["pending_question"] is not None
        pkey = st_b["pending_question"]["proof_key"]
        assert st_b["proofs"][pkey]["error_kind"] == "student"

        st_b2 = ex_b.submit_answer(db, s_b, tp_b, given_answer="TimeoutError")
        assert st_b2["history"][0]["is_correct"] is True

        # Fail-closed : si une preuve heitee contient SandboxError/infra, egalite brute ne valide PAS
        st_b2["proofs"]["p_legacy"] = {
            "function": "moyenne",
            "file": "stats.py",
            "args": [[1]],
            "ok": False,
            "error_kind": "infra",
            "result": "SandboxError",
            "evidence": "moyenne([1]) -> SandboxError",
            "lineno": 1,
        }
        st_b2["status"] = "in_progress"
        st_b2["pending_question"] = {
            "id": "exam-legacy",
            "proof_key": "p_legacy",
            "function": "moyenne",
            "file": "stats.py",
            "lineno": 1,
            "question": "Legacy?",
            "choices": ["SandboxError", "0", "None", "1"],
            "free_text": False,
            "reason": "",
            "code_snippet": "",
            "start_lineno": 1,
        }
        s_b.examiner_state_json = _json.dumps(st_b2, ensure_ascii=False)
        db.commit()
        st_b3 = ex_b.submit_answer(db, s_b, tp_b, given_answer="SandboxError")
        assert st_b3["history"][-1]["is_correct"] is False
