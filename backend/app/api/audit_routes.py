"""Routes API du Mode Audit de Projet Autonome (/api/audit/*).

Permet a un etudiant d'uploader un dossier / .zip (ou projet demo) + son cahier des charges,
d'executer les tests en 3 etats + audit securite deterministe (0 LLM), et de « Prouver un correctif »
sur une copie isolee avec diff avant/apres.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.audit_correlation_agent import AuditCorrelationAgent
from app.agents.spec_audit_agent import SpecAuditAgent, get_demo_audit_project
from app.auth.security import require_user
from app.db.database import get_db
from app.db.models import ProjectAudit, Submission, User
from app.orchestrator import get_language_adapter, get_llm_client
from app.reports.builder import is_evaluation_complete
from app.sandbox.upload_handler import (
    UploadSecurityError,
    collect_safe_uploaded_files,
    extract_specs_text,
)

router = APIRouter(prefix="/api/audit", tags=["Audit Projet"])
MAX_SPECS_TEXT_BYTES = 200_000


def _require_no_active_tp_submission(db: Session, current_user: User) -> None:
    """Anti-triche A04 : bloque le Mode Audit & Prouver un correctif tant qu'un TP de l'etudiant est actif."""
    if current_user.role != "student":
        return
    active_subs = db.scalars(
        select(Submission).where(
            Submission.student_id == current_user.id,
            Submission.status.in_(["queued", "testing", "analyzing", "ready"]),
        )
    ).all()
    for sub in active_subs:
        if not is_evaluation_complete(sub):
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Verrou anti-triche : le Mode Audit est temporairement verrouillé car vous avez "
                    f"une évaluation TP active en cours ({sub.assignment_id}). Terminez vos questions et le défi d'abord."
                ),
            )


class ProveFixRequest(BaseModel):
    target_file: str = Field(..., min_length=1, max_length=200)
    proposed_code: str = Field(..., min_length=1, max_length=200_000)


def _serialize_audit(audit: ProjectAudit) -> dict:
    try:
        result = json.loads(audit.result_json or "{}")
    except json.JSONDecodeError:
        result = {}
    try:
        files = json.loads(audit.files_snapshot_json or "[]")
    except json.JSONDecodeError:
        files = []
    try:
        traces = json.loads(audit.agent_trace_json or "[]")
    except json.JSONDecodeError:
        traces = []

    return {
        "audit_id": audit.id,
        "project_name": audit.project_name,
        "source_type": audit.source_type,
        "specs_text": audit.specs_text,
        "overall_score": audit.overall_score,
        "files": files,
        "agent_traces": traces,
        "created_at": audit.created_at.isoformat() if audit.created_at else None,
        **result,
    }


@router.get("/demo-project")
def get_demo_project():
    """Retourne un projet de demonstration complet (code avec bugs + failles + cahier des charges)."""
    return get_demo_audit_project()


@router.post("/run")
async def run_project_audit(
    project_name: str = Form(default="Mon projet"),
    specs_text: str = Form(default=""),
    use_demo: bool = Form(default=False),
    relative_paths: list[str] = Form(default=[]),
    files: list[UploadFile] = File(default=[]),
    specs_file: UploadFile | None = File(default=None),
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Execute un audit complet : cahier des charges (3 etats) + securite statique + empreinte."""
    _require_no_active_tp_submission(db, current_user)
    if len((specs_text or "").encode("utf-8")) > MAX_SPECS_TEXT_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Le texte du cahier des charges dépasse la limite autorisée (200 Ko).",
        )
    if len((project_name or "").encode("utf-8")) > 500:
        raise HTTPException(status_code=400, detail="Le nom du projet est trop long.")

    source_type = "demo" if use_demo else "upload"

    if use_demo:
        demo = get_demo_audit_project()
        captured_files = demo["files"]
        effective_specs = specs_text.strip() or demo["specs_text"]
        effective_name = project_name.strip() if project_name.strip() != "Mon projet" else demo["project_name"]
    else:
        if not files:
            raise HTTPException(
                status_code=400,
                detail="Veuillez importer un dossier ou une archive .zip (ou activer le projet de démonstration).",
            )
        from app.sandbox.upload_handler import MAX_UPLOAD_TOTAL_BYTES, read_upload_bounded

        raw_items: list[tuple[str, bytes]] = []
        remaining_budget = MAX_UPLOAD_TOTAL_BYTES
        for idx, up in enumerate(files):
            rel_override = (
                relative_paths[idx].strip()
                if idx < len(relative_paths) and relative_paths[idx].strip()
                else (up.filename or f"file_{idx}.py")
            )
            try:
                content_bytes = await read_upload_bounded(up, max_bytes=remaining_budget)
            except UploadSecurityError as exc:
                raise HTTPException(status_code=413, detail=str(exc)) from exc
            remaining_budget -= len(content_bytes)
            raw_items.append((rel_override, content_bytes))

        try:
            captured_files = collect_safe_uploaded_files(raw_items)
        except UploadSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        effective_specs = specs_text.strip()
        if specs_file is not None and specs_file.filename:
            try:
                specs_bytes = await read_upload_bounded(specs_file, max_bytes=2 * 1024 * 1024)
            except UploadSecurityError as exc:
                raise HTTPException(status_code=413, detail=str(exc)) from exc
            try:
                extracted = extract_specs_text(specs_file.filename, specs_bytes)
                if extracted:
                    effective_specs = f"{effective_specs}\n\n{extracted}".strip() if effective_specs else extracted
            except UploadSecurityError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        effective_name = project_name.strip() or "Projet importé"

    if not effective_specs:
        raise HTTPException(
            status_code=400,
            detail="Veuillez fournir un cahier des charges (texte collé ou fichier .md/.txt/.pdf).",
        )

    adapter = get_language_adapter()
    llm = get_llm_client()
    spec_agent = SpecAuditAgent(adapter, llm)

    result, traces = await asyncio.to_thread(
        spec_agent.audit_project,
        files=captured_files,
        specs_text=effective_specs,
    )

    audit_id = str(uuid.uuid4())
    audit = ProjectAudit(
        id=audit_id,
        user_id=current_user.id,
        project_name=effective_name[:160],
        source_type=source_type,
        specs_text=effective_specs,
        files_snapshot_json=json.dumps(captured_files, ensure_ascii=False),
        result_json=json.dumps(result, ensure_ascii=False),
        agent_trace_json=json.dumps([asdict(t) for t in traces], ensure_ascii=False),
        overall_score=float(result.get("overall_score", 0.0)),
    )
    db.add(audit)
    db.flush()

    # Enregistre l'empreinte AST/exigences pour correlation anti-triche a posteriori
    AuditCorrelationAgent().record_audit_fingerprint(
        db,
        audit_id=audit_id,
        user_id=current_user.id,
        files=captured_files,
        specs_text=effective_specs,
    )
    db.commit()
    db.refresh(audit)

    return _serialize_audit(audit)


