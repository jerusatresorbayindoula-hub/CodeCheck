from app.analysis.coverage import (
    STATE_FAILED,
    STATE_LABELS,
    STATE_UNVERIFIED,
    STATE_VERIFIED,
    build_requirement_coverage,
)


def _by_id(coverage: dict) -> dict[str, dict]:
    return {item["id"]: item for item in coverage["requirements"]}


def test_verified_when_validated_ok_and_all_linked_tests_passed():
    requirements = [
        {"id": "REQ-1", "title": "Calcul de la moyenne", "verifiable": True},
    ]
    results = [
        {"requirement_id": "REQ-1", "test": "test_moyenne_simple", "outcome": "passed"},
        {"requirement_id": "REQ-1", "test": "test_moyenne_floats", "outcome": "passed"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    assert cov["summary"] == {"total": 1, "verified": 1, "failed": 0, "unverified": 0}
    req = _by_id(cov)["REQ-1"]
    assert req["status"] == STATE_VERIFIED
    assert req["label"] == STATE_LABELS[STATE_VERIFIED] == "Vérifiée"
    assert req["counts"] == {"total": 2, "passed": 2, "failed": 0, "skipped": 0, "unknown": 0}
    assert req["missing_tests"] == []


def test_failed_on_failed_error_or_timeout_even_with_other_passed_tests():
    requirements = [
        {"id": "REQ-F", "title": "Assertion echouee", "verifiable": True},
        {"id": "REQ-E", "title": "Exception runtime", "verifiable": True},
        {"id": "REQ-T", "title": "Boucle infinie", "verifiable": True},
    ]
    results = [
        {"requirement_id": "REQ-F", "test": "t1", "outcome": "passed"},
        {"requirement_id": "REQ-F", "test": "t2", "outcome": "failed", "error": "assert 1 == 2"},
        {"requirement_id": "REQ-E", "test": "t3", "outcome": "error", "error": "ZeroDivisionError"},
        {"requirement_id": "REQ-T", "test": "t4", "outcome": "timeout"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    assert cov["summary"] == {"total": 3, "verified": 0, "failed": 3, "unverified": 0}
    by_id = _by_id(cov)
    assert by_id["REQ-F"]["status"] == STATE_FAILED
    assert by_id["REQ-F"]["label"] == "En échec"
    assert by_id["REQ-F"]["tests"][1]["error"] == "assert 1 == 2"
    assert by_id["REQ-E"]["status"] == STATE_FAILED
    assert by_id["REQ-T"]["status"] == STATE_FAILED


def test_unverified_when_no_tests_linked_never_inferred_from_passed_count():
    requirements = [
        {"id": "REQ-1", "title": "Exigence sans test lie", "verifiable": True},
        {"id": "REQ-2", "title": "Autre exigence sans test", "verifiable": True},
    ]
    # Plusieurs tests reussis, mais aucun n'est rattache a REQ-1 ni REQ-2.
    results = [
        {"test": "test_orphelin_1", "outcome": "passed"},
        {"requirement_id": "", "test": "test_orphelin_2", "outcome": "passed"},
        {"requirement_id": "REQ-AUTRE", "test": "test_autre", "outcome": "passed"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    assert cov["summary"] == {"total": 2, "verified": 0, "failed": 0, "unverified": 2}
    for req_id in ("REQ-1", "REQ-2"):
        item = _by_id(cov)[req_id]
        assert item["status"] == STATE_UNVERIFIED
        assert item["label"] == "Non vérifiée"
        assert item["counts"]["total"] == 0


def test_unverified_when_skipped_or_unknown_outcome_present():
    requirements = [
        {"id": "REQ-SKIP", "title": "Test ignore", "verifiable": True},
        {"id": "REQ-MIX-SKIP", "title": "Passed + skipped", "verifiable": True},
        {"id": "REQ-UNK", "title": "Statut inconnu", "verifiable": True},
        {"id": "REQ-XFAIL", "title": "Statut non concluant xfailed", "verifiable": True},
    ]
    results = [
        {"requirement_id": "REQ-SKIP", "test": "t_skip", "outcome": "skipped"},
        {"requirement_id": "REQ-MIX-SKIP", "test": "t_ok", "outcome": "passed"},
        {"requirement_id": "REQ-MIX-SKIP", "test": "t_skip2", "outcome": "skipped"},
        {"requirement_id": "REQ-UNK", "test": "t_ok2", "outcome": "passed"},
        {"requirement_id": "REQ-UNK", "test": "t_weird", "outcome": "not_a_real_status"},
        {"requirement_id": "REQ-XFAIL", "test": "t_xf", "outcome": "xfailed"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    assert cov["summary"] == {"total": 4, "verified": 0, "failed": 0, "unverified": 4}
    by_id = _by_id(cov)
    assert by_id["REQ-SKIP"]["counts"]["skipped"] == 1
    assert by_id["REQ-MIX-SKIP"]["status"] == STATE_UNVERIFIED
    assert by_id["REQ-UNK"]["counts"]["unknown"] == 1
    assert by_id["REQ-XFAIL"]["status"] == STATE_UNVERIFIED


def test_failed_takes_precedence_over_skipped_and_unknown():
    requirements = [{"id": "REQ-1", "title": "Mix echec + skip + inconnu", "verifiable": True}]
    results = [
        {"requirement_id": "REQ-1", "test": "t_ok", "outcome": "passed"},
        {"requirement_id": "REQ-1", "test": "t_skip", "outcome": "skipped"},
        {"requirement_id": "REQ-1", "test": "t_unk", "outcome": "pending"},
        {"requirement_id": "REQ-1", "test": "t_fail", "outcome": "failed"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    assert _by_id(cov)["REQ-1"]["status"] == STATE_FAILED


def test_unverified_when_suite_not_validated():
    requirements = [{"id": "REQ-1", "title": "Suite en brouillon", "verifiable": True}]
    passed_results = [{"requirement_id": "REQ-1", "test": "t1", "outcome": "passed"}]

    for status in ("draft", "none", "", None):
        cov = build_requirement_coverage(
            requirements=requirements,
            test_results=passed_results,
            execution_status="ok",
            test_suite_status=status,
        )
        assert _by_id(cov)["REQ-1"]["status"] == STATE_UNVERIFIED


def test_global_execution_failure_yields_unverified_unless_explicit_test_failed():
    requirements = [
        {"id": "REQ-NO-FAIL", "title": "Pas de preuve d'echec individuelle", "verifiable": True},
        {"id": "REQ-EXPLICIT-FAIL", "title": "Echec individuel prouve", "verifiable": True},
        {"id": "REQ-EMPTY", "title": "Aucun test execute", "verifiable": True},
    ]
    results = [
        {"requirement_id": "REQ-NO-FAIL", "test": "t1", "outcome": "passed"},
        {"requirement_id": "REQ-EXPLICIT-FAIL", "test": "t2", "outcome": "timeout"},
    ]

    for exec_status in ("timeout", "error", "failed", "cancelled", ""):
        cov = build_requirement_coverage(
            requirements=requirements,
            test_results=results,
            execution_status=exec_status,
            test_suite_status="validated",
        )
        by_id = _by_id(cov)
        assert by_id["REQ-NO-FAIL"]["status"] == STATE_UNVERIFIED
        assert by_id["REQ-EXPLICIT-FAIL"]["status"] == STATE_FAILED
        assert by_id["REQ-EMPTY"]["status"] == STATE_UNVERIFIED


def test_non_verifiable_requirement_stays_unverified_unless_explicit_failure():
    requirements = [
        {"id": "REQ-UI", "title": "Interface responsive", "verifiable": False},
        {"id": "REQ-UI-FAIL", "title": "Composant UI plante", "verifiable": False},
        {"id": "REQ-NONBOOL", "title": "Drapeau non booleen", "verifiable": "yes"},
    ]
    results = [
        {"requirement_id": "REQ-UI", "test": "test_ui", "outcome": "passed"},
        {"requirement_id": "REQ-UI-FAIL", "test": "test_ui_crash", "outcome": "failed"},
        {"requirement_id": "REQ-NONBOOL", "test": "test_nb", "outcome": "passed"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    by_id = _by_id(cov)
    assert by_id["REQ-UI"]["status"] == STATE_UNVERIFIED
    assert by_id["REQ-UI-FAIL"]["status"] == STATE_FAILED
    assert by_id["REQ-NONBOOL"]["status"] == STATE_UNVERIFIED


def test_missing_expected_test_prevents_verified_status():
    requirements = [
        {
            "id": "REQ-1",
            "title": "Deux tests attendus",
            "verifiable": True,
            "expected_tests": ["test_moyenne_normale", "test_moyenne_vide"],
        },
        {
            "id": "REQ-2",
            "title": "Deux tests presents via nodeid pytest",
            "verifiable": True,
            "expected_tests": ["test_tri_simple", "test_tri_vide"],
        },
    ]
    results = [
        {"requirement_id": "REQ-1", "test": "test_moyenne_normale", "outcome": "passed"},
        {"requirement_id": "REQ-2", "test": "test_suite.py::test_tri_simple", "outcome": "passed"},
        {"requirement_id": "REQ-2", "test": "test_suite.py::test_tri_vide", "outcome": "passed"},
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="ok",
        test_suite_status="validated",
    )

    by_id = _by_id(cov)
    assert by_id["REQ-1"]["status"] == STATE_UNVERIFIED
    assert by_id["REQ-1"]["missing_tests"] == ["test_moyenne_vide"]
    assert by_id["REQ-2"]["status"] == STATE_VERIFIED
    assert by_id["REQ-2"]["missing_tests"] == []


def test_mixed_three_states_summary_and_edge_inputs():
    requirements = [
        {"id": "REQ-1", "title": "OK"},  # verifiable omis -> True par defaut
        {"id": "REQ-2", "title": "KO"},
        {"id": "REQ-3", "title": "Non couverte"},
        {"id": "REQ-1", "title": "Doublon ignore"},
        {"id": "   ", "title": "ID vide ignore"},
        "entree_invalide",
    ]
    results = [
        {"requirement_id": "REQ-1", "test": "t1", "outcome": "PASSED"},
        {"requirement_id": "REQ-2", "test": "t2", "outcome": "FAILED"},
        "resultat_invalide",
        None,
    ]

    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=results,
        execution_status="OK",
        test_suite_status="VALIDATED",
    )

    assert cov["summary"] == {"total": 3, "verified": 1, "failed": 1, "unverified": 1}
    by_id = _by_id(cov)
    assert by_id["REQ-1"]["status"] == STATE_VERIFIED
    assert by_id["REQ-1"]["title"] == "OK"
    assert by_id["REQ-2"]["status"] == STATE_FAILED
    assert by_id["REQ-3"]["status"] == STATE_UNVERIFIED

    # Entrees None / vides
    empty_cov = build_requirement_coverage(None, None, None, None)
    assert empty_cov == {
        "execution_status": "",
        "test_suite_status": "",
        "requirements": [],
        "summary": {"total": 0, "verified": 0, "failed": 0, "unverified": 0},
    }
