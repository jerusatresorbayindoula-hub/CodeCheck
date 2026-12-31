import logging
import os

from app import config
from app.agents.orchestrator_agent import (
    ALLOWED_TRANSITIONS,
    OrchestratorAgent,
    transition_status,
)
from app.db.database import SessionLocal
from app.db.models import Assignment, Submission
from app.languages.base import LanguageAdapter
from app.languages.docker_python import PythonDockerAdapter
from app.languages.mock_python import MockPythonAdapter
from app.llm.base import LLMClient
from app.llm.fallback import FallbackLLMClient
from app.llm.gemini import GeminiLLMClient
from app.llm.router import get_shared_router
from app.sandbox.docker_runner import DockerSandboxRunner

logger = logging.getLogger("codecheck.orchestrator")

__all__ = [
    "ALLOWED_TRANSITIONS",
    "transition_status",
    "get_language_adapter",
    "get_llm_client",
    "process_submission_pipeline",
]


def get_language_adapter(docker_image: str | None = None) -> LanguageAdapter:
    mode = os.getenv("LANGUAGE_ADAPTER", config.LANGUAGE_ADAPTER).strip().lower()
    if mode == "docker":
        image = docker_image or config.SANDBOX_DOCKER_IMAGE
        return PythonDockerAdapter(runner=DockerSandboxRunner(image=image))
    return MockPythonAdapter()


def get_llm_client() -> LLMClient:
    router = get_shared_router()
    # Respecte strictement le bouton Mode Hors-Ligne (LLMStatusBadge / /api/system/llm-mode)
    # meme lorsque LLM_PROVIDER=gemini est configure dans .env (0 appel cloud sortant).
    if router.mode == "offline":
        return router
    provider = os.getenv("LLM_PROVIDER", config.LLM_PROVIDER).strip().lower()
    if provider in {"router", "auto", "multi"}:
        return router
    if provider == "gemini":
        api_key = os.getenv("GEMINI_API_KEY", config.GEMINI_API_KEY)
        model = os.getenv("GEMINI_MODEL", config.GEMINI_MODEL)
        return GeminiLLMClient(api_key=api_key, model=model)
    return FallbackLLMClient()


# Pipeline execute en arriere-plan (BackgroundTasks) via le systeme multi-agent
def process_submission_pipeline(submission_id: str, session_factory=SessionLocal) -> None:
    target_image: str | None = None
    with session_factory() as db:
        sub = db.get(Submission, submission_id)
        if sub:
            assignment = db.get(Assignment, sub.assignment_id)
            if assignment and assignment.image_status == "ready" and assignment.docker_image:
                target_image = assignment.docker_image

    adapter = get_language_adapter(docker_image=target_image)
    llm = get_llm_client()
    orchestrator = OrchestratorAgent(adapter=adapter, llm=llm)
    orchestrator.run_submission_pipeline(submission_id, session_factory=session_factory)
