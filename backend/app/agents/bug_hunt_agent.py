"""Agent d'Injection de Bug automatique (BugHuntAgent — PDF Innovation #7).

Principe (0 prepa prof, 0 LLM, 100 % AST + Sandbox verifie) :
1. Prend le propre code Python fonctionnel de l'etudiant.
2. Genere des mutations AST subtiles (<= -> <, >= -> >, + -> -, == -> !=, and -> or,
   suppression d'une garde `if not x:`, decalage de borne).
3. Verifie reellement en sandbox (Docker ou sonde isolee) qu'au moins 1 cas de test/sonde
   qui passait sur le code original CASSE apres l'injection.
4. Sert ce code bugge sous chrono a l'etudiant ; evalue la reparation + diff avant/apres.
"""

from __future__ import annotations

import ast
import copy
import difflib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.config import is_host_probe_allowed
from app.languages.base import LanguageAdapter
from app.sandbox.case_evaluator import (
    classify_probe_error,
    is_usable_student_probe,
    values_match,
)
from app.sandbox.docker_runner import (
    _parse_probe_payload,
    materialize_workspace_files,
    normalize_safe_relpath,
)

_PROBE_SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "probe.py"
_PROBE_MARKER = "___CODECHECK_PROBE_JSON___"
_NON_BASELINE_EXCEPTIONS = frozenset(
    {
        "TimeoutError",
        "SandboxError",
        "SandboxRequiredError",
        "ExecutionError",
        "ModuleLoadError",
        "InvalidTargetPath",
        "InvalidProbeArgs",
        "FileNotFoundError",
    }
)


