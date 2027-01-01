"""Routes API pour la Soutenance Orale Vocale (AI Viva Voce) et le Mode Injection de Bug (Bug Hunt)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.base import record_agent_trace
from app.agents.bug_hunt_agent import BugHuntAgent
from app.agents.examiner_agent import (
    load_examiner_state,
    record_exam_event,
    save_examiner_state,
)
from app.agents.oral_defense_agent import OralDefenseAgent
from app.api.routes import (
    _compute_challenge_remaining_seconds,
    _effective_target_file,
    _get_examiner_lock,
    _get_submission_lock,
    _load_submission_locked,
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


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    except ValueError:
        return None


@router.get("/submissions/{submission_id}/bug-hunt")
def get_bug_hunt_state(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Consulte l'etat independant de la session d'entrainement Bug Hunt sans toucher au Defi officiel."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)
    state = load_examiner_state(sub)
    existing = state.get("bug_hunt")
    if not isinstance(existing, dict) or not existing.get("buggy_code"):
        return {
            "submission_id": sub.id,
            "started": False,
            "fixed": False,
            "attempts_used": 0,
            "max_attempts": MAX_CHALLENGE_ATTEMPTS,
            "remaining_seconds": CHALLENGE_TIME_LIMIT_SECONDS,
            "expired": False,
        }
    started_dt = _parse_iso_dt(existing.get("started_at"))
    remaining = _compute_challenge_remaining_seconds(started_dt)
    return {
        "submission_id": sub.id,
        "started": True,
        "target_file": existing["target_file"],
        "prompt": existing["prompt_fr"],
        "buggy_code": existing["buggy_code"],
        "broken_symptoms": existing.get("broken_symptoms", []),
        "time_limit_seconds": CHALLENGE_TIME_LIMIT_SECONDS,
        "remaining_seconds": remaining,
        "expired": remaining <= 0,
        "attempts_used": int(existing.get("attempts_used") or 0),
        "max_attempts": MAX_CHALLENGE_ATTEMPTS,
        "fixed": bool(existing.get("fixed")),
        "last_result": existing.get("last_result"),
    }


@router.post("/submissions/{submission_id}/bug-hunt/start")
def start_bug_hunt(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Genere (ou recharge) une session Bug Hunt INDEPENDANTE du Defi officiel."""
    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = _load_submission_locked(db, submission_id)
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
            started_dt = _parse_iso_dt(existing.get("started_at"))
            if started_dt is None:
                started_dt = datetime.now(timezone.utc)
                existing["started_at"] = started_dt.isoformat()
                state["bug_hunt"] = existing
                save_examiner_state(sub, state)
                db.commit()
            remaining = _compute_challenge_remaining_seconds(started_dt)
            return {
                "submission_id": sub.id,
                "target_file": existing["target_file"],
                "prompt": existing["prompt_fr"],
                "buggy_code": existing["buggy_code"],
                "broken_symptoms": existing.get("broken_symptoms", []),
                "time_limit_seconds": CHALLENGE_TIME_LIMIT_SECONDS,
                "remaining_seconds": remaining,
                "expired": remaining <= 0,
                "attempts_used": int(existing.get("attempts_used") or 0),
                "max_attempts": MAX_CHALLENGE_ATTEMPTS,
            }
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

        started_dt = datetime.now(timezone.utc)
        hunt_data["started_at"] = started_dt.isoformat()
        hunt_data["attempts_used"] = 0
        hunt_data["fixed"] = False
        fresh_state = load_examiner_state(sub)
        fresh_state["bug_hunt"] = hunt_data
        save_examiner_state(sub, fresh_state)
        record_exam_event(
            db,
            sub.id,
            "bughunt_started",
            source="bughunt",
            payload={
                "target_file": hunt_data["target_file"],
                "mutation_type": hunt_data.get("mutation_type"),
                "injected_line": hunt_data.get("injected_line"),
            },
        )
        record_agent_trace(sub, trace)
        db.commit()

        remaining = _compute_challenge_remaining_seconds(started_dt)
        return {
            "submission_id": sub.id,
            "target_file": hunt_data["target_file"],
            "prompt": hunt_data["prompt_fr"],
            "buggy_code": hunt_data["buggy_code"],
            "broken_symptoms": hunt_data.get("broken_symptoms", []),
            "time_limit_seconds": CHALLENGE_TIME_LIMIT_SECONDS,
            "remaining_seconds": remaining,
            "expired": remaining <= 0,
            "attempts_used": 0,
            "max_attempts": MAX_CHALLENGE_ATTEMPTS,
        }


@router.post("/submissions/{submission_id}/bug-hunt/submit")
def submit_bug_hunt(
    submission_id: str,
    payload: BugHuntSubmitRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Evalue la reparation Bug Hunt de maniere INDEPENDANTE du Defi officiel."""
    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = _load_submission_locked(db, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

        state = load_examiner_state(sub)
        hunt_data = state.get("bug_hunt")
        if not isinstance(hunt_data, dict) or not hunt_data.get("buggy_code"):
            raise HTTPException(
                status_code=409,
                detail="Démarrez d'abord le mode Injection de Bug avant de soumettre une réparation.",
            )

        started_dt = _parse_iso_dt(hunt_data.get("started_at"))
        remaining = _compute_challenge_remaining_seconds(started_dt)
        if remaining <= 0:
            raise HTTPException(
                status_code=409,
                detail="Le temps imparti pour le défi Bug Hunt est écoulé.",
            )

        attempts = int(hunt_data.get("attempts_used", 0))
        if attempts >= MAX_CHALLENGE_ATTEMPTS:
            raise HTTPException(
                status_code=409,
                detail=f"Nombre maximal de tentatives atteint ({MAX_CHALLENGE_ATTEMPTS}/{MAX_CHALLENGE_ATTEMPTS}).",
            )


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

        eval_status = eval_res.get("status", "ok")
        fresh_state = load_examiner_state(sub)
        fresh_hunt = fresh_state.get("bug_hunt") if isinstance(fresh_state.get("bug_hunt"), dict) else hunt_data
        if eval_status == "ok":
            fresh_hunt["attempts_used"] = attempts + 1
            fresh_hunt["fixed"] = bool(eval_res["fixed"])
            fresh_hunt["last_diff"] = eval_res["diff"]
            fresh_hunt["last_result"] = {
                "passed": eval_res["tests_passed"],
                "total": eval_res["tests_total"],
            }
            fresh_state["bug_hunt"] = fresh_hunt
            save_examiner_state(sub, fresh_state)

        record_exam_event(
            db,
            sub.id,
            "bughunt_submitted" if eval_status == "ok" else "technical_error",
            source="bughunt",
            error_kind=None if eval_status == "ok" else ("timeout" if eval_status == "timeout" else "infra"),
            payload={
                "status": eval_status,
                "fixed": bool(eval_res["fixed"]),
                "attempt": int(fresh_hunt.get("attempts_used", attempts)),
                "passed": eval_res["tests_passed"],
                "total": eval_res["tests_total"],
            },
        )
        record_agent_trace(sub, trace)
        db.commit()

        return {
            **eval_res,
            "attempts_used": int(fresh_hunt.get("attempts_used", attempts)),
            "max_attempts": MAX_CHALLENGE_ATTEMPTS,
        }
