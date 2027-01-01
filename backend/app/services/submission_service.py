import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Assignment, Submission, User


def create_submission_record(
    db: Session,
    *,
    assignment: Assignment,
    repo_url: str,
    student_name: str,
    current_user: User,
    files_snapshot_json: str | None = None,
    submission_id: str | None = None,
) -> Submission:
    if assignment.image_status == "building":
        raise HTTPException(
            status_code=409,
            detail="L'environnement Docker de ce TP est encore en cours de construction. Réessayez dans quelques instants.",
        )
    if assignment.image_status == "failed":
        raise HTTPException(
            status_code=409,
            detail="La construction de l'environnement Docker de ce TP a échoué. Contactez votre enseignant.",
        )

    effective_name = (student_name.strip() or current_user.full_name or "").strip()[:120]
    if not effective_name:
        raise HTTPException(status_code=400, detail="Le nom de l'étudiant est requis.")

    submission = Submission(
        id=submission_id or str(uuid.uuid4()),
        assignment_id=assignment.id,
        student_id=current_user.id if current_user.role == "student" else None,
        student_name=effective_name,
        repo_url=repo_url,
        status="queued",
        files_snapshot_json=files_snapshot_json,
    )
    db.add(submission)
    db.commit()
    return submission
