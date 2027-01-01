import ast
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.languages.base import LanguageAdapter

# A19 : liste blanche stricte des modules stdlib/test autorises dans une suite pytest validee
_ALLOWED_STDLIB_TEST_IMPORTS = frozenset(
    {
        "pytest",
        "unittest",
        "math",
        "cmath",
        "decimal",
        "fractions",
        "statistics",
        "random",
        "string",
        "re",
        "json",
        "datetime",
        "collections",
        "itertools",
        "functools",
        "bisect",
        "heapq",
        "array",
        "enum",
        "dataclasses",
        "typing",
        "copy",
        "numbers",
        "unicodedata",
        "csv",
        "hashlib",
        "hmac",
        "base64",
        "uuid",
        "textwrap",
        "difflib",
        "pprint",
    }
)
_STDLIB_MODULE_NAMES = frozenset(getattr(sys, "stdlib_module_names", frozenset()))
_FORBIDDEN_PYTEST_IMPORTS = frozenset(
    {
        "os",
        "sys",
        "subprocess",
        "shutil",
        "socket",
        "http",
        "urllib",
        "urllib3",
        "requests",
        "httpx",
        "aiohttp",
        "paramiko",
        "ftplib",
        "smtplib",
        "telnetlib",
        "xmlrpc",
        "ssl",
        "selectors",
        "select",
        "ctypes",
        "_ctypes",
        "cffi",
        "importlib",
        "builtins",
        "io",
        "_io",
        "_posixsubprocess",
        "codecs",
        "operator",
        "zipfile",
        "tarfile",
        "gzip",
        "bz2",
        "lzma",
        "logging",
        "pdb",
        "bdb",
        "pathlib",
        "glob",
        "tempfile",
        "signal",
        "multiprocessing",
        "threading",
        "concurrent",
        "asyncio",
        "pty",
        "fcntl",
        "resource",
        "posix",
        "nt",
        "winreg",
        "msvcrt",
        "mmap",
        "pickle",
        "marshal",
        "shelve",
        "sqlite3",
        "webbrowser",
        "code",
        "codeop",
        "runpy",
        "pkgutil",
        "inspect",
        "gc",
        "traceback",
        "linecache",
        "site",
        "sysconfig",
        "platform",
        "getpass",
        "pwd",
        "grp",
    }
)
_FORBIDDEN_PYTEST_CALLS = frozenset(
    {
        "eval",
        "exec",
        "__import__",
        "compile",
        "open",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "breakpoint",
        "input",
        "__builtins__",
        "__loader__",
        "__spec__",
    }
)
_FORBIDDEN_PYTEST_DUNDER_ATTRS = frozenset(
    {
        "__subclasses__",
        "__builtins__",
        "__globals__",
        "__loader__",
        "__spec__",
        "__import__",
        "__class__",
        "__bases__",
        "__mro__",
        "__code__",
        "__closure__",
        "__dict__",
        "__init__",
        "__new__",
        "__reduce__",
        "__reduce_ex__",
        "__getattribute__",
        "__setattr__",
        "__delattr__",
        "gi_frame",
        "cr_frame",
        "ag_frame",
        "f_globals",
        "f_locals",
        "f_builtins",
        "f_back",
        "tb_frame",
        "func_globals",
    }
)
_FORBIDDEN_PYTEST_ATTR_CALLS = frozenset(
    {("os", "system"), ("os", "popen"), ("os", "remove"), ("os", "unlink"), ("shutil", "rmtree")}
)


def _is_forbidden_pytest_module(module_name: str) -> bool:
    root = module_name.split(".", 1)[0].strip()
    if not root:
        return True
    if root.startswith("_"):
        return True
    if root in _FORBIDDEN_PYTEST_IMPORTS:
        return True
    if root in _STDLIB_MODULE_NAMES and root not in _ALLOWED_STDLIB_TEST_IMPORTS:
        return True
    return False


def _validate_pytest_code_ast(code: str) -> tuple[bool, str | None]:
    """Validation statique AST stricte avant toute materialisation de tests pytest valides (B07/A19)."""
    if not isinstance(code, str) or not code.strip():
        return False, "Le code pytest validé est vide."
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        line = f" ligne {exc.lineno}" if exc.lineno else ""
        return False, f"Erreur de syntaxe pytest{line} : {exc.msg}"
    except (ValueError, TypeError, RecursionError) as exc:
        return False, f"Code pytest impossible à analyser : {exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if _is_forbidden_pytest_module(alias.name):
                    return False, f"Import interdit détecté : `{root}`."
                if alias.asname and alias.asname in _FORBIDDEN_PYTEST_CALLS:
                    return False, f"Alias d'import interdit : `{alias.asname}`."
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                return False, "Import relatif interdit dans une suite pytest validée."
            if node.module:
                root = node.module.split(".", 1)[0]
                if _is_forbidden_pytest_module(node.module):
                    return False, f"Import interdit détecté : `{root}`."
            for alias in node.names:
                if (
                    alias.name in _FORBIDDEN_PYTEST_CALLS
                    or alias.name in _FORBIDDEN_PYTEST_IMPORTS
                    or alias.name.startswith("_")
                ):
                    return False, f"Symbole importé interdit : `{alias.name}`."
                if alias.asname and alias.asname in _FORBIDDEN_PYTEST_CALLS:
                    return False, f"Alias d'import interdit : `{alias.asname}`."
        elif isinstance(node, ast.Attribute):
            if node.attr in _FORBIDDEN_PYTEST_DUNDER_ATTRS:
                return False, f"Accès attribut interdit détecté : `.{node.attr}`."
        elif isinstance(node, ast.Name):
            # A19 : bloque toute reference aux appels sensibles (ex. `f = open; f(...)`, `[__import__][0]`)
            if node.id in _FORBIDDEN_PYTEST_CALLS:
                return False, f"Référence interdite détectée : `{node.id}`."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_PYTEST_CALLS:
                return False, f"Appel interdit détecté : `{node.func.id}()`."
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and (node.func.value.id, node.func.attr) in _FORBIDDEN_PYTEST_ATTR_CALLS
            ):
                return False, f"Appel interdit détecté : `{node.func.value.id}.{node.func.attr}()`."

    has_test_fn = any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        for node in tree.body
    )
    if not has_test_fn:
        return False, "Aucune fonction `test_*` détectée au niveau module."
    return True, None

