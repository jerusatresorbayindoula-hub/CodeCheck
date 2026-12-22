import json
import logging
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from app.config import SANDBOX_DOCKER_IMAGE, SANDBOX_TIMEOUT_SECONDS

logger = logging.getLogger("codecheck.sandbox")

PYTEST_MARKER = "___CODECHECK_PYTEST_JSON___"
PROBE_MARKER = "___CODECHECK_PROBE_JSON___"
MODULE_NOT_FOUND_RE = re.compile(r"ModuleNotFoundError:\s+No module named ['\"]([^'\"]+)['\"]")
SYNTAX_ERROR_RE = re.compile(r"SyntaxError:\s*(.+)")


def _safe_filename(filename: str) -> str:
    # Bloque tout chemin dangereux type ../../etc/passwd
    name = Path(filename).name
    if name != filename or not name.endswith(".py"):
        raise ValueError(f"Nom de fichier cible invalide : {filename}")
    return name


def _extract_test_errors(report: dict) -> list[dict]:
    """Extrait les erreurs exactes des tests publics pour l'enseignant."""
    errors: list[dict] = []
    for test in report.get("tests", []):
        if test.get("outcome") in {"failed", "error"}:
            call = test.get("call") or test.get("setup") or {}
            crash = call.get("crash") or {}
            longrepr = str(call.get("longrepr") or "")
            short_msg = crash.get("message") or longrepr.splitlines()[-1] if longrepr else "Test échoué"
            errors.append(
                {
                    "test": test.get("nodeid", "test").split("::")[-1],
                    "file": Path(crash.get("path", "")).name if crash.get("path") else "",
                    "line": crash.get("lineno"),
                    "error": short_msg[:300],
                }
            )
    return errors


def _detect_blocking_error(report: dict, stderr: str, stdout: str) -> str | None:
    """Detecte les erreurs bloquantes (dependance interdite ou erreur de syntaxe) dans la sortie."""
    combined = f"{stderr}\n{stdout}\n"
    for col in report.get("collectors", []):
        if col.get("outcome") == "failed":
            combined += f"\n{col.get('longrepr', '')}"

    mod_match = MODULE_NOT_FOUND_RE.search(combined)
    if mod_match:
        missing_mod = mod_match.group(1)
        if missing_mod == "stats":
            return "Fichier `stats.py` introuvable à la racine du dépôt."
        return f"Dépendance non autorisée (`{missing_mod}`) : demande à l'enseignant de l'ajouter."

    syn_match = SYNTAX_ERROR_RE.search(combined)
    if syn_match:
        return f"Erreur de syntaxe Python dans le code soumis : {syn_match.group(1).strip()}"

    return None


