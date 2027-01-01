"""Superviseur de sonde execute dans le conteneur Docker sandbox.

Architecture de securite :
- Ne charge et n'execute JAMAIS de code etudiant dans ce processus.
- Lance probe_worker.py dans un sous-processus separe :
  * Sous Linux/Docker : drop de privileges vers UID/GID 65534, groupes vides,
    PR_SET_NO_NEW_PRIVS, limites RLIMIT_*, verification effective des droits/caps,
    canal de resultat prive via os.pipe() distinct de stdout/stderr.
  * stdout/stderr du travailleur sont rediriges vers DEVNULL (aucune falsification possible de fd 1).
- Aucun nonce/secret n'est transmis par variable d'environnement, argv ou stdin.
- Seul le superviseur ecrit la ligne JSON finale precedee de PROBE_MARKER sur stdout.

Usage interne :
    python /opt/codecheck/probe.py /workspace/stats.py moyenne "[[10, 14, 16]]" 3
"""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROBE_MARKER = "___CODECHECK_PROBE_JSON___"
WORKER_SCRIPT = Path(__file__).resolve().parent / "probe_worker.py"
WORKER_UID = 65534
WORKER_GID = 65534
MAX_RESULT_BYTES = 8192
MAX_VALUE_CHARS = 200
MAX_ARGS_BYTES = 65536
_PR_SET_NO_NEW_PRIVS = 38
_RESERVED_INFRA_EXCEPTIONS = frozenset(
    {"SandboxError", "InvalidTargetPath", "InvalidProbeArgs", "ResultTooLarge"}
)
_MINIMAL_WORKER_ENV = {
    "PYTHONDONTWRITEBYTECODE": "1",
    "PATH": "/usr/local/bin:/usr/bin:/bin",
}


def _emit(payload: dict) -> None:
    sys.stdout.write(f"\n{PROBE_MARKER}\n{json.dumps(payload, ensure_ascii=False)}\n")
    sys.stdout.flush()


def _infra_error(exc_name: str = "SandboxError") -> dict:
    return {"ok": False, "value": None, "exception": exc_name, "error_kind": "infra"}


def _timeout_error() -> dict:
    return {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "timeout"}


def _validate_worker_payload(raw_bytes: bytes) -> dict:
    """Valide strictement la reponse JSON recue depuis le canal prive du travailleur."""
    if not raw_bytes or len(raw_bytes) > MAX_RESULT_BYTES:
        return _infra_error("SandboxError")
    try:
        text = raw_bytes.decode("utf-8").strip()
    except UnicodeDecodeError:
        return _infra_error("SandboxError")
    if not text or "\n" in text:
        return _infra_error("SandboxError")
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, ValueError, TypeError):
        return _infra_error("SandboxError")
    if not isinstance(parsed, dict):
        return _infra_error("SandboxError")

    ok = parsed.get("ok")
    if not isinstance(ok, bool):
        return _infra_error("SandboxError")

    if ok:
        val = parsed.get("value")
        if val is not None and (not isinstance(val, str) or len(val) > MAX_VALUE_CHARS):
            return _infra_error("SandboxError")
        if parsed.get("exception") is not None or parsed.get("error_kind") is not None:
            return _infra_error("SandboxError")
        return {"ok": True, "value": val, "exception": None}

    exc_name = parsed.get("exception")
    if not isinstance(exc_name, str) or not exc_name.strip():
        return _infra_error("SandboxError")
    exc_clean = exc_name.strip()[:120]
    err_kind = parsed.get("error_kind")

    # Le travailleur ne peut JAMAIS fabriquer un timeout ou un SandboxError/InvalidProbeArgs
    if err_kind == "student":
        if exc_clean in _RESERVED_INFRA_EXCEPTIONS or exc_clean == "ModuleLoadError":
            return _infra_error("SandboxError")
        return {"ok": False, "value": None, "exception": exc_clean, "error_kind": "student"}

    if err_kind == "infra" and exc_clean in {"ModuleLoadError", "InvalidProbeArgs", "InvalidTargetPath"}:
        return {"ok": False, "value": None, "exception": exc_clean, "error_kind": "infra"}

    return _infra_error("SandboxError")


def _verify_proc_status_isolated(status_text: str) -> bool:
    """Verifie que CapEff/CapPrm/CapInh/CapAmb == 0 et NoNewPrivs == 1."""
    required_zero = {"CapEff:": False, "CapPrm:": False, "CapInh:": False, "CapAmb:": False}
    no_new_privs_ok = False
    try:
        for line in status_text.splitlines():
            for prefix in required_zero:
                if line.startswith(prefix):
                    required_zero[prefix] = int(line.split(":", 1)[1].strip(), 16) == 0
            if line.startswith("NoNewPrivs:"):
                no_new_privs_ok = int(line.split(":", 1)[1].strip(), 10) == 1
    except ValueError:
        return False
    return all(required_zero.values()) and no_new_privs_ok


