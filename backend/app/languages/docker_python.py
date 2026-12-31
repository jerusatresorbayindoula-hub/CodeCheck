from pathlib import Path

from app.sandbox.docker_runner import DockerSandboxRunner, normalize_safe_relpath
from app.sandbox.repo_fetcher import RepoFetcher


# Vrai adapteur Python : clone sur l'hote via RepoFetcher et execute tout dans Docker (--network none)
class PythonDockerAdapter:
    language = "python"
    supports_server_side_cases = True

    def __init__(
        self,
        fetcher: RepoFetcher | None = None,
        runner: DockerSandboxRunner | None = None,
    ):
        self.fetcher = fetcher or RepoFetcher()
        self.runner = runner or DockerSandboxRunner()

    def checkout_repo(self, repo_url: str) -> Path:
        return self.fetcher.clone(repo_url)

    def cleanup_repo(self, repo_dir: Path | None) -> None:
        if repo_dir is not None:
            self.fetcher.cleanup(repo_dir)

    def fetch_source_snapshot(self, repo_dir: Path, target_file: str) -> str:
        try:
            safe_rel = normalize_safe_relpath(target_file, require_py=True)
        except ValueError as exc:
            raise PermissionError(f"Chemin de fichier cible non autorisé : `{target_file}`.") from exc

        repo_root = repo_dir.resolve()
        target_path = repo_dir / safe_rel
        # Verifie qu'aucun dossier parent ni le fichier cible n'est un lien symbolique
        if target_path.is_symlink():
            raise PermissionError(
                f"Lien symbolique interdit sur `{safe_rel}` pour raison de sécurité."
            )
        for parent in target_path.parents:
            if parent == repo_dir or repo_dir not in parent.parents:
                break
            if parent.is_symlink():
                raise PermissionError(
                    f"Lien symbolique interdit dans le chemin `{safe_rel}` pour raison de sécurité."
                )
        if not target_path.exists():
            raise FileNotFoundError(f"Fichier `{target_file}` introuvable dans le dépôt.")
        resolved = target_path.resolve(strict=True)
        if not resolved.is_relative_to(repo_root):
            raise PermissionError(
                f"Fichier `{safe_rel}` résolu hors du dépôt autorisé."
            )
        return resolved.read_text(encoding="utf-8")

    def run_tests(self, repo_dir: Path, tests_dir: Path) -> dict:
        return self.runner.run_public_tests(repo_dir, tests_dir)

    def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        return self.runner.run_probe(repo_dir, target_file, func_name, args)

    def run_challenge_tests(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
        files_snapshot_json: str | None = None,
    ) -> dict:
        return self.runner.run_hidden_challenge_tests(
            modified_code,
            target_file,
            hidden_tests_dir,
            files_snapshot_json=files_snapshot_json,
        )