# Limites de securite pour le snapshot multi-fichiers inspectable par l'enseignant
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv", "target", ".dart_tool", "vendor"}
_SKIP_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "cargo.lock", "composer.lock", "pubspec.lock"}
_ALLOWED_EXTENSIONS = {
    ".py", ".txt", ".md", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini",
    ".js", ".mjs", ".cjs", ".ts", ".java", ".php", ".dart", ".rs",
    ".c", ".cpp", ".h", ".html", ".css",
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
        rel_parts = path.relative_to(repo_dir).parts
        if any(part in _SKIP_DIRS for part in rel_parts):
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
        repo_dir: Path | None = None
        try:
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

            adapter_lang = getattr(self.adapter, "language", "python")
            resolved_target = target_file
            if not target_file or target_file.strip().lower() == "auto":
                detected = resolve_target_file_in_repo(repo_dir, "auto", public_test_cases, language=adapter_lang)
                resolved_target = detected or "auto"

            target_snapshot: str | None = None
            if resolved_target and resolved_target.lower() != "auto":
                try:
                    target_snapshot = self.adapter.fetch_source_snapshot(repo_dir, resolved_target)
                except FileNotFoundError:
                    # Si le fichier explicite n'etait pas a la racine, tente l'auto-detection multi-dossiers si des cas existent
                    if public_test_cases:
                        detected = resolve_target_file_in_repo(repo_dir, "auto", public_test_cases, language=adapter_lang)
                        if detected:
                            resolved_target = detected
                            try:
                                target_snapshot = self.adapter.fetch_source_snapshot(repo_dir, resolved_target)
                            except FileNotFoundError:
                                target_snapshot = None
                    else:
                        target_snapshot = None
        except Exception:
            # B43 : nettoie toujours le repertoire temporaire si une etape post-checkout echoue
            if repo_dir is not None:
                self.cleanup(repo_dir)
            raise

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
        validated_tests_code: str | None = None,
        validated_tests_mapping: list[dict] | None = None,
        tests_validation_status: str = "none",
    ) -> tuple[dict, AgentStepTrace]:
        from app.sandbox.case_evaluator import evaluate_cases_server_side

        t0 = time.perf_counter()
        suite_status = (tests_validation_status or "none").strip().lower()
        adapter_lang = getattr(self.adapter, "language", "python")
        runner = getattr(self.adapter, "runner", None)
        # Regle stricte (A18) : pytest valide uniquement pour Python, jamais sur brouillon (`draft`).
        can_run_validated_pytest = bool(
            adapter_lang == "python"
            and suite_status == "validated"
            and isinstance(validated_tests_code, str)
            and validated_tests_code.strip()
            and runner is not None
            and callable(getattr(runner, "run_public_tests", None))
        )
        use_server_cases = bool(
            public_test_cases and getattr(self.adapter, "supports_server_side_cases", False)
        )

        if can_run_validated_pytest:
            valid_ast, ast_err = _validate_pytest_code_ast(validated_tests_code or "")
            if not valid_ast:
                test_res = {
                    "status": "error",
                    "passed": 0,
                    "failed": 0,
                    "total": 0,
                    "error": f"Suite pytest validée invalide : {ast_err or 'erreur de syntaxe'}",
                    "test_errors": [],
                    "case_results": [],
                }
                mode_label = "suite pytest validée (bloquée par contrôle AST)"
            else:
                req_map: dict[str, str] = {}
                for entry in validated_tests_mapping or ():
                    if not isinstance(entry, Mapping):
                        continue
                    t_name = str(entry.get("test_name") or "").strip()
                    r_id = str(entry.get("requirement_id") or "").strip()
                    if t_name and r_id:
                        req_map[t_name] = r_id

                tmp_tests_dir = Path(tempfile.mkdtemp(prefix="codecheck_valtests_"))
                try:
                    try:
                        os.chmod(tmp_tests_dir, 0o755)
                    except OSError:
                        pass
                    test_file = tmp_tests_dir / "test_generated.py"
                    test_file.write_text(validated_tests_code or "", encoding="utf-8")
                    try:
                        os.chmod(test_file, 0o644)
                    except OSError:
                        pass
                    test_res = runner.run_public_tests(
                        repo_dir,
                        tmp_tests_dir,
                        requirement_map=req_map,
                    )
                finally:
                    shutil.rmtree(tmp_tests_dir, ignore_errors=True)
                mode_label = "suite pytest validée en sandbox Docker"
        elif use_server_cases:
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
