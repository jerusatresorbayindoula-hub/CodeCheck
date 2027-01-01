"""Adaptateurs Docker & Mock multi-langages CodeCheck (Spec #10 + PHP, Dart, Rust).

Implemente le contrat `LanguageAdapter` pour :
- NodeDockerAdapter  (JavaScript / Node.js 20 — ~50 ms + AST Acorn)
- JavaDockerAdapter  (Java JDK 21 — javac + reflexion isolee)
- PhpDockerAdapter   (PHP 8.3 CLI)
- DartDockerAdapter  (Dart 3 SDK)
- RustDockerAdapter  (Rust rustc 2021)
- MockMultiLangAdapter (simulation securisee pour tests/dev sans daemon Docker)

Toutes les executions Docker appliquent les memes drapeaux durcis :
`--network none`, `--read-only`, `--cap-drop ALL`, `--security-opt no-new-privileges`,
`--user 1000:1000`, montage `/workspace:ro`, et marqueur nonce aleatoire anti-forge.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path

from app.languages.registry import LanguageSpec, get_language_spec, normalize_language
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath
from app.sandbox.repo_fetcher import RepoFetcher

logger = logging.getLogger("codecheck.languages.multilang")


class MultiLangDockerRunner:
    """Runner Docker durci generique pour Node.js, Java, PHP, Dart et Rust."""

    def __init__(
        self,
        language: str,
        image: str | None = None,
        timeout_seconds: int | None = None,
    ):
        self.spec: LanguageSpec = get_language_spec(language)
        self.language = self.spec.id
        self.image = image or self.spec.get_docker_image()
        self.timeout_seconds = timeout_seconds or self.spec.timeout_seconds

    def _base_docker_cmd(
        self,
        container_name: str,
        repo_dir: Path,
        *,
        nonce_marker: str | None = None,
        tests_dir: Path | None = None,
    ) -> list[str]:
        cmd = [
            "docker",
            "run",
            "--name",
            container_name,
            "--rm",
            "--network",
            "none",
            "--memory",
            self.spec.memory_limit,
            "--memory-swap",
            self.spec.memory_limit,
            "--cpus",
            "1.0",
            "--pids-limit",
            self.spec.pids_limit,
            "--read-only",
            "--tmpfs",
            (
                f"/tmp:rw,nosuid,nodev,size={self.spec.tmpfs_size}"
                if self.language == "rust"
                else f"/tmp:rw,nosuid,nodev,noexec,size={self.spec.tmpfs_size}"
            ),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "1000:1000",
            "-e",
            "HOME=/tmp",
            "-v",
            f"{repo_dir.resolve()}:/workspace:ro",
        ]
        if nonce_marker:
            cmd.extend(["-e", f"CODECHECK_PROBE_MARKER={nonce_marker}"])
        if tests_dir is not None:
            cmd.extend(["-v", f"{tests_dir.resolve()}:/tests:ro"])
        cmd.append(self.image)
        return cmd

    def _force_kill_container(self, container_name: str) -> None:
        try:
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception:
            logger.warning("Echec nettoyage conteneur %s", container_name)

    def _run_docker(
        self,
        cmd: list[str],
        container_name: str,
        timeout: int | None = None,
    ) -> tuple[str, str, str | None]:
        effective_timeout = timeout or self.timeout_seconds
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
            return proc.stdout, proc.stderr, None
        except subprocess.TimeoutExpired:
            self._force_kill_container(container_name)
            return (
                "",
                "",
                f"Délai d'exécution dépassé ({effective_timeout}s) : boucle infinie ou compilation trop longue.",
            )
        except FileNotFoundError:
            return "", "", "Docker n'est pas installé ou introuvable dans le PATH du serveur."

    def _probe_entrypoint(self, safe_rel: str, func_name: str, args_json: str) -> list[str]:
        if self.language == "javascript":
            return ["node", "/opt/codecheck/probe.mjs", safe_rel, func_name, args_json]
        if self.language == "java":
            return ["java", "-cp", "/opt/codecheck", "Probe", safe_rel, func_name, args_json]
        if self.language == "php":
            return ["php", "/opt/codecheck/probe.php", safe_rel, func_name, args_json]
        if self.language == "dart":
            return ["dart", "run", "/opt/codecheck/probe.dart", safe_rel, func_name, args_json]
        if self.language == "rust":
            return ["/opt/codecheck/cc_rust_probe", safe_rel, func_name, args_json]
        raise ValueError(f"Langage non pris en charge par MultiLangDockerRunner : {self.language}")

    def run_probe(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        """Appelle une fonction dans la sandbox Docker du langage avec marqueur nonce anti-forge."""
        try:
            safe_rel = normalize_safe_relpath(
                target_file,
                require_py=False,
                allowed_extensions=self.spec.extensions,
            )
        except ValueError:
            return {"ok": False, "value": None, "exception": "InvalidTargetPath"}

        container_name = f"codecheck-{self.language[:4]}-{uuid.uuid4().hex[:10]}"
        nonce_marker = f"___CC_PROBE_{uuid.uuid4().hex}___"
        args_json = json.dumps(args, ensure_ascii=False)
        entry = self._probe_entrypoint(safe_rel, func_name, args_json)
        cmd = self._base_docker_cmd(container_name, repo_dir, nonce_marker=nonce_marker) + entry

        stdout, stderr, run_err = self._run_docker(cmd, container_name)
        if run_err:
            if "Délai d'exécution dépassé" in run_err:
                return {"ok": False, "value": None, "exception": "TimeoutError"}
            return {"ok": False, "value": None, "exception": "SandboxError"}

        if nonce_marker not in stdout:
            logger.warning(
                "Probe %s sans marqueur (image=%s) : %s",
                self.language,
                self.image,
                (stderr or stdout)[:300],
            )
            return {"ok": False, "value": None, "exception": "SandboxError"}

        raw_json = stdout.rsplit(nonce_marker, 1)[1].strip()
        first_line = raw_json.splitlines()[0] if raw_json.splitlines() else ""
        try:
            parsed = json.loads(first_line)
            if isinstance(parsed, dict) and "ok" in parsed:
                return parsed
        except json.JSONDecodeError:
            pass
        return {"ok": False, "value": None, "exception": "SandboxError"}

    def run_public_tests(
        self,
        repo_dir: Path,
        tests_dir: Path,
        requirement_map: Mapping[str, str] | None = None,
    ) -> dict:
        """Execute une suite de tests native Node.js (`node --test`) si disponible,
        ou indique d'utiliser les cas serveur (evaluate_cases_server_side)."""
        if self.language == "javascript" and tests_dir.exists() and any(tests_dir.glob("*.test.*js")):
            container_name = f"codecheck-jspub-{uuid.uuid4().hex[:10]}"
            cmd = self._base_docker_cmd(container_name, repo_dir, tests_dir=tests_dir) + [
                "node",
                "--test",
                "--test-reporter=tap",
                "/tests",
            ]
            stdout, stderr, run_err = self._run_docker(cmd, container_name)
            if run_err:
                status = "timeout" if "Délai d'exécution dépassé" in run_err else "error"
                return {
                    "status": status,
                    "passed": 0,
                    "failed": 0,
                    "total": 0,
                    "error": run_err,
                    "test_errors": [],
                    "case_results": [],
                }
            passed = sum(1 for ln in stdout.splitlines() if re.match(r"^ok\s+\d+\b", ln))
            failed = sum(1 for ln in stdout.splitlines() if re.match(r"^not ok\s+\d+\b", ln))
            total = passed + failed
            if total == 0:
                return {
                    "status": "error",
                    "passed": 0,
                    "failed": 0,
                    "total": 0,
                    "error": (stderr or stdout).strip()[:300] or "Aucun test Node.js exécuté.",
                    "test_errors": [],
                    "case_results": [],
                }
            return {
                "status": "ok",
                "passed": passed,
                "failed": failed,
                "total": total,
                "error": None,
                "test_errors": [],
                "case_results": [],
            }

        return {
            "status": "error",
            "passed": 0,
            "failed": 0,
            "total": 0,
            "error": (
                f"Aucun cas de test serveur configuré pour ce TP {self.spec.label}. "
                "Définissez des cas de test publics dans la configuration du TP."
            ),
            "test_errors": [],
            "case_results": [],
        }

    def run_hidden_challenge_tests(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
        files_snapshot_json: str | None = None,
    ) -> dict:
        if self.language == "javascript" and hidden_tests_dir.exists() and any(hidden_tests_dir.glob("*.test.*js")):
            try:
                safe_rel = normalize_safe_relpath(
                    target_file,
                    require_py=False,
                    allowed_extensions=self.spec.extensions,
                )
            except ValueError:
                return {"status": "error", "passed": 0, "total": 0}
            with tempfile.TemporaryDirectory(prefix="codecheck_js_defi_") as tmp_dir:
                tmp_path = Path(tmp_dir)
                materialize_workspace_files(
                    tmp_path,
                    files_snapshot_json=files_snapshot_json,
                    override_relpath=safe_rel,
                    override_content=modified_code,
                    allowed_override_extensions=self.spec.extensions,
                )
                res = self.run_public_tests(tmp_path, hidden_tests_dir)
                return {
                    "status": res.get("status", "error"),
                    "passed": int(res.get("passed", 0)),
                    "total": int(res.get("total", 0)),
                }
        return {"status": "error", "passed": 0, "total": 0}


