"""Tests complets de la Sandbox Multi-Langages CodeCheck (Spec #10 + PHP, Dart, Rust).

Couvre les 6 langages : Python, JavaScript (Node.js), Java, PHP, Dart et Rust :
- Registre central & endpoint GET /api/system/languages
- Analyseur statique multi-langages (extraction de fonctions, arguments, complexite)
- Drapeaux Docker durcis, marqueur nonce anti-forge, nettoyage zombie sur timeout
- Resolution multi-dossiers `auto` & evaluation serveur `evaluate_cases_server_side`
- Creation de TP multi-langages via POST /api/assignments & validation npm/PyPI
- Execution reelle live de `backend/docker/probe.mjs` avec Node.js
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app import config
from app.analysis.multilang_analyzer import analyze_source
from app.languages.docker_multilang import (
    DartDockerAdapter,
    JavaDockerAdapter,
    MultiLangDockerRunner,
    NodeDockerAdapter,
    PhpDockerAdapter,
    RustDockerAdapter,
)
from app.languages.docker_python import PythonDockerAdapter
from app.languages.registry import (
    SUPPORTED_LANGUAGES,
    get_default_docker_image,
    normalize_language,
)
from app.main import app
from app.orchestrator import get_language_adapter
from app.sandbox.case_evaluator import (
    build_function_file_map,
    evaluate_cases_server_side,
    resolve_target_file_in_repo,
)
from app.sandbox.image_builder import DependencyValidationError, validate_dependencies

DOCKER_DIR = Path(__file__).resolve().parent.parent / "docker"


def _get_teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _mock_probe_docker(payload: dict, *, prefix: str = ""):
    def _runner(cmd, *args, **kwargs):
        marker = "___CODECHECK_PROBE_JSON___"
        for item in cmd:
            if isinstance(item, str) and item.startswith("CODECHECK_PROBE_MARKER="):
                marker = item.split("=", 1)[1]
                break
        return MagicMock(stdout=f"{prefix}\n{marker}\n{json.dumps(payload)}\n", stderr="")

    return _runner


def test_registry_supports_all_six_languages_and_aliases():
    assert set(SUPPORTED_LANGUAGES.keys()) == {"python", "javascript", "java", "php", "dart", "rust"}
    assert normalize_language("NodeJS") == "javascript"
    assert normalize_language("js") == "javascript"
    assert normalize_language("JDK") == "java"
    assert normalize_language("php8") == "php"
    assert normalize_language("Dart") == "dart"
    assert normalize_language("rush") == "rust"
    assert normalize_language("rs") == "rust"

    with pytest.raises(ValueError):
        normalize_language("cobol")

    # Tous les Dockerfiles et scripts de sonde existent bien sur disque
    expected_files = [
        "Dockerfile.runner", "probe.py",
        "Dockerfile.node", "probe.mjs",
        "Dockerfile.java", "Probe.java",
        "Dockerfile.php", "probe.php",
        "Dockerfile.dart", "probe.dart",
        "Dockerfile.rust", "probe_rust.rs",
    ]
    for fname in expected_files:
        assert (DOCKER_DIR / fname).is_file(), f"Fichier manquant : {fname}"


def test_system_languages_endpoint_lists_all_six_languages():
    with TestClient(app) as client:
        res = client.get("/api/system/languages")
        assert res.status_code == 200
        langs = {item["id"]: item for item in res.json()["languages"]}
        assert set(langs.keys()) == {"python", "javascript", "java", "php", "dart", "rust"}
        assert langs["javascript"]["supports_dynamic_deps"] is True
        assert langs["javascript"]["package_manager"] == "npm"
        assert langs["java"]["docker_image"] == "codecheck-runner-java:latest"
        assert langs["php"]["docker_image"] == "codecheck-runner-php:latest"
        assert langs["dart"]["docker_image"] == "codecheck-runner-dart:latest"
        assert langs["rust"]["docker_image"] == "codecheck-runner-rust:latest"


def test_multilang_static_analyzer_extracts_functions_for_js_java_php_dart_rust():
    js_src = """
