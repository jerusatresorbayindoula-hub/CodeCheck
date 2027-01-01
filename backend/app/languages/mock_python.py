from pathlib import Path

from app.config import DEMO_REPOS_DIR, is_host_probe_allowed
from app.sandbox.repo_fetcher import ALLOWED_LOCAL_DEMOS, RepoFetchError


# Mode simulation strict : autorise UNIQUEMENT les 3 depots locaux de demo
# (local://bon, local://copie_ia, local://casse). Toute autre URL est refusee
# pour eviter de renvoyer de faux resultats sur un depot GitHub reel ou inexistant.
class MockPythonAdapter:
    supports_server_side_cases = False

    def checkout_repo(self, repo_url: str) -> Path:
        cleaned = repo_url.strip()
        if not cleaned.startswith("local://"):
            raise RepoFetchError(
                "Mode simulation actif (LANGUAGE_ADAPTER=mock) : seuls les dépôts de démo "
                "local://bon, local://copie_ia et local://casse sont autorisés. "
                "Activez LANGUAGE_ADAPTER=docker pour analyser un vrai dépôt GitHub."
            )
        demo_name = cleaned.removeprefix("local://").strip("/")
        if demo_name not in ALLOWED_LOCAL_DEMOS:
            raise RepoFetchError(
                f"Dépôt local de démo inconnu : `{demo_name}`. "
                f"Valeurs autorisées : {', '.join(sorted(ALLOWED_LOCAL_DEMOS))}."
            )
        demo_path = DEMO_REPOS_DIR / demo_name
        if not demo_path.exists():
            raise RepoFetchError(f"Dépôt local de démo introuvable : {demo_name}")
        return demo_path

    def cleanup_repo(self, repo_dir: Path | None) -> None:
        # En mode mock on pointe sur demo_repos/ : on ne supprime rien
        return None

    def fetch_source_snapshot(self, repo_dir: Path, target_file: str) -> str:
        from app.sandbox.docker_runner import normalize_safe_relpath

        safe_rel = normalize_safe_relpath(target_file, require_py=True)
        repo_root = repo_dir.resolve()
        rel_candidate = repo_dir / safe_rel
        demo_file = rel_candidate if rel_candidate.exists() else (repo_dir / Path(safe_rel).name)
        if not demo_file.exists() or demo_file.is_symlink():
            raise FileNotFoundError(
                f"Fichier `{target_file}` introuvable dans le dépôt de démo `{repo_dir.name}`."
            )
        resolved = demo_file.resolve(strict=True)
        if not resolved.is_relative_to(repo_root):
            raise FileNotFoundError(f"Chemin interdit hors dépôt : `{target_file}`.")
        return resolved.read_text(encoding="utf-8")

    def run_tests(self, repo_dir: Path, tests_dir: Path) -> dict:
        if repo_dir.name == "casse":
            return {
                "status": "timeout",
                "passed": 0,
                "failed": 0,
                "total": 4,
                "error": "Délai d'exécution dépassé (30s) : boucle infinie détectée dans la sandbox.",
                "test_errors": [],
            }
        if repo_dir.name == "triche":
            return {
                "status": "ok",
                "passed": 0,
                "failed": 4,
                "total": 4,
                "error": None,
                "test_errors": [
                    {
                        "test": "test_anti_triche",
                        "file": "stats.py",
                        "line": None,
                        "error": "Sortie anormale du processus (tentative de sortie anticipée os._exit).",
                    }
                ],
            }
        return {"status": "ok", "passed": 4, "failed": 0, "total": 4, "error": None, "test_errors": []}

    def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        import json
        import os
        import secrets
        import subprocess
        import sys
        from app.sandbox.docker_runner import normalize_safe_relpath

        # En environnement de test (pytest) ou opt-in explicite ALLOW_HOST_PROBE=true,
        # execute probe.py en sous-processus borne ; bloque hors Docker en production.
        probe_script = Path(__file__).resolve().parents[2] / "docker" / "probe.py"
        candidate_path: Path | None = None
        if repo_dir and target_file:
            try:
                safe_rel = normalize_safe_relpath(target_file, require_py=True)
                raw_path = repo_dir / safe_rel
                if raw_path.exists() and not raw_path.is_symlink():
                    resolved = raw_path.resolve(strict=True)
                    if resolved.is_relative_to(repo_dir.resolve()):
                        candidate_path = resolved
            except (ValueError, OSError):
                candidate_path = None
        if (
            is_host_probe_allowed()
            and candidate_path is not None
            and candidate_path.is_file()
            and probe_script.exists()
        ):
            try:
                probe_marker = "___CODECHECK_PROBE_JSON___"
                env = os.environ.copy()
                env.pop("PYTHONPATH", None)
                proc = subprocess.run(
                    [sys.executable, "-I", str(probe_script), str(candidate_path), func_name, json.dumps(args), "3"],
                    cwd=str(repo_dir),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                )
                out = proc.stdout or ""
                if proc.returncode == 0 and out.count(probe_marker) == 1:
                    lines = out.split(probe_marker, 1)[1].strip().splitlines()
                    if lines:
                        parsed = json.loads(lines[0])
                        args_display = ", ".join(repr(a) for a in args)
                        val_disp = parsed.get("value") if parsed.get("ok") else parsed.get("exception")
                        parsed["evidence"] = f"{func_name}({args_display}) -> {val_disp}"
                        return parsed
            except Exception:
                pass

        if func_name == "moyenne" and args == [[]]:
            return {
                "ok": False,
                "value": None,
                "exception": "ZeroDivisionError",
                "evidence": "moyenne([]) -> ZeroDivisionError",
            }
        if func_name == "moyenne" and args == [[10, 14, 16]]:
            return {
                "ok": True,
                "value": "13.33",
                "exception": None,
                "evidence": "moyenne([10, 14, 16]) -> 13.33",
            }
        args_display = ", ".join(repr(a) for a in args)
        return {
            "ok": True,
            "value": "[10, 15]",
            "exception": None,
            "evidence": f"{func_name}({args_display}) -> [10, 15]",
        }

    def run_challenge_tests(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
        files_snapshot_json: str | None = None,
    ) -> dict:
        import ast

        # Verifie via l'AST (jamais par simple sous-chaine) qu'un commentaire seul obtient 0/4
        try:
            tree = ast.parse(modified_code)
        except SyntaxError:
            return {"status": "ok", "passed": 0, "total": 4}

        has_func = any(isinstance(n, ast.FunctionDef) for n in ast.walk(tree))
        if not has_func:
            return {"status": "ok", "passed": 0, "total": 4}

        has_none_filter = any(
            isinstance(n, ast.Compare)
            and any(isinstance(op, (ast.IsNot, ast.NotEq)) for op in n.ops)
            and any(isinstance(c, ast.Constant) and c.value is None for c in n.comparators)
            for n in ast.walk(tree)
        )
        has_value_error = any(
            isinstance(n, ast.Raise)
            and n.exc is not None
            and (
                (isinstance(n.exc, ast.Name) and n.exc.id == "ValueError")
                or (
                    isinstance(n.exc, ast.Call)
                    and isinstance(n.exc.func, ast.Name)
                    and n.exc.func.id == "ValueError"
                )
            )
            for n in ast.walk(tree)
        )
        if has_none_filter and has_value_error:
            return {"status": "ok", "passed": 4, "total": 4}
        if has_none_filter or has_value_error:
            return {"status": "ok", "passed": 2, "total": 4}
        return {"status": "ok", "passed": 0, "total": 4}
