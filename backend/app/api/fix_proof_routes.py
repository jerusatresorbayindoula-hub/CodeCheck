"""Routes API « Prouver un correctif » & Diagnostic d'anomalies regroupees (Spec 02 #12 & #24)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes import _require_submission_access
from app.auth.security import require_user
from app.db.database import get_db
from app.db.models import FixProof, Submission, User
from app.reports.builder import extract_test_errors
from app.services.anomaly_grouping import group_test_anomalies
from app.services.fix_prover import (
    FixProofAccessError,
    _load_original_files,
    can_user_prove_fix,
    prove_submission_fix,
)

router = APIRouter(prefix="/api", tags=["Correctifs Prouvés & Anomalies"])


class SubmissionProveFixRequest(BaseModel):
    patched_files: dict[str, str] = Field(..., min_length=1)

    @field_validator("patched_files")
    @classmethod
    def validate_patched_files_bounds(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 20:
            raise ValueError("Trop de fichiers dans le correctif (maximum 20).")
        total_bytes = 0
        for rel_path, content in value.items():
            if not isinstance(rel_path, str) or not rel_path.strip() or len(rel_path) > 240:
                raise ValueError("Chemin de fichier invalide dans le correctif.")
            if not isinstance(content, str):
                raise ValueError(f"Contenu invalide pour '{rel_path}'.")
            size = len(content.encode("utf-8"))
            if size > 200_000:
                raise ValueError(f"Fichier '{rel_path}' trop volumineux (max 200 Ko).")
            total_bytes += size
        if total_bytes > 1_000_000:
            raise ValueError("Taille totale du correctif dépassée (max 1 Mo).")
        return value


@router.post("/submissions/{submission_id}/prove-fix")
def post_prove_submission_fix(
    submission_id: str,
    payload: SubmissionProveFixRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Execute un patch sur copie isolee en sandbox et enregistre la preuve dans fix_proofs (note figee)."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    assignment, _ = _require_submission_access(sub, current_user, db)
    if not assignment:
        raise HTTPException(status_code=404, detail="TP introuvable.")

    try:
        return prove_submission_fix(
            db,
            submission=sub,
            assignment=assignment,
            user=current_user,
            patched_files=payload.patched_files,
        )
    except FixProofAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/submissions/{submission_id}/fix-proofs")
def get_submission_fix_proofs(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Retourne les anomalies regroupees, le droit de prouver un correctif, les fichiers et l'historique fix_proofs."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    assignment, _ = _require_submission_access(sub, current_user, db)
    if not assignment:
        raise HTTPException(status_code=404, detail="TP introuvable.")

    can_prove, reason = can_user_prove_fix(db, sub, current_user)
    anomalies = group_test_anomalies(extract_test_errors(sub.tests_raw_json))
    files_map = _load_original_files(sub, assignment) if can_prove else {}

    proofs_query = (
        select(FixProof)
        .where(FixProof.submission_id == sub.id)
        .order_by(FixProof.created_at.desc())
        .limit(20)
    )
    # Securite B14 : un etudiant ne voit jamais les diffs/solutions d'un enseignant,
    # ni les fix_proofs tant que le TP est actif (`not can_prove`).
    if current_user.role != "teacher":
        if not can_prove:
            proofs = []
        else:
            proofs = list(
                db.scalars(
                    proofs_query.where(FixProof.author_role != "teacher")
                ).all()
            )
    else:
        proofs = list(db.scalars(proofs_query).all())

    return {
        "submission_id": sub.id,
        "can_prove_fix": can_prove,
        "reason": reason,
        "immutable_official_score": sub.report.score_total if sub.report else None,
        "anomalies_grouped": anomalies,
        "editable_files": files_map,
        "fix_proofs": [
            {
                "proof_id": p.id,
                "author_role": p.author_role,
                "before": {"passed": p.before_passed, "total": p.before_total},
                "after": {"passed": p.after_passed, "total": p.after_total},
                "is_proven_green": p.is_proven_green,
                "unified_diff": p.unified_diff,
                "execution_ms": p.execution_ms,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in proofs
        ],
    }
