import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from app.config import DEMO_REPOS_DIR

# Autorise uniquement les URL HTTPS GitHub propres (evite les injections d'options git ou file://)
GITHUB_URL_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(\.git)?/?$")
ALLOWED_LOCAL_DEMOS = {"bon", "copie_ia", "casse", "triche"}


def _handle_remove_readonly(func, path, _exc_info) -> None:
    # Sous Windows, les fichiers dans .git sont souvent en lecture seule : on force l'ecriture avant suppression
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


class RepoFetchError(Exception):
    """Erreur claire remontee au pipeline si l'URL est invalide ou le clone echoue."""


class RepoFetcher:
    """Tourne UNIQUEMENT sur l'hote (le conteneur Sandbox n'a jamais acces a GitHub)."""

    def __init__(self, clone_timeout: int = 25):
        self.clone_timeout = clone_timeout

    def validate_url(self, repo_url: str) -> str:
        cleaned = repo_url.strip()
        if cleaned.startswith("local://"):
            name = cleaned.removeprefix("local://").strip("/")
            if name not in ALLOWED_LOCAL_DEMOS:
                raise RepoFetchError(f"Dépôt local de démo non autorisé : {name}")
            return cleaned

        if not GITHUB_URL_RE.match(cleaned):
            raise RepoFetchError(
                "URL GitHub invalide : utilisez uniquement un lien HTTPS public (https://github.com/user/repo)."
            )
        return cleaned

    def clone(self, repo_url: str) -> Path:
        """Clone le depot dans un dossier temporaire neuf et retourne son chemin."""
        cleaned_url = self.validate_url(repo_url)
        tmp_root = Path(tempfile.mkdtemp(prefix="codecheck_repo_"))
        try:
            os.chmod(tmp_root, 0o755)
        except OSError:
            pass
        repo_dir = tmp_root / "repo"

        # Mode local:// pour pouvoir faire la demo meme si le Wi-Fi coupe en salle
        if cleaned_url.startswith("local://"):
            demo_name = cleaned_url.removeprefix("local://").strip("/")
            src = DEMO_REPOS_DIR / demo_name
            if not src.exists():
                self.cleanup(tmp_root)
                raise RepoFetchError(f"Dépôt de démo introuvable : {demo_name}")
            shutil.copytree(src, repo_dir)
            return repo_dir

        env = os.environ.copy()
        # Empeche Git de bloquer en attendant un login/mot de passe si le repo est prive ou inexistant
        env["GIT_TERMINAL_PROMPT"] = "0"

        try:
            subprocess.run(
                [
                    "git",
                    "clone",
                    "-c",
                    "core.symlinks=false",
                    "-c",
                    "core.hooksPath=/dev/null",
                    "-c",
                    "protocol.file.allow=never",
                    "--depth",
                    "1",
                    "--single-branch",
                    "--",  # Securite : empeche toute interpretation de l'URL comme option git
                    cleaned_url,
                    str(repo_dir),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=self.clone_timeout,
                env=env,
            )
            return repo_dir
        except subprocess.TimeoutExpired as exc:
            self.cleanup(tmp_root)
            raise RepoFetchError("Délai dépassé lors du clonage du dépôt GitHub.") from exc
        except subprocess.CalledProcessError as exc:
            self.cleanup(tmp_root)
            # On ne renvoie pas les details bruts potentiellement sensibles (ex: token)
            raise RepoFetchError(
                "Impossible de cloner le dépôt GitHub (vérifiez que l'URL existe et que le dépôt est public)."
            ) from exc
        except FileNotFoundError as exc:
            self.cleanup(tmp_root)
            raise RepoFetchError("Git n'est pas installé sur le serveur.") from exc

    def cleanup(self, path: Path) -> None:
        """Supprime proprement le dossier temporaire (meme avec des fichiers .git read-only sous Windows)."""
        if not path:
            return
        # Si on recoit .../codecheck_repo_xxx/repo, on remonte au dossier temporaire parent
        target = path.parent if path.name == "repo" and path.parent.name.startswith("codecheck_repo_") else path
        if target.exists():
            shutil.rmtree(target, onerror=_handle_remove_readonly)