class DockerSandboxRunner:
    """Lance du code inconnu dans un conteneur Docker verrouille (--network none, --read-only, non-root)."""

    def __init__(
        self,
        image: str = SANDBOX_DOCKER_IMAGE,
        timeout_seconds: int = SANDBOX_TIMEOUT_SECONDS,
    ):
        self.image = image
        self.timeout_seconds = timeout_seconds

    def _base_docker_cmd(self, container_name: str, repo_dir: Path, tests_dir: Path | None = None) -> list[str]:
        cmd = [
            "docker",
            "run",
            "--name",
            container_name,
            "--rm",
            "--network",
            "none",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "--cpus",
            "1.0",
            "--pids-limit",
            "64",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,size=64m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "1000:1000",
            "-e",
            "PYTHONPATH=/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-v",
            f"{repo_dir.resolve()}:/workspace:ro",
        ]
        if tests_dir is not None:
            cmd.extend(["-v", f"{tests_dir.resolve()}:/tests:ro"])
        cmd.append(self.image)
        return cmd

    def _force_kill_container(self, container_name: str) -> None:
        # Indispensable apres un timeout : subprocess tue le client CLI mais pas le conteneur !
        try:
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception:
            logger.warning("Echec nettoyage conteneur %s", container_name)

    def _run_docker(self, cmd: list[str], container_name: str, timeout: int | None = None) -> tuple[str, str, str | None]:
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
                f"Délai d'exécution dépassé ({effective_timeout}s) : boucle infinie probable dans le code.",
            )
        except FileNotFoundError:
            return "", "", "Docker n'est pas installé ou introuvable dans le PATH du serveur."

    def run_public_tests(self, repo_dir: Path, tests_dir: Path) -> dict:
        """Execute les tests publics dans la sandbox et extrait le resume + erreurs exactes pour le prof."""
        container_name = f"codecheck-pub-{uuid.uuid4().hex[:10]}"
        inner_cmd = (
            "pytest /tests -q --tb=short --json-report --json-report-file=/tmp/report.json; "
            f"echo '{PYTEST_MARKER}'; "
            "cat /tmp/report.json 2>/dev/null || echo '{}'"
        )
        cmd = self._base_docker_cmd(container_name, repo_dir, tests_dir) + ["sh", "-c", inner_cmd]
        stdout, stderr, run_err = self._run_docker(cmd, container_name)

        if run_err:
            status = "timeout" if "Délai d'exécution dépassé" in run_err else "error"
            return {"status": status, "passed": 0, "failed": 0, "total": 0, "error": run_err, "test_errors": []}

        if PYTEST_MARKER not in stdout:
            # Cas typique : daemon Docker eteint ou image codecheck-runner non construite
            msg = stderr.strip()[:300] or "Erreur lors du lancement de la sandbox Docker."
            return {"status": "error", "passed": 0, "failed": 0, "total": 0, "error": msg, "test_errors": []}

        raw_json = stdout.split(PYTEST_MARKER, 1)[1].strip()
        try:
            report = json.loads(raw_json or "{}")
        except json.JSONDecodeError:
            report = {}

        blocking = _detect_blocking_error(report, stderr, stdout.split(PYTEST_MARKER, 1)[0])
        if blocking:
            return {"status": "error", "passed": 0, "failed": 0, "total": 0, "error": blocking, "test_errors": []}

        summary = report.get("summary", {})
        passed = int(summary.get("passed", 0))
        failed = int(summary.get("failed", 0)) + int(summary.get("error", 0))
        total = int(summary.get("total", passed + failed))

        return {
            "status": "ok",
            "passed": passed,
            "failed": failed,
            "total": total,
            "error": None,
            "test_errors": _extract_test_errors(report),
        }

    def run_hidden_challenge_tests(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
    ) -> dict:
        """Execute les tests caches sur le code modifie.
        SECURITE : renvoie UNIQUEMENT {status, passed, total} (jamais les logs ou assertions pytest !).
        """
        safe_name = _safe_filename(target_file)
        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_challenge_"))
        try:
            (tmp_dir / safe_name).write_text(modified_code, encoding="utf-8")
            container_name = f"codecheck-chal-{uuid.uuid4().hex[:10]}"
            inner_cmd = (
                "pytest /tests -q --tb=no --json-report --json-report-file=/tmp/report.json >/dev/null 2>&1; "
                f"echo '{PYTEST_MARKER}'; "
                "cat /tmp/report.json 2>/dev/null || echo '{}'"
            )
            cmd = self._base_docker_cmd(container_name, tmp_dir, hidden_tests_dir) + ["sh", "-c", inner_cmd]
            stdout, _stderr, run_err = self._run_docker(cmd, container_name)

            if run_err:
                return {"status": "timeout" if "Délai" in run_err else "error", "passed": 0, "total": 0}

            if PYTEST_MARKER not in stdout:
                return {"status": "error", "passed": 0, "total": 0}

            raw_json = stdout.split(PYTEST_MARKER, 1)[1].strip()
            try:
                report = json.loads(raw_json or "{}")
            except json.JSONDecodeError:
                return {"status": "error", "passed": 0, "total": 0}

            summary = report.get("summary", {})
            passed = int(summary.get("passed", 0))
            total = int(summary.get("total", passed + int(summary.get("failed", 0))))
            # Retour strictement limite : aucune fuite des tests caches
            return {"status": "ok", "passed": passed, "total": total}
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def run_probe(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        """Appelle une fonction de l'etudiant dans Docker pour calculer la vraie reponse QLC."""
        safe_name = _safe_filename(target_file)
        container_name = f"codecheck-probe-{uuid.uuid4().hex[:10]}"
        args_json = json.dumps(args)
        cmd = self._base_docker_cmd(container_name, repo_dir) + [
            "python",
            "/opt/codecheck/probe.py",
            f"/workspace/{safe_name}",
            func_name,
            args_json,
            "3",
        ]

        stdout, _stderr, run_err = self._run_docker(cmd, container_name, timeout=min(10, self.timeout_seconds))
        args_display = ", ".join(repr(a) for a in args)

        if run_err:
            return {
                "ok": False,
                "value": None,
                "exception": "TimeoutError",
                "evidence": f"{func_name}({args_display}) -> TimeoutError",
            }

        if PROBE_MARKER not in stdout:
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxError",
                "evidence": f"{func_name}({args_display}) -> SandboxError",
            }

        raw_json = stdout.split(PROBE_MARKER, 1)[1].strip().splitlines()[0]
        parsed = json.loads(raw_json)
        outcome = parsed["value"] if parsed.get("ok") else parsed.get("exception")
        parsed["evidence"] = f"{func_name}({args_display}) -> {outcome}"
        return parsed
