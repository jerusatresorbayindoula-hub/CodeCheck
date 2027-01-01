"""Script execute UNIQUEMENT a l'interieur du conteneur Docker sandbox (ou mode test borne).
Il importe un fichier Python de l'etudiant dans un sous-processus enfant depourvu du marqueur
nonce, appelle la fonction cible avec des arguments precis, puis le processus parent de
confiance emet la sortie JSON signee par `CODECHECK_PROBE_MARKER`.

Usage interne :
    python /opt/codecheck/probe.py /workspace/stats.py moyenne "[[10, 14, 16]]" 3
"""
import contextlib
import importlib
import importlib.util
import io
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_MARKER = "___CODECHECK_PROBE_JSON___"


def _emit(marker: str, payload: dict) -> None:
    sys.stdout.write(f"\n{marker}\n{json.dumps(payload, ensure_ascii=False)}\n")
    sys.stdout.flush()


def _timeout_handler(_signum, _frame):
    raise TimeoutError("ProbeTimeout")


def _allowed_roots() -> list[Path]:
    workspace = Path("/workspace")
    if workspace.exists():
        return [workspace.resolve()]
    env_root = os.environ.get("CODECHECK_WORKSPACE_ROOT", "").strip()
    if env_root:
        return [Path(env_root).resolve()]
    roots = [Path.cwd().resolve()]
    try:
        tmp_root = Path(tempfile.gettempdir()).resolve()
        if tmp_root not in roots:
            roots.append(tmp_root)
    except OSError:
        pass
    return roots


def _resolve_target_path(raw_target: str) -> tuple[Path | None, Path | None, str | None]:
    """Valide le chemin cible (sans lien symbolique ni sortie hors workspace autorise — A52)."""
    if not raw_target or "\x00" in raw_target:
        return None, None, "InvalidTargetPath"

    raw_path = Path(raw_target)
    if not raw_path.is_absolute():
        roots = _allowed_roots()
        raw_path = roots[0] / raw_path

    if raw_path.is_symlink():
        return None, None, "InvalidTargetPath"

    if not raw_path.exists():
        return None, None, "TargetFileNotFoundError"

    try:
        resolved = raw_path.resolve(strict=True)
    except OSError:
        return None, None, "InvalidTargetPath"

    if not resolved.is_file() or resolved.suffix.lower() != ".py":
        return None, None, "InvalidTargetPath"

    matched_root: Path | None = None
    for root in _allowed_roots():
        if resolved.is_relative_to(root):
            matched_root = root
            break
    if matched_root is None:
        return None, None, "InvalidTargetPath"

    # Verifie qu'aucun dossier parent entre matched_root et raw_path n'est un lien symbolique
    try:
        check_path = raw_path
        while check_path != matched_root and check_path != check_path.parent:
            if check_path.is_symlink():
                return None, None, "InvalidTargetPath"
            check_path = check_path.parent
    except OSError:
        return None, None, "InvalidTargetPath"

    return resolved, matched_root, None


def _format_result(result: object) -> str:
    """Formate le resultat sans detruire les petits flottants ni casser ast.literal_eval (A54)."""
    if isinstance(result, float):
        if math.isnan(result) or math.isinf(result):
            return repr(result)
        if result != 0.0 and abs(result) < 0.01:
            return str(round(result, 6)) if abs(result) >= 1e-6 else repr(result)
        return str(round(result, 2))
    return repr(result)[:8192]


