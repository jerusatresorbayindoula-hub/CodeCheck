import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path

from app.config import SANDBOX_DOCKER_IMAGE, SANDBOX_TIMEOUT_SECONDS

logger = logging.getLogger("codecheck.sandbox")

PYTEST_MARKER = "___CODECHECK_PYTEST_JSON___"
PROBE_MARKER = "___CODECHECK_PROBE_JSON___"
MODULE_NOT_FOUND_RE = re.compile(r"ModuleNotFoundError:\s+No module named ['\"]([^'\"]+)['\"]")
SYNTAX_ERROR_RE = re.compile(r"SyntaxError:\s*(.+)")


_RELPATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def normalize_safe_relpath(
    filename: str,
    *,
    require_py: bool = True,
    allowed_extensions: tuple[str, ...] | set[str] | None = None,
) -> str:
    """Valide un chemin relatif sur dans le depot (ex: 'stats.py', 'src/stats.js', 'Stats.java').
    Bloque strictement '..', chemins absolus, lecteurs Windows, backslashes malveillants et noms vides.
    """
    raw = (filename or "").strip().replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]
    if not raw or raw.startswith("/") or ":" in raw or "\x00" in raw:
        raise ValueError(f"Nom de fichier cible invalide : {filename}")

    parts = [p for p in raw.split("/") if p]
    if not parts or any(p in {".", ".."} or not _RELPATH_SEGMENT_RE.match(p) for p in parts):
        raise ValueError(f"Nom de fichier cible invalide : {filename}")

    normalized = "/".join(parts)
    if allowed_extensions is not None:
        exts = tuple(e.lower() for e in allowed_extensions)
        if not normalized.lower().endswith(exts):
            raise ValueError(
                f"Extension de fichier cible non autorisée pour ce langage : {filename} (attendu : {', '.join(exts)})."
            )
    elif require_py and not normalized.endswith(".py"):
        raise ValueError(f"Nom de fichier cible invalide : {filename}")
    return normalized


def _safe_filename(filename: str) -> str:
    return normalize_safe_relpath(filename, require_py=True)