def _caps_are_zero_linux() -> bool:
    """Verifie via /proc/self/status les capabilities et NoNewPrivs du travailleur."""
    try:
        status_text = Path("/proc/self/status").read_text(encoding="utf-8")
    except OSError:
        return False
    return _verify_proc_status_isolated(status_text)


def _apply_required_rlimit(resource_mod, limit_name: str, desired_soft: int, desired_hard: int) -> None:
    """Applique une limite indispensable en mode fail-closed (sans desserrer la limite Docker)."""
    limit_id = getattr(resource_mod, limit_name, None)
    if limit_id is None:
        os._exit(126)
    try:
        cur_soft, cur_hard = resource_mod.getrlimit(limit_id)
        if cur_hard == resource_mod.RLIM_INFINITY:
            eff_hard = desired_hard
        else:
            eff_hard = min(desired_hard, cur_hard)
        if cur_soft == resource_mod.RLIM_INFINITY:
            eff_soft = min(desired_soft, eff_hard)
        else:
            eff_soft = min(desired_soft, cur_soft, eff_hard)
        resource_mod.setrlimit(limit_id, (eff_soft, eff_hard))
    except (OSError, ValueError):
        os._exit(126)


def _make_linux_preexec(timeout_sec: int, result_fd: int):
    """Prepare le worker de confiance avec ses capacites minimales."""
    def _isolate() -> None:
        import ctypes
        import resource

        os.setsid()
        os.setgroups([])

        for limit_name, soft_val, hard_val in (
            ("RLIMIT_CORE", 0, 0),
            ("RLIMIT_FSIZE", 1024 * 1024, 1024 * 1024),
            ("RLIMIT_NOFILE", 64, 64),
            ("RLIMIT_CPU", timeout_sec + 1, timeout_sec + 1),
        ):
            _apply_required_rlimit(resource, limit_name, soft_val, hard_val)

        try:
            if os.geteuid() != 0 or os.getegid() != 0:
                os._exit(126)

            status = Path("/proc/self/status").read_text(encoding="utf-8")
            fields = {}
            for line in status.splitlines():
                if line.startswith(("CapEff:", "CapPrm:", "CapInh:", "CapAmb:")):
                    key, value = line.split(":", 1)
                    fields[key] = int(value.strip(), 16)

            expected_caps = 0xE0
            if (
                fields.get("CapEff") != expected_caps
                or fields.get("CapPrm") != expected_caps
                or fields.get("CapInh") != 0
                or fields.get("CapAmb") != 0
            ):
                os._exit(126)

            libc = ctypes.CDLL("libc.so.6", use_errno=True)

            if libc.prctl(38, 1, 0, 0, 0) != 0:
                os._exit(126)

            if libc.prctl(4, 0, 0, 0, 0) != 0:
                os._exit(126)

            os.dup2(result_fd, 3, inheritable=True)

        except Exception:
            os._exit(126)

    return _isolate


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _read_pipe_bounded(fd_num: int, timeout_sec: int, proc: subprocess.Popen) -> tuple[bytes | None, bool, bool]:
    """Lit le pipe jusqu'a EOF, timeout ou depassement de MAX_RESULT_BYTES.
    Retourne (data_or_none, timed_out, too_large).
    """
    chunks: list[bytes] = []
    total = 0
    deadline = time.monotonic() + timeout_sec

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _kill_process_group(proc.pid)
            return None, True, False

        readable, _, _ = select.select([fd_num], [], [], remaining)
        if not readable:
            _kill_process_group(proc.pid)
            return None, True, False

        chunk = os.read(fd_num, min(4096, MAX_RESULT_BYTES + 1 - total))
        if not chunk:
            return b"".join(chunks), False, False

        total += len(chunk)
        if total > MAX_RESULT_BYTES:
            _kill_process_group(proc.pid)
            return None, False, True
        chunks.append(chunk)


