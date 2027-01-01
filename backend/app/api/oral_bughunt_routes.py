"""Routes API pour la Soutenance Orale Vocale (AI Viva Voce) et le Mode Injection de Bug (Bug Hunt)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.agents.base import record_agent_trace
from app.agents.bug_hunt_agent import BugHuntAgent
from app.agents.examiner_agent import load_examiner_state, save_examiner_state
from app.agents.oral_defense_agent import OralDefenseAgent
from app.api.routes import (
    _compute_challenge_remaining_seconds,
    _effective_target_file,
    _get_submission_lock,
    _parse_json_list,
    _require_submission_access,
)
from app.auth.security import require_user
from app.config import CHALLENGE_TIME_LIMIT_SECONDS, MAX_CHALLENGE_ATTEMPTS
from app.db.database import get_db
from app.db.models import Submission, User
from app.orchestrator import get_language_adapter, get_llm_client

router = APIRouter(prefix="/api", tags=["Soutenance Orale & Bug Hunt"])


class OralStartRequest(BaseModel):
    language: str = Field(default="fr", pattern="^(fr|en|wo)$")


class OralAnswerRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=4000)
    input_mode: str = Field(default="voice", pattern="^(voice|text)$")
    duration_seconds: int = Field(default=0, ge=0, le=600)


class BugHuntSubmitRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=200_000)


@router.post("/submissions/{submission_id}/oral/start")
def start_oral_defense(
    submission_id: str,
    payload: OralStartRequest | None = None,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    with _get_submission_lock(submission_id):
        db.expire_all()
        sub = db.get(Submission, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

        lang = payload.language if payload else "fr"
        agent = OralDefenseAgent(get_llm_client())
        return agent.start_or_resume(db, sub, language=lang)


@router.get("/submissions/{submission_id}/oral")
def get_oral_defense(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)
    return OralDefenseAgent(get_llm_client()).get_state(sub)


@router.post("/submissions/{submission_id}/oral/answer")
def submit_oral_defense_answer(
    submission_id: str,
    payload: OralAnswerRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    with _get_submission_lock(submission_id):
        db.expire_all()
        sub = db.get(Submission, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

        agent = OralDefenseAgent(get_llm_client())
        try:
            return agent.submit_answer(
                db,
                sub,
                transcript=payload.transcript,
                input_mode=payload.input_mode,
                duration_seconds=payload.duration_seconds,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/submissions/{submission_id}/bug-hunt/start")
def start_bug_hunt(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Genere (ou recharge) un défi Bug Hunt : injecte 1 bug AST verifie dans le code de l'etudiant."""
    with _get_submission_lock(submission_id):
        db.expire_all()
        sub = db.get(Submission, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

        state = load_examiner_state(sub)
        existing = state.get("bug_hunt")

        if isinstance(existing, dict) and existing.get("buggy_code"):
            if sub.challenge_started_at is None and (current_user.role == "student" or sub.student_id is None):
                sub.challenge_started_at = datetime.now(timezone.utc)
                db.commit()
            remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)
            attempts_used = max(int(existing.get("attempts_used", 0)), int(sub.challenge_attempts or 0))
            return {
                "submission_id": sub.id,
                "target_file": existing["target_file"],
                "prompt": existing["prompt_fr"],
                "buggy_code": existing["buggy_code"],
                "broken_symptoms": existing.get("broken_symptoms", []),
                "time_limit_seconds": CHALLENGE_TIME_LIMIT_SECONDS,
                "remaining_seconds": remaining,
                "expired": remaining <= 0,
                "attempts_used": attempts_used,
                "max_attempts": MAX_CHALLENGE_ATTEMPTS,
            }

        # Anti-triche B05 : interdit de basculer vers Bug Hunt une fois le defi classique demarre
        # (sinon l'etudiant a deja vu son code original intact et peut le coller pour 30/30).
        prior_attempts = int(sub.challenge_attempts or 0)
        if (sub.challenge_started_at is not None or prior_attempts > 0) and current_user.role != "teacher":
            raise HTTPException(
                status_code=409,
                detail="Le défi classique est déjà démarré pour cette soumission : impossible de basculer vers le mode Bug Hunt.",
            )
        if sub.challenge_started_at is not None:
            remaining_before = _compute_challenge_remaining_seconds(sub.challenge_started_at)
            if remaining_before <= 0:
                raise HTTPException(
                    status_code=409,
                    detail="Le temps imparti pour le défi est déjà écoulé.",
                )
        if prior_attempts >= MAX_CHALLENGE_ATTEMPTS:
            raise HTTPException(
                status_code=409,
                detail=f"Nombre maximal de tentatives déjà atteint ({MAX_CHALLENGE_ATTEMPTS}/{MAX_CHALLENGE_ATTEMPTS}) pour ce défi.",
            )

        effective_target = _effective_target_file(sub, assignment)
        source_code = sub.source_code_snapshot or ""
        if not source_code.strip():
            raise HTTPException(status_code=409, detail="Aucun code source disponible pour l'injection de bug.")

        target_image = (
            assignment.docker_image
            if (assignment.image_status == "ready" and assignment.docker_image)
            else None
        )
        public_cases = _parse_json_list(getattr(assignment, "public_test_cases_json", None))
        agent = BugHuntAgent(
            get_language_adapter(docker_image=target_image, language=assignment.language or "python")
        )
        try:
            hunt_data, trace = agent.generate_bug_hunt(
                source_code=source_code,
                target_file=effective_target,
                files_snapshot_json=sub.files_snapshot_json,
                public_test_cases=public_cases,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        if sub.challenge_started_at is None and (current_user.role == "student" or sub.student_id is None):
            sub.challenge_started_at = datetime.now(timezone.utc)

        hunt_data["attempts_used"] = prior_attempts
        hunt_data["fixed"] = False
        # Recharge l'etat le plus frais avant ecriture de la sous-cle bug_hunt (B11)
        fresh_state = load_examiner_state(sub)
        fresh_state["bug_hunt"] = hunt_data
        save_examiner_state(sub, fresh_state)
        record_agent_trace(sub, trace)
        db.commit()

        remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)
        return {
            "submission_id": sub.id,
            "target_file": hunt_data["target_file"],
            "prompt": hunt_data["prompt_fr"],
            "buggy_code": hunt_data["buggy_code"],
            "broken_symptoms": hunt_data.get("broken_symptoms", []),
            "time_limit_seconds": CHALLENGE_TIME_LIMIT_SECONDS,
            "remaining_seconds": remaining,
            "expired": remaining <= 0,
            "attempts_used": prior_attempts,
            "max_attempts": MAX_CHALLENGE_ATTEMPTS,
        }