// Commentaire avec function factice(x) {}
export function moyenne(notes) {
  if (!notes.length) throw new Error("vide");
  let s = 0;
  for (const n of notes) s += n;
  return s / notes.length;
}
export const doubler = (x) => x * 2;
"""
    js_fns = {f["name"]: f for f in analyze_source(js_src, "stats.js", language="javascript")}
    assert "moyenne" in js_fns and "doubler" in js_fns
    assert "factice" not in js_fns
    assert js_fns["moyenne"]["args"] == ["notes"]
    assert js_fns["moyenne"]["loops"] >= 1

    java_src = """
public class Stats {
    public Stats() {}
    public static void main(String[] args) {}
    public static double moyenne(int[] notes) {
        if (notes.length == 0) throw new IllegalArgumentException("vide");
        double s = 0;
        for (int n : notes) s += n;
        return s / notes.length;
    }
}
"""
    java_fns = {f["name"]: f for f in analyze_source(java_src, "Stats.java", language="java")}
    assert list(java_fns.keys()) == ["moyenne"]
    assert java_fns["moyenne"]["args"] == ["notes"]

    php_src = """<?php
class Stats {
    public function __construct() {}
    public static function moyenne(array $notes): float {
        if (count($notes) === 0) { throw new InvalidArgumentException("vide"); }
        $s = 0;
        foreach ($notes as $n) { $s += $n; }
        return $s / count($notes);
    }
}
function somme(int $a, int $b): int {
    return $a + $b;
}
"""
    php_fns = {f["name"]: f for f in analyze_source(php_src, "stats.php", language="php")}
    assert "moyenne" in php_fns and "somme" in php_fns
    assert "__construct" not in php_fns
    assert php_fns["somme"]["args"] == ["a", "b"]

    dart_src = """
void main() {}

double moyenne(List<num> notes) {
  if (notes.isEmpty) throw ArgumentError('vide');
  num total = 0;
  for (final n in notes) { total += n; }
  return total / notes.length;
}

int doubler(int x) => x * 2;
"""
    dart_fns = {f["name"]: f for f in analyze_source(dart_src, "stats.dart", language="dart")}
    assert "moyenne" in dart_fns and "doubler" in dart_fns
    assert "main" not in dart_fns
    assert dart_fns["moyenne"]["args"] == ["notes"]

    rust_src = """
pub fn moyenne(notes: &[f64]) -> f64 {
    if notes.is_empty() {
        panic!("vide");
    }
    let mut s = 0.0;
    for n in notes {
        s += n;
    }
    s / (notes.len() as f64)
}

#[test]
fn test_moyenne_unit() {}

