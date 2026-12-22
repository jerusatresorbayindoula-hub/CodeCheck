import os
from pathlib import Path
from dotenv import load_dotenv

# Charge les variables depuis le fichier .env (jamais pousse sur GitHub)
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
ASSIGNMENTS_DIR = BASE_DIR / "assignments"
DEMO_REPOS_DIR = BASE_DIR / "demo_repos"

# Connexion MySQL (par defaut compatible avec Laragon en local)
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql+pymysql://root:@127.0.0.1:3306/codecheck",
)

# Code PIN simple pour proteger la validation cote enseignant
TEACHER_PIN = os.getenv("TEACHER_PIN", "2026")

# Choix des modules actifs (on passe sur docker et gemini dans les prochaines branches)
LANGUAGE_ADAPTER = os.getenv("LANGUAGE_ADAPTER", "mock")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "fallback")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

SANDBOX_TIMEOUT_SECONDS = int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "15"))
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
