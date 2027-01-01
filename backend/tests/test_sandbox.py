import json
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.config import DEMO_REPOS_DIR
from app.sandbox.docker_runner import PROBE_MARKER, PYTEST_MARKER, DockerSandboxRunner
from app.sandbox.repo_fetcher import RepoFetcher, RepoFetchError


def _mock_docker_with_marker(payload_str: str, *, prefix: str = "", stderr: str = ""):
    def _runner(cmd, *args, **kwargs):
        stdin_val = str(kwargs.get("input") or "").strip()
        if stdin_val.startswith("___CC_"):
            marker = stdin_val
        else:
            shell_cmd = cmd[-1] if isinstance(cmd, (list, tuple)) and cmd else ""
            match = re.search(r"echo '(___CC_[A-Z]+_[0-9a-f]+___)'", str(shell_cmd))
            marker = match.group(1) if match else PYTEST_MARKER
        return MagicMock(stdout=f"{prefix}{marker}\n{payload_str}", stderr=stderr)

    return _runner


def test_repo_fetcher_blocks_malicious_urls():
    fetcher = RepoFetcher()
    # Injection d'options git, file://, http non securise, path traversal local
    bad_urls = [
        "--upload-pack=calc.exe",
        "file:///etc/passwd",
        "http://github.com/user/repo",
        "https://evil.com/user/repo",
        "local://../app",
    ]
    for url in bad_urls:
        with pytest.raises(RepoFetchError):
            fetcher.validate_url(url)


def test_repo_fetcher_local_demo_clone_and_cleanup():
    fetcher = RepoFetcher()
    repo_dir = fetcher.clone("local://bon")
    assert (repo_dir / "stats.py").exists()
    parent_tmp = repo_dir.parent
    fetcher.cleanup(repo_dir)
    assert not parent_tmp.exists()


def test_probe_script_computes_real_answers_even_with_student_prints(tmp_path):
    # Simule un fichier etudiant qui fait un print() parasite + une division par zero sur []
    student_file = tmp_path / "stats.py"
    student_file.write_text(
        'def moyenne(notes):\n    print("debug bruit")\n    return sum(notes) / len(notes)\n',
        encoding="utf-8",
    )
    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"

    # Cas normal : [10, 14, 16] -> 13.33
    proc_ok = subprocess.run(
        [sys.executable, str(probe_script), str(student_file), "moyenne", "[[10, 14, 16]]", "3"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert PROBE_MARKER in proc_ok.stdout
    data_ok = json.loads(proc_ok.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data_ok == {"ok": True, "value": "13.33", "exception": None}

    # Cas limite : [] -> ZeroDivisionError
    proc_edge = subprocess.run(
        [sys.executable, str(probe_script), str(student_file), "moyenne", "[[]]", "3"],
        capture_output=True,
        text=True,
        check=True,
    )
    data_edge = json.loads(proc_edge.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data_edge == {"ok": False, "value": None, "exception": "ZeroDivisionError"}


def test_docker_runner_uses_all_hardened_security_flags(tmp_path):
    runner = DockerSandboxRunner(image="codecheck-runner:latest", timeout_seconds=30)
    fake_report = {
        "summary": {"passed": 3, "failed": 1, "total": 4},
        "tests": [
            {
                "nodeid": "tests/test_stats.py::test_moyenne_simple",
                "outcome": "failed",
                "call": {
                    "crash": {"path": "/workspace/stats.py", "lineno": 4, "message": "AssertionError: assert 12 == 13.33"}
                },
            }
        ],
    }
    with patch(
        "app.sandbox.docker_runner.subprocess.run",
        side_effect=_mock_docker_with_marker(json.dumps(fake_report), prefix="pytest output\n"),
    ) as mocked_run:
        res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path)

    called_cmd = mocked_run.call_args.args[0]
    # Verifie tous les drapeaux de securite obligatoires
    assert "--network" in called_cmd and "none" in called_cmd
    assert "--read-only" in called_cmd
    assert "--memory" in called_cmd and "256m" in called_cmd
    assert "--memory-swap" in called_cmd
    assert "--cpus" in called_cmd and "1.0" in called_cmd
    assert "--pids-limit" in called_cmd and "64" in called_cmd
    assert "--cap-drop" in called_cmd and "ALL" in called_cmd
    assert "--security-opt" in called_cmd and "no-new-privileges" in called_cmd
    assert "--user" in called_cmd and "1000:1000" in called_cmd
    assert any(arg.endswith(":/workspace:ro") for arg in called_cmd)
    assert any(arg.endswith(":/tests:ro") for arg in called_cmd)

    # Verifie extraction des erreurs exactes des tests publics pour le prof
    assert res["status"] == "ok"
    assert res["passed"] == 3 and res["total"] == 4
    assert len(res["test_errors"]) == 1
    assert res["test_errors"][0]["line"] == 4


def test_docker_runner_kills_zombie_container_on_timeout(tmp_path):
    runner = DockerSandboxRunner(timeout_seconds=30)

    with patch("app.sandbox.docker_runner.subprocess.run") as mocked_run:
        mocked_run.side_effect = [
            subprocess.TimeoutExpired(cmd="docker run", timeout=30),
            MagicMock(returncode=0),
        ]
        res = runner.run_public_tests(DEMO_REPOS_DIR / "casse", tmp_path)

    assert res["status"] == "timeout"
    assert "30s" in res["error"]
    # Le 2e appel doit imperativement tuer le conteneur (docker rm -f <name>)
    assert mocked_run.call_count == 2
    kill_cmd = mocked_run.call_args_list[1].args[0]
    assert kill_cmd[:3] == ["docker", "rm", "-f"]


def test_docker_runner_handles_unauthorized_dependency(tmp_path):
    runner = DockerSandboxRunner()
    fake_report = {
        "collectors": [
            {"outcome": "failed", "longrepr": "ModuleNotFoundError: No module named 'numpy'"}
        ]
    }
    with patch(
        "app.sandbox.docker_runner.subprocess.run",
        side_effect=_mock_docker_with_marker(json.dumps(fake_report)),
    ):
        res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path)

    assert res["status"] == "error"
    assert "Dépendance non autorisée (`numpy`)" in res["error"]


def test_hidden_challenge_never_leaks_pytest_output(tmp_path):
    runner = DockerSandboxRunner()
    fake_report = {
        "summary": {"passed": 2, "failed": 2, "total": 4},
        "tests": [{"nodeid": "secret_assertion_do_not_leak", "outcome": "failed"}],
    }
    with patch(
        "app.sandbox.docker_runner.subprocess.run",
        side_effect=_mock_docker_with_marker(json.dumps(fake_report), stderr="secret traceback"),
    ):
        res = runner.run_hidden_challenge_tests("def moyenne(n): return 0", "stats.py", tmp_path)

    # STRICT : uniquement status, passed, total (jamais les logs ou assertions des tests caches)
    assert set(res.keys()) == {"status", "passed", "total"}
    assert res == {"status": "ok", "passed": 2, "total": 4}


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "{}",
        "{not-valid-json",
        "[]",
        '{"tests": []}',
        '{"summary": {}}',
        '{"summary": {"passed": "oops", "total": 1}}',
    ],
)
def test_public_tests_return_error_on_missing_or_invalid_json_report(tmp_path, payload):
    runner = DockerSandboxRunner()
    mock_proc = MagicMock(stdout=f"pytest output\n{PYTEST_MARKER}\n{payload}", stderr="")

    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_proc):
        res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path)

    assert res["status"] == "error"
    assert res["passed"] == 0
    assert res["failed"] == 0
    assert res["total"] == 0
    assert res["case_results"] == []
    assert res["error"]


