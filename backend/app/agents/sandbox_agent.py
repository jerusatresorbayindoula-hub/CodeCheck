import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.languages.base import LanguageAdapter

# Limites de securite pour le snapshot multi-fichiers inspectable par l'enseignant
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
_SKIP_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock"}
_ALLOWED_EXTENSIONS = {
    ".py", ".txt", ".md", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini",
    ".js", ".ts", ".java", ".c", ".cpp", ".h", ".html", ".css",
}
_MAX_FILES = 25
_MAX_FILE_BYTES = 65_536


def capture_repo_files(repo_dir: Path) -> list[dict]:
    """Capture les fichiers texte du depot clone pour l'inspection manuelle du prof.

    Securite : ignore strictement tout lien symbolique et tout fichier resolu hors du depot
    (bloque les attaques du type `stats.py -> /.../backend/.env`).
    """
    captured: list[dict] = []
    if not repo_dir.exists() or not repo_dir.is_dir():
        return captured

    repo_root = repo_dir.resolve()
    for path in sorted(repo_dir.rglob("*")):
        if len(captured) >= _MAX_FILES:
            break
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.name.lower() in _SKIP_FILES:
            continue
        # Bloque les liens symboliques (fichier ou dossier parent)
        if path.is_symlink():
            continue
        if any(parent.is_symlink() for parent in path.parents if parent != repo_dir and repo_dir in parent.parents):
            continue
        if not path.is_file():
            continue
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(repo_root):
                continue
        except OSError:
            continue
        if path.suffix.lower() not in _ALLOWED_EXTENSIONS:
            continue
        try:
            raw = resolved.read_bytes()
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
        self,
        repo_url: str,
        target_file: str,
        public_test_cases: list[dict] | None = None,
        preloaded_files_json: str | None = None,
    ) -> tuple[Path, list[dict], str | None, str, AgentStepTrace]:
        import tempfile
        from app.sandbox.case_evaluator import resolve_target_file_in_repo
        from app.sandbox.docker_runner import materialize_workspace_files

        t0 = time.perf_counter()
        if repo_url.startswith("upload://") and preloaded_files_json:
            tmp_root = Path(tempfile.mkdtemp(prefix="codecheck_repo_"))
            repo_dir = tmp_root / "repo"
            repo_dir.mkdir(parents=True, exist_ok=True)
            materialize_workspace_files(repo_dir, files_snapshot_json=preloaded_files_json)
            files = capture_repo_files(repo_dir)
            source_label = "Dossier / ZIP importé"
        else:
            repo_dir = self.adapter.checkout_repo(repo_url)
            files = capture_repo_files(repo_dir)
            source_label = "Dépôt cloné"

        resolved_target = target_file
        if not target_file or target_file.strip().lower() == "auto":
            detected = resolve_target_file_in_repo(repo_dir, "auto", public_test_cases)
            resolved_target = detected or "auto"

        target_snapshot: str | None = None
        if resolved_target and resolved_target.lower() != "auto":
            try:
                target_snapshot = self.adapter.fetch_source_snapshot(repo_dir, resolved_target)
            except FileNotFoundError:
                # Si le fichier explicite n'etait pas a la racine, tente l'auto-detection multi-dossiers si des cas existent
                if public_test_cases:
                    detected = resolve_target_file_in_repo(repo_dir, "auto", public_test_cases)
                    if detected:
                        resolved_target = detected
                        try:
                            target_snapshot = self.adapter.fetch_source_snapshot(repo_dir, resolved_target)
                        except FileNotFoundError:
                            target_snapshot = None
                else:
                    target_snapshot = None

        duration_ms = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="checkout_and_capture",
            status="ok",
            duration_ms=duration_ms,
            summary=(
                f"{source_label} et {len(files)} fichier(s) capturé(s) pour inspection "
                f"(fichier principal : {resolved_target})."
            ),
            uses_llm=False,
        )
        return repo_dir, files, target_snapshot, resolved_target, trace

    def run_public_tests(
        self,
        repo_dir: Path,
        public_tests_dir: Path,
        target_file: str = "stats.py",
        public_test_cases: list[dict] | None = None,
    ) -> tuple[dict, AgentStepTrace]:
        from app.sandbox.case_evaluator import evaluate_cases_server_side

        t0 = time.perf_counter()
        use_server_cases = bool(
            public_test_cases and getattr(self.adapter, "supports_server_side_cases", False)
        )
        if use_server_cases:
            test_res = evaluate_cases_server_side(
                self.adapter, repo_dir, target_file, public_test_cases or []
            )
            mode_label = "comparaison serveur infalsifiable (run_probe)"
        else:
            test_res = self.adapter.run_tests(repo_dir, public_tests_dir)
            mode_label = "sandbox pytest"
        duration_ms = int((time.perf_counter() - t0) * 1000)

        ok = test_res.get("status") == "ok"
        passed = test_res.get("passed", 0)
        total = test_res.get("total", 0)
        summary = (
            f"Tests publics exécutés ({mode_label}) : {passed}/{total} réussis."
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
        import shutil

        self.adapter.cleanup_repo(repo_dir)
        # Nettoie aussi les dossiers temporaires upload:// meme si l'adaptateur (ex. mock) est un no-op
        if (
            repo_dir is not None
            and repo_dir.name == "repo"
            and repo_dir.parent.name.startswith("codecheck_repo_")
            and repo_dir.parent.exists()
        ):
            shutil.rmtree(repo_dir.parent, ignore_errors=True)
