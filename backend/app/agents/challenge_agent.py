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
        hidden_test_cases: list[dict] | None = None,
        files_snapshot_json: str | None = None,
    ) -> tuple[dict, AgentStepTrace]:
        from app.sandbox.case_evaluator import evaluate_hidden_cases_server_side

        t0 = time.perf_counter()
        use_server_cases = bool(
            hidden_test_cases and getattr(self.adapter, "supports_server_side_cases", False)
        )
        if use_server_cases:
            res = evaluate_hidden_cases_server_side(
                adapter=self.adapter,
                modified_code=modified_code,
                target_file=target_file,
                hidden_cases=hidden_test_cases or [],
                files_snapshot_json=files_snapshot_json,
            )
            mode_label = "comparaison serveur infalsifiable"
        else:
            res = self.adapter.run_challenge_tests(
                modified_code=modified_code,
                target_file=target_file,
                hidden_tests_dir=hidden_tests_dir,
                files_snapshot_json=files_snapshot_json,
            )
            mode_label = "tests cachés sandbox"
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
            summary=f"Défi évalué ({mode_label}) : {passed}/{total} validés (logs masqués).",
            uses_llm=False,
        )
        return res, trace
