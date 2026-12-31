from dataclasses import dataclass, field
from typing import Literal, Protocol

TaskType = Literal["default", "voice_oral", "code_analysis", "tutor", "offline_exam"]


@dataclass
class LLMResponse:
    """Reponse enrichie pour l'observabilite Multi-Agent (#21) et le Benchmark (#23)."""

    text: str
    provider: str  # "gemini" | "groq" | "deepseek" | "openai" | "claude" | "ollama" | "fallback"
    model: str
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_fcfa: float = 0.0
    failover_chain: list[str] = field(default_factory=list)


# Interface commune pour le LLM (Gemini, MultiLLMRouter ou Fallback sans cle API)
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
