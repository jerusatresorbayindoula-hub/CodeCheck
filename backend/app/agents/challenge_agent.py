import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.languages.base import LanguageAdapter


class ChallengeEvaluatorAgent:
    """Agent Defi (zero LLM) : evalue le code modifie sur les tests caches sans fuite de logs."""

    name = "ChallengeEvaluatorAgent"
    role = "Évaluation isolée du défi de modification sur tests cachés"
    uses_llm = False

    def __init__(self, adapter: LanguageAdapter):
        self.adapter = adapter

    def evaluate(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
    ) -> tuple[dict, AgentStepTrace]:
        t0 = time.perf_counter()
        res = self.adapter.run_challenge_tests(
            modified_code=modified_code,
            target_file=target_file,
            hidden_tests_dir=hidden_tests_dir,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)

        passed = res.get("passed", 0)
        total = res.get("total", 0)
        all_ok = total > 0 and passed == total
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="evaluate_hidden_challenge",
            status="ok" if all_ok else "warning",
            duration_ms=duration_ms,
            summary=f"Défi évalué sur tests cachés : {passed}/{total} validés (logs masqués).",
            uses_llm=False,
        )
        return res, trace