class MultiLangDockerAdapter:
    """Adaptateur Docker generique respectant le contrat `LanguageAdapter`."""

    supports_server_side_cases = True
    language: str = "javascript"

    def __init__(
        self,
        language: str | None = None,
        fetcher: RepoFetcher | None = None,
        runner: MultiLangDockerRunner | None = None,
        image: str | None = None,
    ):
        lang_id = normalize_language(language or self.language)
        self.language = lang_id
        self.spec = get_language_spec(lang_id)
        self.fetcher = fetcher or RepoFetcher()
        self.runner = runner or MultiLangDockerRunner(language=lang_id, image=image)

    def checkout_repo(self, repo_url: str) -> Path:
        return self.fetcher.clone(repo_url)

    def cleanup_repo(self, repo_dir: Path | None) -> None:
        if repo_dir is not None:
            self.fetcher.cleanup(repo_dir)

    def fetch_source_snapshot(self, repo_dir: Path, target_file: str) -> str:
        try:
            safe_rel = normalize_safe_relpath(
                target_file,
                require_py=False,
                allowed_extensions=self.spec.extensions,
            )
        except ValueError as exc:
            raise PermissionError(
                f"Chemin de fichier cible non autorisé pour {self.spec.label} : `{target_file}`."
            ) from exc

        repo_root = repo_dir.resolve()
        target_path = repo_dir / safe_rel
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
            raise PermissionError(f"Fichier `{safe_rel}` résolu hors du dépôt autorisé.")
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


