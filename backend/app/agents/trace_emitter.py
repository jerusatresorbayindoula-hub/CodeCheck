"""Bus temps reel SSE & normalisation d'evenements multi-agent (TraceEmitter — Spec 04 #21).

Permet :
1. De convertir les traces persistees (`agent_trace_json`) en noeuds standardises pour le Graphe Multi-Agent Live.
2. De diffuser en temps reel chaque transition d'agent via `asyncio.Queue` (SSE `text/event-stream`),
   tout en garantissant 0 perte d'evenement lors d'un rafraichissement (replay depuis la base + flux live).
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from datetime import datetime, timezone
from typing import Any

from app.db.models import ProjectAudit, Submission

# Agents 100 % deterministes (0 LLM)
DETERMINISTIC_AGENTS = {
    "OrchestratorAgent",
    "SandboxTestAgent",
    "ChallengeEvaluatorAgent",
    "BugHuntAgent",
    "SecurityAuditAgent",
    "AuditCorrelationAgent",
    "GitProvenanceAgent",
    "PlagiarismASTAgent",
    "ExamProctoringTelemetryAgent",
    "VSCodeCompanionProofAgent",
}


class TraceEventBus:
    """Registre leger de subscribers SSE en memoire (thread-safe pour BackgroundTasks + async endpoints)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

    def subscribe(self, run_id: str) -> asyncio.Queue:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        with self._lock:
            self._subscribers.setdefault(run_id, []).append((loop, q))
        return q

    def unsubscribe(self, run_id: str, queue: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id, [])
            self._subscribers[run_id] = [(lp, q) for lp, q in subs if q is not queue]
            if not self._subscribers[run_id]:
                self._subscribers.pop(run_id, None)

    def publish(self, run_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._subscribers.get(run_id, []))

        def _put_drop_if_full(queue: asyncio.Queue, payload: dict[str, Any]) -> None:
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

        for loop, q in targets:
            try:
                loop.call_soon_threadsafe(_put_drop_if_full, q, event)
            except Exception:
                pass


TRACE_BUS = TraceEventBus()


def redact_trace_event(event: dict[str, Any], *, include_sensitive: bool) -> dict[str, Any] | None:
    """Masque les metadonnees internes sensibles (mutation AST, correlation Audit->TP, proctoring) cote etudiant."""
    if include_sensitive:
        return event
    redacted = dict(event)
    agent_name = str(redacted.get("agent_name") or redacted.get("agent") or "")
    if agent_name == "ExamProctoringTelemetryAgent":
        return None
    summary = str(redacted.get("proof_summary") or "")
    if agent_name == "BugHuntAgent":
        summary = re.sub(r"\s*\((?:mutation_[a-z_]+|suppression_garde)\)", "", summary)
        summary = re.sub(r"\s{2,}", " ", summary).strip()
        redacted["proof_summary"] = summary
    elif agent_name in {"DiagnosticScoringAgent", "AuditCorrelationAgent"}:
        if "audit_correlation_signal" in summary or "corrélation" in summary.lower() or "correlation" in summary.lower():
            summary = re.sub(r",?\s*audit_correlation_signal", "", summary)
            summary = re.sub(r"audit_correlation_signal,?\s*", "", summary)
            summary = re.sub(r"\[,\s*", "[", summary).replace("  ", " ").strip()
            if "corrélation" in summary.lower() or "correlation" in summary.lower():
                summary = "Synthèse diagnostique calculée."
            redacted["proof_summary"] = summary
    return redacted


