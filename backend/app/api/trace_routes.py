"""Endpoints SSE & Snapshot JSON pour le Graphe Multi-Agent en Temps Reel (Spec 04 #21)."""

from __future__ import annotations

import asyncio
import json
import time
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agents.trace_emitter import (
    TRACE_BUS,
    build_audit_trace_snapshot,
    build_submission_trace_snapshot,
    redact_trace_event,
)
from app.api.routes import _require_submission_access
from app.auth.security import require_user
from app.db.database import SessionLocal, get_db
from app.db.models import ProjectAudit, Submission, User

router = APIRouter(prefix="/api", tags=["Observabilité Multi-Agent"])


@router.get("/submissions/{submission_id}/trace")
def get_submission_trace(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Snapshot JSON complet des noeuds multi-agent (polling fallback + mode Replay)."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)
    return build_submission_trace_snapshot(sub, include_sensitive=(current_user.role == "teacher"))


@router.get("/submissions/{submission_id}/stream")
async def stream_submission_trace(
    submission_id: str,
    request: Request,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Flux SSE temps reel rejouant d'abord les evenements persistes puis streamant la suite."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)

    include_sensitive = current_user.role == "teacher"
    initial_snapshot = build_submission_trace_snapshot(sub, include_sensitive=include_sensitive)
    # A13 : libere immediatement la connexion du pool SQLAlchemy avant de maintenir le flux SSE ouvert
    db.close()

    def _poll_snapshot() -> dict | None:
        with SessionLocal() as poll_db:
            fresh = poll_db.get(Submission, submission_id)
            if not fresh:
                return None
            return build_submission_trace_snapshot(fresh, include_sensitive=include_sensitive)

    async def event_generator() -> AsyncGenerator[str, None]:
        # 1. Replay immediat de l'etat deja persiste en DB (0 evenement perdu apres refresh)
        yield f"event: snapshot\ndata: {json.dumps(initial_snapshot, ensure_ascii=False)}\n\n"
        if initial_snapshot["status"] in {"ready", "failed"}:
            yield f"event: complete\ndata: {json.dumps({'status': initial_snapshot['status']})}\n\n"
            return

        queue = TRACE_BUS.subscribe(submission_id)
        deadline = time.monotonic() + 60.0
        try:
            while time.monotonic() < deadline:
                if await request.is_disconnected():
                    break
                remaining = max(0.05, min(1.0, deadline - time.monotonic()))
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=remaining)
                    safe_evt = redact_trace_event(evt, include_sensitive=include_sensitive)
                    if safe_evt is not None:
                        yield f"event: step\ndata: {json.dumps(safe_evt, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    pass

                if await request.is_disconnected():
                    break
                snap = await asyncio.to_thread(_poll_snapshot)
                if snap is None:
                    break
                yield f"event: snapshot\ndata: {json.dumps(snap, ensure_ascii=False)}\n\n"
                if snap["status"] in {"ready", "failed"}:
                    yield f"event: complete\ndata: {json.dumps({'status': snap['status']})}\n\n"
                    return
        finally:
            TRACE_BUS.unsubscribe(submission_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/audit/{audit_id}/trace")
def get_audit_trace(
    audit_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    audit = db.get(ProjectAudit, audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Audit introuvable.")
    if audit.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Accès refusé à cet audit.")
    return build_audit_trace_snapshot(audit)


@router.get("/audit/{audit_id}/stream")
async def stream_audit_trace(
    audit_id: str,
    request: Request,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    audit = db.get(ProjectAudit, audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Audit introuvable.")
    if audit.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Accès refusé à cet audit.")

    snap = build_audit_trace_snapshot(audit)
    # A13 : libere la connexion DB avant de streamer la reponse SSE
    db.close()

    async def gen() -> AsyncGenerator[str, None]:
        if await request.is_disconnected():
            return
        yield f"event: snapshot\ndata: {json.dumps(snap, ensure_ascii=False)}\n\n"
        yield f"event: complete\ndata: {json.dumps({'status': 'ready'})}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
