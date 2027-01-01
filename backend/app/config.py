import os
from pathlib import Path
from dotenv import load_dotenv

# Charge les variables depuis .env (jamais pousse sur GitHub)
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

ASSIGNMENTS_DIR = BASE_DIR / "assignments"
DEMO_REPOS_DIR = BASE_DIR / "demo_repos"

# Connexion MySQL (par defaut compatible avec Laragon en local)
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql+pymysql://root:@127.0.0.1:3306/codecheck",
)

# Code PIN de secours pour la validation enseignant (compatibilite tests/demo)
TEACHER_PIN = os.getenv("TEACHER_PIN", "2026")

# Choix des modules actifs : "mock" ou "docker" | "fallback" ou "gemini"
LANGUAGE_ADAPTER = os.getenv("LANGUAGE_ADAPTER", "mock")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "fallback")

# Configuration Sandbox Docker & Defi
SANDBOX_TIMEOUT_SECONDS = int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "30"))
QUESTION_TIME_LIMIT_SECONDS = int(os.getenv("QUESTION_TIME_LIMIT_SECONDS", "90"))
CHALLENGE_TIME_LIMIT_SECONDS = int(os.getenv("CHALLENGE_TIME_LIMIT_SECONDS", "60"))
MAX_CHALLENGE_ATTEMPTS = int(os.getenv("MAX_CHALLENGE_ATTEMPTS", "3"))
SANDBOX_DOCKER_IMAGE = os.getenv(
    "SANDBOX_DOCKER_IMAGE",
    os.getenv("DOCKER_IMAGE", "codecheck-runner:latest"),
)
DOCKER_IMAGE = SANDBOX_DOCKER_IMAGE

# Images Docker sandbox multi-langages (Spec #10 + PHP, Dart, Rust)
SANDBOX_DOCKER_IMAGE_NODE = os.getenv("SANDBOX_DOCKER_IMAGE_NODE", "codecheck-runner-node:latest")
SANDBOX_DOCKER_IMAGE_JAVA = os.getenv("SANDBOX_DOCKER_IMAGE_JAVA", "codecheck-runner-java:latest")
SANDBOX_DOCKER_IMAGE_PHP = os.getenv("SANDBOX_DOCKER_IMAGE_PHP", "codecheck-runner-php:latest")
SANDBOX_DOCKER_IMAGE_DART = os.getenv("SANDBOX_DOCKER_IMAGE_DART", "codecheck-runner-dart:latest")
SANDBOX_DOCKER_IMAGE_RUST = os.getenv("SANDBOX_DOCKER_IMAGE_RUST", "codecheck-runner-rust:latest")

# Configuration Gemini LLM (cle uniquement dans .env)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Routeur Multi-LLMs & Mode Hors-Ligne Ollama (#22)
CODECHECK_OFFLINE_MODE = os.getenv("CODECHECK_OFFLINE_MODE", "false").lower() in {"1", "true", "yes"}
CODECHECK_LLM_MODE = (
    "offline" if CODECHECK_OFFLINE_MODE else os.getenv("CODECHECK_LLM_MODE", "auto").strip().lower()
)
CODECHECK_DEFAULT_PROVIDER = os.getenv("CODECHECK_DEFAULT_PROVIDER", "gemini").strip().lower()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")

# Configuration Auth JWT & GitHub OAuth (etudiants via GitHub, profs via Email/Mot de passe)
JWT_SECRET = os.getenv("JWT_SECRET", "codecheck-dev-secret-change-me-2026")
JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "24"))
TEACHER_INVITE_CODE = os.getenv("TEACHER_INVITE_CODE", "ISI-TEACHER-2026")
DEMO_TEACHER_PASSWORD = os.getenv("DEMO_TEACHER_PASSWORD", "CodeCheck2026!")
GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "")
GITHUB_REDIRECT_URI = os.getenv(
    "GITHUB_REDIRECT_URI",
    "http://localhost:8000/api/auth/github/callback",
)
ALLOW_DEMO_AUTH = os.getenv("ALLOW_DEMO_AUTH", "false").lower() in {"1", "true", "yes"}

FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")


def is_host_probe_allowed() -> bool:
    """Autorise l'execution de probe.py sur l'hote UNIQUEMENT sous pytest ou opt-in explicite.

    En production/demo hors Docker (`LANGUAGE_ADAPTER=mock`), empeche l'execution arbitraire
    de code etudiant sur le serveur hote.
    """
    if os.getenv("PYTEST_CURRENT_TEST"):
        return True
    return os.getenv("ALLOW_HOST_PROBE", "false").strip().lower() in {"1", "true", "yes", "on"}
