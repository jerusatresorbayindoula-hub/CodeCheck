"""Service de regroupement deterministe des anomalies par cause racine (Spec 02 #12 — 0 LLM)."""

from __future__ import annotations

import re
from typing import Any

_EXCEPTION_RE = re.compile(r"\b([A-Z][A-Za-z0-9]*(?:Error|Exception))\b")

_HINTS_BY_EXCEPTION: dict[str, tuple[str, str]] = {
    "ZeroDivisionError": (
        "Division par zéro détectée (souvent une liste ou un dénominateur vide non vérifié).",
        "Ajoutez une garde `if not ...:` avant la division et levez l'exception attendue (ex. `ValueError`).",
    ),
    "ValueError": (
        "Valeur d'entrée invalide ou exception `ValueError` non gérée/non levée comme attendu.",
        "Vérifiez les bornes et cas limites demandés dans l'énoncé (liste vide, valeurs négatives).",
    ),
    "TypeError": (
        "Incompatibilité de types lors d'un calcul ou d'un appel de fonction.",
        "Contrôlez les types des paramètres (ex. `None`, `int` vs `str`) avant opération.",
    ),
    "IndexError": (
        "Accès à un indice hors des bornes d'une liste ou séquence.",
        "Vérifiez la taille de la collection (`len(...)`) et les indices de début/fin de boucle.",
    ),
    "KeyError": (
        "Accès à une clé absente d'un dictionnaire.",
        "Utilisez `.get(cle, defaut)` ou vérifiez `if cle in dico:` avant la lecture.",
    ),
    "AssertionError": (
        "La valeur retournée par votre fonction ne correspond pas au résultat attendu par le test.",
        "Comparez pas à pas le résultat retourné et la valeur attendue (arrondi, bornes `<=` vs `<`, ordre).",
    ),
    "SyntaxError": (
        "Erreur de syntaxe empêchant la compilation ou le chargement du module.",
        "Vérifiez les délimiteurs (parenthèses, accolades, deux-points, points-virgules ou indentation) autour de la ligne indiquée.",
    ),
}


def _extract_exception_type(error_text: str) -> str:
    raw = error_text or ""
    # B45 : si le message contient `obtenu ...`, extraire en priorite l'exception reellement obtenue
    got_match = re.search(r"obtenu\s+(.+)$", raw, flags=re.IGNORECASE)
    if got_match:
        got_part = got_match.group(1)
        m_got = _EXCEPTION_RE.search(got_part)
        if m_got:
            return m_got.group(1)
        return "AssertionError"
    m = _EXCEPTION_RE.search(raw)
    if m:
        return m.group(1)
    if "attendu" in raw.lower() or "assert" in raw.lower():
        return "AssertionError"
    return "ExecutionError"


def group_test_anomalies(test_errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Regroupe de maniere 100 % deterministe les tests en echec par triplet (exception, fichier, ligne)."""
    clusters: dict[tuple[str, str, int | None], dict[str, Any]] = {}

    for err in test_errors or []:
        if not isinstance(err, dict):
            continue
        test_name = str(err.get("test") or "test_public").strip()
        file_path = str(err.get("file") or "module.py").strip() or "module.py"
        raw_line = err.get("line")
        line_no = (
            raw_line
            if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line > 0
            else None
        )
        raw_msg = str(err.get("error") or "Échec d'exécution").strip()
        exc_type = _extract_exception_type(raw_msg)

        key = (exc_type, file_path, line_no)
        if key not in clusters:
            root_cause, hint = _HINTS_BY_EXCEPTION.get(
                exc_type,
                (
                    f"Erreur `{exc_type}` rencontrée lors de l'exécution des tests publics.",
                    "Relisez le message d'erreur exact et testez votre fonction sur un cas minimal.",
                ),
            )
            loc = f" ligne {line_no}" if line_no else ""
            clusters[key] = {
                "cluster_id": f"{exc_type}:{file_path}:{line_no or 0}",
                "exception_type": exc_type,
                "cluster_title_fr": f"{exc_type} dans `{file_path}`{loc}",
                "file_path": file_path,
                "line_number": line_no,
                "affected_tests": [],
                "count": 0,
                "sample_error": raw_msg[:260],
                "root_cause_fr": root_cause,
                "hint_fr": hint,
            }

        grp = clusters[key]
        if test_name not in grp["affected_tests"]:
            grp["affected_tests"].append(test_name)
        grp["count"] += 1

    ordered = sorted(clusters.values(), key=lambda c: (-c["count"], c["file_path"], c["line_number"] or 0))
    return ordered