class NodeDockerAdapter(MultiLangDockerAdapter):
    """Adaptateur Docker officiel JavaScript / Node.js 20 (Spec #10)."""

    language = "javascript"


class JavaDockerAdapter(MultiLangDockerAdapter):
    """Adaptateur Docker officiel Java JDK 21 (Spec #10)."""

    language = "java"


class PhpDockerAdapter(MultiLangDockerAdapter):
    """Adaptateur Docker officiel PHP 8.3 CLI."""

    language = "php"


class DartDockerAdapter(MultiLangDockerAdapter):
    """Adaptateur Docker officiel Dart 3 SDK."""

    language = "dart"


class RustDockerAdapter(MultiLangDockerAdapter):
    """Adaptateur Docker officiel Rust (rustc 2021)."""

    language = "rust"


class MockMultiLangAdapter:
    """Adaptateur de simulation securise (0 execution hote) pour dev/tests sans Docker."""

    supports_server_side_cases = True

    def __init__(self, language: str):
        self.language = normalize_language(language)
        self.spec = get_language_spec(self.language)
        self.fetcher = RepoFetcher()

    def checkout_repo(self, repo_url: str) -> Path:
        if repo_url.startswith("local://"):
            return self.fetcher.clone(repo_url)
        raise PermissionError(
            f"Mode simulation actif (LANGUAGE_ADAPTER=mock) pour {self.spec.label} : "
            "activez LANGUAGE_ADAPTER=docker pour exécuter un vrai dépôt dans la sandbox isolée."
        )

    def cleanup_repo(self, repo_dir: Path | None) -> None:
        if repo_dir is not None:
            self.fetcher.cleanup(repo_dir)

    def fetch_source_snapshot(self, repo_dir: Path, target_file: str) -> str:
        try:
            safe_rel = normalize_safe_relpath(
                target_file,
                require_py=False,
                allowed_extensions=self.spec.extensions,
            )
        except ValueError as exc:
            raise PermissionError(f"Chemin de fichier cible non autorisé : `{target_file}`.") from exc
        repo_root = repo_dir.resolve()
        target_path = repo_dir / safe_rel
        if target_path.is_symlink():
            raise PermissionError(f"Lien symbolique interdit sur `{safe_rel}`.")
        if not target_path.exists():
            raise FileNotFoundError(f"Fichier `{target_file}` introuvable dans le dépôt.")
        resolved = target_path.resolve(strict=True)
        if not resolved.is_relative_to(repo_root):
            raise PermissionError(f"Fichier `{safe_rel}` résolu hors du dépôt autorisé.")
        return resolved.read_text(encoding="utf-8")

    def run_tests(self, repo_dir: Path, tests_dir: Path) -> dict:
        return {
            "status": "error",
            "passed": 0,
            "failed": 0,
            "total": 0,
            "error": (
                f"Exécution {self.spec.label} requiert Docker (`LANGUAGE_ADAPTER=docker`) "
                f"avec l'image `{self.spec.get_docker_image()}`."
            ),
            "test_errors": [],
            "case_results": [],
        }

    def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        return {"ok": False, "value": None, "exception": "SandboxError"}

    def run_challenge_tests(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
        files_snapshot_json: str | None = None,
    ) -> dict:
        return {"status": "error", "passed": 0, "total": 0}


DOCKER_ADAPTER_BY_LANGUAGE = {
    "javascript": NodeDockerAdapter,
    "java": JavaDockerAdapter,
    "php": PhpDockerAdapter,
    "dart": DartDockerAdapter,
    "rust": RustDockerAdapter,
}
