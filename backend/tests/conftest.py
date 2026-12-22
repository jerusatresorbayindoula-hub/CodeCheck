import os
import tempfile
from pathlib import Path

# Garantit que la suite pytest reste deterministe meme si un .env local active Docker ou Gemini
_tmp_db = Path(tempfile.gettempdir()) / "codecheck_test_suite.db"
if _tmp_db.exists():
    _tmp_db.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db}"
os.environ["TEACHER_PIN"] = "2026"
os.environ["LANGUAGE_ADAPTER"] = "mock"
os.environ["LLM_PROVIDER"] = "fallback"