def _run_worker_posix(
    module_path: Path,
    func_name: str,
    args_json: str,
    timeout_sec: int,
    require_isolation: bool,
) -> dict:
    is_root = os.geteuid() == 0
    if require_isolation and not is_root:
        return _infra_error("SandboxError")

    if not WORKER_SCRIPT.exists():
        return _infra_error("SandboxError")

    res_r, res_w = os.pipe()
    os.set_inheritable(res_r, False)
    os.set_inheritable(res_w, True)

    workspace_root = Path("/workspace").resolve()
    cwd = str(workspace_root) if workspace_root.exists() else str(module_path.parent)
    worker_env = dict(_MINIMAL_WORKER_ENV)

    proc: subprocess.Popen | None = None
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                str(WORKER_SCRIPT),
                "--trusted",
                str(module_path),
                func_name,
                args_json,
                str(timeout_sec),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            pass_fds=(res_w,),
            env=worker_env,
            cwd=cwd,
            preexec_fn=_make_linux_preexec(timeout_sec, res_w),
        )
    except Exception:
        os.close(res_r)
        os.close(res_w)
        return _infra_error("SandboxError")

    # Le parent ferme immediatement son extremite d'ecriture pour recevoir EOF
    os.close(res_w)

    try:
        raw_bytes, timed_out, too_large = _read_pipe_bounded(res_r, timeout_sec + 2, proc)
    finally:
        try:
            os.close(res_r)
        except OSError:
            pass

    if timed_out:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc.pid)
        return _timeout_error()

    if too_large:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc.pid)
        return _infra_error("SandboxError")

    try:
        rc = proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc.pid)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        return _timeout_error()

    # Nettoie d'eventuels descendants orphelins du groupe de processus
    _kill_process_group(proc.pid)

    if rc != 0 or raw_bytes is None:
        return _infra_error("SandboxError")

    return _validate_worker_payload(raw_bytes)


def _run_worker_non_posix_local(
    module_path: Path,
    func_name: str,
    args_json: str,
    timeout_sec: int,
) -> dict:
    """Repli reserve uniquement aux tests unitaires locaux Windows (jamais active dans Docker)."""
    if not WORKER_SCRIPT.exists():
        return _infra_error("SandboxError")

    with tempfile.TemporaryDirectory(prefix="codecheck_probe_res_") as res_dir:
        res_file = Path(res_dir) / "result.json"
        worker_env = {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PATH": os.environ.get("PATH", ""),
        }
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(WORKER_SCRIPT),
                    str(module_path),
                    func_name,
                    args_json,
                    f"file:{res_file}",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=worker_env,
                cwd=str(module_path.parent),
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired:
            return _timeout_error()
        except Exception:
            return _infra_error("SandboxError")

        if proc.returncode != 0 or not res_file.exists():
            return _infra_error("SandboxError")
        try:
            size = res_file.stat().st_size
            if size == 0 or size > MAX_RESULT_BYTES:
                return _infra_error("SandboxError")
            raw_bytes = res_file.read_bytes()
        except OSError:
            return _infra_error("SandboxError")

    return _validate_worker_payload(raw_bytes)


def main() -> None:
    if len(sys.argv) < 4:
        _emit(_infra_error("InvalidProbeArgs"))
        return

    raw_target = sys.argv[1]
    func_name = sys.argv[2]
    raw_args = sys.argv[3]
    raw_timeout = sys.argv[4] if len(sys.argv) > 4 else "3"

    if (
        not raw_target
        or "\x00" in raw_target
        or not func_name
        or not func_name.isidentifier()
        or len(raw_args.encode("utf-8", errors="ignore")) > MAX_ARGS_BYTES
    ):
        _emit(_infra_error("InvalidProbeArgs"))
        return

    try:
        args = json.loads(raw_args)
    except (json.JSONDecodeError, ValueError, TypeError):
        _emit(_infra_error("InvalidProbeArgs"))
        return
    if not isinstance(args, list):
        _emit(_infra_error("InvalidProbeArgs"))
        return

    try:
        timeout_sec = int(raw_timeout)
    except (ValueError, TypeError):
        _emit(_infra_error("InvalidProbeArgs"))
        return
    if timeout_sec <= 0 or timeout_sec > 30:
        _emit(_infra_error("InvalidProbeArgs"))
        return

    module_path = Path(raw_target).resolve()
    workspace_root = Path("/workspace").resolve()
    if workspace_root.exists() and workspace_root not in module_path.parents and module_path != workspace_root:
        _emit(_infra_error("InvalidTargetPath"))
        return
        return

    require_isolation = os.environ.get("CODECHECK_REQUIRE_ISOLATION") == "1"
    if os.name == "posix":
        result = _run_worker_posix(module_path, func_name, raw_args, timeout_sec, require_isolation)
    elif require_isolation:
        result = _infra_error("SandboxError")
    else:
        result = _run_worker_non_posix_local(module_path, func_name, raw_args, timeout_sec)

    _emit(result)


if __name__ == "__main__":
    main()
