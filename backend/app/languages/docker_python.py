from pathlib import Path

from app.sandbox.docker_runner import DockerSandboxRunner
from app.sandbox.repo_fetcher import RepoFetcher


# Vrai adapteur Python : clone sur l'hote via RepoFetcher et execute tout dans Docker (--network none)
class PythonDockerAdapter:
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
        target_path = repo_dir / Path(target_file).name
        if not target_path.exists():
            raise FileNotFoundError(f"Fichier `{target_file}` introuvable dans le dépôt.")
        return target_path.read_text(encoding="utf-8")

    def run_tests(self, repo_dir: Path, tests_dir: Path) -> dict:
        return self.runner.run_public_tests(repo_dir, tests_dir)

    def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        return self.runner.run_probe(repo_dir, target_file, func_name, args)

    def run_challenge_tests(self, modified_code: str, target_file: str, hidden_tests_dir: Path) -> dict:
        return self.runner.run_hidden_challenge_tests(modified_code, target_file, hidden_tests_dir)
