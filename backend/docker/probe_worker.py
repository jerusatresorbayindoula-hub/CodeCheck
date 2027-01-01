"""Travailleur non privilegie execute dans un sous-processus isole par probe.py.

Securite :
- Ne detient aucun secret ni nonce du superviseur.
- Ne communique que sur le canal de resultat prive (fd ou fichier) passe par probe.py.
- Les print() du code etudiant sont captures/jetes (fd 1/2 deja rediriges vers DEVNULL).
- N'emet jamais error_kind='timeout' : le timeout dur est gere exclusivement par le superviseur.
"""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import json
import os
import sys
from pathlib import Path

MAX_RESULT_BYTES = 8192
MAX_VALUE_CHARS = 200
_STDLIB_NAMES = getattr(sys, "stdlib_module_names", frozenset())


def _encode_payload(payload: dict) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_RESULT_BYTES:
        fallback = {"ok": False, "value": None, "exception": "ResultTooLarge", "error_kind": "infra"}
        return json.dumps(fallback, ensure_ascii=False).encode("utf-8")
    return raw


def _write_all_fd(fd_num: int, data: bytes) -> None:
    view = memoryview(data)
    try:
        while view:
            written = os.write(fd_num, view)
            if written <= 0:
                break
            view = view[written:]
    finally:
        try:
            os.close(fd_num)
        except OSError:
            pass


def _write_result(channel: tuple[str, object], payload: dict) -> None:
    data = _encode_payload(payload)
    kind, target = channel
    if kind == "fd":
        _write_all_fd(int(target), data)  # type: ignore[arg-type]
    else:
        Path(str(target)).write_bytes(data)


def _is_system_or_installed_package(name: str) -> bool:
    """Detecte si `name` existe deja dans stdlib, builtins, sys.modules ou site-packages."""
    if not name:
        return False
    if name in sys.modules or name in sys.builtin_module_names or name in _STDLIB_NAMES:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _is_target_load_oserror(exc: OSError, module_path: Path) -> bool:
    """True si l'OSError concerne directement la lecture/absence du fichier cible lui-meme."""
    if not exc.filename:
        return False
    try:
        return Path(exc.filename).resolve() == module_path
    except OSError:
        return str(exc.filename) == str(module_path)


def _load_student_module(module_path: Path, workspace_root: Path):
    """Charge le module etudiant en une seule execution sans masquer stdlib ni dependances."""
    full_mod_name: str | None = None
    rel_parts: list[str] = []
    try:
        rel = module_path.relative_to(workspace_root)
        rel_parts = list(rel.with_suffix("").parts)
        if rel_parts and all(part.isidentifier() for part in rel_parts):
            full_mod_name = ".".join(rel_parts)
    except ValueError:
        full_mod_name = None

    # A evaluer AVANT d'ajouter /workspace (ou le dossier parent) en fin de sys.path
    collides_with_system = bool(rel_parts) and _is_system_or_installed_package(rel_parts[0])

    # Ajoute /workspace et le dossier parent EN FIN de sys.path (jamais devant stdlib/site-packages)
    ws_str = str(workspace_root)
    if workspace_root.exists() and ws_str not in sys.path:
        sys.path.append(ws_str)
    parent_str = str(module_path.parent)
    if parent_str != ws_str and parent_str not in sys.path:
        sys.path.append(parent_str)

    mod = None
    if full_mod_name is not None and not collides_with_system:
        package_prefixes = {
            ".".join(rel_parts[: i + 1]) for i in range(len(rel_parts))
        }
        try:
            mod = importlib.import_module(full_mod_name)
        except ModuleNotFoundError as exc:
            # Ne bascule sur spec_from_file_location que si le module cible lui-meme est introuvable
            if exc.name not in package_prefixes:
                raise
            mod = None

    if mod is None:
        spec = importlib.util.spec_from_file_location("student_module", str(module_path))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    return mod



