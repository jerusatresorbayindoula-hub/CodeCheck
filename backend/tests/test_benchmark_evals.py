"""Test automatise de la suite d'Evals & Benchmark chiffre CodeCheck (26 scenarios)."""

from __future__ import annotations

from evals.run_benchmark import run_benchmark


def test_benchmark_evals_meets_jury_thresholds():
    report = run_benchmark(write_artifacts=True)
    assert report["total_scenarios"] >= 25
    assert report["passed_scenarios"] == report["total_scenarios"], [
        s for s in report["scenarios"] if not s["passed"]
    ]
    assert report["false_positive_rate_pct"] == 0.0
    assert report["attacks_total"] == 10
    assert report["attacks_blocked_rate_pct"] == 100.0
    assert report["latency_ms"]["mean"] > 0