@router.post("/submissions/{submission_id}/bug-hunt/submit")
def submit_bug_hunt(
    submission_id: str,
    payload: BugHuntSubmitRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Evalue la reparation du bug injecte sur les cas de reference en sandbox + diff avant/apres."""
    with _get_submission_lock(submission_id):
        db.expire_all()
        sub = db.get(Submission, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")

        state = load_examiner_state(sub)
        hunt_data = state.get("bug_hunt")
        if not isinstance(hunt_data, dict) or not hunt_data.get("buggy_code"):
            raise HTTPException(
                status_code=409,
                detail="Démarrez d'abord le mode Injection de Bug avant de soumettre une réparation.",
            )

        # A14 : bloque si le chronometre n'a jamais ete demarre (ex: pre-lancement par un enseignant)
        if sub.challenge_started_at is None:
            raise HTTPException(
                status_code=409,
                detail="Vous devez d'abord ouvrir le mode Bug Hunt afin de démarrer le chronomètre avant de soumettre une réparation.",
            )

        # A14 : bloque toute nouvelle tentative une fois le bug deja repare (empeche l'ecrasement de fixed=True)
        if hunt_data.get("fixed") is True:
            raise HTTPException(
                status_code=409,
                detail="Ce défi Bug Hunt a déjà été résolu avec succès (100 %). Aucune nouvelle tentative n'est nécessaire.",
            )

        remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)
        if remaining <= 0:
            raise HTTPException(
                status_code=409,
                detail="Le temps imparti pour le défi Bug Hunt est écoulé.",
            )

        attempts = max(int(hunt_data.get("attempts_used", 0)), int(sub.challenge_attempts or 0))
        if attempts >= MAX_CHALLENGE_ATTEMPTS:
            raise HTTPException(
                status_code=409,
                detail=f"Nombre maximal de tentatives atteint ({MAX_CHALLENGE_ATTEMPTS}/{MAX_CHALLENGE_ATTEMPTS}).",
            )

        # B11 & A43 : reservation atomique en base avant execution sandbox
        next_attempts = attempts + 1
        upd = db.execute(
            update(Submission)
            .where(
                Submission.id == submission_id,
                (Submission.challenge_attempts < MAX_CHALLENGE_ATTEMPTS)
                | (Submission.challenge_attempts.is_(None)),
            )
            .values(challenge_attempts=next_attempts)
        )
        if upd.rowcount == 0:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Nombre maximal de tentatives atteint ({MAX_CHALLENGE_ATTEMPTS}/{MAX_CHALLENGE_ATTEMPTS}).",
            )
        hunt_data["attempts_used"] = next_attempts
        state["bug_hunt"] = hunt_data
        save_examiner_state(sub, state)
        db.commit()
        db.refresh(sub)

        target_image = (
            assignment.docker_image
            if (assignment.image_status == "ready" and assignment.docker_image)
            else None
        )
        agent = BugHuntAgent(
            get_language_adapter(docker_image=target_image, language=assignment.language or "python")
        )
        eval_res, trace = agent.evaluate_fix(
            buggy_code=hunt_data["buggy_code"],
            repaired_code=payload.code,
            target_file=hunt_data["target_file"],
            verification_cases=hunt_data.get("verification_cases", []),
            files_snapshot_json=sub.files_snapshot_json,
        )

        fresh_state = load_examiner_state(sub)
        fresh_hunt = fresh_state.get("bug_hunt") if isinstance(fresh_state.get("bug_hunt"), dict) else hunt_data
        fresh_hunt["attempts_used"] = next_attempts
        fresh_hunt["fixed"] = bool(fresh_hunt.get("fixed") or eval_res["fixed"])
        fresh_hunt["last_diff"] = eval_res["diff"]
        fresh_hunt["last_result"] = {
            "passed": eval_res["tests_passed"],
            "total": eval_res["tests_total"],
        }
        fresh_state["bug_hunt"] = fresh_hunt
        save_examiner_state(sub, fresh_state)

        # B05 : compare les ratios (et non les comptes bruts) pour ne pas ecraser un meilleur score
        new_total = int(eval_res["tests_total"] or 0)
        new_passed = int(eval_res["tests_passed"] or 0)
        old_total = int(sub.challenge_total or 0)
        old_passed = int(sub.challenge_passed or 0)
        new_ratio = (new_passed / new_total) if new_total > 0 else 0.0
        old_ratio = (old_passed / old_total) if old_total > 0 else 0.0
        if old_total == 0 or new_ratio > old_ratio:
            sub.challenge_submitted_code = payload.code
            sub.challenge_passed = new_passed
            sub.challenge_total = new_total

        record_agent_trace(sub, trace)
        db.commit()

        return {
            **eval_res,
            "attempts_used": next_attempts,
            "max_attempts": MAX_CHALLENGE_ATTEMPTS,
        }