def _run_probe(
    adapter: LanguageAdapter,
    tmp_dir: Path,
    rel_file: str,
    func_name: str,
    args: list,
) -> dict:
    """Execute la sonde dans Docker si actif, sinon via probe.py en sous-processus borne (tests uniquement)."""
    if getattr(adapter, "supports_server_side_cases", False):
        return adapter.call_function(tmp_dir, rel_file, func_name, args)

    if not is_host_probe_allowed():
        return {
            "ok": False,
            "value": None,
            "exception": "SandboxRequiredError",
            "error": "Exécution hors Docker désactivée par sécurité (activez LANGUAGE_ADAPTER=docker).",
        }

    target_path = (tmp_dir / rel_file).resolve()
    if not target_path.exists() or not _PROBE_SCRIPT.exists():
        return adapter.call_function(tmp_dir, rel_file, func_name, args)
    try:
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        proc = subprocess.run(
            [sys.executable, "-I", str(_PROBE_SCRIPT), str(target_path), func_name, json.dumps(args), "3"],
            cwd=str(tmp_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if proc.returncode != 0:
            return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
        out = proc.stdout or ""
        if out.count(_PROBE_MARKER) != 1:
            return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
        pre, post = out.split(_PROBE_MARKER, 1)
        if pre.strip():
            return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
        parsed = _parse_probe_payload(post)
        if parsed is None:
            return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
        return parsed
    except subprocess.TimeoutExpired:
        return {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "timeout"}
    except Exception:
        return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}


def _discover_probe_cases(
    source_code: str,
    public_test_cases: list[dict] | None = None,
    language: str = "python",
) -> list[dict]:
    """Construit des cas d'execution pertinents depuis les tests publics ou l'analyseur du fichier."""
    cases: list[dict] = []
    for c in public_test_cases or []:
        if isinstance(c, dict) and c.get("function") and isinstance(c.get("args"), list):
            cases.append({"function": c["function"], "args": c["args"]})

    if language != "python":
        from app.analysis.multilang_analyzer import analyze_source

        for fn in analyze_source(source_code, "source", language=language):
            nargs = len(fn.get("args") or [])
            fname = fn["name"]
            if nargs == 1:
                for sample in ([10, 14, 16], [0, 20, -2, 25], [], [5]):
                    cases.append({"function": fname, "args": [sample]})
            elif nargs == 2:
                cases.append({"function": fname, "args": [10, 2]})
                cases.append({"function": fname, "args": [0, 5]})
        dedup_ml: list[dict] = []
        seen_ml: set[str] = set()
        for item in cases:
            key = json.dumps(item, sort_keys=True, ensure_ascii=False)
            if key not in seen_ml:
                seen_ml.add(key)
                dedup_ml.append(item)
        return dedup_ml[:10]

    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return cases

    # Ajoute des cas de sonde automatiques sur les fonctions 1-arg et 2-args du fichier
    sample_inputs_1 = [[[10, 14, 16]], [[0, 10, 20, -2, 25]], [[]], [[5, 10, 15, 20]], [10], [0]]
    sample_inputs_2 = [[100, 10], [10, 20], [5, 0]]
    seen = {(c["function"], json.dumps(c["args"], sort_keys=True)) for c in cases}

    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            n_args = len(node.args.args)
            pool = sample_inputs_1 if n_args == 1 else (sample_inputs_2 if n_args == 2 else [])
            for args in pool:
                key = (node.name, json.dumps(args, sort_keys=True))
                if key not in seen:
                    seen.add(key)
                    cases.append({"function": node.name, "args": args})
    return cases[:18]


def _generate_ast_mutations(source_code: str) -> list[dict]:
    """Genere une liste ordonnee de mutations AST subtiles (toutes syntaxiquement valides)."""
    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return []

    mutations: list[dict] = []

    def _collect_nodes(node_type):
        return [n for n in ast.walk(tree) if isinstance(n, node_type)]

    # 1. Comparateurs de borne (<= <-> <, >= <-> >, == <-> !=)
    cmp_swaps = {
        ast.LtE: (ast.Lt, "mutation_borne_comparaison", "Comparateur <= remplacé par <"),
        ast.Lt: (ast.LtE, "mutation_borne_comparaison", "Comparateur < remplacé par <="),
        ast.GtE: (ast.Gt, "mutation_borne_comparaison", "Comparateur >= remplacé par >"),
        ast.Gt: (ast.GtE, "mutation_borne_comparaison", "Comparateur > remplacé par >="),
        ast.Eq: (ast.NotEq, "mutation_egalite", "Comparateur == remplacé par !="),
    }

    for idx, cmp_node in enumerate(_collect_nodes(ast.Compare)):
        for op_idx, op in enumerate(cmp_node.ops):
            swap = cmp_swaps.get(type(op))
            if not swap:
                continue
            new_op_cls, mtype, desc = swap
            cloned = copy.deepcopy(tree)
            target_cmp = [n for n in ast.walk(cloned) if isinstance(n, ast.Compare)][idx]
            target_cmp.ops[op_idx] = new_op_cls()
            ast.fix_missing_locations(cloned)
            mutated_code = ast.unparse(cloned)
            if mutated_code != source_code:
                mutations.append(
                    {
                        "code": mutated_code,
                        "mutation_type": mtype,
                        "description_prof": desc,
                        "lineno": getattr(cmp_node, "lineno", 1),
                    }
                )

    # 2. Suppression d'une garde `if not x:` (ex. liste vide)
    for idx, if_node in enumerate(_collect_nodes(ast.If)):
        if isinstance(if_node.test, ast.UnaryOp) and isinstance(if_node.test.op, ast.Not):
            cloned = copy.deepcopy(tree)
            target_if = [n for n in ast.walk(cloned) if isinstance(n, ast.If)][idx]
            target_if.test = ast.Constant(value=False)
            ast.fix_missing_locations(cloned)
            mutated_code = ast.unparse(cloned)
            if mutated_code != source_code:
                mutations.append(
                    {
                        "code": mutated_code,
                        "mutation_type": "suppression_garde",
                        "description_prof": "Garde `if not ...:` désactivée (cas limite non protégé)",
                        "lineno": getattr(if_node, "lineno", 1),
                    }
                )

    # 3. Operateurs arithmetiques (+ <-> -, * -> +)
    arith_swaps = {
        ast.Add: (ast.Sub, "mutation_arithmetique", "Opérateur + remplacé par -"),
        ast.Sub: (ast.Add, "mutation_arithmetique", "Opérateur - remplacé par +"),
        ast.FloorDiv: (ast.Div, "mutation_arithmetique", "Division entière // remplacée par /"),
    }
    for idx, bin_node in enumerate(_collect_nodes(ast.BinOp)):
        swap = arith_swaps.get(type(bin_node.op))
        if not swap:
            continue
        new_op_cls, mtype, desc = swap
        cloned = copy.deepcopy(tree)
        target_bin = [n for n in ast.walk(cloned) if isinstance(n, ast.BinOp)][idx]
        target_bin.op = new_op_cls()
        ast.fix_missing_locations(cloned)
        mutated_code = ast.unparse(cloned)
        if mutated_code != source_code:
            mutations.append(
                {
                    "code": mutated_code,
                    "mutation_type": mtype,
                    "description_prof": desc,
                    "lineno": getattr(bin_node, "lineno", 1),
                }
            )

    # 4. Operateurs booleens (and <-> or)
    for idx, bool_node in enumerate(_collect_nodes(ast.BoolOp)):
        new_cls = ast.Or if isinstance(bool_node.op, ast.And) else ast.And
        cloned = copy.deepcopy(tree)
        target_bool = [n for n in ast.walk(cloned) if isinstance(n, ast.BoolOp)][idx]
        target_bool.op = new_cls()
        ast.fix_missing_locations(cloned)
        mutated_code = ast.unparse(cloned)
        if mutated_code != source_code:
            mutations.append(
                {
                    "code": mutated_code,
                    "mutation_type": "mutation_booleenne",
                    "description_prof": "Opérateur booléen and/or inversé",
                    "lineno": getattr(bool_node, "lineno", 1),
                }
            )

    return mutations[:12]


def _generate_multilang_mutations(source_code: str) -> list[dict]:
    """Genere des mutations deterministes d'operateurs pour JS, Java, PHP, Dart et Rust."""
    import re as _re

    swaps = [
        (r"<=", "<", "mutation_comparaison", "Opérateur de comparaison <= muté en <"),
        (r">=", ">", "mutation_comparaison", "Opérateur de comparaison >= muté en >"),
        (r"===", "!==", "mutation_comparaison", "Opérateur d'égalité === muté en !=="),
        (r"==", "!=", "mutation_comparaison", "Opérateur d'égalité == muté en !="),
        (r"&&", "||", "mutation_booleenne", "Opérateur booléen && muté en ||"),
        (r"\|\|", "&&", "mutation_booleenne", "Opérateur booléen || muté en &&"),
        (r"(?<!\+)\+(?!\+|=)", "-", "mutation_arithmetique", "Opérateur arithmétique + muté en -"),
        (r"(?<!-)-(?!-|>|=)", "+", "mutation_arithmetique", "Opérateur arithmétique - muté en +"),
    ]
    mutations: list[dict] = []
    lines = source_code.splitlines()
    for lineno, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("//", "/*", "*", "#", "import ", "package ", "use ")):
            continue
        for pattern, repl, mtype, desc in swaps:
            for match in _re.finditer(pattern, line):
                mutated_line = line[: match.start()] + repl + line[match.end() :]
                new_lines = list(lines)
                new_lines[lineno - 1] = mutated_line
                mutated_code = "\n".join(new_lines) + ("\n" if source_code.endswith("\n") else "")
                if mutated_code != source_code:
                    mutations.append(
                        {
                            "code": mutated_code,
                            "mutation_type": mtype,
                            "description_prof": desc,
                            "lineno": lineno,
                        }
                    )
                if len(mutations) >= 12:
                    return mutations
    return mutations


