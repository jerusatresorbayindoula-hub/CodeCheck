import os
import tempfile
import uuid
from pathlib import Path

# Garantit que la suite pytest reste deterministe meme si un .env local active Docker ou Gemini
_tmp_db = Path(tempfile.gettempdir()) / "codecheck_test_suite.db"
if _tmp_db.exists():
    _tmp_db.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db}"
os.environ["TEACHER_PIN"] = "2026"
os.environ["LANGUAGE_ADAPTER"] = "mock"
os.environ["LLM_PROVIDER"] = "fallback"

from app.auth.rate_limit import limiter

limiter.enabled = False


def make_student_headers(full_name: str = "Etudiant Test") -> dict[str, str]:
    """Cree un etudiant en base de test et renvoie son en-tete JWT Bearer."""
    from app.auth.security import create_access_token
    from app.db.database import SessionLocal
    from app.db.models import User

    uid = str(uuid.uuid4())
    login = f"gh-{uid[:8]}"
    with SessionLocal() as db:
        db.add(
            User(
                id=uid,
                role="student",
                full_name=full_name,
                github_id=f"id-{uid[:10]}",
                github_login=login,
            )
        )
        db.commit()
    token = create_access_token(uid, "student", {"github_login": login})
    return {"Authorization": f"Bearer {token}"}
