import json
import time
from sqlalchemy.orm import Session

from app.agents.base import AgentStepTrace, record_agent_trace
from app.db.models import Report, Submission
from app.llm.base import LLMClient
from app.reports.builder import build_or_refresh_report


class DiagnosticScoringAgent:
    """Agent Synthese & Scoring : note deterministe 40/30/30 + flags neutres + explication Gemini."""

    name = "DiagnosticScoringAgent"
    role = "Calcul déterministe 40/30/30, détection d'écarts et rédaction du bilan pédagogique"
    uses_llm = True

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def build_report(self, db: Session, submission: Submission) -> Report:
        t0 = time.perf_counter()
        existed_before = submission.report is not None
        was_in_progress = bool(
            submission.report is not None
            and "evaluation_in_progress" in (submission.report.flags_json or "")
        )
        report = build_or_refresh_report(db, submission, self.llm)
        duration_ms = int((time.perf_counter() - t0) * 1000)

        flags = json.loads(report.flags_json or "[]")
        just_completed = was_in_progress and "evaluation_in_progress" not in flags
        # Trace lors de la creation initiale OU de la transition vers le rapport final (B48)
        if not existed_before or just_completed:
            flag_txt = f" | signaux : {', '.join(flags)}" if flags else " | aucun écart détecté"
            actually_used_llm = (
                "evaluation_in_progress" not in flags
                and bool(getattr(self.llm, "is_remote_llm", False))
            )
            trace = AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="compute_report_and_diagnosis",
                status="warning" if flags else "ok",
                duration_ms=duration_ms,
                summary=(
                    f"Score 40/30/30 calculé : {report.score_total}/100 "
                    f"(T:{report.score_tests}, Q:{report.score_questions}, D:{report.score_challenge})"
                    f"{flag_txt}."
                ),
                uses_llm=actually_used_llm,
            )
            record_agent_trace(submission, trace)
            db.commit()
        return report