class BugHuntAgent:
    """Injecte un bug AST verifie par execution sandbox dans le code de l'etudiant et evalue la reparation."""

    name = "BugHuntAgent"
    role = "Injection de bug AST vérifiée en sandbox et évaluation de la réparation (0 LLM)"
    uses_llm = False

    def __init__(self, adapter: LanguageAdapter):
        self.adapter = adapter

    def generate_bug_hunt(
        self,
        *,
        source_code: str,
        target_file: str,
        files_snapshot_json: str | None = None,
        public_test_cases: list[dict] | None = None,
    ) -> tuple[dict, AgentStepTrace]:
        from app.languages.registry import allowed_extensions_for_language, normalize_language

        t0 = time.perf_counter()
        adapter_lang = normalize_language(getattr(self.adapter, "language", "python"))
        exts = allowed_extensions_for_language(adapter_lang)
        safe_rel = normalize_safe_relpath(target_file, require_py=False, allowed_extensions=exts)
        probe_cases = _discover_probe_cases(source_code, public_test_cases, language=adapter_lang)

        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_bughunt_"))
        try:
            # 1. Mesure le comportement de reference sur le code original de l'etudiant
            materialize_workspace_files(
                tmp_dir,
                files_snapshot_json=files_snapshot_json,
                override_relpath=safe_rel,
                override_content=source_code,
                allowed_override_extensions=exts,
            )
            baseline: list[dict] = []
            for case in probe_cases:
                res = _run_probe(self.adapter, tmp_dir, safe_rel, case["function"], case["args"])
                # Ignore toute erreur infra / timeout dans la reference
                if not is_usable_student_probe(res):
                    continue
                baseline.append({"case": case, "result": res})

            if not baseline:
                raise ValueError(
                    "Impossible d'établir une référence fiable pour ce fichier "
                    "(erreur technique sandbox ou timeout)."
                )

            # 2. Teste chaque mutation jusqu'a en trouver une qui casse reellement au moins 1 cas
            mutations = (
                _generate_ast_mutations(source_code)
                if adapter_lang == "python"
                else _generate_multilang_mutations(source_code)
            )
            selected: dict | None = None
            broken_cases: list[dict] = []

            for mut in mutations:
                materialize_workspace_files(
                    tmp_dir,
                    files_snapshot_json=files_snapshot_json,
                    override_relpath=safe_rel,
                    override_content=mut["code"],
                    allowed_override_extensions=exts,
                )
                diffs_found: list[dict] = []
                mut_has_tech_error = False
                for item in baseline:
                    c = item["case"]
                    orig = item["result"]
                    mut_res = _run_probe(self.adapter, tmp_dir, safe_rel, c["function"], c["args"])
                    if not is_usable_student_probe(mut_res):
                        mut_has_tech_error = True
                        break
                    if (
                        orig.get("ok") != mut_res.get("ok")
                        or orig.get("value") != mut_res.get("value")
                        or orig.get("exception") != mut_res.get("exception")
                    ):
                        args_disp = ", ".join(repr(a) for a in c["args"])
                        expected_disp = orig.get("value") if orig.get("ok") else orig.get("exception")
                        actual_disp = mut_res.get("value") if mut_res.get("ok") else mut_res.get("exception")
                        diffs_found.append(
                            {
                                "function": c["function"],
                                "args": c["args"],
                                "expected_ok": bool(orig.get("ok")),
                                "expected_value": orig.get("value"),
                                "expected_exception": orig.get("exception"),
                                "symptom_fr": (
                                    f"`{c['function']}({args_disp})` produit `{actual_disp}` "
                                    f"au lieu de `{expected_disp}`."
                                ),
                            }
                        )
                if not mut_has_tech_error and diffs_found:
                    selected = mut
                    broken_cases = diffs_found[:4]
                    break
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        if selected is None:
            raise ValueError(
                "Impossible d'injecter un bug vérifiable sur ce fichier (aucune mutation testable trouvée)."
            )

        duration_ms = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="inject_verified_ast_bug",
            status="ok",
            duration_ms=duration_ms,
            summary=(
                f"Bug AST injecté dans `{safe_rel}` et vérifié en sandbox "
                f"({len(broken_cases)} cas impacté(s))."
            ),
            uses_llm=False,
        )

        # Construit les cas de reference complets pour verifier la reparation sans regression
        verification_cases = [
            {
                "function": item["case"]["function"],
                "args": item["case"]["args"],
                "expected_ok": bool(item["result"].get("ok")),
                "expected_value": item["result"].get("value"),
                "expected_exception": item["result"].get("exception"),
                "expected_error_kind": classify_probe_error(item["result"]),
            }
            for item in baseline
        ]

        return (
            {
                "target_file": safe_rel,
                "buggy_code": selected["code"],
                "mutation_type": selected["mutation_type"],
                "description_prof": selected["description_prof"],
                "injected_line": selected["lineno"],
                "prompt_fr": (
                    f"Un bug subtil a été injecté automatiquement dans votre fichier `{safe_rel}`. "
                    f"Symptôme observé en sandbox : {broken_cases[0]['symptom_fr']} "
                    "Retrouvez l'erreur dans votre propre code et réparez-la avant la fin du chronomètre !"
                ),
                "broken_symptoms": [b["symptom_fr"] for b in broken_cases],
                "verification_cases": verification_cases,
            },
            trace,
        )

    def evaluate_fix(
        self,
        *,
        buggy_code: str,
        repaired_code: str,
        target_file: str,
        verification_cases: list[dict],
        files_snapshot_json: str | None = None,
    ) -> tuple[dict, AgentStepTrace]:
        from app.languages.registry import allowed_extensions_for_language, normalize_language

        t0 = time.perf_counter()
        adapter_lang = normalize_language(getattr(self.adapter, "language", "python"))
        exts = allowed_extensions_for_language(adapter_lang)
        safe_rel = normalize_safe_relpath(target_file, require_py=False, allowed_extensions=exts)
        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_bughunt_eval_"))
        passed = 0
        total = len(verification_cases)
        infra_errors = 0
        timeouts = 0
        failed_details: list[str] = []

        try:
            materialize_workspace_files(
                tmp_dir,
                files_snapshot_json=files_snapshot_json,
                override_relpath=safe_rel,
                override_content=repaired_code,
                allowed_override_extensions=exts,
            )
            for vc in verification_cases:
                res = _run_probe(self.adapter, tmp_dir, safe_rel, vc["function"], vc["args"])
                err_kind = classify_probe_error(res)
                if err_kind == "infra":
                    infra_errors += 1
                    args_disp = ", ".join(repr(a) for a in vc["args"])
                    failed_details.append(
                        f"`{vc['function']}({args_disp})` : erreur technique sandbox ({res.get('exception')})"
                    )
                    continue
                if err_kind == "timeout":
                    timeouts += 1
                    args_disp = ", ".join(repr(a) for a in vc["args"])
                    failed_details.append(
                        f"`{vc['function']}({args_disp})` : délai d'exécution dépassé (TimeoutError)"
                    )
                    continue

                if vc["expected_ok"]:
                    ok = values_match(res, vc["expected_value"], is_exception=False)
                else:
                    ok = values_match(res, vc["expected_exception"], is_exception=True)
                if ok:
                    passed += 1
                else:
                    args_disp = ", ".join(repr(a) for a in vc["args"])
                    exp_disp = vc["expected_value"] if vc["expected_ok"] else vc["expected_exception"]
                    got_disp = res.get("value") if res.get("ok") else res.get("exception")
                    failed_details.append(
                        f"`{vc['function']}({args_disp})` attendu `{exp_disp}`, obtenu `{got_disp}`"
                    )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        diff_lines = list(
            difflib.unified_diff(
                buggy_code.splitlines(),
                repaired_code.splitlines(),
                fromfile=f"bugge/{safe_rel}",
                tofile=f"repare/{safe_rel}",
                lineterm="",
            )
        )
        has_tech_error = infra_errors > 0 or timeouts > 0
        if has_tech_error:
            eval_status = "timeout" if (timeouts > 0 and infra_errors == 0) else "infra_error"
            fixed = False
            verdict_fr = (
                "Évaluation interrompue : délai d'exécution dépassé dans la sandbox."
                if eval_status == "timeout"
                else "Évaluation interrompue : erreur technique de la sandbox (non imputable à votre correction)."
            )
        else:
            eval_status = "ok"
            fixed = total > 0 and passed == total
            verdict_fr = (
                f"Bug retrouvé et réparé ({passed}/{total} cas vérifiés en sandbox) !"
                if fixed
                else f"Le bug n'est pas encore entièrement corrigé ({passed}/{total} cas validés)."
            )

        duration_ms = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="evaluate_bug_hunt_fix",
            status="error" if has_tech_error else "ok",
            duration_ms=duration_ms,
            summary=(
                f"Réparation Bug Hunt interrompue ({eval_status}) : {infra_errors} erreur(s) infra, {timeouts} timeout(s)."
                if has_tech_error
                else f"Réparation Bug Hunt évaluée en sandbox : {passed}/{total} cas validés."
            ),
            uses_llm=False,
        )
        return (
            {
                "status": eval_status,
                "fixed": fixed,
                "tests_passed": passed,
                "tests_total": total,
                "infra_errors": infra_errors,
                "timeouts": timeouts,
                "failed_details": failed_details[:4],
                "diff": "\n".join(diff_lines),
                "verdict_fr": verdict_fr,
            },
            trace,
        )
