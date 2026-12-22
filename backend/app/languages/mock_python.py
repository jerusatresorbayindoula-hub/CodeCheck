from pathlib import Path

from app.config import DEMO_REPOS_DIR


# Version simulee pour tester toute l'API sans avoir encore lance Docker
class MockPythonAdapter:
    def checkout_repo(self, repo_url: str) -> Path:
        lower = repo_url.lower()
        if "casse" in lower:
            return DEMO_REPOS_DIR / "casse"
        if "copie_ia" in lower:
            return DEMO_REPOS_DIR / "copie_ia"
        return DEMO_REPOS_DIR / "bon"

    def cleanup_repo(self, repo_dir: Path | None) -> None:
        # En mode mock on pointe sur demo_repos/ : on ne supprime rien
        return None

    def fetch_source_snapshot(self, repo_dir: Path, target_file: str) -> str:
        demo_file = repo_dir / Path(target_file).name
        if demo_file.exists():
            return demo_file.read_text(encoding="utf-8")
        return "def moyenne(notes):\n    return sum(notes) / len(notes)\n"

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
        return {"status": "ok", "passed": 4, "failed": 0, "total": 4, "error": None, "test_errors": []}

    def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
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

    def run_challenge_tests(self, modified_code: str, target_file: str, hidden_tests_dir: Path) -> dict:
        has_none_filter = "is not None" in modified_code or "!= None" in modified_code
        has_value_error = "ValueError" in modified_code
        if has_none_filter and has_value_error:
            return {"status": "ok", "passed": 4, "total": 4}
        if has_none_filter or has_value_error:
            return {"status": "ok", "passed": 2, "total": 4}
        return {"status": "ok", "passed": 0, "total": 4}