@router.get("/mine")
def list_my_audits(
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(ProjectAudit)
        .where(ProjectAudit.user_id == current_user.id)
        .order_by(ProjectAudit.created_at.desc())
        .limit(30)
    )
    audits = list(db.scalars(stmt).all())
    out = []
    for a in audits:
        try:
            res = json.loads(a.result_json or "{}")
        except json.JSONDecodeError:
            res = {}
        out.append(
            {
                "audit_id": a.id,
                "project_name": a.project_name,
                "source_type": a.source_type,
                "overall_score": a.overall_score,
                "coverage_counts": res.get("coverage_counts", {}),
                "security_total": (res.get("security") or {}).get("total", 0),
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
        )
    return out


@router.get("/{audit_id}")
def get_project_audit(
    audit_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    audit = db.get(ProjectAudit, audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Audit introuvable.")
    if audit.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Accès refusé à cet audit.")
    return _serialize_audit(audit)


@router.post("/{audit_id}/prove-fix")
def prove_audit_fix(
    audit_id: str,
    payload: ProveFixRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Teste une correction sur une copie isolee dans la sandbox (avant/apres + diff) sans alterer l'audit."""
    _require_no_active_tp_submission(db, current_user)
    audit = db.get(ProjectAudit, audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Audit introuvable.")
    if audit.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Accès refusé à cet audit.")

    try:
        original_files = json.loads(audit.files_snapshot_json or "[]")
    except json.JSONDecodeError:
        original_files = []

    spec_agent = SpecAuditAgent(get_language_adapter(), get_llm_client())
    try:
        proof = spec_agent.prove_fix(
            original_files=original_files,
            specs_text=audit.specs_text or "",
            target_file=payload.target_file,
            proposed_code=payload.proposed_code,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # B39 : enregistre egalement l'empreinte AST du code corrige dans audit_fingerprints
    # pour maintenir la correlation anti-triche sur les correctifs prouves en Mode Audit.
    patched_files: list[dict] = []
    replaced = False
    norm_target = str(proof.get("target_file") or payload.target_file).replace("\\", "/").lstrip("./")
    for entry in original_files:
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        epath = str(entry["path"]).replace("\\", "/").lstrip("./")
        if epath == norm_target:
            patched_files.append({"path": epath, "content": payload.proposed_code})
            replaced = True
        else:
            patched_files.append({"path": epath, "content": str(entry.get("content", ""))})
    if not replaced:
        patched_files.append({"path": norm_target, "content": payload.proposed_code})

    AuditCorrelationAgent().record_audit_fingerprint(
        db,
        audit_id=audit.id,
        user_id=current_user.id,
        files=patched_files,
        specs_text=audit.specs_text or "",
    )
    db.commit()
    return proof