def _trusted_main() -> int:
    """Worker de confiance : execute le code etudiant dans un processus distinct."""
    import ctypes
    import select
    import signal
    import subprocess

    if len(sys.argv) != 6:
        return 2

    raw_target, func_name, raw_args, raw_timeout = sys.argv[2:]
    try:
        timeout_sec = int(raw_timeout)
        args = json.loads(raw_args)
    except (ValueError, TypeError, json.JSONDecodeError):
        return 2

    if (
        timeout_sec <= 0
        or timeout_sec > 30
        or not func_name.isidentifier()
        or not isinstance(args, list)
        or len(raw_args.encode("utf-8")) > 65536
    ):
        return 2

    # Le descripteur final 3 reste exclusivement au worker de confiance.
    try:
        os.fstat(3)
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        if libc.prctl(4, 0, 0, 0, 0) != 0:
            return 2

        # Verifie l'identite et les privileges reels du worker apres exec Python.
        if (
            os.getuid() != 0
            or os.geteuid() != 0
            or os.getgid() != 0
            or os.getegid() != 0
            or os.getgroups()
        ):
            return 2

        status = Path("/proc/self/status").read_text(encoding="utf-8")
        fields = {}
        for line in status.splitlines():
            if line.startswith((
                "CapEff:", "CapPrm:", "CapInh:", "CapAmb:", "NoNewPrivs:"
            )):
                key, value = line.split(":", 1)
                fields[key] = value.strip()

        expected_caps = 0xE0
        try:
            if (
                int(fields.get("CapEff", ""), 16) != expected_caps
                or int(fields.get("CapPrm", ""), 16) != expected_caps
                or int(fields.get("CapInh", ""), 16) != 0
                or int(fields.get("CapAmb", ""), 16) != 0
                or fields.get("NoNewPrivs") != "1"
            ):
                return 2
        except ValueError:
            return 2
    except Exception:
        return 2

    module_path = Path(raw_target).resolve()
    workspace_root = Path("/workspace").resolve()

    if not module_path.is_file() or workspace_root not in module_path.parents:
        _write_all_fd(3, _encode_payload({
            "ok": False, "value": None,
            "exception": "ModuleLoadError", "error_kind": "infra",
        }))
        return 0

    read_fd, write_fd = os.pipe()

    def _student_preexec() -> None:
        import resource

        os.setsid()
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)

        for name, value in (
            ("RLIMIT_CORE", 0),
            ("RLIMIT_FSIZE", 1024 * 1024),
            ("RLIMIT_NOFILE", 64),
            ("RLIMIT_CPU", timeout_sec + 1),
        ):
            limit_id = getattr(resource, name)
            resource.setrlimit(limit_id, (value, value))

        if libc.prctl(38, 1, 0, 0, 0) != 0:
            os._exit(126)

        status = Path("/proc/self/status").read_text(encoding="utf-8")
        caps = {}
        for line in status.splitlines():
            if line.startswith(("CapEff:", "CapPrm:", "CapInh:", "CapAmb:")):
                key, value = line.split(":", 1)
                caps[key] = int(value.strip(), 16)

        if (
            os.getuid() != 65534
            or os.geteuid() != 65534
            or os.getgid() != 65534
            or os.getegid() != 65534
            or os.getgroups()
            or any(caps.get(key) != 0 for key in (
                "CapEff", "CapPrm", "CapInh", "CapAmb"
            ))
        ):
            os._exit(126)

        # Seul le descripteur intermediaire 4 est conserve.
        if write_fd != 4:
            os.dup2(write_fd, 4, inheritable=True)
            os.close(write_fd)
        else:
            os.set_inheritable(4, True)

    try:
        proc = subprocess.Popen(
            [
                sys.executable, "-I", str(Path(__file__).resolve()),
                raw_target, func_name, raw_args, "fd:4",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            pass_fds=(write_fd,),
            cwd=str(workspace_root),
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            preexec_fn=_student_preexec,
        )
    except Exception:
        os.close(read_fd)
        os.close(write_fd)
        _write_all_fd(3, _encode_payload({
            "ok": False, "value": None,
            "exception": "SandboxError", "error_kind": "infra",
        }))
        return 0

    os.close(write_fd)

    try:
        try:
            proc.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait()
            _write_all_fd(3, _encode_payload({
                "ok": False, "value": None,
                "exception": "TimeoutError", "error_kind": "timeout",
            }))
            return 0

        # Termine les descendants qui seraient restes dans le groupe etudiant.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass

        readable, _, _ = select.select([read_fd], [], [], 1.0)
        raw = os.read(read_fd, MAX_RESULT_BYTES + 1) if readable else b""
    finally:
        os.close(read_fd)

    if proc.returncode != 0 or not raw or len(raw) > MAX_RESULT_BYTES:
        payload = {
            "ok": False, "value": None,
            "exception": "SandboxError", "error_kind": "infra",
        }
    else:
        try:
            child = json.loads(raw.decode("utf-8"))
            if not isinstance(child, dict) or not isinstance(child.get("ok"), bool):
                raise ValueError("Invalid child result")

            if child["ok"]:
                value = child.get("value")
                if value is not None and (
                    not isinstance(value, str) or len(value) > MAX_VALUE_CHARS
                ):
                    raise ValueError("Invalid child value")
                payload = {"ok": True, "value": value, "exception": None}
            else:
                exc = child.get("exception")
                if not isinstance(exc, str) or not exc.strip():
                    exc = "StudentError"
                payload = {
                    "ok": False, "value": None,
                    "exception": exc[:120], "error_kind": "student",
                }
        except (ValueError, TypeError, UnicodeDecodeError):
            payload = {
                "ok": False, "value": None,
                "exception": "SandboxError", "error_kind": "infra",
            }

    _write_all_fd(3, _encode_payload(payload))
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--trusted":
        return _trusted_main()

    if len(sys.argv) < 5:
        return 2

    raw_target = sys.argv[1]
    func_name = sys.argv[2]
    raw_args = sys.argv[3]
    channel_spec = sys.argv[4]

    if channel_spec.startswith("fd:"):
        try:
            fd_num = int(channel_spec[3:])
            if fd_num < 3:
                return 2
            channel: tuple[str, object] = ("fd", fd_num)
        except ValueError:
            return 2
    elif channel_spec.startswith("file:"):
        file_path = channel_spec[5:]
        if not file_path or "\x00" in file_path:
            return 2
        channel = ("file", file_path)
    else:
        return 2

    if not raw_target or "\x00" in raw_target or not func_name or not func_name.isidentifier():
        _write_result(channel, {"ok": False, "value": None, "exception": "InvalidProbeArgs", "error_kind": "infra"})
        return 0

    try:
        args = json.loads(raw_args)
    except (json.JSONDecodeError, ValueError, TypeError):
        _write_result(channel, {"ok": False, "value": None, "exception": "InvalidProbeArgs", "error_kind": "infra"})
        return 0
    if not isinstance(args, list):
        _write_result(channel, {"ok": False, "value": None, "exception": "InvalidProbeArgs", "error_kind": "infra"})
        return 0

    module_path = Path(raw_target).resolve()
    workspace_root = Path("/workspace").resolve()
    if workspace_root.exists() and workspace_root not in module_path.parents and module_path != workspace_root:
        _write_result(channel, {"ok": False, "value": None, "exception": "InvalidTargetPath", "error_kind": "infra"})
        return 0

    if not module_path.exists() or not module_path.is_file():
        _write_result(channel, {"ok": False, "value": None, "exception": "ModuleLoadError", "error_kind": "infra"})
        return 0

    try:
        with module_path.open("rb"):
            pass
    except OSError:
        _write_result(channel, {"ok": False, "value": None, "exception": "ModuleLoadError", "error_kind": "infra"})
        return 0

    devnull = open(os.devnull, "r", encoding="utf-8")
    sys.stdin = devnull
    captured_stdout = io.StringIO()
    try:
        # 1. Chargement du module etudiant (separe de l'appel de fonction)
        try:
            with contextlib.redirect_stdout(captured_stdout):
                mod = _load_student_module(module_path, workspace_root)
        except OSError as exc:
            if _is_target_load_oserror(exc, module_path):
                _write_result(
                    channel,
                    {"ok": False, "value": None, "exception": "ModuleLoadError", "error_kind": "infra"},
                )
                return 0
            _write_result(
                channel,
                {"ok": False, "value": None, "exception": type(exc).__name__, "error_kind": "student"},
            )
            return 0
        except Exception as exc:
            _write_result(
                channel,
                {"ok": False, "value": None, "exception": type(exc).__name__, "error_kind": "student"},
            )
            return 0

        if mod is None:
            _write_result(channel, {"ok": False, "value": None, "exception": "ModuleLoadError", "error_kind": "infra"})
            return 0

        # 2. Resolution et appel de la fonction etudiante
        try:
            with contextlib.redirect_stdout(captured_stdout):
                if not hasattr(mod, func_name):
                    _write_result(
                        channel,
                        {"ok": False, "value": None, "exception": "AttributeError", "error_kind": "student"},
                    )
                    return 0

                fn = getattr(mod, func_name)
                result = fn(*args)
        except Exception as exc:
            _write_result(
                channel,
                {"ok": False, "value": None, "exception": type(exc).__name__, "error_kind": "student"},
            )
            return 0

        if isinstance(result, float):
            formatted_value = str(round(result, 2))
        else:
            formatted_value = repr(result)[:MAX_VALUE_CHARS]

        _write_result(channel, {"ok": True, "value": formatted_value, "exception": None})
        return 0
    finally:
        devnull.close()


if __name__ == "__main__":
    raise SystemExit(main())
