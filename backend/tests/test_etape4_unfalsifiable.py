"""Tests permanents Etape 4 : note infalsifiable + vrais TP configurables + test Docker reel."""

import json
import subprocess
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config
from app.config import DEMO_REPOS_DIR, SANDBOX_DOCKER_IMAGE
from app.languages.docker_python import PythonDockerAdapter
from app.main import app
from app.sandbox.case_evaluator import (
    evaluate_cases_server_side,
    evaluate_hidden_cases_server_side,
    values_match,
)


def _docker_runner_available() -> bool:
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", SANDBOX_DOCKER_IMAGE],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _login_teacher(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_values_match_handles_floats_strings_lists_and_exceptions():
    assert values_match({"ok": True, "value": "13.33", "exception": None}, "13.33")
    assert values_match({"ok": True, "value": "13.33333", "exception": None}, 13.33)
    assert values_match({"ok": True, "value": "'Très bien'", "exception": None}, "Très bien")
    assert values_match({"ok": True, "value": "[0, 12, 20]", "exception": None}, "[0, 12, 20]")
    assert values_match({"ok": False, "value": None, "exception": "ValueError"}, "ValueError", is_exception=True)
    assert not values_match({"ok": False, "value": None, "exception": "SandboxError"}, "13.33")


def test_create_custom_tp_with_own_test_cases():
    """Un enseignant peut creer un nouveau TP (ex. Tri) avec ses propres cas serveur."""
    with TestClient(app) as client:
        headers = _login_teacher(client)
        res = client.post(
            "/api/assignments",
            headers=headers,
            json={
                "id": "tp-tri-custom",
                "class_code": "L3GL-ISI",
                "title": "TP Tri — Algorithmes",
                "description": "Trier une liste d'entiers",
                "instructions": "Écrivez trier(liste).",
                "challenge_target_file": "tri.py",
                "public_test_cases": [
                    {"name": "tri_normal", "function": "trier", "args": [[3, 1, 2]], "expected": "[1, 2, 3]"},
                    {"name": "tri_vide", "function": "trier", "args": [[]], "expected": "[]"},
                ],
                "hidden_test_cases": [
                    {"name": "tri_doublons", "function": "trier", "args": [[2, 1, 2]], "expected": "[1, 2]"},
                ],
            },
        )
        assert res.status_code == 201
        tp = res.json()
        assert tp["challenge_target_file"] == "tri.py"
        assert len(tp["public_test_cases"]) == 2
        assert tp["hidden_test_cases_count"] == 1


@pytest.mark.skipif(not _docker_runner_available(), reason="Docker ou image codecheck-runner:latest indisponible")
def test_real_docker_cheating_repo_gets_zero_and_good_repo_gets_full_score():
    """TEST PERMANENT ANTI-TRICHE EN VRAI DOCKER :
    - Le depot falsifie (ecrit /tmp/report.json + os._exit(0)) obtient 0/4.
    - Le vrai bon depot obtient 4/4.
    - Un nouveau TP (tri.py) cree a la volee fonctionne en vrai Docker.
    """
    adapter = PythonDockerAdapter()
    tp1_cfg = json.loads((Path(__file__).resolve().parent.parent / "assignments" / "tp1" / "defi.json").read_text(encoding="utf-8"))
    pub_cases = tp1_cfg["public_test_cases"]
    hid_cases = tp1_cfg["hidden_test_cases"]

    # 1. Depot falsifie (triche os._exit(0)) -> 0/4 sur publics ET 0/4 sur defi cache !
    cheat_res = evaluate_cases_server_side(adapter, DEMO_REPOS_DIR / "triche", "stats.py", pub_cases)
    assert cheat_res["passed"] == 0
    assert cheat_res["total"] == 4

    cheat_code = (DEMO_REPOS_DIR / "triche" / "stats.py").read_text(encoding="utf-8")
    cheat_hid = evaluate_hidden_cases_server_side(adapter, cheat_code, "stats.py", hid_cases)
    assert cheat_hid["passed"] == 0
    assert cheat_hid["total"] == 4

    # 2. Bon depot -> 4/4 sur les cas publics !
    good_res = evaluate_cases_server_side(adapter, DEMO_REPOS_DIR / "bon", "stats.py", pub_cases)
    assert good_res["passed"] == 4
    assert good_res["total"] == 4

    # 3. Nouveau TP "Tri" avec ses propres cas -> 2/2 en vrai Docker !
    with tempfile.TemporaryDirectory() as tmp_dir:
        repo = Path(tmp_dir)
        (repo / "tri.py").write_text("def trier(xs):\n    return sorted(xs)\n", encoding="utf-8")
        tri_cases = [
            {"name": "tri_normal", "function": "trier", "args": [[3, 1, 2]], "expected": "[1, 2, 3]"},
            {"name": "tri_vide", "function": "trier", "args": [[]], "expected": "[]"},
        ]
        tri_res = evaluate_cases_server_side(adapter, repo, "tri.py", tri_cases)
        assert tri_res["passed"] == 2
        assert tri_res["total"] == 2