def materialize_workspace_files(
    tmp_dir: Path,
    files_snapshot_json: str | None = None,
    override_relpath: str | None = None,
    override_content: str | None = None,
    allowed_override_extensions: tuple[str, ...] | set[str] | None = None,
) -> None:
    """Reconstruit l'arborescence complete du depot etudiant dans tmp_dir (multi-dossiers/multi-fichiers).
    Permissions 0755/0644 pour que Docker --user 1000:1000 puisse tout lire sous Linux/WSL2.
    """
    try:
        os.chmod(tmp_dir, 0o755)
    except OSError:
        pass

    tmp_root = tmp_dir.resolve()
    entries: list[tuple[str, str]] = []
    if files_snapshot_json:
        try:
            parsed = json.loads(files_snapshot_json)
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict) and item.get("path"):
                        entries.append((str(item["path"]), str(item.get("content", ""))))
            elif isinstance(parsed, dict):
                for k, v in parsed.items():
                    entries.append((str(k), str(v)))
        except json.JSONDecodeError:
            entries = []

    for rel_raw, content in entries:
        try:
            rel_clean = normalize_safe_relpath(rel_raw, require_py=False)
        except ValueError:
            continue
        dest = (tmp_root / rel_clean).resolve()
        if not dest.is_relative_to(tmp_root):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        for parent in dest.parents:
            if parent == tmp_root or not parent.is_relative_to(tmp_root):
                break
            try:
                os.chmod(parent, 0o755)
            except OSError:
                pass
        dest.write_text(content, encoding="utf-8")
        try:
            os.chmod(dest, 0o644)
        except OSError:
            pass

    if override_relpath is not None and override_content is not None:
        safe_override = normalize_safe_relpath(
            override_relpath,
            require_py=(allowed_override_extensions is None),
            allowed_extensions=allowed_override_extensions,
        )
        dest = (tmp_root / safe_override).resolve()
        if not dest.is_relative_to(tmp_root):
            raise ValueError(f"Chemin cible hors workspace : {override_relpath}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        for parent in dest.parents:
            if parent == tmp_root or not parent.is_relative_to(tmp_root):
                break
            try:
                os.chmod(parent, 0o755)
            except OSError:
                pass
        dest.write_text(override_content, encoding="utf-8")
        try:
            os.chmod(dest, 0o644)
        except OSError:
            pass


_FAILURE_OUTCOMES = frozenset({"failed", "error", "timeout"})
_TEST_PHASES = ("call", "setup", "teardown")


def _extract_test_errors(report: dict) -> list[dict]:
    """Extrait les erreurs exactes des tests publics pour l'enseignant."""
    errors: list[dict] = []
    for test in report.get("tests", []):
        if test.get("outcome") in {"failed", "error"}:
            call = test.get("call") or test.get("setup") or {}
            crash = call.get("crash") or {}
            longrepr = str(call.get("longrepr") or "")
            short_msg = crash.get("message") or (
                longrepr.splitlines()[-1] if longrepr.strip() else "Test échoué"
            )
            errors.append(
                {
                    "test": test.get("nodeid", "test").split("::")[-1],
                    "file": Path(crash.get("path", "")).name if crash.get("path") else "",
                    "line": crash.get("lineno"),
                    "error": short_msg[:300],
                }
            )
    return errors


def _resolve_requirement_id(
    nodeid: str,
    test_name: str,
    requirement_map: Mapping[str, str] | None,
) -> str | None:
    """Resout un requirement_id uniquement depuis le mapping fourni par le serveur."""
    if not requirement_map:
        return None
    base_param_name = test_name.split("[", 1)[0]
    for key in (nodeid, test_name, base_param_name):
        if not key:
            continue
        mapped = requirement_map.get(key)
        if isinstance(mapped, str) and mapped.strip():
            return mapped.strip()
    return None


def _extract_phase_failure(test_item: dict) -> tuple[str, int | None, str | None]:
    """Extrait (fichier_basename, ligne, message_court) depuis la phase pytest en echec."""
    selected_phase: dict | None = None
    for phase_name in _TEST_PHASES:
        phase = test_item.get(phase_name)
        if not isinstance(phase, dict):
            continue
        phase_outcome = str(phase.get("outcome") or "").strip().lower()
        if phase_outcome in _FAILURE_OUTCOMES:
            selected_phase = phase
            break
    if selected_phase is None:
        for phase_name in ("call", "setup"):
            phase = test_item.get(phase_name)
            if isinstance(phase, dict):
                selected_phase = phase
                break
    if selected_phase is None:
        return "", None, None

    crash = selected_phase.get("crash")
    crash_dict = crash if isinstance(crash, dict) else {}
    raw_path = crash_dict.get("path")
    file_name = Path(raw_path).name if isinstance(raw_path, str) and raw_path.strip() else ""
    raw_line = crash_dict.get("lineno")
    line_no = (
        raw_line
        if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line > 0
        else None
    )
    longrepr = selected_phase.get("longrepr")
    longrepr_str = longrepr if isinstance(longrepr, str) else ""
    short_msg = crash_dict.get("message") or (
        longrepr_str.splitlines()[-1] if longrepr_str.strip() else ""
    )
    error_msg = str(short_msg).strip()[:300] if short_msg else None
    return file_name, line_no, error_msg


def _extract_case_results(
    report: dict,
    requirement_map: Mapping[str, str] | None = None,
) -> list[dict]:
    """Extrait le resultat individuel de chaque test pytest (passed, failed, error, skipped, etc.)."""
    raw_tests = report.get("tests")
    if not isinstance(raw_tests, list):
        return []

    results: list[dict] = []
    for test in raw_tests:
        if not isinstance(test, dict):
            continue
        raw_nodeid = test.get("nodeid")
        nodeid = raw_nodeid.strip() if isinstance(raw_nodeid, str) else ""
        test_name = nodeid.rsplit("::", 1)[-1].strip() if nodeid else "test"

        raw_outcome = test.get("outcome")
        outcome = raw_outcome.strip().lower() if isinstance(raw_outcome, str) else ""
        if not outcome:
            for phase_name in _TEST_PHASES:
                phase = test.get(phase_name)
                if isinstance(phase, dict):
                    phase_outcome = phase.get("outcome")
                    if isinstance(phase_outcome, str) and phase_outcome.strip():
                        outcome = phase_outcome.strip().lower()
                        if outcome in _FAILURE_OUTCOMES:
                            break

        file_name = ""
        line_no: int | None = None
        error_msg: str | None = None
        if outcome in _FAILURE_OUTCOMES:
            file_name, line_no, error_msg = _extract_phase_failure(test)

        entry: dict = {
            "test": test_name,
            "nodeid": nodeid,
            "outcome": outcome or "unknown",
            "requirement_id": _resolve_requirement_id(nodeid, test_name, requirement_map),
            "file": file_name,
            "line": line_no,
        }
        if error_msg:
            entry["error"] = error_msg
        results.append(entry)
    return results


def _detect_blocking_error(report: dict, stderr: str, stdout: str = "") -> str | None:
    """Detecte les erreurs bloquantes (dependance interdite ou erreur de syntaxe).
    B06 : inspecte uniquement stderr et les collecteurs pytest en echec (jamais le stdout brut etudiant).
    """
    combined = f"{stderr}\n"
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

    def run_public_tests(
        self,
        repo_dir: Path,
        tests_dir: Path,
        requirement_map: Mapping[str, str] | None = None,
    ) -> dict:
        """Execute les tests publics dans la sandbox et extrait le resume + erreurs + resultats individuels."""
        container_name = f"codecheck-pub-{uuid.uuid4().hex[:10]}"
        report_file = f"/tmp/cc_pub_{uuid.uuid4().hex[:12]}.json"
        # B06 : marqueur aleatoire par conteneur + rsplit(..., 1) pour empecher toute forge par print()
        nonce_marker = f"___CC_PYTEST_{uuid.uuid4().hex}___"
        inner_cmd = (
            f"pytest /tests -q --tb=short --json-report --json-report-file={report_file}; "
            f"echo '{nonce_marker}'; "
            f"cat {report_file} 2>/dev/null || echo '{{}}'"
        )
        cmd = self._base_docker_cmd(container_name, repo_dir, tests_dir) + ["sh", "-c", inner_cmd]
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

        if nonce_marker not in stdout:
            # Cas typique : daemon Docker eteint ou image codecheck-runner non construite
            msg = stderr.strip()[:300] or "Erreur lors du lancement de la sandbox Docker."
            return {
                "status": "error",
                "passed": 0,
                "failed": 0,
                "total": 0,
                "error": msg,
                "test_errors": [],
                "case_results": [],
            }

        raw_json = stdout.rsplit(nonce_marker, 1)[1].strip()
        report_invalid = not raw_json
        report: dict = {}
        if raw_json:
            try:
                parsed_report = json.loads(raw_json)
            except json.JSONDecodeError:
                report_invalid = True
            else:
                if isinstance(parsed_report, dict):
                    report = parsed_report
                else:
                    report_invalid = True

        blocking = _detect_blocking_error(report, stderr)
        if blocking:
            return {
                "status": "error",
                "passed": 0,
                "failed": 0,
                "total": 0,
                "error": blocking,
                "test_errors": [],
                "case_results": [],
            }

        summary = report.get("summary")
        if report_invalid or not isinstance(summary, dict) or not summary:
            return {
                "status": "error",
                "passed": 0,
                "failed": 0,
                "total": 0,
                "error": "Rapport JSON pytest absent ou invalide.",
                "test_errors": [],
                "case_results": [],
            }

        try:
            passed = int(summary.get("passed", 0))
            failed = int(summary.get("failed", 0)) + int(summary.get("error", 0))
            total = int(summary.get("total", passed + failed))
        except (TypeError, ValueError):
            return {
                "status": "error",
                "passed": 0,
                "failed": 0,
                "total": 0,
                "error": "Rapport JSON pytest absent ou invalide.",
                "test_errors": [],
                "case_results": [],
            }

        return {
            "status": "ok",
            "passed": passed,
            "failed": failed,
            "total": total,
            "error": None,
            "test_errors": _extract_test_errors(report),
            "case_results": _extract_case_results(report, requirement_map=requirement_map),
        }

    def run_hidden_challenge_tests(
        self,
        modified_code: str,
        target_file: str,
        hidden_tests_dir: Path,
        files_snapshot_json: str | None = None,
    ) -> dict:
        """Execute les tests caches sur le code modifie (avec toute l'arborescence multi-fichiers).
        SECURITE : renvoie UNIQUEMENT {status, passed, total} (jamais les logs ou assertions pytest !).
        """
        safe_rel = _safe_filename(target_file)
        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_challenge_"))
        try:
            materialize_workspace_files(
                tmp_dir,
                files_snapshot_json=files_snapshot_json,
                override_relpath=safe_rel,
                override_content=modified_code,
            )
            container_name = f"codecheck-chal-{uuid.uuid4().hex[:10]}"
            report_file = f"/tmp/cc_chal_{uuid.uuid4().hex[:12]}.json"
            nonce_marker = f"___CC_CHAL_{uuid.uuid4().hex}___"
            inner_cmd = (
                f"pytest /tests -q --tb=no --json-report --json-report-file={report_file} >/dev/null 2>&1; "
                f"echo '{nonce_marker}'; "
                f"cat {report_file} 2>/dev/null || echo '{{}}'"
            )
            cmd = self._base_docker_cmd(container_name, tmp_dir, hidden_tests_dir) + ["sh", "-c", inner_cmd]
            stdout, _stderr, run_err = self._run_docker(cmd, container_name)

            if run_err:
                return {"status": "timeout" if "Délai" in run_err else "error", "passed": 0, "total": 0}

            if nonce_marker not in stdout:
                return {"status": "error", "passed": 0, "total": 0}

            raw_json = stdout.rsplit(nonce_marker, 1)[1].strip()
            if not raw_json:
                return {"status": "error", "passed": 0, "total": 0}
            try:
                report = json.loads(raw_json)
            except json.JSONDecodeError:
                return {"status": "error", "passed": 0, "total": 0}

            if not isinstance(report, dict):
                return {"status": "error", "passed": 0, "total": 0}
            summary = report.get("summary")
            if not isinstance(summary, dict) or not summary:
                return {"status": "error", "passed": 0, "total": 0}
            try:
                passed = int(summary.get("passed", 0))
                total = int(summary.get("total", passed + int(summary.get("failed", 0))))
            except (TypeError, ValueError):
                return {"status": "error", "passed": 0, "total": 0}
            # Retour strictement limite : aucune fuite des tests caches
            return {"status": "ok", "passed": passed, "total": total}
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def run_probe(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
        """Appelle une fonction de l'etudiant dans Docker pour calculer la vraie reponse QLC/cas serveur."""
        safe_name = _safe_filename(target_file)
        container_name = f"codecheck-probe-{uuid.uuid4().hex[:10]}"
        nonce_marker = f"___CC_PROBE_{uuid.uuid4().hex}___"
        args_json = json.dumps(args)
        base_cmd = self._base_docker_cmd(container_name, repo_dir)
        # Injecte le marqueur aleatoire avant le nom de l'image Docker
        cmd = base_cmd[:-1] + ["-e", f"CODECHECK_PROBE_MARKER={nonce_marker}", base_cmd[-1]] + [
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
            err_kind = "TimeoutError" if "Délai d'exécution dépassé" in run_err else "SandboxError"
            return {
                "ok": False,
                "value": None,
                "exception": err_kind,
                "evidence": f"{func_name}({args_display}) -> {err_kind}",
            }

        # Exige strictement le marqueur aleatoire nonce_marker (empeche toute forge via PROBE_MARKER statique)
        if nonce_marker not in stdout:
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxError",
                "evidence": f"{func_name}({args_display}) -> SandboxError",
            }

        raw_tail = stdout.split(nonce_marker, 1)[1].strip()
        raw_lines = raw_tail.splitlines()
        if not raw_lines:
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxError",
                "evidence": f"{func_name}({args_display}) -> SandboxError",
            }
        try:
            parsed = json.loads(raw_lines[0])
            if not isinstance(parsed, dict):
                raise ValueError("JSON probe non-objet")
        except (json.JSONDecodeError, ValueError, TypeError):
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxError",
                "evidence": f"{func_name}({args_display}) -> SandboxError",
            }
        outcome = parsed.get("value") if parsed.get("ok") else parsed.get("exception")
        parsed["evidence"] = f"{func_name}({args_display}) -> {outcome}"
        return parsed
