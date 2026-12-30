"""Tests de la route GET /api/analytics/class/export.csv."""

import csv
import io
import uuid

from fastapi.testclient import TestClient

from app import config
from app.auth.security import create_access_token
from app.db.database import SessionLocal
from app.db.models import Assignment, ClassRoom, Report, Submission, User
from app.main import app
from tests.conftest import make_student_headers

EXPECTED_HEADERS = [
    "submission_id",
    "student_name",
    "assignment_id",
    "assignment_title",
    "class_code",
    "created_at",
    "status",
    "tests_passed",
    "tests_total",
    "score_tests",
    "score_questions",
    "score_challenge",
    "score_total",
    "teacher_validation",
]


def _make_teacher_headers(full_name: str, email: str | None = None) -> tuple[str, dict[str, str]]:
    uid = str(uuid.uuid4())
    addr = email or f"teacher-{uid[:8]}@isi.sn"
    with SessionLocal() as db:
        db.add(
            User(
                id=uid,
                role="teacher",
                full_name=full_name,
                email=addr,
                password_hash="hashed-secret-value",
            )
        )
        db.commit()
    token = create_access_token(uid, "teacher", {"email": addr})
    return uid, {"Authorization": f"Bearer {token}"}


def _seed_assignment(teacher_id: str, class_code: str, title: str, assignment_id: str | None = None) -> str:
    aid = assignment_id or f"tp-{uuid.uuid4().hex[:8]}"
    cid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(
            ClassRoom(
                id=cid,
                code=class_code,
                name=f"Classe {class_code}",
                teacher_id=teacher_id,
            )
        )
        db.flush()
        db.add(
            Assignment(
                id=aid,
                class_id=cid,
                teacher_id=teacher_id,
                class_code=class_code,
                teacher_name="Prof Test",
                title=title,
                language="python",
                public_tests_path="tests_publics",
                hidden_tests_path="tests_caches",
                challenge_prompt="Modifier la fonction.",
                challenge_target_file="stats.py",
            )
        )
        db.commit()
    return aid


def _seed_submission(
    assignment_id: str,
    student_name: str,
    status: str = "ready",
    tests_passed: int = 3,
    tests_total: int = 4,
    score_total: float | None = 15.5,
    teacher_validation: str | None = None,
) -> str:
    sid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(
            Submission(
                id=sid,
                assignment_id=assignment_id,
                student_name=student_name,
                repo_url="https://github.com/example/private-repo",
                status=status,
                source_code_snapshot="SECRET_SOURCE_CODE",
                files_snapshot_json='[{"path":"secret.py","content":"SECRET"}]',
                tests_passed=tests_passed,
                tests_total=tests_total,
            )
        )
        if score_total is not None:
            db.flush()
            db.add(
                Report(
                    id=str(uuid.uuid4()),
                    submission_id=sid,
                    score_tests=4.0,
                    score_questions=5.5,
                    score_challenge=6.0,
                    score_total=score_total,
                    teacher_validation=teacher_validation,
                )
            )
        db.commit()
    return sid


def _parse_csv(content: bytes) -> list[list[str]]:
    assert content.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM manquant"
    text = content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text, newline="")))


def test_export_csv_requires_teacher_auth():
    with TestClient(app) as client:
        # Sans connexion -> 401
        res_unauth = client.get("/api/analytics/class/export.csv")
        assert res_unauth.status_code == 401

        # Etudiant connecte -> 403
        student_headers = make_student_headers("Eleve Non Prof")
        res_student = client.get("/api/analytics/class/export.csv", headers=student_headers)
        assert res_student.status_code == 403


def test_export_csv_empty_returns_bom_headers_and_header_row():
    with TestClient(app) as client:
        _, teacher_headers = _make_teacher_headers("Prof Vide")

        res = client.get("/api/analytics/class/export.csv", headers=teacher_headers)
        assert res.status_code == 200
        assert "text/csv" in res.headers["content-type"]
        assert "utf-8" in res.headers["content-type"].lower()
        assert "attachment" in res.headers["content-disposition"].lower()
        assert ".csv" in res.headers["content-disposition"].lower()
        assert res.headers.get("x-content-type-options") == "nosniff"

        rows = _parse_csv(res.content)
        assert rows == [EXPECTED_HEADERS]


