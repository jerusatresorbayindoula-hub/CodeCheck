import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.agents.orchestrator_agent import OrchestratorAgent
from app.auth.security import create_access_token
from app.db.database import SessionLocal, engine
from app.db.models import Assignment, Base, ClassRoom, Submission, User
from app.llm.fallback import FallbackLLMClient
from app.main import app
from app.reports.builder import extract_requirements_coverage


class _FakeDockerRunner:
    def __init__(self, result: dict):
        self.result = result
        self.calls: list[dict] = []

    def run_public_tests(self, repo_dir: Path, tests_dir: Path, requirement_map=None) -> dict:
        test_file = tests_dir / "test_generated.py"
        self.calls.append(
            {
                "repo_dir": repo_dir,
                "tests_dir_exists": tests_dir.exists(),
                "test_file_content": test_file.read_text(encoding="utf-8") if test_file.exists() else None,
                "requirement_map": dict(requirement_map or {}),
            }
        )
        return dict(self.result)


class _FakeDockerAdapter:
    supports_server_side_cases = True

    def __init__(self, runner: _FakeDockerRunner, repo_dir: Path):
        self.runner = runner
        self.repo_dir = repo_dir

    def checkout_repo(self, _repo_url: str) -> Path:
        return self.repo_dir

    def cleanup_repo(self, _repo_dir: Path | None) -> None:
        return None

    def fetch_source_snapshot(self, _repo_dir: Path, _target_file: str) -> str:
        return "def total(xs):\n    return sum(xs)\n"

    def run_tests(self, _repo_dir: Path, _tests_dir: Path) -> dict:
        raise AssertionError("run_tests ne devrait pas etre appele quand la suite validee est executee")

    def call_function(self, _repo_dir: Path, _target_file: str, _func_name: str, _args: list) -> dict:
        return {"ok": True, "value": "6", "exception": None, "evidence": "total([1,2,3]) -> 6"}

    def run_challenge_tests(self, **_kwargs) -> dict:
        return {"status": "ok", "passed": 0, "total": 0}


def _seed_teacher_tp_and_sub(
    *,
    validation_status: str,
    generated_code: str | None,
    mapping: list[dict],
    requirements: list[dict],
) -> tuple[str, str, dict[str, str]]:
    uid = str(uuid.uuid4())
    stu_id = str(uuid.uuid4())
    tp_id = f"tp-cov-{uid[:8]}"
    sub_id = str(uuid.uuid4())
    email = f"prof-{uid[:8]}@isi.sn"
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        db.add(User(id=uid, role="teacher", full_name="Prof Cov", email=email))
        db.add(
            User(
                id=stu_id,
                role="student",
                full_name="Etudiant Cov",
                github_id=f"gh-{stu_id[:10]}",
                github_login=f"etu-{stu_id[:8]}",
            )
        )
        db.add(
            ClassRoom(
                id=str(uuid.uuid4()),
                code=f"CV-{uid[:5].upper()}",
                name="Classe Cov",
                teacher_id=uid,
            )
        )
        db.add(
            Assignment(
                id=tp_id,
                teacher_id=uid,
                class_code=f"CV-{uid[:5].upper()}",
                teacher_name="Prof Cov",
                title="TP Couverture",
                language="python",
                public_tests_path="/tmp/pub",
                hidden_tests_path="/tmp/hid",
                challenge_prompt="Modifier total",
                challenge_target_file="app.py",
                requirements_json=json.dumps(requirements, ensure_ascii=False),
                generated_tests_code=generated_code,
                generated_tests_mapping_json=json.dumps(mapping, ensure_ascii=False),
                tests_validation_status=validation_status,
            )
        )
        db.add(
            Submission(
                id=sub_id,
                assignment_id=tp_id,
                student_id=stu_id,
                student_name="Etudiant Cov",
                repo_url="local://bon",
                status="queued",
            )
        )
        db.commit()
    teacher_headers = {"Authorization": f"Bearer {create_access_token(uid, 'teacher', {'email': email})}"}
    return tp_id, sub_id, teacher_headers


