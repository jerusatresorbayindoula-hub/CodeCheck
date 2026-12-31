"""Tests unitaires du service deterministe Skills Heatmap et plan de remediation."""

import json
from types import SimpleNamespace

from app.reports.skills_heatmap import (
    SKILLS_CATALOG,
    STATUS_AT_RISK,
    STATUS_DEVELOPING,
    STATUS_MASTERED,
    STATUS_NOT_EVALUATED,
    build_skills_heatmap,
)


SAMPLE_SOURCE = """
def moyenne(notes):
    if not notes:
        raise ValueError("liste vide")
    total = 0
    for n in notes:
        total += n
    try:
        return total / len(notes)
    except ZeroDivisionError:
        return 0
"""


def _make_question(
    q_type: str,
    target_function: str,
    *,
    is_correct: bool | None,
    target_file: str = "stats.py",
    evidence: str = "",
    correct_answer: str = "42",
):
    answer = SimpleNamespace(is_correct=is_correct) if is_correct is not None else None
    return SimpleNamespace(
        type=q_type,
        target_file=target_file,
        target_function=target_function,
        execution_evidence=evidence,
        correct_answer=correct_answer,
        answer=answer,
    )


def _make_submission(
    student_name: str,
    *,
    student_id: str | None = None,
    tests_passed: int = 0,
    tests_total: int = 0,
    tests_raw_json: str | None = None,
    challenge_passed: int = 0,
    challenge_total: int = 0,
    questions: list | None = None,
    source_code: str | None = SAMPLE_SOURCE,
    files_snapshot_json: str | None = None,
    examiner_state_json: str | None = None,
):
    return SimpleNamespace(
        student_id=student_id,
        student_name=student_name,
        tests_passed=tests_passed,
        tests_total=tests_total,
        tests_raw_json=tests_raw_json,
        challenge_passed=challenge_passed,
        challenge_total=challenge_total,
        questions=questions or [],
        source_code_snapshot=source_code,
        files_snapshot_json=files_snapshot_json,
        examiner_state_json=examiner_state_json,
    )


def test_empty_submissions_returns_all_columns_not_evaluated():
    result = build_skills_heatmap([])

    assert result["total_submissions"] == 0
    assert result["total_students"] == 0
    assert result["evaluated_skills_count"] == 0
    assert result["overall_average_score"] is None
    assert result["rows"] == []
    assert result["remediation_plan"] == []
    assert len(result["columns"]) == len(SKILLS_CATALOG)
    for col in result["columns"]:
        assert col["average_score"] is None
        assert col["status"] == STATUS_NOT_EVALUATED
        assert col["status_label"] == "non évalué"
        assert col["evaluated_students"] == 0


def test_unassessed_skills_are_not_evaluated_not_zero():
    sub = _make_submission(
        "Etudiant Sans Donnees",
        tests_passed=0,
        tests_total=0,
        challenge_passed=0,
        challenge_total=0,
        questions=[_make_question("predict_output", "moyenne", is_correct=None)],
        source_code="def helper(x):\n    return x\n",
    )

    result = build_skills_heatmap([sub])
    assert result["total_students"] == 1
    assert result["overall_average_score"] is None
    assert result["remediation_plan"] == []

    row = result["rows"][0]
    assert row["average_score"] is None
    for skill_id, cell in row["skills"].items():
        assert cell["score"] is None, f"{skill_id} ne doit pas valoir 0 %"
        assert cell["status"] == STATUS_NOT_EVALUATED
        assert cell["status_label"] == "non évalué"


