"""Routes Backend pour l'Application Desktop 'Salle d'Examen & Cockpit Prof' (PDF #2 & #20).

Fournit :
- POST /api/desktop/submissions/{id}/exam-events : enregistre la telemetrie comportementale objective
  (perte de focus, Alt+Tab, sortie plein ecran, copier-coller > 80 car.) sans jamais accuser automatiquement.
- GET  /api/desktop/submissions/{id}/exam-events : lecture reservee a l'enseignant proprietaire.
- GET  /api/desktop/cockpit/status               : diagnostic local Cockpit Prof (Docker + 6 images sandbox,
  Ollama / mode hors-ligne, statistiques de classe et raccourcis exports).
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.examiner_agent import load_examiner_state, save_examiner_state
from app.api.routes import _get_submission_lock, _require_submission_access
from app.auth.security import require_teacher, require_user
from app.db.database import get_db
from app.db.models import Assignment, Report, Submission, User
from app.languages.registry import SUPPORTED_LANGUAGES
from app.llm.router import get_shared_router
from app.reports.builder import is_evaluation_complete

router = APIRouter(prefix="/api/desktop", tags=["Desktop Salle d'Examen & Cockpit Prof"])

MAX_STORED_EVENTS = 100
_FOCUS_DURATION_EVENT_TYPES = frozenset(
    {"window_blur", "visibility_hidden", "alt_tab", "focus_restored", "fullscreen_exit"}
)

ExamEventType = Literal[
    "window_blur",
    "alt_tab",
    "fullscreen_exit",
    "visibility_hidden",
    "large_paste",
    "focus_restored",
    "exam_started",
    "exam_ended",
]


class ExamEventItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_type: ExamEventType
    source: Literal["desktop_pywebview", "web_browser"] = "desktop_pywebview"
    phase: Literal["questions", "challenge", "general"] = "challenge"
    duration_ms: int = Field(default=0, ge=0, le=3_600_000)
    pasted_chars: int = Field(default=0, ge=0, le=200_000)
    detail: str = Field(default="", max_length=200)


class ExamEventsBatchIn(BaseModel):
    events: list[ExamEventItem] = Field(min_length=1, max_length=50)


def _summarize_telemetry(tel: dict[str, Any]) -> str:
    blurs = int(tel.get("blur_count", 0))
    alt_tabs = int(tel.get("alt_tab_count", 0))
    fs_exits = int(tel.get("fullscreen_exit_count", 0))
    pastes = int(tel.get("large_paste_count", 0))
    unfocused_sec = round(int(tel.get("total_unfocused_ms", 0)) / 1000.0, 1)
    mode_label = "Salle d'Examen Desktop" if tel.get("desktop_exam_mode") else "Navigateur Web"

    if blurs == 0 and alt_tabs == 0 and fs_exits == 0 and pastes == 0:
        return (
            f"Télémétrie neutre ({mode_label}) : aucune perte de focus, sortie plein écran ni collage massif observé."
        )
    return (
        f"Signaux contextuels neutres ({mode_label}, pour échange oral uniquement) : "
        f"{blurs} perte(s) de focus, {alt_tabs} Alt+Tab, {fs_exits} sortie(s) plein écran, "
        f"{pastes} collage(s) > 80 car. (temps hors fenêtre : {unfocused_sec}s)."
    )


def _probe_local_docker_images() -> dict[str, Any]:
    """Verifie si le daemon Docker local repond et quelles images sandbox multi-langages sont disponibles."""
    expected_images = {lang_id: spec.get_docker_image() for lang_id, spec in SUPPORTED_LANGUAGES.items()}
    try:
        info_proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if info_proc.returncode != 0:
            return {
                "docker_available": False,
                "docker_version": None,
                "images": {k: {"image": v, "installed": False} for k, v in expected_images.items()},
                "error": (info_proc.stderr or "Daemon Docker inactif").strip()[:200],
            }
        version = info_proc.stdout.strip() or "unknown"
        img_proc = subprocess.run(
            ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        installed_set = {ln.strip() for ln in (img_proc.stdout or "").splitlines() if ln.strip()}
        return {
            "docker_available": True,
            "docker_version": version,
            "images": {
                k: {"image": v, "installed": v in installed_set}
                for k, v in expected_images.items()
            },
            "error": None,
        }
    except FileNotFoundError:
        return {
            "docker_available": False,
            "docker_version": None,
            "images": {k: {"image": v, "installed": False} for k, v in expected_images.items()},
            "error": "Docker CLI introuvable sur cette machine.",
        }
    except subprocess.TimeoutExpired:
        return {
            "docker_available": False,
            "docker_version": None,
            "images": {k: {"image": v, "installed": False} for k, v in expected_images.items()},
            "error": "Délai dépassé lors de la détection du daemon Docker.",
        }


@router.post("/submissions/{submission_id}/exam-events")
def record_exam_events(
    submission_id: str,
    payload: ExamEventsBatchIn,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Enregistre les evenements objectifs de la Salle d'Examen (blur, Alt+Tab, plein ecran, collage > 80 car.)."""
    with _get_submission_lock(submission_id):
        db.expire_all()
        sub = db.get(Submission, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        _require_submission_access(sub, current_user, db)

        # A46 : bloque toute ecriture de telemetrie une fois l'evaluation terminee
        if is_evaluation_complete(sub):
            raise HTTPException(
                status_code=409,
                detail="Évaluation déjà terminée : la télémétrie d'examen est verrouillée.",
            )

        state = load_examiner_state(sub)
        tel = state.get("exam_telemetry")
        if not isinstance(tel, dict):
            tel = {
                "desktop_exam_mode": False,
                "blur_count": 0,
                "alt_tab_count": 0,
                "fullscreen_exit_count": 0,
                "large_paste_count": 0,
                "total_pasted_chars": 0,
                "total_unfocused_ms": 0,
                "events": [],
                "summary_fr": "",
            }

        now_iso = datetime.now(timezone.utc).isoformat()
        events_list: list[dict[str, Any]] = list(tel.get("events") or [])
        for ev in payload.events:
            if ev.source == "desktop_pywebview":
                tel["desktop_exam_mode"] = True
            if ev.event_type in {"window_blur", "visibility_hidden"}:
                tel["blur_count"] = int(tel.get("blur_count", 0)) + 1
            elif ev.event_type == "alt_tab":
                tel["alt_tab_count"] = int(tel.get("alt_tab_count", 0)) + 1
                tel["blur_count"] = int(tel.get("blur_count", 0)) + 1
            elif ev.event_type == "fullscreen_exit":
                tel["fullscreen_exit_count"] = int(tel.get("fullscreen_exit_count", 0)) + 1
            elif ev.event_type == "large_paste":
                tel["large_paste_count"] = int(tel.get("large_paste_count", 0)) + 1
                tel["total_pasted_chars"] = int(tel.get("total_pasted_chars", 0)) + ev.pasted_chars

            # A46 : n'additionne duration_ms a total_unfocused_ms que sur les evenements de perte/retour focus
            if ev.duration_ms > 0 and ev.event_type in _FOCUS_DURATION_EVENT_TYPES:
                tel["total_unfocused_ms"] = int(tel.get("total_unfocused_ms", 0)) + ev.duration_ms

            if len(events_list) < MAX_STORED_EVENTS:
                events_list.append(
                    {
                        "event_type": ev.event_type,
                        "source": ev.source,
                        "phase": ev.phase,
                        "duration_ms": ev.duration_ms,
                        "pasted_chars": ev.pasted_chars,
                        "detail": ev.detail,
                        "timestamp": now_iso,
                    }
                )

        tel["events"] = events_list
        tel["summary_fr"] = _summarize_telemetry(tel)
        tel["updated_at"] = now_iso

        state["exam_telemetry"] = tel
        save_examiner_state(sub, state)

        # A46 : met a jour sur place une unique entree ExamProctoringTelemetryAgent au lieu d'empiler sans borne
        trace_entry = {
            "agent": "ExamProctoringTelemetryAgent",
            "role": "Télémétrie neutre Salle d'Examen Desktop / Web (focus, Alt+Tab, plein écran, collage — 0 LLM)",
            "action": "record_exam_events",
            "status": "ok",
            "duration_ms": 1,
            "summary": tel["summary_fr"],
            "uses_llm": False,
            "timestamp": now_iso,
        }
        try:
            existing_traces = json.loads(sub.agent_trace_json) if sub.agent_trace_json else []
            if not isinstance(existing_traces, list):
                existing_traces = []
        except json.JSONDecodeError:
            existing_traces = []
        updated_in_place = False
        for idx, item in enumerate(existing_traces):
            if isinstance(item, dict) and item.get("agent") == "ExamProctoringTelemetryAgent":
                existing_traces[idx] = trace_entry
                updated_in_place = True
                break
        if not updated_in_place:
            existing_traces.append(trace_entry)
        sub.agent_trace_json = json.dumps(existing_traces, ensure_ascii=False)

        db.commit()
        return {"recorded": len(payload.events), "status": "ok"}


@router.get("/submissions/{submission_id}/exam-events")
def get_exam_events_for_teacher(
    submission_id: str,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    """Retourne la telemetrie de Salle d'Examen (strictement reservee a l'enseignant proprietaire)."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, teacher, db)
    state = load_examiner_state(sub)
    tel = state.get("exam_telemetry") if isinstance(state, dict) else None
    return {
        "submission_id": sub.id,
        "student_name": sub.student_name,
        "exam_telemetry": tel
        or {
            "desktop_exam_mode": False,
            "blur_count": 0,
            "alt_tab_count": 0,
            "fullscreen_exit_count": 0,
            "large_paste_count": 0,
            "total_pasted_chars": 0,
            "total_unfocused_ms": 0,
            "events": [],
            "summary_fr": "Aucune télémétrie d'examen enregistrée pour cette soumission.",
        },
    }


@router.get("/cockpit/status")
def get_cockpit_local_status(
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    """Diagnostic complet pour le Mode Cockpit Prof Local (Docker, 6 images, Ollama, stats classe)."""
    docker_info = _probe_local_docker_images()
    llm_health = get_shared_router().get_health(probe_ollama=True)

    teacher_assignments = list(
        db.scalars(select(Assignment).where(Assignment.teacher_id == teacher.id))
    )
    assign_ids = [a.id for a in teacher_assignments]
    subs = (
        list(db.scalars(select(Submission).where(Submission.assignment_id.in_(assign_ids))))
        if assign_ids
        else []
    )
    sub_ids = [s.id for s in subs]
    reports = (
        list(db.scalars(select(Report).where(Report.submission_id.in_(sub_ids))))
        if sub_ids
        else []
    )
    flagged_count = sum(1 for r in reports if "tests_ok_but_low_understanding" in (r.flags_json or ""))

    return {
        "teacher_name": teacher.full_name,
        "docker": docker_info,
        "llm": llm_health,
        "class_summary": {
            "assignments_count": len(teacher_assignments),
            "submissions_count": len(subs),
            "ready_count": sum(1 for s in subs if s.status == "ready"),
            "flagged_count": flagged_count,
        },
        "exports": {
            "class_csv_endpoint": "/api/analytics/class/export.csv",
            "report_pdf_endpoint_template": "/api/submissions/{submission_id}/report/pdf",
        },
    }
