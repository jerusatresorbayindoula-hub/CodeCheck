"""Evaluateur de cas de test cote serveur (note infalsifiable — Etape 4).

Principe fondamental :
- Le conteneur Docker execute UNIQUEMENT la fonction de l'etudiant via probe.py.
- Les valeurs attendues n'entrent JAMAIS dans le conteneur.
- La comparaison (obtenu == attendu) se fait strictement sur le serveur hote.
- Un depot falsifie qui ecrit /tmp/report.json ou appelle os._exit(0) obtient 0/N.
"""

import ast
import json
import math
import os
import shutil
import tempfile
from pathlib import Path

from app.analysis.multilang_analyzer import analyze_source
from app.languages.base import LanguageAdapter
from app.languages.registry import allowed_extensions_for_language, normalize_language
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

_SKIP_SCAN_DIRS = {
    ".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv",
    "target", ".dart_tool", "vendor", "tests", "test", "tests_publics", "tests_caches",
}
_RESERVED_INFRA_EXCEPTIONS = frozenset(
    {"SandboxError", "ModuleLoadError", "InvalidTargetPath", "InvalidProbeArgs", "ResultTooLarge"}
)
_INFRA_EXCEPTIONS = _RESERVED_INFRA_EXCEPTIONS | frozenset({"FileNotFoundError"})


def classify_probe_error(probe_result: dict) -> str | None:
    """Retourne 'infra', 'timeout', 'student' pour un resultat ok=False, ou None si ok=True.
    Fail-closed : tout ok non-booleen, error_kind inconnu ou nom d'exception reserve -> 'infra'.
    """
    if not isinstance(probe_result, dict):
        return "infra"
    ok = probe_result.get("ok")
    if ok is True:
        return None
    if ok is not False:
        return "infra"

    exc_name = str(probe_result.get("exception") or "").strip()
    if exc_name in _RESERVED_INFRA_EXCEPTIONS:
        return "infra"

    raw_kind = probe_result.get("error_kind")
    if raw_kind is not None:
        if isinstance(raw_kind, str) and raw_kind in {"infra", "timeout", "student"}:
            return raw_kind
        return "infra"

    if exc_name in _INFRA_EXCEPTIONS:
        return "infra"
    if exc_name == "TimeoutError":
        return "timeout"
    return "student"


def is_usable_student_probe(probe_result: dict) -> bool:
    """Retourne True uniquement pour une vraie execution etudiante (ok=True ou exception metier)."""
    return classify_probe_error(probe_result) in (None, "student")


# Alias interne pour retrocompatibilite
_classify_probe_error = classify_probe_error


def _is_test_source_filename(lname: str) -> bool:
    return (
        lname.startswith("test_")
        or lname.endswith("_test.py")
        or lname.endswith(".test.js")
        or lname.endswith(".test.mjs")
        or lname.endswith(".spec.js")
        or lname.endswith("test.java")
        or lname.endswith("test.php")
        or lname.endswith("_test.dart")
    )


def build_function_file_map(repo_dir: Path, language: str = "python") -> dict[str, str]:
    """Scanne tous les fichiers source non-tests du depot (tous sous-dossiers)
    et retourne {nom_fonction: chemin_relatif_posix}.
    Ignore strictement les liens symboliques.
    """
    fn_map: dict[str, str] = {}
    if not repo_dir.exists() or not repo_dir.is_dir():
        return fn_map

    lang = normalize_language(language)
    exts = allowed_extensions_for_language(lang)
    repo_root = repo_dir.resolve()
    candidates: list[Path] = []
    for ext in exts:
        candidates.extend(repo_dir.rglob(f"*{ext}"))

    for path in sorted(set(candidates)):
        rel_parts = path.relative_to(repo_dir).parts
        if any(part in _SKIP_SCAN_DIRS for part in rel_parts):
            continue
        if _is_test_source_filename(path.name.lower()):
            continue
        if path.is_symlink():
            continue
        if any(p.is_symlink() for p in path.parents if p != repo_dir and repo_dir in p.parents):
            continue
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(repo_root):
                continue
            source = resolved.read_text(encoding="utf-8", errors="ignore")
            rel = path.relative_to(repo_dir).as_posix()
            for fn in analyze_source(source, rel, language=lang):
                fn_name = fn.get("name")
                if fn_name and fn_name not in fn_map:
                    fn_map[fn_name] = rel
        except (OSError, SyntaxError):
            continue
    return fn_map