def test_pipeline_executes_validated_suite_persists_coverage_and_exposes_in_report(tmp_path: Path):
    (tmp_path / "app.py").write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    reqs = [
        {"id": "REQ-1", "title": "Somme nominale", "verifiable": True},
        {"id": "REQ-2", "title": "Cas limite", "verifiable": True},
        {"id": "REQ-3", "title": "Test skipped", "verifiable": True},
        {"id": "REQ-UI", "title": "UI claire", "verifiable": False},
    ]
    valid_code = (
        "def test_r1():\n    assert 1 == 1\n"
        "def test_r2():\n    assert 1 == 2\n"
        "def test_r3():\n    pass\n"
    )
    mapping = [
        {"test_name": "test_r1", "requirement_id": "REQ-1"},
        {"test_name": "test_r2", "requirement_id": "REQ-2"},
        {"test_name": "test_r3", "requirement_id": "REQ-3"},
    ]
    _tp_id, sub_id, teacher_headers = _seed_teacher_tp_and_sub(
        validation_status="validated",
        generated_code=valid_code,
        mapping=mapping,
        requirements=reqs,
    )

    runner = _FakeDockerRunner(
        {
            "status": "ok",
            "passed": 1,
            "failed": 1,
            "total": 3,
            "error": None,
            "test_errors": [{"test": "test_r2", "file": "app.py", "line": 1, "error": "assert 1 == 2"}],
            "case_results": [
                {"test": "test_r1", "outcome": "passed", "requirement_id": "REQ-1"},
                {"test": "test_r2", "outcome": "failed", "requirement_id": "REQ-2", "error": "C:\\secret\\path\\app.py assert 1 == 2"},
                {"test": "test_r3", "outcome": "skipped", "requirement_id": "REQ-3"},
            ],
        }
    )
    orchestrator = OrchestratorAgent(adapter=_FakeDockerAdapter(runner, tmp_path), llm=FallbackLLMClient())
    orchestrator.run_submission_pipeline(sub_id, session_factory=SessionLocal)

    assert len(runner.calls) == 1
    assert runner.calls[0]["requirement_map"] == {
        "test_r1": "REQ-1",
        "test_r2": "REQ-2",
        "test_r3": "REQ-3",
    }
    assert "def test_r1():" in (runner.calls[0]["test_file_content"] or "")

    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        assert sub is not None
        assert sub.status == "ready"
        raw = json.loads(sub.tests_raw_json or "{}")
        # Toutes les donnees existantes sont preservees
        assert raw["resolved_target_file"] == "app.py"
        assert len(raw["test_errors"]) == 1
        assert raw["coverage_summary"] == {"total": 4, "verified": 1, "failed": 1, "unverified": 2}
        statuses = {item["id"]: item["status"] for item in raw["requirements_coverage"]}
        assert statuses == {
            "REQ-1": "verified",
            "REQ-2": "failed",
            "REQ-3": "unverified",
            "REQ-UI": "unverified",
        }

    with TestClient(app) as client:
        resp = client.get(f"/api/submissions/{sub_id}/report", headers=teacher_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["coverage_summary"] == {"total": 4, "verified": 1, "failed": 1, "unverified": 2}
        req2 = next(r for r in data["requirements_coverage"] if r["id"] == "REQ-2")
        # Chemin absolu hote assaini
        assert "C:\\secret" not in (req2["tests"][0].get("error") or "")
        # Scoring 40/30/30 inchange
        assert data["scores"]["tests"] == round(40.0 * (1 / 3), 1)


def test_pipeline_never_executes_draft_suite_and_marks_unverified(tmp_path: Path):
    (tmp_path / "app.py").write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    reqs = [{"id": "REQ-1", "title": "Somme", "verifiable": True}]
    _tp_id, sub_id, _teacher_headers = _seed_teacher_tp_and_sub(
        validation_status="draft",
        generated_code="def test_draft():\n    assert 1 == 1\n",
        mapping=[{"test_name": "test_draft", "requirement_id": "REQ-1"}],
        requirements=reqs,
    )

    runner = _FakeDockerRunner({"status": "ok", "passed": 1, "failed": 0, "total": 1, "error": None, "test_errors": [], "case_results": []})

    class _FallbackAdapter(_FakeDockerAdapter):
        supports_server_side_cases = False

        def run_tests(self, _repo_dir: Path, _tests_dir: Path) -> dict:
            return {"status": "ok", "passed": 1, "failed": 0, "total": 1, "error": None, "test_errors": []}

    orchestrator = OrchestratorAgent(adapter=_FallbackAdapter(runner, tmp_path), llm=FallbackLLMClient())
    orchestrator.run_submission_pipeline(sub_id, session_factory=SessionLocal)

    # Le brouillon ne doit JAMAIS etre execute via runner.run_public_tests
    assert runner.calls == []
    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        raw = json.loads(sub.tests_raw_json or "{}")
        assert raw["coverage_summary"] == {"total": 1, "verified": 0, "failed": 0, "unverified": 1}
        assert raw["requirements_coverage"][0]["status"] == "unverified"


def test_pipeline_persists_coverage_before_early_return_on_failed_execution(tmp_path: Path):
    (tmp_path / "app.py").write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    reqs = [
        {"id": "REQ-1", "title": "Timeout global", "verifiable": True},
        {"id": "REQ-2", "title": "Echec explicite", "verifiable": True},
    ]
    _tp_id, sub_id, _teacher_headers = _seed_teacher_tp_and_sub(
        validation_status="validated",
        generated_code="def test_a():\n    pass\ndef test_b():\n    pass\n",
        mapping=[
            {"test_name": "test_a", "requirement_id": "REQ-1"},
            {"test_name": "test_b", "requirement_id": "REQ-2"},
        ],
        requirements=reqs,
    )

    runner = _FakeDockerRunner(
        {
            "status": "timeout",
            "passed": 0,
            "failed": 1,
            "total": 2,
            "error": "Délai dépassé",
            "test_errors": [],
            "case_results": [
                {"test": "test_a", "outcome": "passed", "requirement_id": "REQ-1"},
                {"test": "test_b", "outcome": "timeout", "requirement_id": "REQ-2"},
            ],
        }
    )
    orchestrator = OrchestratorAgent(adapter=_FakeDockerAdapter(runner, tmp_path), llm=FallbackLLMClient())
    orchestrator.run_submission_pipeline(sub_id, session_factory=SessionLocal)

    with SessionLocal() as db:
        sub = db.get(Submission, sub_id)
        assert sub.status == "failed"
        raw = json.loads(sub.tests_raw_json or "{}")
        statuses = {item["id"]: item["status"] for item in raw["requirements_coverage"]}
        assert statuses == {"REQ-1": "unverified", "REQ-2": "failed"}


def test_extract_requirements_coverage_backward_compat_and_hidden_filter():
    assert extract_requirements_coverage(None) == ([], None)
    assert extract_requirements_coverage("{}") == ([], None)
    assert extract_requirements_coverage("not json") == ([], None)

    legacy = json.dumps({"status": "ok", "passed": 4, "total": 4, "test_errors": []})
    assert extract_requirements_coverage(legacy) == ([], None)

    with_hidden = json.dumps(
        {
            "requirements_coverage": [
                {
                    "id": "REQ-1",
                    "title": "Test",
                    "status": "failed",
                    "label": "En échec",
                    "tests": [
                        {"test": "test_defi_secret", "outcome": "failed", "error": "secret"},
                        {"test": "test_public", "outcome": "failed", "error": "/abs/path/stats.py boom"},
                    ],
                }
            ]
        }
    )
    items, summary = extract_requirements_coverage(with_hidden)
    assert len(items) == 1
    assert [t["test"] for t in items[0]["tests"]] == ["test_public"]
    assert "/abs/path/" not in items[0]["tests"][0]["error"]
    assert summary == {"total": 1, "verified": 0, "failed": 1, "unverified": 0}