def test_public_tests_preserves_blocking_error_when_report_missing(tmp_path):
    runner = DockerSandboxRunner()

    with patch(
        "app.sandbox.docker_runner.subprocess.run",
        side_effect=_mock_docker_with_marker("{}", stderr="ModuleNotFoundError: No module named 'pandas'"),
    ):
        res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path)

    assert res["status"] == "error"
    assert "Dépendance non autorisée (`pandas`)" in res["error"]


@pytest.mark.parametrize(
    "payload",
    ["", "{}", "{bad", "[]", '{"tests": []}', '{"summary": {}}'],
)
def test_hidden_challenge_returns_error_on_missing_or_invalid_json_report(tmp_path, payload):
    runner = DockerSandboxRunner()
    mock_proc = MagicMock(stdout=f"{PYTEST_MARKER}\n{payload}", stderr="")

    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_proc):
        res = runner.run_hidden_challenge_tests("def moyenne(n): return 0", "stats.py", tmp_path)

    assert res == {"status": "error", "passed": 0, "total": 0}


def test_requirement_id_ignores_pytest_report_and_uses_only_server_mapping(tmp_path):
    runner = DockerSandboxRunner()
    fake_report = {
        "summary": {"passed": 3, "total": 3},
        "tests": [
            {
                "nodeid": "tests/test_gen.py::test_spoofed",
                "outcome": "passed",
                "requirement_id": "REQ-SPOOFED",
            },
            {
                "nodeid": "tests/test_gen.py::test_mapped",
                "outcome": "passed",
                "requirement_id": "REQ-FAKE",
            },
            {
                "nodeid": "tests/test_gen.py::test_param[case1]",
                "outcome": "passed",
                "requirement_id": "REQ-PARAM-FAKE",
            },
        ],
    }
    server_map = {
        "test_mapped": "REQ-SERVER",
        "test_param": "REQ-PARAM-SERVER",
    }

    with patch(
        "app.sandbox.docker_runner.subprocess.run",
        side_effect=_mock_docker_with_marker(json.dumps(fake_report)),
    ):
        res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path, requirement_map=server_map)

    assert res["status"] == "ok"
    by_test = {item["test"]: item["requirement_id"] for item in res["case_results"]}
    assert by_test == {
        "test_spoofed": None,
        "test_mapped": "REQ-SERVER",
        "test_param[case1]": "REQ-PARAM-SERVER",
    }


def test_base_docker_cmd_keeps_all_hardening_protections(tmp_path):
    runner = DockerSandboxRunner(image="codecheck-runner:latest", timeout_seconds=30)
    repo_dir = DEMO_REPOS_DIR / "bon"

    for tests_dir in (None, tmp_path):
        cmd = runner._base_docker_cmd("cc-test", repo_dir, tests_dir)
        pairs = list(zip(cmd, cmd[1:]))
        assert ("--network", "none") in pairs
        assert ("--cap-drop", "ALL") in pairs
        assert ("--security-opt", "no-new-privileges") in pairs
        assert ("--user", "1000:1000") in pairs
        assert "--read-only" in cmd
        assert ("--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m") in pairs
        assert ("--memory", "256m") in pairs
        assert ("--memory-swap", "256m") in pairs
        assert ("--cpus", "1.0") in pairs
        assert ("--pids-limit", "64") in pairs
        assert any(arg.endswith(":/workspace:ro") for arg in cmd)
        if tests_dir is not None:
            assert any(arg.endswith(":/tests:ro") for arg in cmd)
        else:
            assert not any(arg.endswith(":/tests:ro") for arg in cmd)
        assert cmd[-1] == "codecheck-runner:latest"
