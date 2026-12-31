"""Moteur deterministe de couverture des exigences en trois etats (zero LLM, zero Docker).

Etats possibles pour chaque exigence du cahier des charges :
- ``failed``     (``En échec``)     : au moins un test reellement rattache a
                                      l'exigence a echoue (``failed``, ``error``
                                      ou ``timeout``).
- ``verified``   (``Vérifiée``)     : l'exigence est verifiable automatiquement,
                                      la suite est validee par l'enseignant
                                      (``test_suite_status == "validated"``),
                                      l'execution Docker s'est terminee avec
                                      ``execution_status == "ok"``, au moins un
                                      test rattache a reellement ete execute,
                                      aucun test attendu ne manque et tous les
                                      tests rattaches ont reussi (``passed``).
- ``unverified`` (``Non vérifiée``) : tous les autres cas (aucun test rattache,
                                      test ``skipped`` ou statut inconnu, test
                                      attendu absent du rapport, suite non
                                      validee, execution interrompue/en erreur
                                      sans preuve individuelle d'echec, ou
                                      exigence marquee non verifiable sans echec
                                      explicite).

Regles de securite et d'honnetete :
- Aucun acces base de donnees, reseau, Docker ou LLM.
- Aucune execution de code etudiant.
- Ne deduit jamais qu'une exigence est verifiee a partir d'un simple nombre
  de tests reussis : seule la liaison explicite par ``requirement_id`` compte.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

STATE_VERIFIED = "verified"
STATE_FAILED = "failed"
STATE_UNVERIFIED = "unverified"

STATE_LABELS: dict[str, str] = {
    STATE_VERIFIED: "Vérifiée",
    STATE_FAILED: "En échec",
    STATE_UNVERIFIED: "Non vérifiée",
}

_PASSED_OUTCOME = "passed"
_SKIPPED_OUTCOME = "skipped"
_FAILURE_OUTCOMES = frozenset({"failed", "error", "timeout"})


def _normalize_str(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()


def _normalize_status(value: object) -> str:
    return _normalize_str(value).lower()


def _base_test_name(raw_name: str) -> str:
    """Extrait le nom de fonction de test depuis un nodeid pytest ou un nom simple."""
    return raw_name.rsplit("::", 1)[-1].strip()


def _extract_expected_tests(req: Mapping[str, Any]) -> list[str]:
    """Recupere la liste optionnelle des noms de tests explicitement attendus."""
    raw = req.get("expected_tests")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        name = _normalize_str(item)
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(name)
    return result


def _normalize_test_result(item: object) -> dict[str, Any] | None:
    if not isinstance(item, Mapping):
        return None
    req_id = _normalize_str(item.get("requirement_id"))
    if not req_id:
        return None

    raw_test_name = _normalize_str(item.get("test") or item.get("name"))
    raw_outcome = _normalize_status(item.get("outcome"))

    if raw_outcome == _PASSED_OUTCOME:
        category = _PASSED_OUTCOME
    elif raw_outcome in _FAILURE_OUTCOMES:
        category = "failed"
    elif raw_outcome == _SKIPPED_OUTCOME:
        category = _SKIPPED_OUTCOME
    else:
        category = "unknown"

    normalized: dict[str, Any] = {
        "requirement_id": req_id,
        "test": raw_test_name,
        "outcome": raw_outcome or "unknown",
        "category": category,
    }
    raw_error = item.get("error")
    if isinstance(raw_error, str) and raw_error.strip():
        normalized["error"] = raw_error.strip()
    return normalized


def _find_missing_expected_tests(
    expected_tests: list[str],
    matched_results: list[dict[str, Any]],
) -> list[str]:
    if not expected_tests:
        return []
    present_exact: set[str] = set()
    present_base: set[str] = set()
    for res in matched_results:
        test_name = res.get("test") or ""
        if test_name:
            present_exact.add(test_name)
            base = _base_test_name(test_name)
            present_base.add(base)
            # B45 : reconnait aussi les tests parametres pytest (`test_fn[case1]` -> `test_fn`)
            present_base.add(base.split("[", 1)[0])

    missing: list[str] = []
    for expected in expected_tests:
        expected_base = _base_test_name(expected)
        if expected not in present_exact and expected_base not in present_base:
            missing.append(expected)
    return missing


def _evaluate_requirement(
    *,
    verifiable: bool,
    matched_results: list[dict[str, Any]],
    missing_tests: list[str],
    exec_status: str,
    suite_status: str,
) -> tuple[str, str]:
    """Applique strictement les regles de decision 1 -> 2 -> 3."""
    failed_count = sum(1 for r in matched_results if r["category"] == "failed")
    passed_count = sum(1 for r in matched_results if r["category"] == _PASSED_OUTCOME)
    skipped_count = sum(1 for r in matched_results if r["category"] == _SKIPPED_OUTCOME)
    unknown_count = sum(1 for r in matched_results if r["category"] == "unknown")
    total_count = len(matched_results)

    # Regle 1 : tout echec reel explicitement rattache classe l'exigence en `failed`.
    if failed_count > 0:
        if failed_count == 1:
            return STATE_FAILED, "Un test rattaché à cette exigence a échoué."
        return STATE_FAILED, f"{failed_count} tests rattachés à cette exigence ont échoué."

    # A partir d'ici, aucun echec explicite n'est present : verifier strictement
    # toutes les conditions indispensables avant d'accepter `verified`.
    if not verifiable:
        return (
            STATE_UNVERIFIED,
            "Exigence non vérifiable automatiquement par exécution.",
        )

    if suite_status != "validated":
        return (
            STATE_UNVERIFIED,
            "La suite de tests n'a pas encore été validée par l'enseignant.",
        )

    if exec_status != "ok":
        return (
            STATE_UNVERIFIED,
            f"Exécution sandbox non concluante (statut : {exec_status or 'inconnu'}).",
        )

    if total_count == 0:
        return (
            STATE_UNVERIFIED,
            "Aucun test exécuté n'est rattaché à cette exigence.",
        )

    if missing_tests:
        return (
            STATE_UNVERIFIED,
            f"Test(s) attendu(s) absent(s) du rapport d'exécution : {', '.join(missing_tests)}.",
        )

    if skipped_count > 0:
        return (
            STATE_UNVERIFIED,
            f"{skipped_count} test(s) rattaché(s) ignoré(s) (skipped) : preuve incomplète.",
        )

    if unknown_count > 0:
        return (
            STATE_UNVERIFIED,
            f"{unknown_count} test(s) rattaché(s) avec un statut inconnu ou non concluant.",
        )

    # Regle 2 : toutes les preconditions sont satisfaites et tous les tests sont `passed`.
    if passed_count == total_count:
        if total_count == 1:
            return STATE_VERIFIED, "Test rattaché exécuté et réussi dans la sandbox."
        return STATE_VERIFIED, f"Tous les tests rattachés ({passed_count}/{total_count}) ont réussi."

    # Filet defensif : ne jamais declarer `verified` par defaut.
    return STATE_UNVERIFIED, "Résultat insuffisant pour confirmer cette exigence."


def build_requirement_coverage(
    requirements: Sequence[Mapping[str, Any]] | None,
    test_results: Sequence[Mapping[str, Any]] | None,
    execution_status: str | None,
    test_suite_status: str | None,
) -> dict[str, Any]:
    """Associe chaque exigence a ses tests rattaches et calcule son etat (3 etats)."""
    exec_status = _normalize_status(execution_status)
    suite_status = _normalize_status(test_suite_status)

    # Indexe uniquement les resultats explicitement rattaches par `requirement_id`.
    results_by_req: dict[str, list[dict[str, Any]]] = {}
    for raw_result in test_results or ():
        normalized = _normalize_test_result(raw_result)
        if normalized is None:
            continue
        results_by_req.setdefault(normalized["requirement_id"], []).append(normalized)

    coverage_items: list[dict[str, Any]] = []
    seen_req_ids: set[str] = set()
    summary_counts: Counter[str] = Counter()

    for raw_req in requirements or ():
        if not isinstance(raw_req, Mapping):
            continue
        req_id = _normalize_str(raw_req.get("id"))
        if not req_id or req_id in seen_req_ids:
            continue
        seen_req_ids.add(req_id)

        title = _normalize_str(raw_req.get("title")) or req_id
        # Seul un booleen explicite True (ou l'absence de la cle) est considere verifiable.
        raw_verifiable = raw_req.get("verifiable", True)
        verifiable = raw_verifiable is True

        matched_results = results_by_req.get(req_id, [])
        expected_tests = _extract_expected_tests(raw_req)
        missing_tests = _find_missing_expected_tests(expected_tests, matched_results)

        state, reason = _evaluate_requirement(
            verifiable=verifiable,
            matched_results=matched_results,
            missing_tests=missing_tests,
            exec_status=exec_status,
            suite_status=suite_status,
        )
        summary_counts[state] += 1

        category_counts = Counter(r["category"] for r in matched_results)
        public_tests: list[dict[str, Any]] = []
        for r in matched_results:
            entry: dict[str, Any] = {
                "test": r["test"],
                "outcome": r["outcome"],
            }
            if "error" in r:
                entry["error"] = r["error"]
            public_tests.append(entry)

        coverage_items.append(
            {
                "id": req_id,
                "title": title,
                "verifiable": verifiable,
                "status": state,
                "label": STATE_LABELS[state],
                "reason": reason,
                "tests": public_tests,
                "missing_tests": missing_tests,
                "counts": {
                    "total": len(matched_results),
                    "passed": category_counts[_PASSED_OUTCOME],
                    "failed": category_counts["failed"],
                    "skipped": category_counts[_SKIPPED_OUTCOME],
                    "unknown": category_counts["unknown"],
                },
            }
        )

    return {
        "execution_status": exec_status,
        "test_suite_status": suite_status,
        "requirements": coverage_items,
        "summary": {
            "total": len(coverage_items),
            "verified": summary_counts[STATE_VERIFIED],
            "failed": summary_counts[STATE_FAILED],
            "unverified": summary_counts[STATE_UNVERIFIED],
        },
    }
