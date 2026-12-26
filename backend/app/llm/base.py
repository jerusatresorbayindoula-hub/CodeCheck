from typing import Protocol


# Interface commune pour le LLM (Gemini ou Fallback sans cle API)
class LLMClient(Protocol):
    is_remote_llm: bool

    def chat(
        self,
        message: str,
        history: list[dict],
        language: str = "fr",
        tp_context: dict | None = None,
    ) -> str: ...

    def format_question(
        self, code_snippet: str, raw_prompt: str, computed_answer: str
    ) -> dict: ...

    def generate_explanation(self, report_facts: dict) -> str: ...

    def decide_examiner_step(
        self,
        code: str,
        functions: list[dict],
        journal: list[dict],
        proofs: dict[str, dict],
        min_questions: int = 3,
        seed_key: str = "",
    ) -> dict: ...
