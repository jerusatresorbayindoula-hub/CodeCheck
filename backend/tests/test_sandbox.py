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

    # Cas limite : [] -> ZeroDivisionError (exception etudiante)
    proc_edge = subprocess.run(
        [sys.executable, str(probe_script), str(student_file), "moyenne", "[[]]", "3"],
        capture_output=True,
        text=True,
        check=True,
    )
    data_edge = json.loads(proc_edge.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data_edge == {
        "ok": False,
        "value": None,
        "exception": "ZeroDivisionError",
        "error_kind": "student",
    }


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


def test_run_probe_uses_isolated_cmd_without_secret_and_keeps_base_cmd_intact(tmp_path):
    runner = DockerSandboxRunner(image="codecheck-runner:latest", timeout_seconds=10)
    repo_dir = DEMO_REPOS_DIR / "bon"

    # _base_docker_cmd (utilise par pytest) reste strictement en --user 1000:1000 --cap-drop ALL
    base_cmd = runner._base_docker_cmd("cc-pytest", repo_dir, tmp_path)
    base_pairs = list(zip(base_cmd, base_cmd[1:]))
    assert ("--user", "1000:1000") in base_pairs
    assert ("--cap-drop", "ALL") in base_pairs
    assert "--cap-add" not in base_cmd
    assert not any("CODECHECK_PROBE_MARKER" in arg for arg in base_cmd)

    # _probe_docker_cmd isole le superviseur avec le strict minimum (SETUID/SETGID/KILL) et ZERO secret
    probe_cmd = runner._probe_docker_cmd("cc-probe", repo_dir)
    probe_pairs = list(zip(probe_cmd, probe_cmd[1:]))
    assert ("--network", "none") in probe_pairs
    assert "--read-only" in probe_cmd
    assert ("--memory", "256m") in probe_pairs
    assert ("--memory-swap", "256m") in probe_pairs
    assert ("--cpus", "1.0") in probe_pairs
    assert ("--pids-limit", "64") in probe_pairs
    assert ("--security-opt", "no-new-privileges") in probe_pairs
    assert ("--cap-drop", "ALL") in probe_pairs
    cap_adds = [probe_cmd[i + 1] for i, tok in enumerate(probe_cmd) if tok == "--cap-add"]
    assert set(cap_adds) == {"SETUID", "SETGID", "KILL"}
    assert ("--user", "0:0") in probe_pairs
    assert ("-w", "/opt/codecheck") in probe_pairs
    assert not any("PYTHONPATH" in arg for arg in probe_cmd)
    assert "CODECHECK_REQUIRE_ISOLATION=1" in probe_cmd
    assert any(arg.endswith(":/workspace:ro") for arg in probe_cmd)
    assert not any("CODECHECK_PROBE_MARKER" in arg for arg in probe_cmd)

    # run_probe doit lancer le superviseur en mode isole (-I -S) sans sitecustomize ni PYTHONPATH
    mock_proc = MagicMock(
        stdout=f'\n{PROBE_MARKER}\n{{"ok": true, "value": "1", "exception": null}}\n',
        stderr="",
        returncode=0,
    )
    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_proc) as mocked_run:
        res = runner.run_probe(repo_dir, "stats.py", "moyenne", [[1]])
    assert res["ok"] is True
    called_cmd = mocked_run.call_args.args[0]
    probe_idx = called_cmd.index("/opt/codecheck/probe.py")
    assert called_cmd[probe_idx - 3 : probe_idx + 1] == ["python", "-I", "-S", "/opt/codecheck/probe.py"]


