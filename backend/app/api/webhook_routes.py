from __future__ import annotations

import hashlib
import hmac
import json
import re

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config
from app.auth.security import require_teacher
from app.db.database import get_db
from app.db.models import Assignment, GitHubWebhookMapping, User
from app.jobs.submission_queue import enqueue_submission
from app.services.submission_service import create_submission_record

router = APIRouter(prefix="/api/webhooks/github", tags=["GitHub Webhooks"])

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class GitHubMappingRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    repository_full_name: str = Field(min_length=3, max_length=300)
    assignment_id: str = Field(min_length=1, max_length=50)
    student_github_login: str | None = Field(default=None, max_length=100)

    def normalized_repo(self) -> str:
        repo = self.repository_full_name.strip().strip("/")
        if not _REPO_RE.fullmatch(repo):
            raise ValueError("repository_full_name doit être au format owner/repository.")
        return repo


@router.post("/mappings")
def create_github_mapping(
    payload: GitHubMappingRequest,
    current_user: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    try:
        repo = payload.normalized_repo()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assignment = db.get(Assignment, payload.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="TP introuvable.")
    if assignment.teacher_id != current_user.id:
        raise HTTPException(status_code=403, detail="Ce TP ne vous appartient pas.")

    mapping = db.get(GitHubWebhookMapping, repo)
    student_login = (payload.student_github_login or "").strip().lstrip("@") or None
    if mapping is None:
        mapping = GitHubWebhookMapping(
            repository_full_name=repo,
            assignment_id=assignment.id,
            student_github_login=student_login,
        )
        db.add(mapping)
    else:
        mapping.assignment_id = assignment.id
        mapping.student_github_login = student_login
    db.commit()
    return {
        "repository_full_name": repo,
        "assignment_id": assignment.id,
        "student_github_login": student_login,
        "status": "configured",
    }


def _verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    secret = config.GITHUB_WEBHOOK_SECRET
    if not secret or not signature_header:
        return False
    prefix = "sha256="
    if not signature_header.startswith(prefix):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header[len(prefix):])


@router.post("/push")
async def github_push_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    if not config.GITHUB_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="GITHUB_WEBHOOK_SECRET non configuré.")
    if request.headers.get("x-github-event", "").strip().lower() != "push":
        raise HTTPException(status_code=400, detail="Événement GitHub attendu : push.")

    raw_body = await request.body()
    if not _verify_signature(raw_body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=401, detail="Signature GitHub invalide.")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Payload GitHub invalide.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload GitHub invalide.")

    repository = payload.get("repository")
    sender = payload.get("sender")
    repo_full_name = (
        str(repository.get("full_name") or "").strip()
        if isinstance(repository, dict)
        else ""
    )
    sender_login = (
        str(sender.get("login") or "").strip().lstrip("@")
        if isinstance(sender, dict)
        else ""
    )
    if not repo_full_name or not sender_login:
        raise HTTPException(status_code=400, detail="repository.full_name ou sender.login absent.")

    mapping = db.get(GitHubWebhookMapping, repo_full_name)
    if mapping is None:
        raise HTTPException(status_code=404, detail="Dépôt GitHub non configuré dans CodeCheck.")
    if (
        mapping.student_github_login
        and mapping.student_github_login.lower() != sender_login.lower()
    ):
        raise HTTPException(status_code=403, detail="Ce push ne correspond pas à l'étudiant configuré.")

    user = db.scalar(
        select(User).where(func.lower(User.github_login) == sender_login.lower())
    )
    if user is None or user.role != "student":
        raise HTTPException(status_code=404, detail="Utilisateur étudiant GitHub introuvable.")

    assignment = db.get(Assignment, mapping.assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="TP configuré introuvable.")

    submission = create_submission_record(
        db,
        assignment=assignment,
        repo_url=f"https://github.com/{repo_full_name}.git",
        student_name=user.full_name,
        current_user=user,
    )
    enqueue_submission(submission.id, background_tasks)
    return {
        "status": "queued",
        "submission_id": submission.id,
        "repository_full_name": repo_full_name,
        "assignment_id": assignment.id,
    }