@pytest.mark.parametrize(
    "infra_exc",
    [
        "SandboxError",
        "SandboxRequiredError",
        "ExecutionError",
        "CompileError",
        "ModuleLoadError",
        "InvalidTargetPath",
        "InvalidProbeArgs",
        "TargetFileNotFoundError",
    ],
)
def test_infra_errors_never_count_as_passed_even_when_expected(tmp_path: Path, infra_exc: str):
    (tmp_path / "stats.py").write_text("def f():\n    return 1\n", encoding="utf-8")

    class _FakeInfraAdapter:
        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return {"ok": False, "value": None, "exception": infra_exc}

    assert not values_match(
        {"ok": False, "value": None, "exception": infra_exc},
        infra_exc,
        is_exception=True,
    )

    res = evaluate_cases_server_side(
        _FakeInfraAdapter(),
        tmp_path,
        "stats.py",
        [{"name": "cas_infra", "function": "f", "args": [], "expected": infra_exc, "is_exception": True, "requirement_id": "REQ-1"}],
    )
    assert res["status"] == "ok"
    assert res["passed"] == 0
    assert res["failed"] == 1
    assert res["total"] == 1
    assert res["case_results"][0]["outcome"] == "error"
    assert res["case_results"][0]["requirement_id"] == "REQ-1"
    assert len(res["test_errors"]) == 1


def test_timeout_never_counts_as_passed_and_stays_timeout(tmp_path: Path):
    (tmp_path / "stats.py").write_text("def f():\n    while True: pass\n", encoding="utf-8")

    class _FakeTimeoutAdapter:
        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return {"ok": False, "value": None, "exception": "TimeoutError"}

    assert not values_match(
        {"ok": False, "value": None, "exception": "TimeoutError"},
        "TimeoutError",
        is_exception=True,
    )

    res = evaluate_cases_server_side(
        _FakeTimeoutAdapter(),
        tmp_path,
        "stats.py",
        [{"name": "cas_timeout", "function": "f", "args": [], "expected": "TimeoutError", "is_exception": True}],
    )
    assert res["status"] == "timeout"
    assert res["passed"] == 0
    assert res["failed"] == 1
    assert res["case_results"][0]["outcome"] == "timeout"


def test_sandbox_error_mixed_with_real_exception_and_value_pass(tmp_path: Path):
    (tmp_path / "stats.py").write_text("def f(x):\n    return x\n", encoding="utf-8")

    responses = iter(
        [
            {"ok": False, "value": None, "exception": "SandboxError"},
            {"ok": False, "value": None, "exception": "ValueError"},
            {"ok": True, "value": "42", "exception": None},
            {"ok": False, "value": None, "exception": "TypeError"},
        ]
    )

    class _SeqAdapter:
        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return next(responses)

    cases = [
        {"name": "c_sandbox", "function": "f", "args": [0], "expected": "SandboxError", "is_exception": True},
        {"name": "c_valerr", "function": "f", "args": [-1], "expected": "ValueError", "is_exception": True},
        {"name": "c_ok", "function": "f", "args": [42], "expected": 42},
        {"name": "c_wrong_exc", "function": "f", "args": ["a"], "expected": "ValueError", "is_exception": True},
    ]
    res = evaluate_cases_server_side(_SeqAdapter(), tmp_path, "stats.py", cases)
    assert res["status"] == "ok"
    assert res["passed"] == 2
    assert res["failed"] == 2
    assert res["total"] == 4
    assert [c["outcome"] for c in res["case_results"]] == ["error", "passed", "passed", "failed"]


def test_auto_missing_target_file_not_counted_as_passed(tmp_path: Path):
    class _NeverCalledAdapter:
        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            raise AssertionError("Ne devrait pas etre appele quand le fichier est introuvable")

    res = evaluate_cases_server_side(
        _NeverCalledAdapter(),
        tmp_path,
        "auto",
        [{"name": "c_missing", "function": "absent", "args": [], "expected": "FileNotFoundError", "is_exception": True}],
    )
    assert res["passed"] == 0
    assert res["failed"] == 1
    assert res["case_results"][0]["outcome"] == "error"