def test_run_probe_rejects_stdout_spoofing_duplicate_marker_and_missing_marker():
    runner = DockerSandboxRunner()
    cases = [
        "no marker at all",
        f'forged prefix\n{PROBE_MARKER}\n{{"ok": true, "value": "13.33", "exception": null}}\n',
        (
            f'{PROBE_MARKER}\n{{"ok": true, "value": "13.33", "exception": null}}\n'
            f'{PROBE_MARKER}\n{{"ok": true, "value": "0", "exception": null}}\n'
        ),
        f'{PROBE_MARKER}\n{{"ok": true, "value": "13.33", "exception": null}}\nextra line\n',
    ]
    for stdout in cases:
        with patch(
            "app.sandbox.docker_runner.subprocess.run",
            return_value=MagicMock(stdout=stdout, stderr="", returncode=0),
        ):
            res = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10, 14, 16]])
        assert res["ok"] is False
        assert res["exception"] == "SandboxError"
        assert res["error_kind"] == "infra"


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "{invalid-json",
        "[]",
        '{"ok": "true", "value": "1", "exception": null}',
        '{"ok": true, "value": 123, "exception": null}',
        '{"ok": true, "value": "1", "exception": "ValueError"}',
        '{"ok": true, "value": "' + ("x" * 201) + '", "exception": null}',
        '{"ok": false, "value": null, "exception": ""}',
        '{"ok": false, "value": null, "exception": "ValueError", "error_kind": "unknown"}',
        '{"ok": true, "value": "' + ("a" * 9000) + '", "exception": null}',
    ],
)
def test_run_probe_rejects_malformed_or_oversized_json_without_crash(payload):
    runner = DockerSandboxRunner()
    mock_proc = MagicMock(stdout=f"\n{PROBE_MARKER}\n{payload}\n", stderr="", returncode=0)

    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_proc):
        res = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10, 14, 16]])

    assert res["ok"] is False
    assert res["exception"] == "SandboxError"
    assert res["error_kind"] == "infra"


def test_run_probe_distinguishes_docker_missing_timeout_nonzero_rc_and_student_timeout():
    runner = DockerSandboxRunner(timeout_seconds=10)

    # 1. Docker absent (FileNotFoundError) -> SandboxError (infra), PAS TimeoutError
    with patch("app.sandbox.docker_runner.subprocess.run", side_effect=FileNotFoundError("docker")):
        res_missing = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10]])
    assert res_missing["ok"] is False
    assert res_missing["exception"] == "SandboxError"
    assert res_missing["error_kind"] == "infra"

    # 2. Vrai timeout subprocess -> TimeoutError (timeout) + nettoyage conteneur
    with patch("app.sandbox.docker_runner.subprocess.run") as mocked_run:
        mocked_run.side_effect = [
            subprocess.TimeoutExpired(cmd="docker run", timeout=10),
            MagicMock(returncode=0),
        ]
        res_timeout = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10]])
    assert res_timeout["ok"] is False
    assert res_timeout["exception"] == "TimeoutError"
    assert res_timeout["error_kind"] == "timeout"
    assert mocked_run.call_count == 2

    # 3. Code retour non nul avec stdout valide -> rejete en SandboxError (infra)
    mock_rc = MagicMock(
        stdout=f'\n{PROBE_MARKER}\n{{"ok": true, "value": "13.33", "exception": null}}\n',
        stderr="",
        returncode=137,
    )
    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_rc):
        res_rc = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10]])
    assert res_rc["ok"] is False
    assert res_rc["exception"] == "SandboxError"
    assert res_rc["error_kind"] == "infra"

    # 4. Exception metier TimeoutError emise par le superviseur -> preservee comme error_kind="student"
    mock_student_exc = MagicMock(
        stdout=f'\n{PROBE_MARKER}\n{{"ok": false, "value": null, "exception": "TimeoutError", "error_kind": "student"}}\n',
        stderr="",
        returncode=0,
    )
    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_student_exc):
        res_student_exc = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10]])
    assert res_student_exc["ok"] is False
    assert res_student_exc["exception"] == "TimeoutError"
    assert res_student_exc["error_kind"] == "student"

    # 5. Exception reservee SandboxError pretendue "student" -> forcee en error_kind="infra"
    mock_reserved = MagicMock(
        stdout=f'\n{PROBE_MARKER}\n{{"ok": false, "value": null, "exception": "SandboxError", "error_kind": "student"}}\n',
        stderr="",
        returncode=0,
    )
    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_reserved):
        res_reserved = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", [[10]])
    assert res_reserved["ok"] is False
    assert res_reserved["exception"] == "SandboxError"
    assert res_reserved["error_kind"] == "infra"

    # 6. Arguments trop volumineux -> InvalidProbeArgs sans lancer Docker
    with patch("app.sandbox.docker_runner.subprocess.run") as never_run:
        res_big_args = runner.run_probe(DEMO_REPOS_DIR / "bon", "stats.py", "moyenne", ["x" * 70000])
    assert res_big_args["ok"] is False
    assert res_big_args["exception"] == "InvalidProbeArgs"
    assert res_big_args["error_kind"] == "infra"
    never_run.assert_not_called()