def test_heatmap_aggregates_scores_and_generates_prioritized_remediation():
    failed_tests_payload = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_vide",
                    "outcome": "failed",
                    "call": {
                        "crash": {
                            "path": "tests_publics/test_stats.py",
                            "lineno": 10,
                            "message": "ZeroDivisionError: division by zero",
                        }
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_neg",
                    "outcome": "failed",
                    "call": {
                        "crash": {
                            "path": "tests_publics/test_stats.py",
                            "lineno": 18,
                            "message": "ValueError: note invalide",
                        }
                    },
                },
            ]
        }
    )

    sub_alice = _make_submission(
        "Alice",
        student_id="stu-1",
        tests_passed=4,
        tests_total=4,
        challenge_passed=2,
        challenge_total=2,
        questions=[
            _make_question("predict_output", "moyenne", is_correct=True),
            _make_question("edge_case", "moyenne", is_correct=True),
        ],
    )
    sub_bob = _make_submission(
        "Bob",
        student_id="stu-2",
        tests_passed=1,
        tests_total=4,
        tests_raw_json=failed_tests_payload,
        challenge_passed=1,
        challenge_total=2,
        questions=[
            _make_question("predict_output", "moyenne", is_correct=True),
            _make_question("edge_case", "moyenne", is_correct=False),
        ],
    )

    result = build_skills_heatmap([sub_alice, sub_bob])
    assert result["total_submissions"] == 2
    assert result["total_students"] == 2

    rows_by_name = {r["student_name"]: r for r in result["rows"]}
    # Bob a des scores plus faibles -> apparait en premier
    assert result["rows"][0]["student_name"] == "Bob"

    alice = rows_by_name["Alice"]
    assert alice["skills"]["tests_fonctionnels"]["score"] == 100.0
    assert alice["skills"]["tests_fonctionnels"]["status"] == STATUS_MASTERED
    assert alice["skills"]["modification_code"]["score"] == 100.0
    assert alice["skills"]["cas_limites"]["score"] == 100.0
    assert alice["skills"]["boucles_iterations"]["score"] == 100.0
    assert alice["skills"]["conditions_bornes"]["score"] == 100.0
    assert alice["skills"]["gestion_exceptions"]["score"] == 100.0

    bob = rows_by_name["Bob"]
    assert bob["skills"]["tests_fonctionnels"]["score"] == 25.0
    assert bob["skills"]["tests_fonctionnels"]["status"] == STATUS_AT_RISK
    assert bob["skills"]["cas_limites"]["score"] == 0.0
    assert bob["skills"]["cas_limites"]["status"] == STATUS_AT_RISK
    assert bob["skills"]["modification_code"]["score"] == 50.0
    assert bob["skills"]["modification_code"]["status"] == STATUS_DEVELOPING
    assert bob["skills"]["gestion_exceptions"]["score"] == 25.0
    assert bob["skills"]["gestion_exceptions"]["status"] == STATUS_AT_RISK

    plan = result["remediation_plan"]
    assert len(plan) >= 3
    # Les competences les plus faibles et prioritaires sont en tete
    plan_by_id = {item["skill_id"]: item for item in plan}
    assert "cas_limites" in plan_by_id
    assert plan_by_id["cas_limites"]["priority"] == "high"
    assert plan_by_id["cas_limites"]["at_risk_students"] == ["Bob"]
    assert plan_by_id["tests_fonctionnels"]["priority"] == "high"
    assert len(plan_by_id["tests_fonctionnels"]["recommended_actions"]) >= 1
    # prediction_resultat est a 100 % pour les deux -> pas dans le plan
    assert "prediction_resultat" not in plan_by_id


def test_examiner_free_text_ignored_and_syntax_error_does_not_crash():
    examiner_state = json.dumps(
        {
            "status": "concluded",
            "journal": [],
            "history": [
                {
                    "function": "moyenne",
                    "file": "stats.py",
                    "is_correct": None,
                    "free_text": True,
                },
                {
                    "function": "moyenne",
                    "file": "stats.py",
                    "type": "edge_case",
                    "is_correct": False,
                    "evidence": "moyenne([]) -> ZeroDivisionError",
                },
            ],
        }
    )
    sub = _make_submission(
        "Chloé",
        source_code="def cassée(:\n    pass",
        examiner_state_json=examiner_state,
    )

    result = build_skills_heatmap([sub])
    row = result["rows"][0]
    assert row["skills"]["cas_limites"]["score"] == 0.0
    assert row["skills"]["cas_limites"]["status"] == STATUS_AT_RISK
    # Reponse libre ignoree -> prediction_resultat reste "non evalue"
    assert row["skills"]["prediction_resultat"]["status"] == STATUS_NOT_EVALUATED
    assert row["skills"]["prediction_resultat"]["score"] is None
    # ZeroDivisionError detectee dans evidence -> gestion_exceptions evaluee
    assert row["skills"]["gestion_exceptions"]["status"] == STATUS_AT_RISK