def test_export_csv_owner_allowed_and_other_teacher_isolated():
    with TestClient(app) as client:
        owner_id, owner_headers = _make_teacher_headers("Prof Proprietaire")
        _, other_headers = _make_teacher_headers("Autre Prof")

        tp_a = _seed_assignment(owner_id, f"CL-A-{uuid.uuid4().hex[:4]}", "TP Algo 1")
        tp_b = _seed_assignment(owner_id, f"CL-B-{uuid.uuid4().hex[:4]}", "TP Algo 2")

        sub_a1 = _seed_submission(tp_a, "Aminata Diallo", score_total=17.5, teacher_validation="approved")
        sub_a2 = _seed_submission(tp_a, "Moussa Sow", status="queued", tests_passed=0, tests_total=0, score_total=None)
        sub_b1 = _seed_submission(tp_b, "Awa Fall", score_total=12.0)

        # Proprietaire sans filtre : voit les 3 soumissions, une ligne par soumission
        res_owner_all = client.get("/api/analytics/class/export.csv", headers=owner_headers)
        assert res_owner_all.status_code == 200
        rows_all = _parse_csv(res_owner_all.content)
        assert rows_all[0] == EXPECTED_HEADERS
        assert len(rows_all) == 4
        exported_ids = {row[0] for row in rows_all[1:]}
        assert exported_ids == {sub_a1, sub_a2, sub_b1}

        # Aucune donnee sensible exposee
        raw_text = res_owner_all.content.decode("utf-8-sig")
        assert "SECRET_SOURCE_CODE" not in raw_text
        assert "hashed-secret-value" not in raw_text
        assert "https://github.com/example/private-repo" not in raw_text

        # Verification des colonnes d'une ligne avec rapport
        row_a1 = next(row for row in rows_all[1:] if row[0] == sub_a1)
        row_map = dict(zip(rows_all[0], row_a1))
        assert row_map["student_name"] == "Aminata Diallo"
        assert row_map["assignment_id"] == tp_a
        assert row_map["assignment_title"] == "TP Algo 1"
        assert row_map["status"] == "ready"
        assert row_map["tests_passed"] == "3"
        assert row_map["tests_total"] == "4"
        assert row_map["score_total"] == "17.5"
        assert row_map["teacher_validation"] == "approved"
        assert row_map["created_at"] != ""

        # Proprietaire avec assignment_id : filtre uniquement ce devoir
        res_owner_tp = client.get(
            f"/api/analytics/class/export.csv?assignment_id={tp_a}",
            headers=owner_headers,
        )
        assert res_owner_tp.status_code == 200
        assert tp_a in res_owner_tp.headers["content-disposition"]
        rows_tp = _parse_csv(res_owner_tp.content)
        assert rows_tp[0] == EXPECTED_HEADERS
        assert {row[0] for row in rows_tp[1:]} == {sub_a1, sub_a2}

        # Autre enseignant sans assignment_id : aucune donnee
        res_other_all = client.get("/api/analytics/class/export.csv", headers=other_headers)
        assert res_other_all.status_code == 200
        assert _parse_csv(res_other_all.content) == [EXPECTED_HEADERS]

        # Autre enseignant avec assignment_id du proprietaire : aucune donnee
        res_other_tp = client.get(
            f"/api/analytics/class/export.csv?assignment_id={tp_a}",
            headers=other_headers,
        )
        assert res_other_tp.status_code == 200
        assert _parse_csv(res_other_tp.content) == [EXPECTED_HEADERS]


def test_export_csv_neutralizes_formula_injection():
    with TestClient(app) as client:
        owner_id, owner_headers = _make_teacher_headers("Prof Securite")
        tp_id = _seed_assignment(owner_id, f"CL-S-{uuid.uuid4().hex[:4]}", "=HYPERLINK(\"http://evil\")")

        payloads = [
            "=CMD|' /C calc'!A0",
            "+1+1",
            "-2+3",
            "@SUM(A1:A2)",
            "\t=1+1",
            "\r=1+1",
        ]
        seeded: dict[str, str] = {}
        for p in payloads:
            sid = _seed_submission(tp_id, p, score_total=10.0)
            seeded[sid] = p

        res = client.get(
            f"/api/analytics/class/export.csv?assignment_id={tp_id}",
            headers=owner_headers,
        )
        assert res.status_code == 200
        rows = _parse_csv(res.content)
        assert rows[0] == EXPECTED_HEADERS
        assert len(rows) == 1 + len(payloads)

        for row in rows[1:]:
            row_map = dict(zip(rows[0], row))
            expected_student = seeded[row_map["submission_id"]]
            assert row_map["student_name"] == f"'{expected_student}"
            assert row_map["assignment_title"] == "'=HYPERLINK(\"http://evil\")"


def test_export_csv_sanitizes_content_disposition_filename():
    with TestClient(app) as client:
        res_login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        assert res_login.status_code == 200
        headers = {"Authorization": f"Bearer {res_login.json()['access_token']}"}

        res = client.get(
            "/api/analytics/class/export.csv",
            params={"assignment_id": 'bad"name;evil'},
            headers=headers,
        )
        assert res.status_code == 200
        disposition = res.headers["content-disposition"]
        assert disposition.count('"') == 2
        assert ";" not in disposition.split("filename=")[1]
