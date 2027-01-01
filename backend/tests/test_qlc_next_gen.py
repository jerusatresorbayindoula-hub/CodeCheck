"""Tests cibles pour la Fonctionnalite 6 — QLC Next Generation (Chantiers A, B, C, D)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.agents.examiner_agent import (
    ExaminerAgent,
    list_exam_events,
    load_examiner_state,
    record_exam_event,
    recover_examiner_state_from_journal,
    save_examiner_state,
)
from app.db.database import SessionLocal
from app.db.models import Assignment, Submission
from app.languages.base import LanguageAdapter
from app.languages.mock_python import MockPythonAdapter
from app.llm.base import LLMClient
from app.main import DEMO_TEACHER_EMAIL, DEMO_TEACHER_PASSWORD, app
from app.questions.generator import generate_differential_mutation_question
from tests.conftest import make_student_headers


def _make_teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": DEMO_TEACHER_EMAIL, "password": DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}

SAMPLE_STATS_CODE = (
    "def moyenne(notes):\n"
    "    if not notes:\n"
    "        raise ValueError('liste vide')\n"
    "    return sum(notes) / len(notes)\n\n"
    "def filtrer_valides(notes):\n"
    "    return [n for n in notes if 0 <= n <= 20]\n"
)


class _AlwaysInfraAdapter(LanguageAdapter):
    def call_function(self, repo_dir, file_path, function_name, args):
        return {
            "ok": False,
            "exception": "SandboxError",
            "message": "docker down",
            "error_kind": "infra",
            "evidence": f"{function_name} -> SandboxError",
        }

    def run_public_tests(self, repo_dir, tests):
        return {"status": "error", "passed": 0, "total": 0, "cases": []}

    def run_hidden_tests(self, repo_dir, tests):
        return {"status": "error", "passed": 0, "total": 0, "cases": []}


class _AlwaysTimeoutAdapter(LanguageAdapter):
    def call_function(self, repo_dir, file_path, function_name, args):
        return {
            "ok": False,
            "exception": "TimeoutError",
            "message": "timeout",
            "error_kind": "timeout",
            "evidence": f"{function_name} -> TimeoutError",
        }

    def run_public_tests(self, repo_dir, tests):
        return {"status": "timeout", "passed": 0, "total": 0, "cases": []}

    def run_hidden_tests(self, repo_dir, tests):
        return {"status": "timeout", "passed": 0, "total": 0, "cases": []}


class _ScriptedExaminerLLM(LLMClient):
    def __init__(self):
        self.calls = 0

    def is_remote(self) -> bool:
        return False

    def complete_json(self, system: str, user: str) -> dict | None:
        return None

    def decide_examiner_step(
        self, code, functions, journal, proofs,
        min_questions=3, seed_key="",
    ):
        self.calls += 1
        if self.calls == 1:
            if not functions:
                return {"outil": "conclure", "bilan": "Aucune fonction disponible."}
            fn = functions[0]
            samples = fn.get("sample_args") or [[]]
            args = samples[0] if isinstance(samples[0], list) else []
            return {
                "outil": "executer",
                "fonction": fn["name"],
                "args": args,
                "raison": "Verifier une execution.",
            }
        if self.calls == 2:
            return {
                "outil": "interroger",
                "preuve": next(iter(proofs), "p1"),
                "question": "Quel est le resultat de cette execution ?",
                "choices": ["10", "20", "0"],
                "raison": "Verifier la comprehension.",
            }
        return {"outil": "conclure", "bilan": "Entretien termine."}



def _create_ready_submission(client: TestClient, headers: dict[str, str], name: str = "Awa QLC") -> str:
    res = client.post(
        "/api/submissions",
        headers=headers,
        json={
            "assignment_id": "tp1",
            "student_name": name,
            "repo_url": "local://bon",
        },
    )
    assert res.status_code == 200, res.text
    sub_id = res.json()["submission_id"]
    state = client.get(f"/api/submissions/{sub_id}", headers=headers).json()
    assert state["status"] == "ready", state
    return sub_id


# ---------------------------------------------------------------------------
# Chantier A : QLC adaptatif et mutations AST différentielles
# ---------------------------------------------------------------------------


def test_differential_mutation_question_valid_and_four_unique_choices():
    q = generate_differential_mutation_question(
        source_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
        adapter=MockPythonAdapter(),
        public_test_cases=[
            {"function": "moyenne", "args": [[10, 20]]},
            {"function": "filtrer_valides", "args": [[-1, 10, 25]]},
        ],
        seed_key="sub-alpha",
    )
    assert q is not None
    assert q["type"] == "differential_mutation"
    assert q["computed_by"] == "execution_mutation"
    assert len(q["choices"]) == 4
    assert len(set(q["choices"])) == 4
    assert q["correct_answer"] in q["choices"]
    assert q["original_answer"] in q["choices"]
    assert q["correct_answer"] != q["original_answer"]


def test_differential_mutation_rejects_infra_and_timeout_errors():
    q_infra = generate_differential_mutation_question(
        source_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
        adapter=_AlwaysInfraAdapter(),
        public_test_cases=[{"function": "moyenne", "args": [[10, 20]]}],
    )
    assert q_infra is None

    q_timeout = generate_differential_mutation_question(
        source_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
        adapter=_AlwaysTimeoutAdapter(),
        public_test_cases=[{"function": "moyenne", "args": [[10, 20]]}],
    )
    assert q_timeout is None


def test_mutation_qlc_api_hides_correct_answer_and_logs_event():
    with TestClient(app) as client:
        student = make_student_headers("Moussa Mutation")
        teacher = _make_teacher_headers(client)
        sub_id = _create_ready_submission(client, student, "Moussa Mutation")

        res = client.post(f"/api/submissions/{sub_id}/questions/mutation", headers=student)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["type"] == "differential_mutation"
        assert "correct_answer" not in data
        assert len(data["choices"]) == 4
        assert len(set(data["choices"])) == 4

        j_student = client.get(f"/api/submissions/{sub_id}/examiner/journal", headers=student).json()
        mut_events_s = [e for e in j_student["events"] if e["event_type"] == "mutation_generated"]
        assert len(mut_events_s) == 1
        assert "correct_answer" not in mut_events_s[0]["payload"]

        j_teacher = client.get(f"/api/submissions/{sub_id}/examiner/journal", headers=teacher).json()
        mut_events_t = [e for e in j_teacher["events"] if e["event_type"] == "mutation_generated"]
        assert len(mut_events_t) == 1
        assert "correct_answer" in mut_events_t[0]["payload"]


# ---------------------------------------------------------------------------
# Chantier B : Journal persistant des preuves & reprise après interruption
# ---------------------------------------------------------------------------


def test_examination_journal_persists_events_and_recovers_corrupted_state():
    with TestClient(app) as client:
        student = make_student_headers("Khady Journal")
        teacher = _make_teacher_headers(client)
        sub_id = _create_ready_submission(client, student, "Khady Journal")

    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        assert sub is not None
        assignment = db.get(Assignment, sub.assignment_id)
        assert assignment is not None
        # Efface l'etat et simule un journal d'une session interrompue avec une preuve + question en attente
        sub.examiner_state_json = "{corrupted json"
        db.commit()

        llm = _ScriptedExaminerLLM()
        agent = ExaminerAgent(llm=llm, adapter=MockPythonAdapter())
        # Execution 1 : produit proof_executed + question_asked dans examination_events
        state_after_q = agent.advance_until_question_or_done(db, sub, assignment)
        assert state_after_q["pending_question"] is not None
        assert len(state_after_q["proofs"]) == 1
        pending_id = state_after_q["pending_question"]["id"]

        events = list_exam_events(db, sub_id)
        ev_types = {e["event_type"] for e in events}
        assert "proof_executed" in ev_types
        assert "question_asked" in ev_types

        # Simule une perte/corruption de examiner_state_json
        sub.examiner_state_json = ""
        db.commit()

        recovered = recover_examiner_state_from_journal(db, sub)
        assert len(recovered["proofs"]) == 1
        assert recovered["pending_question"] is not None
        assert recovered["pending_question"]["id"] == pending_id
        assert recovered["recovered_from_journal"] is True

        # advance_until_question_or_done doit reprendre sans inventer de nouvelle preuve ni reappeler le LLM
        calls_before = llm.calls
        resumed = agent.advance_until_question_or_done(db, sub, assignment)
        assert llm.calls == calls_before
        assert resumed["pending_question"]["id"] == pending_id
        assert len(resumed["proofs"]) == 1

        ev_types_after = {e["event_type"] for e in list_exam_events(db, sub_id)}
        assert "session_resumed" in ev_types_after

    # Verification de la confidentialite du journal cote etudiant vs prof
    with TestClient(app) as client:
        js = client.get(f"/api/submissions/{sub_id}/examiner/journal", headers=student)
        assert js.status_code == 200
        proof_evs_s = [e for e in js.json()["events"] if e["event_type"] == "proof_executed"]
        assert proof_evs_s
        assert "proof" not in proof_evs_s[0]["payload"]

        jt = client.get(f"/api/submissions/{sub_id}/examiner/journal", headers=teacher)
        assert jt.status_code == 200
        proof_evs_t = [e for e in jt.json()["events"] if e["event_type"] == "proof_executed"]
        assert proof_evs_t
        assert "proof" in proof_evs_t[0]["payload"]


# ---------------------------------------------------------------------------
# Chantier C : Protection contre la concurrence & anti-double-soumission
# ---------------------------------------------------------------------------


def test_examiner_answer_rejects_stale_question_id_with_409():
    with TestClient(app) as client:
        student = make_student_headers("Ibrahima Concurrence")
        sub_id = _create_ready_submission(client, student, "Ibrahima Concurrence")

        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            state = load_examiner_state(sub)
            state["status"] = "in_progress"
            state["pending_question"] = {
                "id": "q-active-123",
                "prompt_text": "Que retourne moyenne([10, 20]) ?",
                "choices": ["15.0", "10", "20", "0"],
                "correct_answer": "15.0",
                "proof_id": "p1",
                "evidence": "moyenne([10, 20]) -> 15.0",
            }
            save_examiner_state(sub, state)
            db.commit()

        r_stale = client.post(
            f"/api/submissions/{sub_id}/examiner/answer",
            headers=student,
            json={"answer": "15.0", "question_id": "q-old-999"},
        )
        assert r_stale.status_code == 409, r_stale.text


def test_concurrent_challenge_and_bughunt_submissions_remain_consistent():
    with TestClient(app) as client:
        student = make_student_headers("Ndeye Parallel")
        sub_id = _create_ready_submission(client, student, "Ndeye Parallel")

        ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=student).json()
        starter = ch["starter_code"]
        r_start = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=student)
        assert r_start.status_code == 200
        buggy = r_start.json()["buggy_code"]

        def _submit_bughunt(_: int):
            return client.post(
                f"/api/submissions/{sub_id}/bug-hunt/submit",
                headers=student,
                json={"code": buggy},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(_submit_bughunt, range(2)))
        assert all(s in (200, 409) for s in statuses), statuses

        bh_state = client.get(f"/api/submissions/{sub_id}/bug-hunt", headers=student).json()
        assert bh_state["attempts_used"] == sum(1 for s in statuses if s == 200)

        # Double verrouillage /answers refuse avec 409
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=student).json()
        answers_payload = {
            "answers": [
                {"question_id": q["question_id"], "answer": q["choices"][0]}
                for q in qs
            ]
        }
        r1 = client.post(f"/api/submissions/{sub_id}/answers", headers=student, json=answers_payload)
        assert r1.status_code == 200, r1.text
        r2 = client.post(f"/api/submissions/{sub_id}/answers", headers=student, json=answers_payload)
        assert r2.status_code == 409, r2.text

        # Le defi officiel reste totalement independant
        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            assert sub.challenge_attempts == 0
            assert sub.challenge_passed == 0
            assert sub.challenge_submitted_code is None
        assert starter


# ---------------------------------------------------------------------------
# Chantier D : Séparation fonctionnelle Bug Hunt / Défi officiel
# ---------------------------------------------------------------------------


def test_bughunt_is_completely_separated_from_official_challenge_and_score():
    with TestClient(app) as client:
        student = make_student_headers("Pape Separation")
        teacher = _make_teacher_headers(client)
        sub_id = _create_ready_submission(client, student, "Pape Separation")

        # Avant demarrage Bug Hunt
        bh_before = client.get(f"/api/submissions/{sub_id}/bug-hunt", headers=student).json()
        assert bh_before["started"] is False
        assert bh_before["attempts_used"] == 0

        # Verifie qu'aucun champ challenge_* n'est touche
        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            assert sub.challenge_started_at is None
            assert sub.challenge_attempts == 0

        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            original_code = sub.source_code_snapshot or ""
            assert original_code

        r_start = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=student)
        assert r_start.status_code == 200
        buggy = r_start.json()["buggy_code"]

        r_bad = client.post(
            f"/api/submissions/{sub_id}/bug-hunt/submit",
            headers=student,
            json={"code": buggy},
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["fixed"] is False

        r_ok = client.post(
            f"/api/submissions/{sub_id}/bug-hunt/submit",
            headers=student,
            json={"code": original_code},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["fixed"] is True

        # Le defi officiel doit etre INTACT
        with SessionLocal() as db:
            sub = db.get(Submission, sub_id)
            assert sub is not None
            assert sub.challenge_started_at is None
            assert sub.challenge_attempts == 0
            assert sub.challenge_submitted_code is None
            assert sub.challenge_passed == 0
            assert sub.challenge_total == 0

        # Le rapport expose bughunt_summary au professeur uniquement
        rep_teacher = client.get(f"/api/submissions/{sub_id}/report", headers=teacher)
        assert rep_teacher.status_code == 200, rep_teacher.text
        bh_sum = rep_teacher.json().get("bughunt_summary")
        assert isinstance(bh_sum, dict)
        assert bh_sum["started_at"] is not None
        assert bh_sum["fixed"] is True
        assert bh_sum["attempts_used"] == 2

        rep_student = client.get(f"/api/submissions/{sub_id}/report", headers=student)
        assert rep_student.status_code == 200, rep_student.text
        assert rep_student.json().get("bughunt_summary") is None
