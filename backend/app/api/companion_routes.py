"""API dediee a l'Extension VS Code Compagnon (`CodeCheck Companion` — PDF Innovation #4).

Routes :
- POST /api/companion/session                      : Ouvre une session de preuve de frappe signee HMAC-SHA256
- POST /api/companion/submit                       : Soumission 1-clic depuis VS Code avec verification de la preuve signee
- GET  /api/companion/submissions/{id}/debrief     : Rapport + diagnostics ligne-a-ligne + statut Tuteur IA (verrouille 403/locked tant que le TP est actif)
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import AgentStepTrace, record_agent_trace
from app.agents.diagnostic_agent import DiagnosticScoringAgent
from app.agents.examiner_agent import load_examiner_state, save_examiner_state
from app.api.routes import (
    _check_tutor_eligibility,
    _effective_target_file,
    _require_submission_access,
)
from app.auth.security import require_user
from app.config import FRONTEND_ORIGIN
from app.db.database import get_db
from app.db.models import Assignment, Submission, User
from app.orchestrator import get_llm_client, process_submission_pipeline
from app.reports.builder import (
    extract_requirements_coverage,
    extract_test_errors,
    is_evaluation_complete,
)
from app.sandbox.upload_handler import (
    MAX_SINGLE_FILE_BYTES,
    MAX_UPLOAD_FILES,
    MAX_UPLOAD_TOTAL_BYTES,
    UploadSecurityError,
    collect_safe_uploaded_files,
)
from app.services.anomaly_grouping import group_test_anomalies
from app.services.typing_proof import (
    create_companion_session,
    verify_and_summarize_typing_proof,
)

router = APIRouter(prefix="/api/companion", tags=["Extension VS Code Companion"])


class CompanionSessionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    assignment_id: str = Field(min_length=1, max_length=50)


class CompanionFileItem(BaseModel):
    path: str = Field(min_length=1, max_length=250)
    content: str = Field(max_length=MAX_SINGLE_FILE_BYTES)


class CompanionTypingProofIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    issued_at: int
    content_sha256: str = Field(min_length=64, max_length=64)
    signature: str = Field(min_length=64, max_length=64)
    keystrokes: int = Field(default=0, ge=0, le=10_000_000)
    typed_chars: int = Field(default=0, ge=0, le=10_000_000)
    pasted_chars: int = Field(default=0, ge=0, le=10_000_000)
    paste_events: int = Field(default=0, ge=0, le=1_000_000)
    large_paste_events: int = Field(default=0, ge=0, le=1_000_000)
    deletions: int = Field(default=0, ge=0, le=10_000_000)
    active_seconds: int = Field(default=0, ge=0, le=86_400)
    files_edited: int = Field(default=0, ge=0, le=1000)


class CompanionSubmitRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    assignment_id: str = Field(min_length=1, max_length=50)
    student_name: str = Field(default="", max_length=120)
    files: list[CompanionFileItem] = Field(min_length=1, max_length=MAX_UPLOAD_FILES)
    typing_proof: CompanionTypingProofIn | None = None


@router.post("/session")
def start_companion_session(
    payload: CompanionSessionRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Demarre une session de suivi d'authenticite (Preuve de Travail Authentique) dans VS Code."""
    assignment = db.get(Assignment, payload.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {payload.assignment_id}")
    session_data = create_companion_session(user_id=current_user.id, assignment_id=assignment.id, db=db)
    return {
        **session_data,
        "assignment_title": assignment.title,
        "language": assignment.language or "python",
        "challenge_target_file": assignment.challenge_target_file,
        "web_origin": FRONTEND_ORIGIN.rstrip("/"),
    }


@router.post("/submit")
def submit_from_vscode(
    payload: CompanionSubmitRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Soumission en 1 clic depuis VS Code avec preuve de frappe signee HMAC et redirection salle web verrouillee."""
    assignment = db.get(Assignment, payload.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {payload.assignment_id}")
    if current_user.role == "teacher" and (not assignment.teacher_id or assignment.teacher_id != current_user.id):
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez soumettre ou tester que sur vos propres TP.",
        )
    if assignment.image_status == "building":
        raise HTTPException(
            status_code=409,
            detail="L'environnement Docker de ce TP est encore en cours de construction.",
        )
    if assignment.image_status == "failed":
        raise HTTPException(
            status_code=409,
            detail="La construction de l'environnement Docker de ce TP a échoué.",
        )

    effective_name = (payload.student_name or current_user.full_name or "").strip()[:120]
    if not effective_name:
        raise HTTPException(status_code=400, detail="Le nom de l'étudiant est requis.")

    # Verifie le budget total avant normalisation securisee
    total_bytes = 0
    raw_items: list[tuple[str, bytes]] = []
    for item in payload.files:
        raw_bytes = item.content.encode("utf-8")
        total_bytes += len(raw_bytes)
        if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Taille totale supérieure à {MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} Mo.",
            )
        raw_items.append((item.path, raw_bytes))

    try:
        # A09 : preserve les chemins exacts relatifs au workspace VS Code (strip_root=False)
        # afin que le hash SHA-256 et les diagnostics fichier/ligne correspondent exactement a VS Code.
        captured_files = collect_safe_uploaded_files(raw_items, strip_root=False)
    except UploadSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    sub_id = str(uuid.uuid4())
    verified_proof = verify_and_summarize_typing_proof(
        raw_proof=payload.typing_proof.model_dump() if payload.typing_proof else None,
        user_id=current_user.id,
        assignment_id=assignment.id,
        submitted_files=captured_files,
        db=db,
        submission_id=sub_id,
    )

    submission = Submission(
        id=sub_id,
        assignment_id=assignment.id,
        student_id=current_user.id if current_user.role == "student" else None,
        student_name=effective_name,
        repo_url="upload://vscode-companion",
        status="queued",
        files_snapshot_json=json.dumps(captured_files, ensure_ascii=False),
    )

    if verified_proof is not None:
        state = load_examiner_state(submission)
        state["vscode_typing_proof"] = verified_proof
        save_examiner_state(submission, state)
        record_agent_trace(
            submission,
            AgentStepTrace(
                agent="VSCodeCompanionProofAgent",
                role="Vérification cryptographique HMAC de la dynamique de rédaction VS Code (0 LLM)",
                action="verify_typing_proof",
                status="ok" if verified_proof.get("signature_valid") else "warning",
                duration_ms=2,
                summary=str(verified_proof.get("summary_fr") or "Preuve VS Code enregistrée."),
                uses_llm=False,
            ),
        )

    db.add(submission)
    db.commit()

    background_tasks.add_task(process_submission_pipeline, sub_id)

    web_base = FRONTEND_ORIGIN.rstrip("/")
    return {
        "submission_id": sub_id,
        "status": "queued",
        "files_count": len(captured_files),
        "tracking_url": f"{web_base}/suivi/{sub_id}",
        "web_exam_url": f"{web_base}/questions/{sub_id}",
        "challenge_url": f"{web_base}/defi/{sub_id}",
        "typing_proof": verified_proof,
        "notice_fr": (
            "Soumission envoyée ! Passez maintenant les questions et le défi chronométré dans "
            "la salle web verrouillée (sans Copilot), puis revenez dans VS Code pour votre débriefing."
        ),
    }


@router.get("/submissions/{submission_id}/debrief")
def get_vscode_debrief(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Debriefing lateral VS Code : verrouille pendant le TP actif, complet avec diagnostics fichier/ligne apres la fin."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    assignment, is_owning_teacher = _require_submission_access(sub, current_user, db)

    complete = is_evaluation_complete(sub)
    state = load_examiner_state(sub)
    typing_proof = state.get("vscode_typing_proof") if isinstance(state, dict) else None
    web_base = FRONTEND_ORIGIN.rstrip("/")

    # A12 : verifie egalement qu'aucune AUTRE soumission de l'etudiant n'est active en cours
    other_active_assignment: str | None = None
    if not is_owning_teacher and current_user.role == "student":
        active_others = db.scalars(
            select(Submission).where(
                Submission.student_id == current_user.id,
                Submission.id != sub.id,
                Submission.status.in_(["queued", "testing", "analyzing", "ready"]),
            )
        ).all()
        for other in active_others:
            if not is_evaluation_complete(other):
                other_active_assignment = other.assignment_id
                break

    # Verrou anti-triche strict : pendant un TP actif (celui-ci ou un autre), pas de Tuteur IA ni de diagnostics dans VS Code !
    if (not complete or other_active_assignment is not None) and not is_owning_teacher:
        lock_msg = (
            f"Un autre TP est actuellement en cours ({other_active_assignment}) : le débriefing complet, "
            "les diagnostics sur vos fichiers et le Tuteur IA sont temporairement verrouillés dans VS Code."
            if other_active_assignment
            else (
                "TP en cours : le débriefing complet, les diagnostics sur vos fichiers et le Tuteur IA "
                "sont verrouillés dans VS Code jusqu'à la fin des questions et du défi sur la salle web verrouillée."
            )
        )
        return {
            "submission_id": sub.id,
            "assignment_id": sub.assignment_id,
            "assignment_title": assignment.title if assignment else sub.assignment_id,
            "language": (assignment.language if assignment else "python") or "python",
            "status": sub.status,
            "evaluation_complete": complete,
            "locked": True,
            "tutor_allowed": False,
            "web_exam_url": f"{web_base}/questions/{sub.id}",
            "tracking_url": f"{web_base}/suivi/{sub.id}",
            "typing_proof": typing_proof,
            "scores": None,
            "explanation": "",
            "refactor_suggestions": [],
            "diagnostics": [],
            "anomalies_grouped": [],
            "requirements_coverage": [],
            "message_fr": lock_msg,
        }

    diagnostic_agent = DiagnosticScoringAgent(get_llm_client())
    report = diagnostic_agent.build_report(db, sub)
    test_errors = extract_test_errors(sub.tests_raw_json)
    anomalies_grouped = group_test_anomalies(test_errors)
    req_coverage, cov_summary = extract_requirements_coverage(sub.tests_raw_json)

    # A12 : repli dynamique par langage/soumission au lieu de "stats.py" code en dur
    fallback_target = _effective_target_file(sub, assignment)

    # Diagnostics prets pour `vscode.DiagnosticCollection` (surlignage direct sur les vrais fichiers locaux)
    diagnostics: list[dict[str, Any]] = []
    for err in test_errors:
        file_rel = str(err.get("file") or "").strip()
        if not file_rel or file_rel == "auto":
            file_rel = fallback_target
        raw_line = err.get("line")
        line_no = int(raw_line) if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line >= 1 else 1
        diagnostics.append(
            {
                "file": file_rel,
                "line": line_no,
                "severity": "error",
                "test": str(err.get("test") or "test"),
                "message": str(err.get("error") or "Échec du test dans la sandbox."),
                "source": "CodeCheck",
            }
        )

    explanation = report.explanation_text or ""
    if not is_owning_teacher and "\n\nSignal contextuel (Mode Audit)" in explanation:
        explanation = explanation.split("\n\nSignal contextuel (Mode Audit)", 1)[0]

    # A12 : aligne tutor_allowed exactement sur _check_tutor_eligibility (evite les 403 prof / autre TP)
    tutor_allowed, _tutor_reason, _ = _check_tutor_eligibility(db, sub, current_user)

    return {
        "submission_id": sub.id,
        "assignment_id": sub.assignment_id,
        "assignment_title": assignment.title if assignment else sub.assignment_id,
        "language": (assignment.language if assignment else "python") or "python",
        "status": sub.status,
        "evaluation_complete": complete,
        "locked": False,
        "tutor_allowed": tutor_allowed,
        "web_exam_url": f"{web_base}/rapport/{sub.id}",
        "tracking_url": f"{web_base}/suivi/{sub.id}",
        "typing_proof": typing_proof,
        "scores": {
            "tests": report.score_tests,
            "questions": report.score_questions,
            "challenge": report.score_challenge,
            "total": report.score_total,
        },
        "explanation": explanation,
        "refactor_suggestions": json.loads(report.refactor_suggestions_json or "[]"),
        "diagnostics": diagnostics,
        "anomalies_grouped": anomalies_grouped,
        "requirements_coverage": req_coverage,
        "coverage_summary": cov_summary,
        "message_fr": "Débriefing post-TP débloqué ! Vos erreurs sont surlignées dans VS Code et le Tuteur IA est prêt.",
    }
