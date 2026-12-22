import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from app.db.models import Submission


@dataclass
class AgentStepTrace:
    """Trace normalisee d'une action realisee par un agent specialise."""

    agent: str
    role: str
    action: str
    status: str  # "ok" | "warning" | "error"
    duration_ms: int
    summary: str
    uses_llm: bool = False
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


def record_agent_trace(submission: Submission, trace: AgentStepTrace) -> None:
    """Ajoute une entree au journal multi-agent persiste sur la soumission."""
    existing: list[dict] = []
    if submission.agent_trace_json:
        try:
            parsed = json.loads(submission.agent_trace_json)
            if isinstance(parsed, list):
                existing = parsed
        except json.JSONDecodeError:
            existing = []
    existing.append(asdict(trace))
    submission.agent_trace_json = json.dumps(existing, ensure_ascii=False)