fn main() {}
"""
    rust_fns = {f["name"]: f for f in analyze_source(rust_src, "stats.rs", language="rust")}
    assert list(rust_fns.keys()) == ["moyenne"]
    assert rust_fns["moyenne"]["args"] == ["notes"]


@pytest.mark.parametrize(
    "lang,expected_cls,filename,entry_prefix",
    [
        ("javascript", NodeDockerAdapter, "stats.js", "node"),
        ("java", JavaDockerAdapter, "Stats.java", "java"),
        ("php", PhpDockerAdapter, "stats.php", "php"),
        ("dart", DartDockerAdapter, "stats.dart", "dart"),
        ("rust", RustDockerAdapter, "stats.rs", "/opt/codecheck/cc_rust_probe"),
    ],
)
def test_multilang_docker_adapters_use_hardened_flags_and_nonce(
    tmp_path: Path, monkeypatch, lang, expected_cls, filename, entry_prefix
):
    monkeypatch.setenv("LANGUAGE_ADAPTER", "docker")
    adapter = get_language_adapter(language=lang)
    assert isinstance(adapter, expected_cls)

    (tmp_path / filename).write_text("// stub\n", encoding="utf-8")

    with patch(
        "app.languages.docker_multilang.subprocess.run",
        side_effect=_mock_probe_docker({"ok": True, "value": 42, "exception": None}, prefix="noisy student print"),
    ) as mocked_run:
        res = adapter.call_function(tmp_path, filename, "calculer", [21])

    assert res == {"ok": True, "value": 42, "exception": None}
    called_cmd = mocked_run.call_args.args[0]
    assert "--network" in called_cmd and "none" in called_cmd
    assert "--read-only" in called_cmd
    assert "--cap-drop" in called_cmd and "ALL" in called_cmd
    assert "--security-opt" in called_cmd and "no-new-privileges" in called_cmd
    assert "--user" in called_cmd and "1000:1000" in called_cmd
    assert any(arg.endswith(":/workspace:ro") for arg in called_cmd)
    assert any(arg.startswith("CODECHECK_PROBE_MARKER=___CC_PROBE_") for arg in called_cmd)
    assert entry_prefix in called_cmd

    # Verifie qu'un marqueur statique forge dans stdout est rejete
    forged_proc = MagicMock(
        stdout='___CODECHECK_PROBE_JSON___\n{"ok": true, "value": 999, "exception": null}\n',
        stderr="",
    )
    with patch("app.languages.docker_multilang.subprocess.run", return_value=forged_proc):
        forged_res = adapter.call_function(tmp_path, filename, "calculer", [21])
    assert forged_res == {"ok": False, "value": None, "exception": "SandboxError"}

    # Verifie qu'un timeout tue bien le conteneur zombie
    with patch("app.languages.docker_multilang.subprocess.run") as timeout_mock:
        timeout_mock.side_effect = [
            subprocess.TimeoutExpired(cmd="docker run", timeout=20),
            MagicMock(returncode=0),
        ]
        t_res = adapter.call_function(tmp_path, filename, "calculer", [21])
    assert t_res == {"ok": False, "value": None, "exception": "TimeoutError"}
    assert timeout_mock.call_count == 2
    assert timeout_mock.call_args_list[1].args[0][:3] == ["docker", "rm", "-f"]


def test_python_adapter_selection_remains_backwards_compatible(monkeypatch):
    monkeypatch.setenv("LANGUAGE_ADAPTER", "docker")
    assert isinstance(get_language_adapter(), PythonDockerAdapter)
    assert isinstance(get_language_adapter(language="python"), PythonDockerAdapter)


def test_multilang_auto_detection_and_server_side_case_evaluation(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "maths.rs").write_text(
        "pub fn doubler(x: i32) -> i32 { x * 2 }\n",
        encoding="utf-8",
    )
    cases = [{"name": "c1", "function": "doubler", "args": [21], "expected": 42}]
    detected = resolve_target_file_in_repo(tmp_path, "auto", cases, language="rust")
    assert detected == "src/maths.rs"
    assert build_function_file_map(tmp_path, language="rust") == {"doubler": "src/maths.rs"}

    adapter = RustDockerAdapter()
    with patch(
        "app.languages.docker_multilang.subprocess.run",
        side_effect=_mock_probe_docker({"ok": True, "value": 42, "exception": None}),
    ):
        eval_res = evaluate_cases_server_side(adapter, tmp_path, "auto", cases)
    assert eval_res["status"] == "ok"
    assert eval_res["passed"] == 1 and eval_res["total"] == 1


def test_validate_dependencies_supports_npm_and_blocks_unsafe_specs():
    assert validate_dependencies(["lodash", "dayjs@1.11.13", "@types/node"], language="javascript") == [
        "lodash",
        "dayjs@1.11.13",
        "@types/node",
    ]
    with pytest.raises(DependencyValidationError):
        validate_dependencies(["--registry=http://evil.com"], language="javascript")
    with pytest.raises(DependencyValidationError):
        validate_dependencies(["serde"], language="rust")


def test_create_multilang_assignments_via_api():
    fake_proc = subprocess.CompletedProcess(
        args=["docker", "build"], returncode=0, stdout="Successfully built", stderr=""
    )
    with TestClient(app) as client:
        headers = _get_teacher_headers(client)

        # 1. Creation TP JavaScript avec dependance npm (build dynamique)
        with patch("app.sandbox.image_builder.subprocess.run", return_value=fake_proc):
            r_js = client.post(
                "/api/assignments",
                headers=headers,
                json={
                    "id": "tp-node-ml",
                    "class_code": "L3GL-ISI",
                    "title": "TP Node.js Algorithmes",
                    "description": "Manipulation de tableaux en JS",
                    "instructions": "Implémentez moyenne(notes)",
                    "language": "javascript",
                    "challenge_target_file": "stats.js",
                    "dependencies": ["lodash"],
                    "public_test_cases": [
                        {"name": "moy", "function": "moyenne", "args": [[10, 20]], "expected": 15}
                    ],
                },
            )
        assert r_js.status_code == 201, r_js.text
        assert r_js.json()["language"] == "javascript"
        assert r_js.json()["dependencies"] == ["lodash"]

        # 2. Creation TP Java, PHP, Dart et Rust (alias "rush" normalise en "rust")
        for lang_in, lang_out, target, expected_img in [
            ("java", "java", "Stats.java", get_default_docker_image("java")),
            ("php", "php", "stats.php", get_default_docker_image("php")),
            ("dart", "dart", "stats.dart", get_default_docker_image("dart")),
            ("rush", "rust", "stats.rs", get_default_docker_image("rust")),
        ]:
            r = client.post(
                "/api/assignments",
                headers=headers,
                json={
                    "id": f"tp-{lang_out}-ml",
                    "class_code": "L3GL-ISI",
                    "title": f"TP {lang_out.upper()} Sandbox",
                    "description": "Test multi-langages",
                    "instructions": "Implémentez la fonction demandée.",
                    "language": lang_in,
                    "challenge_target_file": target,
                    "public_test_cases": [
                        {"name": "c1", "function": "doubler", "args": [5], "expected": 10}
                    ],
                },
            )
            assert r.status_code == 201, r.text
            body = r.json()
            assert body["language"] == lang_out
            assert body["docker_image"] == expected_img
            assert body["image_status"] == "ready"

        # 3. Mauvaise extension pour Rust (.py au lieu de .rs) -> 400
        r_bad_ext = client.post(
            "/api/assignments",
            headers=headers,
            json={
                "id": "tp-rust-badext",
                "class_code": "L3GL-ISI",
                "title": "TP Rust Bad Ext",
                "description": "Test",
                "instructions": "Test",
                "language": "rust",
                "challenge_target_file": "stats.py",
                "public_test_cases": [
                    {"name": "c1", "function": "doubler", "args": [5], "expected": 10}
                ],
            },
        )
        assert r_bad_ext.status_code == 400

        # 4. Langage inconnu -> 400
        r_bad_lang = client.post(
            "/api/assignments",
            headers=headers,
            json={
                "id": "tp-cobol-bad",
                "class_code": "L3GL-ISI",
                "title": "TP COBOL",
                "description": "Test",
                "instructions": "Test",
                "language": "cobol",
                "challenge_target_file": "auto",
                "public_test_cases": [
                    {"name": "c1", "function": "doubler", "args": [5], "expected": 10}
                ],
            },
        )
        assert r_bad_lang.status_code == 400


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js non installé localement")
def test_live_node_probe_mjs_executes_and_isolates_stdout(tmp_path: Path):
    """Execute reellement backend/docker/probe.mjs via Node.js : stdout bruyant, retour exact et exception."""
    js_file = tmp_path / "stats.js"
    js_file.write_text(
        """