def test_no_sensitive_data_in_output_and_multiple_submissions_merged():
    s1 = _make_submission(
        "Moussa",
        student_id="stu-m",
        tests_passed=2,
        tests_total=4,
        questions=[_make_question("predict_output", "moyenne", is_correct=True, correct_answer="SECRET_ANSWER")],
        source_code=SAMPLE_SOURCE + "\n# SECRET_CODE_MARKER\n",
    )
    s2 = _make_submission(
        "Moussa",
        student_id="stu-m",
        tests_passed=4,
        tests_total=4,
        questions=[_make_question("predict_output", "moyenne", is_correct=False, correct_answer="SECRET_ANSWER")],
    )

    result = build_skills_heatmap([s1, s2])
    assert result["total_submissions"] == 2
    assert result["total_students"] == 1
    row = result["rows"][0]
    assert row["submission_count"] == 2
    assert row["skills"]["tests_fonctionnels"]["score"] == 75.0
    assert row["skills"]["prediction_resultat"]["score"] == 50.0

    serialized = json.dumps(result)
    assert "SECRET_ANSWER" not in serialized
    assert "SECRET_CODE_MARKER" not in serialized


def test_all_mastered_produces_empty_remediation_plan():
    sub = _make_submission(
        "Fatou",
        tests_passed=5,
        tests_total=5,
        challenge_passed=2,
        challenge_total=2,
        questions=[
            _make_question("predict_output", "moyenne", is_correct=True),
            _make_question("edge_case", "moyenne", is_correct=True),
        ],
    )
    result = build_skills_heatmap([sub])
    assert result["overall_average_score"] == 100.0
    assert result["remediation_plan"] == []


# --- Tests API (acces, roles et isolation stricte multi-enseignants) ---


def _build_test_app_and_session():
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.api.skills_routes import router as skills_router
    from app.db.database import get_db
    from app.db.models import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    test_app = FastAPI()
    test_app.include_router(skills_router)

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = _override_get_db
    return test_app, TestingSession