def normalize_trace_event(raw: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """Convertit une entree AgentStepTrace en contrat standard Spec 04 (AgentTraceEvent)."""
    agent_name = str(raw.get("agent") or raw.get("agent_name") or f"Agent-{index + 1}")
    uses_llm = bool(raw.get("uses_llm", agent_name not in DETERMINISTIC_AGENTS))
    category = "llm" if uses_llm else "deterministic"

    raw_status = str(raw.get("status") or "ok").lower()
    if raw_status in {"ok", "done", "ready", "success"}:
        status = "done"
    elif raw_status in {"error", "failed"}:
        status = "failed"
    elif raw_status in {"warning", "warn"}:
        status = "warning"
    elif raw_status == "running":
        status = "running"
    else:
        status = "pending"

    if category == "deterministic":
        if "Sandbox" in agent_name:
            engine_badge = "0 LLM · Docker --network none"
        elif "Security" in agent_name:
            engine_badge = "0 LLM · AST & Règles Sécurité"
        elif "Correlation" in agent_name:
            engine_badge = "0 LLM · Empreinte AST"
        elif "BugHunt" in agent_name:
            engine_badge = "0 LLM · Mutation AST + Sandbox"
        else:
            engine_badge = "0 LLM · Déterministe"
    else:
        engine_badge = "Multi-LLM · Preuve Sandbox"

    action = str(raw.get("action") or f"step_{index + 1}")
    return {
        "step_id": f"{agent_name.lower()}_{action}_{index}",
        "agent_name": agent_name,
        "role": str(raw.get("role") or ""),
        "action": action,
        "category": category,
        "engine_badge": engine_badge,
        "status": status,
        "started_at": str(raw.get("timestamp") or datetime.now(timezone.utc).isoformat()),
        "duration_ms": int(raw.get("duration_ms") or 0),
        "proof_summary": str(raw.get("summary") or raw.get("proof_summary") or ""),
        "metadata": {
            "uses_llm": uses_llm,
            "container_isolated": "Sandbox" in agent_name or "Challenge" in agent_name or "BugHunt" in agent_name,
        },
    }


def build_submission_trace_snapshot(
    sub: Submission,
    *,
    include_sensitive: bool = True,
) -> dict[str, Any]:
    """Construit le graphe complet + KPIs (latence totale, part 0 LLM, cout estime) pour une soumission."""
    raw_items: list[dict] = []
    if sub.agent_trace_json:
        try:
            parsed = json.loads(sub.agent_trace_json)
            if isinstance(parsed, list):
                raw_items = [x for x in parsed if isinstance(x, dict)]
        except json.JSONDecodeError:
            raw_items = []

    events: list[dict[str, Any]] = [
        {
            "step_id": "orchestrator_init",
            "agent_name": "OrchestratorAgent",
            "role": "Pilotage du cycle de vie et transitions d'état",
            "action": "orchestrate_pipeline",
            "category": "deterministic",
            "engine_badge": "0 LLM · Déterministe",
            "status": "done" if sub.status in {"testing", "analyzing", "ready", "failed"} else "running",
            "started_at": sub.created_at.isoformat() if sub.created_at else datetime.now(timezone.utc).isoformat(),
            "duration_ms": 5,
            "proof_summary": f"Cycle piloté jusqu'à l'état `{sub.status}` ({sub.tests_passed}/{sub.tests_total} tests publics).",
            "metadata": {"uses_llm": False, "container_isolated": False},
        }
    ]

    for idx, item in enumerate(raw_items):
        norm = normalize_trace_event(item, idx)
        redacted = redact_trace_event(norm, include_sensitive=include_sensitive)
        if redacted is not None:
            events.append(redacted)

    # Ajoute les noeuds futurs en pending/running si le pipeline est encore en cours
    seen_actions = {e["action"] for e in events}
    if sub.status in {"queued", "testing"} and "run_public_tests" not in seen_actions:
        events.append(
            {
                "step_id": "sandbox_pending",
                "agent_name": "SandboxTestAgent",
                "role": "Clonage et exécution isolée des tests publics",
                "action": "run_public_tests",
                "category": "deterministic",
                "engine_badge": "0 LLM · Docker --network none",
                "status": "running" if sub.status == "testing" else "pending",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "duration_ms": 0,
                "proof_summary": "Exécution des tests en cours dans la sandbox isolée...",
                "metadata": {"uses_llm": False, "container_isolated": True},
            }
        )
    if sub.status in {"queued", "testing", "analyzing"} and "analyze_and_generate_qlc" not in seen_actions:
        events.append(
            {
                "step_id": "ast_questions_pending",
                "agent_name": "ASTQuestionAgent",
                "role": "Analyse AST et génération de questions prouvées",
                "action": "analyze_and_generate_qlc",
                "category": "llm",
                "engine_badge": "Multi-LLM · Preuve Sandbox",
                "status": "running" if sub.status == "analyzing" else "pending",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "duration_ms": 0,
                "proof_summary": "Analyse AST et préparation des questions ciblées...",
                "metadata": {"uses_llm": True, "container_isolated": False},
            }
        )

    total_ms = sum(int(e.get("duration_ms") or 0) for e in events)
    det_count = sum(1 for e in events if e.get("category") == "deterministic")
    llm_count = sum(1 for e in events if e.get("category") == "llm")
    est_cost_fcfa = round(llm_count * 0.6, 2)

    return {
        "run_id": sub.id,
        "mode": "tp_submission",
        "status": sub.status,
        "error": sub.error_message,
        "events": events,
        "summary": {
            "total_duration_ms": total_ms,
            "deterministic_steps": det_count,
            "llm_steps": llm_count,
            "total_steps": len(events),
            "estimated_cost_fcfa": est_cost_fcfa,
        },
    }


def build_audit_trace_snapshot(audit: ProjectAudit) -> dict[str, Any]:
    """Construit le graphe complet + KPIs pour un Audit de Projet Autonome."""
    raw_items: list[dict] = []
    if audit.agent_trace_json:
        try:
            parsed = json.loads(audit.agent_trace_json)
            if isinstance(parsed, list):
                raw_items = [x for x in parsed if isinstance(x, dict)]
        except json.JSONDecodeError:
            raw_items = []

    events = [
        {
            "step_id": "orchestrator_audit_init",
            "agent_name": "OrchestratorAgent",
            "role": "Orchestration du Mode Audit Autonome",
            "action": "orchestrate_audit",
            "category": "deterministic",
            "engine_badge": "0 LLM · Déterministe",
            "status": "done",
            "started_at": audit.created_at.isoformat() if audit.created_at else datetime.now(timezone.utc).isoformat(),
            "duration_ms": 4,
            "proof_summary": f"Audit lancé sur `{audit.project_name}` (score global {audit.overall_score}/100).",
            "metadata": {"uses_llm": False, "container_isolated": False},
        }
    ]
    for idx, item in enumerate(raw_items):
        events.append(normalize_trace_event(item, idx))

    total_ms = sum(int(e.get("duration_ms") or 0) for e in events)
    det_count = sum(1 for e in events if e.get("category") == "deterministic")
    llm_count = sum(1 for e in events if e.get("category") == "llm")

    return {
        "run_id": audit.id,
        "mode": "project_audit",
        "status": "ready",
        "error": None,
        "events": events,
        "summary": {
            "total_duration_ms": total_ms,
            "deterministic_steps": det_count,
            "llm_steps": llm_count,
            "total_steps": len(events),
            "estimated_cost_fcfa": round(llm_count * 0.6, 2),
        },
    }