def _run_worker(argv: list[str]) -> None:
    """Processus enfant isole : ne recoit JAMAIS CODECHECK_PROBE_MARKER dans son environnement."""
    if len(argv) < 5:
        sys.stdout.write(json.dumps({"ok": False, "value": None, "exception": "InvalidProbeArgs"}) + "\n")
        sys.stdout.flush()
        return

    module_path = Path(argv[0])
    workspace_root = Path(argv[1])
    func_name = argv[2]
    args = json.loads(argv[3])
    timeout_sec = int(argv[4]) if len(argv) > 4 else 3

    # Sauvegarde fd 1 reel pour le JSON final, puis redirige fd 1 vers devnull pendant le code etudiant
    real_fd = os.dup(1)
    devnull_r = open(os.devnull, "r", encoding="utf-8")
    devnull_w = open(os.devnull, "w", encoding="utf-8")
    sys.stdin = devnull_r

    def _write_worker_payload(payload: dict) -> None:
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        os.write(real_fd, raw)

    if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, _timeout_handler)
        signal.alarm(timeout_sec)

    captured_stdout = io.StringIO()
    try:
        os.dup2(devnull_w.fileno(), 1)

        if str(workspace_root) not in sys.path:
            sys.path.insert(0, str(workspace_root))
        parent_str = str(module_path.parent)
        if parent_str not in sys.path:
            sys.path.insert(0, parent_str)

        with contextlib.redirect_stdout(captured_stdout):
            mod = None
            stdlib_names = getattr(sys, "stdlib_module_names", frozenset())
            try:
                rel = module_path.relative_to(workspace_root)
                rel_parts = list(rel.with_suffix("").parts)
                if (
                    rel_parts
                    and all(part.isidentifier() for part in rel_parts)
                    and rel_parts[0] not in stdlib_names
                    and rel_parts[0] not in sys.modules
                ):
                    mod = importlib.import_module(".".join(rel_parts))
            except (ValueError, ImportError):
                mod = None

            if mod is None:
                spec = importlib.util.spec_from_file_location("student_module", str(module_path))
                if spec is None or spec.loader is None:
                    _write_worker_payload({"ok": False, "value": None, "exception": "ModuleLoadError"})
                    return
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)

            if not hasattr(mod, func_name):
                _write_worker_payload({"ok": False, "value": None, "exception": "AttributeError"})
                return

            fn = getattr(mod, func_name)
            result = fn(*args)

        formatted_value = _format_result(result)
        _write_worker_payload({"ok": True, "value": formatted_value, "exception": None})
    except (Exception, SystemExit) as exc:
        _write_worker_payload({"ok": False, "value": None, "exception": type(exc).__name__})
    finally:
        if hasattr(signal, "SIGALRM"):
            signal.alarm(0)
        try:
            os.close(real_fd)
        except OSError:
            pass
        devnull_r.close()
        devnull_w.close()


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "--worker":
        _run_worker(sys.argv[2:])
        return

    # A02 : le marqueur aleatoire reste strictement local au parent et est retire avant tout fork/spawn
    marker = os.environ.pop("CODECHECK_PROBE_MARKER", DEFAULT_MARKER) or DEFAULT_MARKER

    if len(sys.argv) < 4:
        _emit(marker, {"ok": False, "value": None, "exception": "InvalidProbeArgs"})
        return

    raw_target = sys.argv[1]
    func_name = sys.argv[2]
    args_json = sys.argv[3]
    try:
        parsed_args = json.loads(args_json)
        if not isinstance(parsed_args, list):
            _emit(marker, {"ok": False, "value": None, "exception": "InvalidProbeArgs"})
            return
        timeout_sec = max(1, min(30, int(sys.argv[4]) if len(sys.argv) > 4 else 3))
    except (ValueError, TypeError):
        _emit(marker, {"ok": False, "value": None, "exception": "InvalidProbeArgs"})
        return

    module_path, workspace_root, path_err = _resolve_target_path(raw_target)
    if path_err or module_path is None or workspace_root is None:
        _emit(marker, {"ok": False, "value": None, "exception": path_err or "InvalidTargetPath"})
        return

    child_env = {k: v for k, v in os.environ.items() if k != "CODECHECK_PROBE_MARKER"}
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        str(module_path),
        str(workspace_root),
        func_name,
        args_json,
        str(timeout_sec),
    ]
    try:
        proc = subprocess.run(
            child_cmd,
            env=child_env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec + 2,
        )
    except subprocess.TimeoutExpired:
        _emit(marker, {"ok": False, "value": None, "exception": "TimeoutError"})
        return
    except Exception:
        _emit(marker, {"ok": False, "value": None, "exception": "SandboxError"})
        return

    if proc.returncode != 0:
        _emit(marker, {"ok": False, "value": None, "exception": "ExecutionError"})
        return

    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if not lines:
        _emit(marker, {"ok": False, "value": None, "exception": "ExecutionError"})
        return

    try:
        payload = json.loads(lines[-1])
        if not isinstance(payload, dict) or "ok" not in payload:
            raise ValueError("Invalid worker JSON")
    except (json.JSONDecodeError, ValueError):
        _emit(marker, {"ok": False, "value": None, "exception": "ExecutionError"})
        return

    _emit(marker, payload)


if __name__ == "__main__":
    main()