def _seed_api_data(TestingSession):
    from app.auth.security import create_access_token
    from app.db.models import Answer, Assignment, ClassRoom, Question, Submission, User

    with TestingSession() as db:
        t1 = User(id="teacher-1", role="teacher", full_name="Prof A", email="a@isi.sn")
        t2 = User(id="teacher-2", role="teacher", full_name="Prof B", email="b@isi.sn")
        s_user = User(
            id="student-1",
            role="student",
            full_name="Etudiant Un",
            github_id="gh-1",
            github_login="etudiant1",
        )
        db.add_all([t1, t2, s_user])
        db.flush()

        c1a = ClassRoom(id="cls-1a", code="L3GL-A", name="L3 GL A", teacher_id=t1.id)
        c1b = ClassRoom(id="cls-1b", code="M1GL-A", name="M1 GL A", teacher_id=t1.id)
        c2 = ClassRoom(id="cls-2", code="L3GL-B", name="L3 GL B", teacher_id=t2.id)
        db.add_all([c1a, c1b, c2])
        db.flush()

        a1a = Assignment(
            id="tp-a1",
            class_id=c1a.id,
            teacher_id=t1.id,
            class_code=c1a.code,
            teacher_name=t1.full_name,
            title="TP1 Prof A",
            language="python",
            public_tests_path="pub",
            hidden_tests_path="hid",
            challenge_prompt="Modifier.",
            challenge_target_file="stats.py",
        )
        a1b = Assignment(
            id="tp-a2",
            class_id=c1b.id,
            teacher_id=t1.id,
            class_code=c1b.code,
            teacher_name=t1.full_name,
            title="TP2 Prof A",
            language="python",
            public_tests_path="pub",
            hidden_tests_path="hid",
            challenge_prompt="Modifier.",
            challenge_target_file="stats.py",
        )
        a2 = Assignment(
            id="tp-b1",
            class_id=c2.id,
            teacher_id=t2.id,
            class_code=c2.code,
            teacher_name=t2.full_name,
            title="TP1 Prof B",
            language="python",
            public_tests_path="pub",
            hidden_tests_path="hid",
            challenge_prompt="Modifier.",
            challenge_target_file="stats.py",
        )
        # Cas defensif : TP appartenant a teacher_id=t1 mais rattache a une classe de t2
        a_mismatch = Assignment(
            id="tp-mismatch",
            class_id=c2.id,
            teacher_id=t1.id,
            class_code=c2.code,
            teacher_name=t1.full_name,
            title="TP Mismatch",
            language="python",
            public_tests_path="pub",
            hidden_tests_path="hid",
            challenge_prompt="Modifier.",
            challenge_target_file="stats.py",
        )
        db.add_all([a1a, a1b, a2, a_mismatch])
        db.flush()

        sub_a1 = Submission(
            id="sub-a1",
            assignment_id=a1a.id,
            student_id=s_user.id,
            student_name="Aminata A",
            repo_url="local://a1",
            status="ready",
            source_code_snapshot=SAMPLE_SOURCE,
            tests_passed=1,
            tests_total=4,
            challenge_passed=1,
            challenge_total=2,
        )
        sub_a2 = Submission(
            id="sub-a2",
            assignment_id=a1b.id,
            student_id=None,
            student_name="Ibrahima A2",
            repo_url="local://a2",
            status="ready",
            source_code_snapshot=SAMPLE_SOURCE,
            tests_passed=4,
            tests_total=4,
        )
        sub_b1 = Submission(
            id="sub-b1",
            assignment_id=a2.id,
            student_id=None,
            student_name="Mariama B",
            repo_url="local://b1",
            status="ready",
            source_code_snapshot=SAMPLE_SOURCE,
            tests_passed=2,
            tests_total=4,
        )
        sub_mismatch = Submission(
            id="sub-mm",
            assignment_id=a_mismatch.id,
            student_id=None,
            student_name="Intrus Mismatch",
            repo_url="local://mm",
            status="ready",
            source_code_snapshot=SAMPLE_SOURCE,
            tests_passed=0,
            tests_total=4,
        )
        db.add_all([sub_a1, sub_a2, sub_b1, sub_mismatch])
        db.flush()

        q_a1 = Question(
            id="q-a1",
            submission_id=sub_a1.id,
            type="edge_case",
            target_file="stats.py",
            target_function="moyenne",
            target_lineno=2,
            prompt_text="Que se passe-t-il sur [] ?",
            choices_json='["ValueError", "0"]',
            correct_answer="ValueError",
            execution_evidence="moyenne([]) -> ValueError",
            computed_by="execution",
        )
        db.add(q_a1)
        db.flush()
        db.add(
            Answer(
                id="ans-a1",
                question_id=q_a1.id,
                given_answer="0",
                is_correct=False,
            )
        )
        db.commit()

    return {
        "t1": {"Authorization": f"Bearer {create_access_token('teacher-1', 'teacher')}"},
        "t2": {"Authorization": f"Bearer {create_access_token('teacher-2', 'teacher')}"},
        "student": {"Authorization": f"Bearer {create_access_token('student-1', 'student')}"},
    }


def test_skills_heatmap_route_requires_teacher_auth():
    from fastapi.testclient import TestClient

    test_app, TestingSession = _build_test_app_and_session()
    tokens = _seed_api_data(TestingSession)

    with TestClient(test_app) as client:
        assert client.get("/api/analytics/class/skills-heatmap").status_code == 401
        assert (
            client.get(
                "/api/analytics/class/skills-heatmap",
                headers=tokens["student"],
            ).status_code
            == 403
        )


