from __future__ import annotations

import hashlib
import hmac
import json
import uuid

from fastapi.testclient import TestClient

from app import config
from app.db.database import SessionLocal, engine
from app.db.models import Base, Submission, User
from app.main import app


def _teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_github_push_webhook_verifies_signature_and_creates_submission(monkeypatch):
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(config, "GITHUB_WEBHOOK_SECRET", "test-webhook-secret")
    monkeypatch.setattr(
        "app.api.webhook_routes.enqueue_submission",
        lambda submission_id, background_tasks=None: "background",
    )

    login = f"push-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(
            User(
                id=str(uuid.uuid4()),
                role="student",
                full_name="Push Student",
                github_id=f"id-{uuid.uuid4().hex[:10]}",
                github_login=login,
            )
        )
        db.commit()

    payload = {
        "ref": "refs/heads/main",
        "repository": {"full_name": "isi-org/classroom-repo"},
        "sender": {"login": login},
        "after": "0123456789abcdef",
    }
    raw = json.dumps(payload).encode("utf-8")
    signature = "sha256=" + hmac.new(
        b"test-webhook-secret", raw, hashlib.sha256
    ).hexdigest()

    with TestClient(app) as client:
        headers = _teacher_headers(client)
        mapping = client.post(
            "/api/webhooks/github/mappings",
            headers=headers,
            json={
                "repository_full_name": "isi-org/classroom-repo",
                "assignment_id": "tp1",
                "student_github_login": login,
            },
        )
        assert mapping.status_code == 200, mapping.text

        response = client.post(
            "/api/webhooks/github/push",
            content=raw,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "push",
                "X-Hub-Signature-256": signature,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "queued"
        assert body["assignment_id"] == "tp1"

        with SessionLocal() as db:
            sub = db.get(Submission, body["submission_id"])
            assert sub is not None
            assert sub.repo_url == "https://github.com/isi-org/classroom-repo.git"
            assert sub.student_name == "Push Student"


def test_github_push_webhook_rejects_invalid_signature(monkeypatch):
    monkeypatch.setattr(config, "GITHUB_WEBHOOK_SECRET", "test-webhook-secret")
    raw = b'{"repository":{"full_name":"isi-org/repo"},"sender":{"login":"student"}}'
    with TestClient(app) as client:
        response = client.post(
            "/api/webhooks/github/push",
            content=raw,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "push",
                "X-Hub-Signature-256": "sha256=bad",
            },
        )
        assert response.status_code == 401