function moyenne(notes) {
  console.log("BRUIT ETUDIANT ___CODECHECK_PROBE_JSON___ {\\"ok\\":true,\\"value\\":999}");
  if (!notes || notes.length === 0) {
    throw new RangeError("liste vide");
  }
  return notes.reduce((a, b) => a + b, 0) / notes.length;
}
module.exports = { moyenne };
""",
        encoding="utf-8",
    )
    marker = "___CC_LIVE_NODE_TEST_9f8e7d___"
    env = dict(os.environ)
    env["CODECHECK_PROBE_MARKER"] = marker

    proc_ok = subprocess.run(
        ["node", str(DOCKER_DIR / "probe.mjs"), "stats.js", "moyenne", json.dumps([[10, 14, 16]])],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert marker in proc_ok.stdout, proc_ok.stderr
    data_ok = json.loads(proc_ok.stdout.rsplit(marker, 1)[1].strip().splitlines()[0])
    assert data_ok["ok"] is True
    assert abs(data_ok["value"] - 13.3333333333) < 1e-4

    proc_exc = subprocess.run(
        ["node", str(DOCKER_DIR / "probe.mjs"), "stats.js", "moyenne", json.dumps([[]])],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    data_exc = json.loads(proc_exc.stdout.rsplit(marker, 1)[1].strip().splitlines()[0])
    assert data_exc == {"ok": False, "value": None, "exception": "RangeError"}


@pytest.mark.skipif(shutil.which("dart") is None, reason="Dart SDK non installé localement")
def test_live_dart_probe_executes_and_isolates_print(tmp_path: Path):
    """M4 : Execute reellement backend/docker/probe.dart via Dart 3 SDK : print isole, float et ArgumentError."""
    dart_file = tmp_path / "stats.dart"
    dart_file.write_text(
        """