def test_skills_heatmap_route_owner_sees_only_own_classes_and_filters():
    from fastapi.testclient import TestClient

    test_app, TestingSession = _build_test_app_and_session()
    tokens = _seed_api_data(TestingSession)

    with TestClient(test_app) as client:
        # Prof A sans filtre : voit uniquement ses propres classes et soumissions
        res_t1 = client.get("/api/analytics/class/skills-heatmap", headers=tokens["t1"])
        assert res_t1.status_code == 200
        data_t1 = res_t1.json()
        assert data_t1["total_submissions"] == 2
        assert {r["student_name"] for r in data_t1["rows"]} == {"Aminata A", "Ibrahima A2"}
        assert "Intrus Mismatch" not in {r["student_name"] for r in data_t1["rows"]}
        assert {c["code"] for c in data_t1["available_classes"]} == {"L3GL-A", "M1GL-A"}
        assert {a["id"] for a in data_t1["available_assignments"]} == {"tp-a1", "tp-a2"}
        assert len(data_t1["remediation_plan"]) >= 1

        # Filtre par class_code (insensible a la casse)
        res_cls = client.get(
            "/api/analytics/class/skills-heatmap",
            params={"class_code": "l3gl-a"},
            headers=tokens["t1"],
        )
        assert res_cls.status_code == 200
        data_cls = res_cls.json()
        assert data_cls["total_submissions"] == 1
        assert [r["student_name"] for r in data_cls["rows"]] == ["Aminata A"]
        assert {a["id"] for a in data_cls["available_assignments"]} == {"tp-a1"}

        # Filtre par assignment_id
        res_tp = client.get(
            "/api/analytics/class/skills-heatmap",
            params={"assignment_id": "tp-a2"},
            headers=tokens["t1"],
        )
        assert res_tp.status_code == 200
        data_tp = res_tp.json()
        assert data_tp["total_submissions"] == 1
        assert [r["student_name"] for r in data_tp["rows"]] == ["Ibrahima A2"]


def test_skills_heatmap_route_blocks_cross_teacher_access():
    from fastapi.testclient import TestClient

    test_app, TestingSession = _build_test_app_and_session()
    tokens = _seed_api_data(TestingSession)

    with TestClient(test_app) as client:
        # Prof B sans filtre : ne voit que Mariama B et sa classe L3GL-B
        res_t2 = client.get("/api/analytics/class/skills-heatmap", headers=tokens["t2"])
        assert res_t2.status_code == 200
        data_t2 = res_t2.json()
        assert data_t2["total_submissions"] == 1
        assert [r["student_name"] for r in data_t2["rows"]] == ["Mariama B"]
        assert {c["code"] for c in data_t2["available_classes"]} == {"L3GL-B"}
        assert {a["id"] for a in data_t2["available_assignments"]} == {"tp-b1"}

        # Prof B demande le class_code de Prof A : aucune donnee
        res_cross_cls = client.get(
            "/api/analytics/class/skills-heatmap",
            params={"class_code": "L3GL-A"},
            headers=tokens["t2"],
        )
        assert res_cross_cls.status_code == 200
        data_cross_cls = res_cross_cls.json()
        assert data_cross_cls["total_submissions"] == 0
        assert data_cross_cls["rows"] == []
        assert data_cross_cls["remediation_plan"] == []
        assert data_cross_cls["available_assignments"] == []

        # Prof B demande l'assignment_id de Prof A : aucune donnee
        res_cross_tp = client.get(
            "/api/analytics/class/skills-heatmap",
            params={"assignment_id": "tp-a1"},
            headers=tokens["t2"],
        )
        assert res_cross_tp.status_code == 200
        data_cross_tp = res_cross_tp.json()
        assert data_cross_tp["total_submissions"] == 0
        assert data_cross_tp["rows"] == []
        assert data_cross_tp["remediation_plan"] == []
        for col in data_cross_tp["columns"]:
            assert col["status"] == STATUS_NOT_EVALUATED
            assert col["average_score"] is None

