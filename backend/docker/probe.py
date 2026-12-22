"""Script execute UNIQUEMENT a l'interieur du conteneur Docker sandbox.
Il importe un fichier Python de l'etudiant et appelle une fonction avec des arguments precis
pour calculer la vraie reponse par execution (jamais devinee par un LLM).

Usage interne :
    python /opt/codecheck/probe.py /workspace/stats.py moyenne "[[10, 14, 16]]" 3
"""
import contextlib
import importlib.util
import io
import json
import os
import signal
import sys
from pathlib import Path

MARKER = "___CODECHECK_PROBE_JSON___"


def _timeout_handler(_signum, _frame):
    raise TimeoutError("ProbeTimeout")


def _emit(payload: dict) -> None:
    # On ecrit toujours sur le vrai stdout avec un marqueur clair
    sys.stdout.write(f"\n{MARKER}\n{json.dumps(payload, ensure_ascii=False)}\n")
    sys.stdout.flush()


def main() -> None:
    if len(sys.argv) < 4:
        _emit({"ok": False, "value": None, "exception": "InvalidProbeArgs"})
        return

    module_path = Path(sys.argv[1]).resolve()
    func_name = sys.argv[2]
    args = json.loads(sys.argv[3])
    timeout_sec = int(sys.argv[4]) if len(sys.argv) > 4 else 3

    # Verifie qu'on ne sort pas du dossier /workspace (protection contre path traversal)
    workspace_root = Path("/workspace").resolve()
    if workspace_root.exists() and workspace_root not in module_path.parents and module_path != workspace_root:
        _emit({"ok": False, "value": None, "exception": "InvalidTargetPath"})
        return

    # Redirige stdin vers devnull pour eviter qu'un input() bloque le script
    devnull = open(os.devnull, "r", encoding="utf-8")
    sys.stdin = devnull

    # Coupe toute boucle infinie sous Linux (dans le conteneur Docker)
    if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, _timeout_handler)
        signal.alarm(timeout_sec)

    captured_stdout = io.StringIO()
    try:
        # On capture les print() eventuels de l'etudiant pour ne pas casser notre sortie JSON
        with contextlib.redirect_stdout(captured_stdout):
            spec = importlib.util.spec_from_file_location("student_module", str(module_path))
            if spec is None or spec.loader is None:
                _emit({"ok": False, "value": None, "exception": "ModuleLoadError"})
                return
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            if not hasattr(mod, func_name):
                _emit({"ok": False, "value": None, "exception": "AttributeError"})
                return

            fn = getattr(mod, func_name)
            result = fn(*args)

        # Arrondi propre si float pour eviter les 13.333333333333334 illisibles dans les QCM
        if isinstance(result, float):
            formatted_value = str(round(result, 2))
        else:
            formatted_value = repr(result)[:200]

        _emit({"ok": True, "value": formatted_value, "exception": None})
    except Exception as exc:
        _emit({"ok": False, "value": None, "exception": type(exc).__name__})
    finally:
        if hasattr(signal, "SIGALRM"):
            signal.alarm(0)
        devnull.close()


if __name__ == "__main__":
    main()