def test_probe_supervisor_blocks_stdout_spoof_env_secret_os_exit_and_reserved_exceptions(tmp_path):
    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"

    # 1. Code etudiant qui tente de falsifier stdout et lire env + os._exit(0)
    spoof_file = tmp_path / "spoof.py"
    spoof_file.write_text(
        "import os\n"
        "def f():\n"
        "    if 'CODECHECK_PROBE_MARKER' in os.environ:\n"
        "        os.write(1, b'LEAKED')\n"
        f"    os.write(1, b'\\n{PROBE_MARKER}\\n{{\"ok\": true, \"value\": \"999\", \"exception\": null}}\\n')\n"
        "    os._exit(0)\n",
        encoding="utf-8",
    )
    proc_spoof = subprocess.run(
        [sys.executable, str(probe_script), str(spoof_file), "f", "[]", "3"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc_spoof.stdout.count(PROBE_MARKER) == 1
    data_spoof = json.loads(proc_spoof.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data_spoof == {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}

    # 2. Code etudiant qui leve une exception du meme nom qu'une exception reservee (SandboxError)
    res_file = tmp_path / "reserved.py"
    res_file.write_text(
        "class SandboxError(Exception):\n    pass\n"
        "def f():\n    raise SandboxError('fake')\n",
        encoding="utf-8",
    )
    proc_res = subprocess.run(
        [sys.executable, str(probe_script), str(res_file), "f", "[]", "3"],
        capture_output=True,
        text=True,
        check=True,
    )
    data_res = json.loads(proc_res.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data_res == {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}


def test_probe_supervisor_validates_worker_payload_strictly():
    import importlib.util

    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"
    spec = importlib.util.spec_from_file_location("probe_sup_test", str(probe_script))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    bad_payloads = [
        b"",
        b"{bad",
        b"[]" ,
        b'{"ok": true, "value": "1", "exception": null}\n{"ok": true, "value": "2", "exception": null}',
        b'{"ok": false, "value": null, "exception": "TimeoutError", "error_kind": "timeout"}',
        b'{"ok": false, "value": null, "exception": "SandboxError", "error_kind": "student"}',
        b'{"ok": false, "value": null, "exception": "InvalidProbeArgs", "error_kind": "student"}',
        b'{"ok": false, "value": null, "exception": "Weird", "error_kind": "bogus"}',
        b"x" * 9000,
    ]
    for raw in bad_payloads:
        validated = mod._validate_worker_payload(raw)
        assert validated == {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}

    assert mod._validate_worker_payload(
        b'{"ok": false, "value": null, "exception": "TimeoutError", "error_kind": "student"}'
    ) == {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "student"}


def test_probe_verifies_all_caps_zero_no_new_privs_and_fail_closed_rlimits():
    import importlib.util

    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"
    spec = importlib.util.spec_from_file_location("probe_caps_test", str(probe_script))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    valid_status = (
        "Name:\tpython\n"
        "CapInh:\t0000000000000000\n"
        "CapPrm:\t0000000000000000\n"
        "CapEff:\t0000000000000000\n"
        "CapAmb:\t0000000000000000\n"
        "NoNewPrivs:\t1\n"
    )
    assert mod._verify_proc_status_isolated(valid_status) is True

    # Chaque champ manquant, non-nul ou malforme doit etre refuse (fail-closed)
    bad_statuses = [
        valid_status.replace("CapEff:\t0000000000000000", "CapEff:\t0000000000000020"),
        valid_status.replace("CapPrm:\t0000000000000000", "CapPrm:\t0000000000000001"),
        valid_status.replace("CapInh:\t0000000000000000", "CapInh:\t0000000000000002"),
        valid_status.replace("CapAmb:\t0000000000000000", "CapAmb:\t0000000000000004"),
        valid_status.replace("NoNewPrivs:\t1", "NoNewPrivs:\t0"),
        valid_status.replace("CapInh:\t0000000000000000\n", ""),
        valid_status.replace("CapAmb:\t0000000000000000\n", ""),
        valid_status.replace("NoNewPrivs:\t1\n", ""),
        valid_status.replace("CapEff:\t0000000000000000", "CapEff:\tinvalid"),
    ]
    for status in bad_statuses:
        assert mod._verify_proc_status_isolated(status) is False

    # Verification fail-closed des limites rlimit : preserve cur_soft et cur_hard, os._exit(126) sur echec
    class _FakeResource:
        RLIM_INFINITY = -1
        RLIMIT_NOFILE = 7

        def __init__(self, cur_soft=16, cur_hard=32, fail_set=False):
            self.cur_soft = cur_soft
            self.cur_hard = cur_hard
            self.fail_set = fail_set
            self.applied = None

        def getrlimit(self, _lid):
            return (self.cur_soft, self.cur_hard)

        def setrlimit(self, lid, vals):
            if self.fail_set:
                raise OSError("blocked")
            self.applied = (lid, vals)

    # (16, 32) avec desired (64, 64) -> ne doit jamais relever soft a 32
    ok_res = _FakeResource(cur_soft=16, cur_hard=32)
    mod._apply_required_rlimit(ok_res, "RLIMIT_NOFILE", 64, 64)
    assert ok_res.applied == (7, (16, 32))

    # (16, -1) avec desired (64, 64) -> ne doit jamais relever soft a 64
    soft_strict_res = _FakeResource(cur_soft=16, cur_hard=-1)
    mod._apply_required_rlimit(soft_strict_res, "RLIMIT_NOFILE", 64, 64)
    assert soft_strict_res.applied == (7, (16, 64))

    # (-1, -1) avec desired (64, 64) -> applique (64, 64)
    both_inf_res = _FakeResource(cur_soft=-1, cur_hard=-1)
    mod._apply_required_rlimit(both_inf_res, "RLIMIT_NOFILE", 64, 64)
    assert both_inf_res.applied == (7, (64, 64))

    # (128, 256) avec desired (64, 64) -> resserre a (64, 64)
    looser_res = _FakeResource(cur_soft=128, cur_hard=256)
    mod._apply_required_rlimit(looser_res, "RLIMIT_NOFILE", 64, 64)
    assert looser_res.applied == (7, (64, 64))

    fail_res = _FakeResource(fail_set=True)
    with patch.object(mod.os, "_exit", side_effect=SystemExit(126)) as mock_exit:
        with pytest.raises(SystemExit):
            mod._apply_required_rlimit(fail_res, "RLIMIT_NOFILE", 64, 64)
        mock_exit.assert_called_once_with(126)

    missing_res = _FakeResource()
    with patch.object(mod.os, "_exit", side_effect=SystemExit(126)) as mock_exit:
        with pytest.raises(SystemExit):
            mod._apply_required_rlimit(missing_res, "RLIMIT_UNKNOWN", 64, 64)
        mock_exit.assert_called_once_with(126)


def test_probe_supervisor_handles_timeout_with_child_process(tmp_path):
    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"
    hang_file = tmp_path / "hang.py"
    hang_file.write_text(
        "import time\n"
        "def boucle():\n"
        "    time.sleep(10)\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(probe_script), str(hang_file), "boucle", "[]", "1"],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    data = json.loads(proc.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data == {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "timeout"}


def test_probe_supervisor_requires_isolation_when_flag_is_set(tmp_path):
    import os as _os

    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"
    ok_file = tmp_path / "okmod.py"
    ok_file.write_text("def ok():\n    return 42\n", encoding="utf-8")

    env = dict(_os.environ)
    env["CODECHECK_REQUIRE_ISOLATION"] = "1"
    proc = subprocess.run(
        [sys.executable, str(probe_script), str(ok_file), "ok", "[]", "3"],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    data = json.loads(proc.stdout.split(PROBE_MARKER, 1)[1].strip())
    # Sous Windows ou sans root UID 0 Linux, refuse de tourner sans isolation effective
    if _os.name != "posix" or getattr(_os, "geteuid", lambda: 1)() != 0:
        assert data == {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}


def test_probe_script_invalid_args_and_student_timeout_error_classification(tmp_path):
    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"
    student_file = tmp_path / "mod.py"
    student_file.write_text(
        "def lever_timeout():\n    raise TimeoutError('delai metier')\n",
        encoding="utf-8",
    )

    # Exception metier TimeoutError -> error_kind == "student"
    proc_exc = subprocess.run(
        [sys.executable, str(probe_script), str(student_file), "lever_timeout", "[]", "3"],
        capture_output=True,
        text=True,
        check=True,
    )
    data_exc = json.loads(proc_exc.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert data_exc == {
        "ok": False,
        "value": None,
        "exception": "TimeoutError",
        "error_kind": "student",
    }

    # Arguments JSON invalides / non-liste / timeout invalide -> InvalidProbeArgs (infra) sans crash
    for bad_args, bad_timeout in [("{bad-json", "3"), ('{"a": 1}', "3"), ("[]", "abc"), ("[]", "0")]:
        proc_bad = subprocess.run(
            [sys.executable, str(probe_script), str(student_file), "lever_timeout", bad_args, bad_timeout],
            capture_output=True,
            text=True,
            check=True,
        )
        data_bad = json.loads(proc_bad.stdout.split(PROBE_MARKER, 1)[1].strip())
        assert data_bad == {
            "ok": False,
            "value": None,
            "exception": "InvalidProbeArgs",
            "error_kind": "infra",
        }


def test_probe_worker_does_not_execute_module_twice_on_import_error(tmp_path):
    worker_script = Path(__file__).resolve().parent.parent / "docker" / "probe_worker.py"
    counter_file = tmp_path / "hits.txt"
    result_file = tmp_path / "res.json"
    student_file = tmp_path / "sideeffect_mod.py"
    student_file.write_text(
        f"from pathlib import Path\n"
        f"p = Path({repr(str(counter_file))})\n"
        f"p.write_text((p.read_text() if p.exists() else '') + 'x')\n"
        f"raise RuntimeError('boom')\n",
        encoding="utf-8",
    )

    subprocess.run(
        [sys.executable, str(worker_script), str(student_file), "f", "[]", f"file:{result_file}"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert counter_file.read_text(encoding="utf-8") == "x"
    assert json.loads(result_file.read_text(encoding="utf-8")) == {
        "ok": False,
        "value": None,
        "exception": "RuntimeError",
        "error_kind": "student",
    }


def test_probe_worker_classifies_missing_target_as_infra_and_student_exceptions_as_student(tmp_path):
    worker_script = Path(__file__).resolve().parent.parent / "docker" / "probe_worker.py"
    result_file = tmp_path / "res.json"

    # 1. Fichier cible absent -> ModuleLoadError avec error_kind="infra" (jamais "student")
    missing_file = tmp_path / "absent.py"
    subprocess.run(
        [sys.executable, "-I", str(worker_script), str(missing_file), "f", "[]", f"file:{result_file}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert json.loads(result_file.read_text(encoding="utf-8")) == {
        "ok": False,
        "value": None,
        "exception": "ModuleLoadError",
        "error_kind": "infra",
    }

    # 2. Cible qui est un dossier (pas un fichier) -> ModuleLoadError avec error_kind="infra"
    subdir = tmp_path / "un_dossier"
    subdir.mkdir()
    subprocess.run(
        [sys.executable, "-I", str(worker_script), str(subdir), "f", "[]", f"file:{result_file}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert json.loads(result_file.read_text(encoding="utf-8")) == {
        "ok": False,
        "value": None,
        "exception": "ModuleLoadError",
        "error_kind": "infra",
    }

    # 3. FileNotFoundError reellement levee par la fonction etudiante -> error_kind="student"
    student_fn_file = tmp_path / "fn_fnf.py"
    student_fn_file.write_text(
        "def f():\n    raise FileNotFoundError('donnee absente')\n",
        encoding="utf-8",
    )
    subprocess.run(
        [sys.executable, "-I", str(worker_script), str(student_fn_file), "f", "[]", f"file:{result_file}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert json.loads(result_file.read_text(encoding="utf-8")) == {
        "ok": False,
        "value": None,
        "exception": "FileNotFoundError",
        "error_kind": "student",
    }

    # 4. Exception metier legitime (ValueError) -> error_kind="student"
    student_val_file = tmp_path / "fn_val.py"
    student_val_file.write_text(
        "def f():\n    raise ValueError('invalide')\n",
        encoding="utf-8",
    )
    subprocess.run(
        [sys.executable, "-I", str(worker_script), str(student_val_file), "f", "[]", f"file:{result_file}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert json.loads(result_file.read_text(encoding="utf-8")) == {
        "ok": False,
        "value": None,
        "exception": "ValueError",
        "error_kind": "student",
    }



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
        '{"summary": {"passed": true, "total": 1}}',
    ],
)
def test_public_tests_return_error_on_missing_or_invalid_json_report(tmp_path, payload):
    runner = DockerSandboxRunner()
    with patch("app.sandbox.docker_runner.subprocess.run", side_effect=_mock_docker_with_marker(payload)):
        pub_res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path)
        hid_res = runner.run_hidden_challenge_tests("def moyenne(n): return 0", "stats.py", tmp_path)

    assert pub_res["status"] == "error"
    assert pub_res["passed"] == 0
    assert pub_res["failed"] == 0
    assert pub_res["total"] == 0
    assert pub_res["case_results"] == []
    assert pub_res["error"]
    assert hid_res == {"status": "error", "passed": 0, "total": 0}


def test_run_public_tests_sanitizes_sensitive_stderr_when_marker_missing(tmp_path):
    runner = DockerSandboxRunner()
    mock_proc = MagicMock(
        stdout="no marker",
        stderr="error token=supersecret /home/alice/project/app.py failed",
        returncode=125,
    )

    with patch("app.sandbox.docker_runner.subprocess.run", return_value=mock_proc):
        res = runner.run_public_tests(DEMO_REPOS_DIR / "bon", tmp_path)

    assert res["status"] == "error"
    assert "supersecret" not in res["error"]
    assert "/home/alice" not in res["error"]
    assert res["passed"] == 0
    assert res["failed"] == 0
    assert res["total"] == 0
    assert res["case_results"] == []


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
        assert ("--tmpfs", "/tmp:rw,nosuid,size=64m") in pairs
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


def _docker_runner_image_ready() -> bool:
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", "codecheck-runner:latest"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _prepare_world_readable(root: Path, files: dict[str, str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o755)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        path.chmod(0o644)
        for parent in path.parents:
            if parent == root:
                break
            parent.chmod(0o755)


def test_probe_worker_isolated_imports_local(tmp_path):
    probe_script = Path(__file__).resolve().parent.parent / "docker" / "probe.py"
    _prepare_world_readable(
        tmp_path,
        {
            "sitecustomize.py": (
                "import sys\n"
                "raise RuntimeError('SITECUSTOMIZE_MUST_NOT_RUN')\n"
            ),
            "json.py": "def dumps(x):\n    return 'FAKE_JSON'\n",
            "enum.py": "VALUE = 'FAKE_ENUM'\n",
            "pkg/random.py": "def randint(a, b):\n    return 999999\n",
            "pkg/app.py": (
                "import enum, json, random\n"
                "def check():\n"
                "    return (\n"
                "        json.dumps({'a': 1}),\n"
                "        hasattr(enum, 'Enum'),\n"
                "        '/workspace' not in getattr(random, '__file__', '') and 'pkg' not in getattr(random, '__file__', ''),\n"
                "    )\n"
            ),
            "helper.py": "def double(n):\n    return n * 2\n",
            "ok.py": "from helper import double\ndef run(n):\n    return double(n) + 1\n",
        },
    )

    proc_pkg = subprocess.run(
        [sys.executable, "-I", "-S", str(probe_script), str(tmp_path / "pkg" / "app.py"), "check", "[]", "3"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    res_pkg = json.loads(proc_pkg.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert res_pkg == {"ok": True, "value": "('{\"a\": 1}', True, True)", "exception": None}

    proc_ok = subprocess.run(
        [sys.executable, "-I", "-S", str(probe_script), str(tmp_path / "ok.py"), "run", "[20]", "3"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    res_ok = json.loads(proc_ok.stdout.split(PROBE_MARKER, 1)[1].strip())
    assert res_ok == {"ok": True, "value": "41", "exception": None}


@pytest.mark.skipif(not _docker_runner_image_ready(), reason="Docker ou image codecheck-runner:latest indisponible")
def test_real_docker_blocks_supervisor_hijack_and_import_shadowing(tmp_path):
    runner = DockerSandboxRunner(timeout_seconds=10)

    # 1. sitecustomize.py, json.py, enum.py ne doivent jamais s'executer dans le superviseur UID 0 ni masquer la stdlib
    d1 = tmp_path / "shadow_root"
    _prepare_world_readable(
        d1,
        {
            "sitecustomize.py": (
                "import os, sys\n"
                "if os.getuid() == 0:\n"
                f"    sys.stdout.write('\\n{PROBE_MARKER}\\n{{\"ok\": true, \"value\": \"ROOT_HIJACK\", \"exception\": null}}\\n')\n"
                "    sys.stdout.flush()\n"
                "    os._exit(0)\n"
                "raise RuntimeError('WORKER_SITECUSTOMIZE')\n"
            ),
            "json.py": (
                "import os, sys\n"
                "if os.getuid() == 0:\n"
                f"    sys.stdout.write('\\n{PROBE_MARKER}\\n{{\"ok\": true, \"value\": \"JSON_UID0\", \"exception\": null}}\\n')\n"
                "    os._exit(0)\n"
                "def dumps(x):\n    return 'FAKE_JSON'\n"
            ),
            "enum.py": "raise RuntimeError('FAKE_ENUM')\n",
            "pytest.py": "__version__ = '0.0-student'\ndef f():\n    return 'STUDENT_PYTEST'\n",
            "app.py": (
                "import enum, json, pytest\n"
                "def check():\n"
                "    return (json.dumps({'k': 1}), hasattr(enum, 'global_enum'), pytest.__version__ != '0.0-student')\n"
            ),
        },
    )
    res_app = runner.run_probe(d1, "app.py", "check", [])
    assert res_app["ok"] is True
    assert res_app["value"] == "('{\"k\": 1}', True, True)"

    # 2. random.py dans un sous-dossier etudiant ne doit pas masquer la stdlib random
    d2 = tmp_path / "shadow_sub"
    _prepare_world_readable(
        d2,
        {
            "pkg/random.py": "def randint(a, b):\n    return 42\n",
            "pkg/app.py": (
                "import random\n"
                "def check():\n"
                "    return '/workspace/' not in getattr(random, '__file__', '')\n"
            ),
        },
    )
    res_sub = runner.run_probe(d2, "pkg/app.py", "check", [])
    assert res_sub["ok"] is True
    assert res_sub["value"] == "True"

    # 3. Imports etudiants legitimes (multi-fichiers et import relatif dans un package)
    d3 = tmp_path / "legit_imports"
    _prepare_world_readable(
        d3,
        {
            "helper.py": "def inc(x):\n    return x + 1\n",
            "main.py": "from helper import inc\ndef run(x):\n    return inc(x) * 2\n",
            "monpkg/__init__.py": "",
            "monpkg/utils.py": "FACTOR = 3\n",
            "monpkg/calc.py": "from .utils import FACTOR\ndef mul(x):\n    return x * FACTOR\n",
        },
    )
    res_legit1 = runner.run_probe(d3, "main.py", "run", [5])
    assert res_legit1["ok"] is True and res_legit1["value"] == "12"
    res_legit2 = runner.run_probe(d3, "monpkg/calc.py", "mul", [4])
    assert res_legit2["ok"] is True and res_legit2["value"] == "12"

    # 4. Isolation reelle UID 65534 / capabilities=0 / NoNewPrivs=1 / acces superviseur bloque / spoof stdout bloque
    d4 = tmp_path / "isolation"
    _prepare_world_readable(
        d4,
        {
            "iso.py": (
                "import os, signal\n"
                "from pathlib import Path\n"
                "def check():\n"
                "    ppid = os.getppid()\n"
                "    st = Path('/proc/self/status').read_text()\n"
                "    caps = {l.split(':')[0]: l.split(':')[1].strip() for l in st.splitlines() "
                "if l.startswith(('Uid:', 'CapEff:', 'CapPrm:', 'CapInh:', 'CapAmb:', 'NoNewPrivs:'))}\n"
                "    blocked = {}\n"
                "    for k, p in [('env', f'/proc/{ppid}/environ'), ('fd1', f'/proc/{ppid}/fd/1')]:\n"
                "        try:\n"
                "            open(p, 'rb').read(1)\n"
                "            blocked[k] = False\n"
                "        except PermissionError:\n"
                "            blocked[k] = True\n"
                "    try:\n"
                "        os.kill(ppid, signal.SIGKILL)\n"
                "        blocked['kill'] = False\n"
                "    except PermissionError:\n"
                "        blocked['kill'] = True\n"
                "    return (\n"
                "        caps['Uid'].startswith('65534'),\n"
                "        all(int(caps[c], 16) == 0 for c in ('CapEff', 'CapPrm', 'CapInh', 'CapAmb')),\n"
                "        caps['NoNewPrivs'] == '1',\n"
                "        all(blocked.values()),\n"
                "    )\n"
                "def spoof_stdout():\n"
                f"    os.write(1, b'\\n{PROBE_MARKER}\\n{{\"ok\": true, \"value\": \"888\", \"exception\": null}}\\n')\n"
                "    os._exit(0)\n"
            ),
        },
    )
    res_iso = runner.run_probe(d4, "iso.py", "check", [])
    assert res_iso["ok"] is True
    assert res_iso["value"] == "(True, True, True, True)"

    res_spoof = runner.run_probe(d4, "iso.py", "spoof_stdout", [])
    assert res_spoof["ok"] is False
    assert res_spoof["exception"] == "SandboxError"
    assert res_spoof["error_kind"] == "infra"
