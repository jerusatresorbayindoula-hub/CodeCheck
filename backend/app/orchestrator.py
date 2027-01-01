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
from app.languages.docker_multilang import DOCKER_ADAPTER_BY_LANGUAGE, MockMultiLangAdapter
from app.languages.docker_python import PythonDockerAdapter
from app.languages.mock_python import MockPythonAdapter
from app.languages.registry import get_default_docker_image, normalize_language
from app.llm.base import LLMClient
from app.llm.fallback import FallbackLLMClient
from app.llm.gemini import GeminiLLMClient
from app.llm.router import get_shared_router
from app.sandbox.docker_runner import DockerSandboxRunner
from app.services.sandbox_quota import consume_sandbox_quota

logger = logging.getLogger("codecheck.orchestrator")

__all__ = [
    "ALLOWED_TRANSITIONS",
    "transition_status",
    "get_language_adapter",
    "get_llm_client",
    "process_submission_pipeline",
]


def get_language_adapter(
    docker_image: str | None = None,
    language: str = "python",
) -> LanguageAdapter:
    lang = normalize_language(language)
    mode = os.getenv("LANGUAGE_ADAPTER", config.LANGUAGE_ADAPTER).strip().lower()
    if mode == "docker":
        image = docker_image or get_default_docker_image(lang)
        if lang == "python":
            return PythonDockerAdapter(runner=DockerSandboxRunner(image=image))
        adapter_cls = DOCKER_ADAPTER_BY_LANGUAGE[lang]
        return adapter_cls(image=image)
    if lang == "python":
        return MockPythonAdapter()
    return MockMultiLangAdapter(language=lang)


def get_llm_client() -> LLMClient:
    router = get_shared_router()
    # Respecte strictement le basculement runtime (/api/system/llm-mode : offline, auto, single)
    # meme lorsque LLM_PROVIDER=gemini ou fallback est configure dans .env.
    if router.mode == "offline" or getattr(router, "mode_overridden_at_runtime", False):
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
    target_language = "python"
    with session_factory() as db:
        sub = db.get(Submission, submission_id)
        if sub:
            if sub.student_id and not consume_sandbox_quota(db, sub.student_id):
                sub.status = "failed"
                sub.error_message = "Quota sandbox quotidien atteint."
                db.commit()
                return
            assignment = db.get(Assignment, sub.assignment_id)
            if assignment:
                target_language = assignment.language or "python"
                if assignment.image_status == "ready" and assignment.docker_image:
                    target_image = assignment.docker_image

    adapter = get_language_adapter(docker_image=target_image, language=target_language)
    llm = get_llm_client()
    orchestrator = OrchestratorAgent(adapter=adapter, llm=llm)
    orchestrator.run_submission_pipeline(submission_id, session_factory=session_factory)