def resolve_target_file_in_repo(
    repo_dir: Path,
    configured_target: str | None,
    cases: list[dict] | None = None,
    language: str = "python",
) -> str | None:
    """Resout le fichier principal a analyser (mono ou multi-langages) :
    - Si un fichier explicite existe dans le depot, on le garde.
    - Sinon (mode 'auto' ou fichier deplace dans un sous-dossier), on detecte automatiquement
      le fichier qui definit le plus de fonctions demandees dans `cases` (ou le 1er module analysable).
    """
    lang = normalize_language(language)
    exts = allowed_extensions_for_language(lang)
    raw = (configured_target or "").strip()
    if raw and raw.lower() != "auto":
        try:
            safe_rel = normalize_safe_relpath(raw, require_py=False, allowed_extensions=exts)
            candidate = repo_dir / safe_rel
            if candidate.exists() and not candidate.is_symlink():
                return safe_rel
        except ValueError:
            pass

    fn_map = build_function_file_map(repo_dir, language=lang)
    if not fn_map:
        return None

    case_fns = [str(c.get("function") or "").strip() for c in (cases or []) if isinstance(c, dict)]
    if case_fns:
        votes: dict[str, int] = {}
        for fn in case_fns:
            f_path = fn_map.get(fn)
            if f_path:
                votes[f_path] = votes.get(f_path, 0) + 1
        if votes:
            return max(votes.items(), key=lambda kv: (kv[1], -len(kv[0])))[0]

    return next(iter(fn_map.values()), None)


def _parse_python_value(raw: object) -> tuple[bool, object]:
    if not isinstance(raw, str):
        return True, raw
    text = raw.strip()
    try:
        return True, ast.literal_eval(text)
    except (ValueError, SyntaxError):
        pass
    try:
        return True, json.loads(text)
    except (ValueError, TypeError):
        pass
    return False, text


