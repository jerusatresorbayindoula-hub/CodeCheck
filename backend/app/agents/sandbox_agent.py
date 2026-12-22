import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.languages.base import LanguageAdapter

# Limites de securite pour le snapshot multi-fichiers inspectable par l'enseignant
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
_ALLOWED_EXTENSIONS = {
    ".py", ".txt", ".md", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini",
    ".js", ".ts", ".java", ".c", ".cpp", ".h", ".html", ".css",
}
_MAX_FILES = 25
_MAX_FILE_BYTES = 65_536


def capture_repo_files(repo_dir: Path) -> list[dict]:
    """Capture les fichiers texte du depot clone pour l'inspection manuelle du prof.

    Execute juste apres le clone (avant les tests) afin que meme un code qui plante
    ou boucle a l'infini reste 100% consultable par l'enseignant.
    """
    captured: list[dict] = []
    if not repo_dir.exists() or not repo_dir.is_dir():
        return captured

    for path in sorted(repo_dir.rglob("*")):
        if len(captured) >= _MAX_FILES:
            break
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() not in _ALLOWED_EXTENSIONS:
            continue
        try:
            raw = path.read_bytes()
            if len(raw) > _MAX_FILE_BYTES:
                content = raw[:_MAX_FILE_BYTES].decode("utf-8", errors="replace") + "\n# ... (tronqué)"
            else:
                content = raw.decode("utf-8", errors="replace")
            rel = path.relative_to(repo_dir).as_posix()
            captured.append(
                {
                    "path": rel,
                    "content": content,
                    "lines": len(content.splitlines()),
                }
            )
        except OSError:
            continue
    return captured


class SandboxTestAgent:
    """Agent Executeur (zero LLM) : seul autorise a cloner le depot et lancer Docker (--network none)."""

    name = "SandboxTestAgent"
    role = "Clonage, capture du code source et exécution des tests en sandbox isolée"
    uses_llm = False

    def __init__(self, adapter: LanguageAdapter):
        self.adapter = adapter

    def checkout_and_capture(
        self, repo_url: str, target_file: str
    ) -> tuple[Path, list[dict], str | None, AgentStepTrace]:
        t0 = time.perf_counter()
        repo_dir = self.adapter.checkout_repo(repo_url)
        files = capture_repo_files(repo_dir)

        target_snapshot: str | None = None
        try:
            target_snapshot = self.adapter.fetch_source_snapshot(repo_dir, target_file)
        except FileNotFoundError:
            target_snapshot = None

        duration_ms = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="checkout_and_capture",
            status="ok",
            duration_ms=duration_ms,
            summary=f"Dépôt cloné et {len(files)} fichier(s) capturé(s) pour inspection.",
            uses_llm=False,
        )
        return repo_dir, files, target_snapshot, trace

    def run_public_tests(
        self, repo_dir: Path, public_tests_dir: Path
    ) -> tuple[dict, AgentStepTrace]:
        t0 = time.perf_counter()
        test_res = self.adapter.run_tests(repo_dir, public_tests_dir)
        duration_ms = int((time.perf_counter() - t0) * 1000)

        ok = test_res.get("status") == "ok"
        passed = test_res.get("passed", 0)
        total = test_res.get("total", 0)
        summary = (
            f"Tests publics exécutés : {passed}/{total} réussis."
            if ok
            else f"Échec d'exécution sandbox : {test_res.get('error') or test_res.get('status')}"
        )
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="run_public_tests",
            status="ok" if ok else "error",
            duration_ms=duration_ms,
            summary=summary,
            uses_llm=False,
        )
        return test_res, trace

    def cleanup(self, repo_dir: Path | None) -> None:
        self.adapter.cleanup_repo(repo_dir)