double moyenne(List<num> notes) {
  print('BRUIT ETUDIANT');
  if (notes.isEmpty) throw ArgumentError('liste vide');
  return notes.reduce((a, b) => a + b) / notes.length;
}
""",
        encoding="utf-8",
    )
    marker = "___CC_LIVE_DART_TEST_1a2b3c___"
    env = dict(os.environ)
    env["CODECHECK_PROBE_MARKER"] = marker

    proc_ok = subprocess.run(
        [shutil.which("dart") or "dart", "run", str(DOCKER_DIR / "probe.dart"), "stats.dart", "moyenne", json.dumps([[10, 14, 16]])],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert marker in proc_ok.stdout, proc_ok.stderr
    data_ok = json.loads(proc_ok.stdout.rsplit(marker, 1)[1].strip().splitlines()[0])
    assert data_ok["ok"] is True
    assert abs(data_ok["value"] - 13.3333333333) < 1e-4

    proc_exc = subprocess.run(
        [shutil.which("dart") or "dart", "run", str(DOCKER_DIR / "probe.dart"), "stats.dart", "moyenne", json.dumps([[]])],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    data_exc = json.loads(proc_exc.stdout.rsplit(marker, 1)[1].strip().splitlines()[0])
    assert data_exc == {"ok": False, "value": None, "exception": "ArgumentError"}


def test_multilang_examiner_oral_defense_and_bughunt_agents():
    """M1, M2, M3, M7, M8 : Verifie ExaminerAgent, OralDefenseAgent et BugHuntAgent sur JS/Java/Dart/Rust."""
    from app.agents.bug_hunt_agent import BugHuntAgent
    from app.agents.examiner_agent import ExaminerAgent
    from app.agents.oral_defense_agent import _build_oral_questions
    from app.api.routes import _effective_target_file
    from app.db.database import SessionLocal
    from app.db.models import Assignment, Submission
    from app.llm.fallback import FallbackLLMClient

    # M7 : arrow function JS sans parentheses & skip constructeur Dart
    js_single = "export const triple = x => x * 3;\n"
    assert [f["name"] for f in analyze_source(js_single, "a.js", language="javascript")] == ["triple"]
    dart_cls = "class Calc { Calc(int x) {} }\nint add(int a, int b) { return a + b; }\n"
    assert [f["name"] for f in analyze_source(dart_cls, "calc.dart", language="dart")] == ["add"]

    # M2 & M8 : OralDefenseAgent + _effective_target_file sur Java
    java_code = (
        "public class Stats {\n"
        "  public static int somme(int a, int b) { return a + b; }\n"
        "  public static double moyenne(int[] notes) { if (notes.length == 0) throw new IllegalArgumentException(); return 0; }\n"
        "}\n"
    )
    sub_java = Submission(
        id="sub-oral-java",
        assignment_id="tp-java-oral",
        student_name="Awa Java",
        repo_url="upload://java",
        status="ready",
        source_code_snapshot=java_code,
        files_snapshot_json=json.dumps([{"path": "src/Stats.java", "content": java_code}]),
    )
    assign_java = Assignment(
        id="tp-java-oral",
        class_code="L3GL-ISI",
        teacher_name="Prof",
        title="TP Java",
        language="java",
        public_tests_path=".",
        hidden_tests_path=".",
        challenge_prompt="Test",
        challenge_target_file="auto",
    )
    assert _effective_target_file(sub_java, assign_java) == "src/Stats.java"
    oral_qs = _build_oral_questions(sub_java, language="fr", programming_language="java")
    assert len(oral_qs) == 2
    assert {q["function"] for q in oral_qs} == {"somme", "moyenne"}
    assert all(q["file"] == "src/Stats.java" for q in oral_qs)

    # M3 : BugHuntAgent sur JavaScript (mutation <= -> < ou + -> - verifiee par adaptateur)
    js_code = "export function somme(a, b) {\n  return a + b;\n}\n"

    class _JsInlineAdapter:
        language = "javascript"
        supports_server_side_cases = True

        def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
            src = (repo_dir / target_file).read_text(encoding="utf-8")
            a, b = args[0], args[1]
            if "a - b" in src:
                return {"ok": True, "value": a - b, "exception": None}
            return {"ok": True, "value": a + b, "exception": None}

    bh_agent = BugHuntAgent(_JsInlineAdapter())
    hunt, _ = bh_agent.generate_bug_hunt(
        source_code=js_code,
        target_file="stats.js",
        public_test_cases=[{"function": "somme", "args": [10, 4], "expected": 14}],
    )
    assert "a - b" in hunt["buggy_code"]
    eval_res, _ = bh_agent.evaluate_fix(
        buggy_code=hunt["buggy_code"],
        repaired_code=js_code,
        target_file="stats.js",
        verification_cases=hunt["verification_cases"],
    )
    assert eval_res["fixed"] is True

    # M1 : ExaminerAgent sur Rust (ne crash plus avec SyntaxError Python !)
    rust_code = "pub fn doubler(x: i32) -> i32 { x * 2 }\n"

    class _RustInlineAdapter:
        language = "rust"
        supports_server_side_cases = True

        def call_function(self, repo_dir: Path, target_file: str, func_name: str, args: list) -> dict:
            return {"ok": True, "value": args[0] * 2, "exception": None}

    with TestClient(app):
        with SessionLocal() as db:
            a_rust = Assignment(
                id="tp-rust-examiner-m1",
                class_code="L3GL-ISI",
                teacher_name="Prof",
                title="TP Rust",
                language="rust",
                public_tests_path=".",
                hidden_tests_path=".",
                challenge_prompt="Test",
                challenge_target_file="auto",
                public_test_cases_json=json.dumps([{"function": "doubler", "args": [7], "expected": 14}]),
            )
            s_rust = Submission(
                id="sub-rust-examiner-m1",
                assignment_id=a_rust.id,
                student_name="Moussa Rust",
                repo_url="upload://rust",
                status="ready",
                source_code_snapshot=rust_code,
                files_snapshot_json=json.dumps([{"path": "src/stats.rs", "content": rust_code}]),
            )
            db.add(a_rust)
            db.add(s_rust)
            db.commit()
            try:
                ex = ExaminerAgent(adapter=_RustInlineAdapter(), llm=FallbackLLMClient())
                st = ex.advance_until_question_or_done(db, s_rust, a_rust)
                assert st["pending_question"] is not None
                assert st["pending_question"]["function"] == "doubler"
                assert st["pending_question"]["file"] == "src/stats.rs"
            finally:
                db.delete(s_rust)
                db.delete(a_rust)
                db.commit()