def _unwrap_single_quotes(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in {"'", '"'}:
        return s[1:-1]
    return s


def values_match(probe_result: dict, expected: object, is_exception: bool = False) -> bool:
    """Compare de maniere deterministe le resultat de la sonde avec la valeur attendue."""
    if is_exception:
        if probe_result.get("ok"):
            return False
        err_kind = _classify_probe_error(probe_result)
        # Les pannes techniques et les timeouts reels de sandbox ne valident jamais une reponse
        if err_kind in {"infra", "timeout"}:
            return False
        return str(probe_result.get("exception") or "").strip() == str(expected).strip()

    if not probe_result.get("ok"):
        return False

    actual_raw = probe_result.get("value")
    ok_a, val_a = _parse_python_value(actual_raw)
    ok_e, val_e = _parse_python_value(expected)

    if ok_a and ok_e:
        # B27 : un booleen (True/False) n'est jamais egal a un entier/flottant (1/0)
        if isinstance(val_a, bool) != isinstance(val_e, bool):
            return False
        # Comparaison numerique avec tolerance (ex. 13.33 vs 13.3333 ou 15 vs 15.0)
        if (
            isinstance(val_a, (int, float))
            and isinstance(val_e, (int, float))
            and not isinstance(val_a, bool)
            and not isinstance(val_e, bool)
        ):
            return math.isclose(float(val_a), float(val_e), rel_tol=1e-2, abs_tol=1e-2)
        return val_a == val_e

    if isinstance(actual_raw, str) and isinstance(expected, str):
        if actual_raw.strip() == expected.strip():
            return True
        if _unwrap_single_quotes(actual_raw) == _unwrap_single_quotes(expected):
            return True

    return str(actual_raw).strip() == str(expected).strip()


def evaluate_cases_server_side(
    adapter: LanguageAdapter,
    repo_dir: Path,
    target_file: str,
    cases: list[dict],
) -> dict:
    """Execute chaque cas dans la sandbox via call_function (run_probe) et compare cote serveur."""
    if not cases:
        return {
            "status": "ok",
            "passed": 0,
            "failed": 0,
            "total": 0,
            "error": None,
            "test_errors": [],
            "case_results": [],
        }

    passed = 0
    failed = 0
    timeouts = 0
    test_errors: list[dict] = []
    case_results: list[dict] = []
    adapter_lang = normalize_language(getattr(adapter, "language", "python"))
    fn_file_map = build_function_file_map(repo_dir, language=adapter_lang)
    auto_mode = not target_file or target_file.strip().lower() == "auto"

    for idx, case in enumerate(cases, start=1):
        func_name = str(case.get("function") or "").strip()
        args = case.get("args")
        if not isinstance(args, list):
            args = []
        expected = case.get("expected")
        is_exc = bool(case.get("is_exception", False))
        case_name = str(case.get("name") or f"cas_{idx}_{func_name}")
        raw_req_id = case.get("requirement_id")
        req_id = raw_req_id.strip() if isinstance(raw_req_id, str) and raw_req_id.strip() else None

        # En mode auto ou multi-dossiers, trouve automatiquement le fichier exact definissant `func_name`
        effective_target = target_file
        if auto_mode or (func_name in fn_file_map and not (repo_dir / target_file).exists()):
            effective_target = fn_file_map.get(func_name) or target_file
        elif func_name in fn_file_map:
            # Si le fichier cible existe mais ne definit pas `func_name`, on sonde le module qui la definit !
            target_norm = target_file.replace("\\", "/").lstrip("./")
            if fn_file_map[func_name] != target_norm:
                try:
                    t_src = (repo_dir / target_norm).read_text(encoding="utf-8", errors="ignore")
                    defined_in_target = {
                        fn["name"] for fn in analyze_source(t_src, target_norm, language=adapter_lang)
                    }
                    if func_name not in defined_in_target:
                        effective_target = fn_file_map[func_name]
                except (OSError, SyntaxError):
                    pass

        if not effective_target or effective_target.strip().lower() == "auto":
            probe = {
                "ok": False,
                "value": None,
                "exception": "FileNotFoundError",
                "error_kind": "infra",
            }
        else:
            probe = adapter.call_function(repo_dir, effective_target, func_name, args)
        probe_ok = bool(probe.get("ok"))
        probe_exc = probe.get("exception")
        probe_exc_name = str(probe_exc or "").strip()
        err_kind = _classify_probe_error(probe)
        safe_file = effective_target if effective_target and effective_target != "auto" else "auto"
        expected_label = f"exception {expected}" if is_exc else repr(expected)

        # 1. Erreurs d'infrastructure : jamais comptabilisees comme reussites
        if err_kind == "infra":
            failed += 1
            error_msg = f"{func_name}({', '.join(repr(a) for a in args)}) : attendu {expected_label}, obtenu {probe_exc}"
            test_errors.append(
                {
                    "test": case_name,
                    "file": safe_file,
                    "line": None,
                    "error": error_msg,
                }
            )
            case_results.append(
                {
                    "test": case_name,
                    "function": func_name,
                    "file": safe_file,
                    "outcome": "error",
                    "requirement_id": req_id,
                    "error": error_msg,
                }
            )
            continue

        # 2. Timeouts reels de la sandbox : toujours classes timeout, jamais reussites
        if err_kind == "timeout":
            timeouts += 1
            failed += 1
            error_msg = f"{func_name}({', '.join(repr(a) for a in args)}) : attendu {expected_label}, obtenu {probe_exc}"
            test_errors.append(
                {
                    "test": case_name,
                    "file": safe_file,
                    "line": None,
                    "error": error_msg,
                }
            )
            case_results.append(
                {
                    "test": case_name,
                    "function": func_name,
                    "file": safe_file,
                    "outcome": "timeout",
                    "requirement_id": req_id,
                    "error": error_msg,
                }
            )
            continue

        # 3. Resultat normal ou exception produite par le code teste (y compris TimeoutError metier)
        if values_match(probe, expected, is_exception=is_exc):
            passed += 1
            case_results.append(
                {
                    "test": case_name,
                    "function": func_name,
                    "file": safe_file,
                    "outcome": "passed",
                    "requirement_id": req_id,
                }
            )
        else:
            failed += 1
            got = probe.get("value") if probe_ok else probe_exc
            error_msg = f"{func_name}({', '.join(repr(a) for a in args)}) : attendu {expected_label}, obtenu {got}"
            test_errors.append(
                {
                    "test": case_name,
                    "file": safe_file,
                    "line": None,
                    "error": error_msg,
                }
            )
            case_results.append(
                {
                    "test": case_name,
                    "function": func_name,
                    "file": safe_file,
                    "outcome": "failed",
                    "requirement_id": req_id,
                    "error": error_msg,
                }
            )

    if timeouts == len(cases) and passed == 0:
        return {
            "status": "timeout",
            "passed": 0,
            "failed": failed,
            "total": len(cases),
            "error": "Délai d'exécution dépassé : boucle infinie probable dans le code soumis.",
            "test_errors": test_errors,
            "case_results": case_results,
        }

    return {
        "status": "ok",
        "passed": passed,
        "failed": failed,
        "total": len(cases),
        "error": None,
        "test_errors": test_errors,
        "case_results": case_results,
    }


def evaluate_hidden_cases_server_side(
    adapter: LanguageAdapter,
    modified_code: str,
    target_file: str,
    hidden_cases: list[dict],
    files_snapshot_json: str | None = None,
) -> dict:
    """Evalue le code modifie du defi via run_probe + comparaison serveur (ZERO fuite de logs).
    Reconstruit toute l'arborescence multi-dossiers du depot avant d'ecraser le fichier modifie.
    """
    adapter_lang = normalize_language(getattr(adapter, "language", "python"))
    exts = allowed_extensions_for_language(adapter_lang)
    safe_rel = normalize_safe_relpath(target_file, require_py=False, allowed_extensions=exts)

    tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_chal_cases_"))
    try:
        materialize_workspace_files(
            tmp_dir,
            files_snapshot_json=files_snapshot_json,
            override_relpath=safe_rel,
            override_content=modified_code,
            allowed_override_extensions=exts,
        )

        result = evaluate_cases_server_side(adapter, tmp_dir, safe_rel, hidden_cases)
        # Securite : ne renvoie JAMAIS les valeurs attendues ni les messages d'erreur des tests caches
        return {
            "status": result.get("status", "ok"),
            "passed": result.get("passed", 0),
            "total": result.get("total", len(hidden_cases)),
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
