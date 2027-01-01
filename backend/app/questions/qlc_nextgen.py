"""Moteur de Questions QLC Nouvelle Generation (PDF Innovation #8 — Recherche SIGCSE).

Genere 3 familles de questions de comprehension profonde, 100 % prouvees par execution
reelle isolee en sandbox Docker via `adapter.call_function(...)` (ZERO hallucination LLM) :

1. `mutation_impact` (Mutation) :
   Modifie un operateur reel (<= <-> <, >= <-> >, == <-> !=, + <-> -, and <-> or) a une ligne
   precise, execute le code original ET le code mute en sandbox, et ne retient la question
   que si le resultat change reellement.

2. `bug_hunt_input` (Chasse au bug) :
   Teste un ensemble d'entrees candidates dans la sandbox jusqu'a prouver exactement 1 appel
   qui leve une exception runtime et 3 appels qui reussissent (4 choix prouves, 0 ambiguite).

3. `loop_iteration_count` (Comptage d'iterations) :
   Instrumente une copie isolee de la boucle (`for`/`while`) ligne N dans le workspace temporaire
   (avec compteur `_cc_iter_box[0] += 1` qui survit meme a un `return` anticipe) et l'execute
   dans la sandbox pour prouver le nombre exact de tours de boucle.
"""

from __future__ import annotations

import ast
import copy
import json
import shutil
import tempfile
import re
from pathlib import Path
from typing import Any

from app.languages.base import LanguageAdapter
from app.languages.registry import allowed_extensions_for_language, normalize_language
from app.sandbox.case_evaluator import INFRA_EXCEPTIONS
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

_INFRA_ERRORS = INFRA_EXCEPTIONS | frozenset({"TimeoutError"})

_CMP_SWAPS: dict[type[ast.cmpop], tuple[type[ast.cmpop], str, str]] = {
    ast.LtE: (ast.Lt, "<=", "<"),
    ast.Lt: (ast.LtE, "<", "<="),
    ast.GtE: (ast.Gt, ">=", ">"),
    ast.Gt: (ast.GtE, ">", ">="),
    ast.Eq: (ast.NotEq, "==", "!="),
    ast.NotEq: (ast.Eq, "!=", "=="),
}

_BINOP_SWAPS: dict[type[ast.operator], tuple[type[ast.operator], str, str]] = {
    ast.Add: (ast.Sub, "+", "-"),
    ast.Sub: (ast.Add, "-", "+"),
}

_TEXT_OPERATOR_SWAPS = (
    ("=== ", "!== ", "==="),
    ("!== ", "=== ", "!=="),
    ("==", "!=", "=="),
    ("!=", "==", "!="),
    ("<= ", "< ", "<="),
    (">= ", "> ", ">="),
    ("&&", "||", "&&"),
    ("||", "&&", "||"),
)


def _safe_relpath_for_language(raw: str, language: str) -> str | None:
    try:
        return normalize_safe_relpath(
            raw,
            require_py=False,
            allowed_extensions=allowed_extensions_for_language(language),
        )
    except ValueError:
        return None


def _function_range(source_code: str, fn: dict[str, Any]) -> tuple[int, int] | None:
    lines = source_code.splitlines(keepends=True)
    start = max(0, int(fn.get("lineno") or 1) - 1)
    length = max(1, int(fn.get("length") or 1))
    if start >= len(lines):
        return None
    end = min(len(lines), start + length)
    char_start = sum(len(line) for line in lines[:start])
    char_end = sum(len(line) for line in lines[:end])
    return char_start, char_end


def _generate_text_mutations(
    source_code: str,
    fn: dict[str, Any],
    language: str,
) -> list[tuple[str, int, str, str]]:
    range_pos = _function_range(source_code, fn)
    if range_pos is None:
        return []
    range_start, range_end = range_pos
    function_source = source_code[range_start:range_end]
    mutations: list[tuple[str, int, str, str]] = []
    patterns = [
        (r"===|!==|==|!=|<=|>=|&&|\|\|", "comparison"),
        (r"(?<![+])\+(?![+=])", "plus"),
        (r"(?<![-])-(?![-=>])", "minus"),
    ]
    line_offset = int(fn.get("lineno") or 1)
    for pattern, kind in patterns:
        for match in re.finditer(pattern, function_source):
            orig = match.group(0)
            if kind == "comparison":
                swap = {
                    "===": "!==",
                    "!==": "===",
                    "==": "!=",
                    "!=": "==",
                    "<=": "<",
                    ">=": ">",
                    "&&": "||",
                    "||": "&&",
                }.get(orig)
            elif kind == "plus":
                swap = "-"
            else:
                swap = "+"
            if not swap:
                continue
            mutated_range = function_source[: match.start()] + swap + function_source[match.end():]
            mutated = source_code[:range_start] + mutated_range + source_code[range_end:]
            if mutated == source_code:
                continue
            line = line_offset + function_source[: match.start()].count("\n")
            mutations.append((mutated, line, orig, swap))
    return mutations[:12]


def _is_infra_failure(probe: dict[str, Any]) -> bool:
    if probe.get("ok"):
        return False
    return str(probe.get("exception") or "").strip() in _INFRA_ERRORS


def _format_args(args: list[Any]) -> str:
    return ", ".join(repr(a) for a in args)


def _format_probe_outcome(probe: dict[str, Any]) -> str:
    if probe.get("ok"):
        return str(probe.get("value"))
    return str(probe.get("exception") or "Exception")


def _candidate_inputs_for_function(
    fn: dict[str, Any],
    public_test_cases: list[dict[str, Any]] | None = None,
) -> list[list[Any]]:
    """Construit une banque deterministe d'entrees pertinentes (tests publics + cas limites)."""
    fname = str(fn.get("name") or "")
    nargs = len([a for a in (fn.get("args") or []) if not str(a).startswith("*")])
    candidates: list[list[Any]] = []

    for c in public_test_cases or []:
        if isinstance(c, dict) and str(c.get("function") or "") == fname and isinstance(c.get("args"), list):
            candidates.append(list(c["args"]))

    if nargs == 1:
        candidates.extend(
            [
                [[10, 14, 16]],
                [[0, 20, -2, 25]],
                [[-5, 0, 10, 20, 25]],
                [[5, 10, 15]],
                [[1, 2, 3, 4]],
                [[10]],
                [[]],
                [[None, 10]],
                [0],
                [-1],
                [5],
                [10],
                [16],
                [""],
                ["radar"],
            ]
        )
    elif nargs == 2:
        candidates.extend(
            [
                [10, 2],
                [10, 0],
                [100, 0.2],
                [0, 5],
                [-5, 2],
                [[1, 2, 3], 2],
                [[], 0],
            ]
        )
    elif nargs == 0:
        candidates.append([])

    dedup: list[list[Any]] = []
    seen: set[str] = set()
    for args in candidates:
        key = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        if key not in seen:
            seen.add(key)
            dedup.append(args)
    return dedup


def _build_numeric_distractors(correct: str, extra: list[str] | None = None) -> list[str]:
    choices: list[str] = [correct]
    for item in extra or []:
        s = str(item)
        if s and s not in choices:
            choices.append(s)
    try:
        num = float(correct)
        is_int = correct.lstrip("-").isdigit()
        for delta in (1, -1, 2, -2, 3):
            if len(choices) >= 4:
                break
            cand_val = int(round(num)) + delta if is_int else round(num + delta, 2)
            cand_str = str(cand_val)
            if cand_str not in choices:
                choices.append(cand_str)
    except ValueError:
        pass
    for fallback in ("0", "None", "[]", "ValueError", "True", "False"):
        if len(choices) >= 4:
            break
        if fallback not in choices:
            choices.append(fallback)
    return choices[:4]


def _snapshot_files_json(sources_by_file: dict[str, str] | None, target_file: str, source_code: str) -> str:
    merged = dict(sources_by_file or {})
    if target_file and source_code and target_file not in merged:
        merged[target_file] = source_code
    return json.dumps([{"path": k, "content": v} for k, v in merged.items()], ensure_ascii=False)


def generate_mutation_question(
    *,
    repo_dir: Path,
    target_file: str,
    source_code: str,
    functions: list[dict[str, Any]],
    adapter: LanguageAdapter,
    public_test_cases: list[dict[str, Any]] | None = None,
    sources_by_file: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Famille (a) Mutation : prouve en sandbox qu'une mutation d'operateur ligne N change le resultat."""
    language = normalize_language(getattr(adapter, "language", "python"))

    snap_json = _snapshot_files_json(sources_by_file, target_file, source_code)

    for fn in functions:
        fn_file = str(fn.get("file") or target_file)
        fn_src = (sources_by_file or {}).get(fn_file, source_code)
        if not fn_src.strip():
            continue
        safe_rel = _safe_relpath_for_language(fn_file, language)
        if safe_rel is None:
            continue

        if language == "python":
            try:
                tree = ast.parse(fn_src)
            except SyntaxError:
                continue
        else:
            tree = None

        mutations: list[tuple[str, int, str, str]] = []
        if language == "python" and tree is not None:
            fn_node = next(
                (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn["name"]),
                None,
            )
            if fn_node is None:
                continue
            cmps = [n for n in ast.walk(fn_node) if isinstance(n, ast.Compare) and len(n.ops) == 1]
            for idx, cmp_node in enumerate(cmps):
                swap = _CMP_SWAPS.get(type(cmp_node.ops[0]))
                if not swap:
                    continue
                new_cls, orig_op, mut_op = swap
                cloned = copy.deepcopy(tree)
                c_fn = next(n for n in cloned.body if isinstance(n, ast.FunctionDef) and n.name == fn["name"])
                target_cmp = [n for n in ast.walk(c_fn) if isinstance(n, ast.Compare) and len(n.ops) == 1][idx]
                target_cmp.ops[0] = new_cls()
                ast.fix_missing_locations(cloned)
                mut_code = ast.unparse(cloned)
                if mut_code != fn_src:
                    mutations.append((mut_code, getattr(cmp_node, "lineno", fn["lineno"]), orig_op, mut_op))
            binops = [n for n in ast.walk(fn_node) if isinstance(n, ast.BinOp) and type(n.op) in _BINOP_SWAPS]
            for idx, bin_node in enumerate(binops):
                new_cls, orig_op, mut_op = _BINOP_SWAPS[type(bin_node.op)]
                cloned = copy.deepcopy(tree)
                c_fn = next(n for n in cloned.body if isinstance(n, ast.FunctionDef) and n.name == fn["name"])
                target_bin = [n for n in ast.walk(c_fn) if isinstance(n, ast.BinOp) and type(n.op) in _BINOP_SWAPS][idx]
                target_bin.op = new_cls()
                ast.fix_missing_locations(cloned)
                mut_code = ast.unparse(cloned)
                if mut_code != fn_src:
                    mutations.append((mut_code, getattr(bin_node, "lineno", fn["lineno"]), orig_op, mut_op))
        else:
            mutations = _generate_text_mutations(fn_src, fn, language)

        if not mutations:
            continue

        candidate_inputs = _candidate_inputs_for_function(fn, public_test_cases)[:8]
        # Mesure baseline sur le code original dans la sandbox
        baseline_by_idx: list[tuple[list[Any], dict[str, Any]]] = []
        for args in candidate_inputs:
            orig_res = adapter.call_function(repo_dir, safe_rel, fn["name"], args)
            if _is_infra_failure(orig_res):
                continue
            baseline_by_idx.append((args, orig_res))
        if not baseline_by_idx:
            continue

        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_qlc_mut_"))
        try:
            for mut_code, mut_line, orig_op, mut_op in mutations[:6]:
                materialize_workspace_files(
                    tmp_dir,
                    files_snapshot_json=snap_json,
                    override_relpath=safe_rel,
                    override_content=mut_code,
                )
                for args, orig_res in baseline_by_idx:
                    mut_res = adapter.call_function(tmp_dir, safe_rel, fn["name"], args)
                    if _is_infra_failure(mut_res):
                        continue
                    orig_str = _format_probe_outcome(orig_res)
                    mut_str = _format_probe_outcome(mut_res)
                    if mut_str != orig_str:
                        args_txt = _format_args(args)
                        choices = _build_numeric_distractors(mut_str, extra=[orig_str])
                        return {
                            "type": "mutation_impact",
                            "target": {**fn, "lineno": mut_line},
                            "raw_prompt": (
                                f"Mutation (ligne {mut_line} de `{fn_file}`) : si l'on remplace `{orig_op}` "
                                f"par `{mut_op}` dans `{fn['name']}`, que renvoie (ou quelle exception lève) "
                                f"`{fn['name']}({args_txt})` ?"
                            ),
                            "correct_answer": mut_str,
                            "explicit_choices": choices,
                            "evidence": (
                                f"Mutation prouvée en sandbox ligne {mut_line} (`{orig_op}` → `{mut_op}`) : "
                                f"`{fn['name']}({args_txt})` passe de `{orig_str}` à `{mut_str}`."
                            ),
                            "computed_by": "execution_mutation",
                        }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    return None


def generate_bug_hunt_input_question(
    *,
    repo_dir: Path,
    target_file: str,
    functions: list[dict[str, Any]],
    adapter: LanguageAdapter,
    public_test_cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Famille (b) Chasse au bug : prouve en sandbox 1 appel qui leve une exception et 3 qui reussissent."""
    for fn in functions:
        fn_file = str(fn.get("file") or target_file)
        candidates = _candidate_inputs_for_function(fn, public_test_cases)
        raising_calls: list[tuple[str, str]] = []
        ok_calls: list[str] = []

        for args in candidates:
            probe = adapter.call_function(repo_dir, fn_file, fn["name"], args)
            if _is_infra_failure(probe):
                continue
            call_label = f"{fn['name']}({_format_args(args)})"
            if probe.get("ok"):
                if call_label not in ok_calls:
                    ok_calls.append(call_label)
            else:
                exc_name = str(probe.get("exception") or "Exception").strip()
                if exc_name and all(c != call_label for c, _ in raising_calls):
                    raising_calls.append((call_label, exc_name))

            if len(raising_calls) >= 1 and len(ok_calls) >= 3:
                bad_call, exc_name = raising_calls[0]
                choices = [bad_call, ok_calls[0], ok_calls[1], ok_calls[2]]
                return {
                    "type": "bug_hunt_input",
                    "target": fn,
                    "raw_prompt": (
                        f"Chasse au bug dans `{fn_file}` (ligne {fn.get('lineno', 1)}) : "
                        f"parmi ces 4 appels à `{fn['name']}`, lequel provoque l'exception `{exc_name}` sur votre code ?"
                    ),
                    "correct_answer": bad_call,
                    "explicit_choices": choices,
                    "evidence": (
                        f"Exécution prouvée en sandbox : `{bad_call}` lève `{exc_name}`, "
                        f"tandis que les 3 autres appels réussissent sans erreur."
                    ),
                    "computed_by": "execution_bug_hunt",
                }
    return None


def _instrument_loop_counter_source(source_code: str, fn_name: str) -> tuple[str, int, str] | None:
    """Instrumente la 1re boucle for/while de `fn_name` dans une copie AST sans modifier le comportement."""
    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return None

    fn_node = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn_name),
        None,
    )
    if fn_node is None:
        return None

    loops = [n for n in ast.walk(fn_node) if isinstance(n, (ast.For, ast.While))]
    if not loops:
        return None

    target_loop = loops[0]
    loop_lineno = int(getattr(target_loop, "lineno", fn_node.lineno))
    cloned = copy.deepcopy(tree)
    c_fn = next(n for n in cloned.body if isinstance(n, ast.FunctionDef) and n.name == fn_name)
    c_loop = [n for n in ast.walk(c_fn) if isinstance(n, (ast.For, ast.While))][0]

    inc_stmt = ast.parse("_cc_iter_box[0] += 1").body[0]
    c_loop.body.insert(0, inc_stmt)

    wrapper_name = f"__cc_count_iters_{fn_name}"
    box_init = ast.parse("_cc_iter_box = [0]").body[0]
    # A21 : ne jamais avaler les exceptions runtime (un crash au 1er tour ne doit pas compter comme 1 iteration valide)
    wrapper_code = (
        f"def {wrapper_name}(*args, **kwargs):\n"
        f"    _cc_iter_box[0] = 0\n"
        f"    {fn_name}(*args, **kwargs)\n"
        f"    return _cc_iter_box[0]\n"
    )
    wrapper_ast = ast.parse(wrapper_code).body[0]

    # A21 : insere `_cc_iter_box = [0]` apres la docstring module et les `from __future__ import ...`
    insert_at = 0
    if (
        cloned.body
        and isinstance(cloned.body[0], ast.Expr)
        and isinstance(cloned.body[0].value, ast.Constant)
        and isinstance(cloned.body[0].value.value, str)
    ):
        insert_at = 1
    while (
        insert_at < len(cloned.body)
        and isinstance(cloned.body[insert_at], ast.ImportFrom)
        and cloned.body[insert_at].module == "__future__"
    ):
        insert_at += 1

    cloned.body.insert(insert_at, box_init)
    cloned.body.append(wrapper_ast)
    ast.fix_missing_locations(cloned)
    return ast.unparse(cloned), loop_lineno, wrapper_name


def _instrument_multilang_loop_counter(
    source_code: str,
    fn: dict[str, Any],
    language: str,
) -> tuple[str, int, str] | None:
    """Instrumente la première boucle for/while d'une fonction dans les 5 langages non-Python."""
    range_pos = _function_range(source_code, fn)
    if range_pos is None:
        return None
    range_start, range_end = range_pos
    function_source = source_code[range_start:range_end]
    loop_pattern = (
        r"\bfor\s+[^{}]+|while\s*\("
        if language == "rust"
        else r"\b(for|while)\s*\("
    )
    loop_match = re.search(loop_pattern, function_source)
    if loop_match is None:
        return None
    body_open = function_source.find("{", loop_match.end())
    if body_open == -1:
        return None
    loop_lineno = int(fn.get("lineno") or 1) + function_source[: loop_match.start()].count("\n")
    fn_name = str(fn.get("name") or "")
    wrapper_name = f"__cc_count_iters_{fn_name}"
    nargs = len(fn.get("args") or [])

    if language == "javascript":
        increment = "_cc_iter_box[0] += 1;"
        counter = "let _cc_iter_box = [0];"
        wrapper = (
            f"function {wrapper_name}(...args) {{ "
            f"_cc_iter_box[0] = 0; {fn_name}(...args); return _cc_iter_box[0]; }}"
        )
        export = (
            f"export {{ {wrapper_name} }};"
            if re.search(r"\b(?:import|export)\b", source_code)
            else f"module.exports.{wrapper_name} = {wrapper_name};"
        )
        mutated = (
            source_code[:range_start]
            + function_source[: body_open + 1]
            + " "
            + increment
            + function_source[body_open + 1:]
            + source_code[range_end:]
        )
        return counter + "\n" + mutated + "\n" + wrapper + "\n" + export, loop_lineno, wrapper_name

    if language == "php":
        increment = "$_cc_iter_box += 1;"
        counter = "$_cc_iter_box = 0;"
        wrapper = (
            f"function {wrapper_name}(...$args) {{ "
            f"global $_cc_iter_box; $_cc_iter_box = 0; {fn_name}(...$args); return $_cc_iter_box; }}"
        )
        mutated = (
            source_code[:range_start]
            + function_source[: body_open + 1]
            + " "
            + increment
            + function_source[body_open + 1:]
            + source_code[range_end:]
        )
        return counter + "\n" + mutated + "\n" + wrapper, loop_lineno, wrapper_name

    if language == "dart":
        increment = "_cc_iter_box += 1;"
        counter = "int _cc_iter_box = 0;"
        call_args = ", ".join(f"args[{i}]" for i in range(nargs))
        wrapper = (
            f"int {wrapper_name}(List<dynamic> args) {{ "
            f"_cc_iter_box = 0; {fn_name}({call_args}); return _cc_iter_box; }}"
        )
        mutated = (
            source_code[:range_start]
            + function_source[: body_open + 1]
            + " "
            + increment
            + function_source[body_open + 1:]
            + source_code[range_end:]
        )
        return counter + "\n" + mutated + "\n" + wrapper, loop_lineno, wrapper_name

    if language == "java":
        method_re = re.compile(
            r"(?:public|protected|private)?\s*(?:static\s+)?(?:final\s+)?(?:synchronized\s+)?"
            r"(?:<[^>]+>\s+)?(?:[A-Za-z_][A-Za-z0-9_<>\[\], ?]*?)\s+"
            + re.escape(fn_name)
            + r"\s*\(([^)]*)\)\s*(?:throws\s+[A-Za-z0-9_.,\s]+)?\{"
        )
        method_match = method_re.search(source_code)
        if method_match is None:
            return None
        params = [p.strip() for p in method_match.group(1).split(",") if p.strip()]
        typed_params: list[tuple[str, str]] = []
        for idx, param in enumerate(params):
            match = re.match(r"(.+?)\s+([A-Za-z_][A-Za-z0-9_]*)$", param)
            if match is None:
                return None
            typed_params.append((match.group(1).strip(), f"arg{idx}"))
        class_match = re.search(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", source_code)
        if class_match is None:
            return None
        class_name = class_match.group(1)
        is_static = "static" in method_match.group(0)
        call_target = f"{class_name}.{fn_name}" if is_static else f"new {class_name}().{fn_name}"
        call_args = ", ".join(name for _, name in typed_params)
        wrapper_params = ", ".join(f"{typ} {name}" for typ, name in typed_params)
        wrapper = (
            f"public static int {wrapper_name}({wrapper_params}) {{ "
            f"_cc_iter_box = 0; {call_target}({call_args}); return _cc_iter_box; }}"
        )
        counter = "static int _cc_iter_box = 0;"
        increment = "_cc_iter_box += 1;"
        mutated = (
            source_code[:range_start]
            + function_source[: body_open + 1]
            + " "
            + increment
            + function_source[body_open + 1:]
            + source_code[range_end:]
        )
        last_brace = mutated.rfind("}")
        if last_brace == -1:
            return None
        inserted = mutated[:last_brace] + "\n" + counter + "\n" + wrapper + "\n" + mutated[last_brace:]
        return inserted, loop_lineno, wrapper_name

    if language == "rust":
        fn_re = re.compile(
            r"(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+"
            + re.escape(fn_name)
            + r"\s*\(([^)]*)\)\s*(?:->\s*[^\\{]+)?\{"
        )
        fn_match = fn_re.search(source_code)
        if fn_match is None:
            return None
        params = [p.strip() for p in fn_match.group(1).split(",") if p.strip()]
        typed_params: list[tuple[str, str]] = []
        for idx, param in enumerate(params):
            match = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+)$", param)
            if match is None:
                return None
            typed_params.append((match.group(2).strip(), f"arg{idx}"))
        wrapper_params = ", ".join(f"{name}: {typ}" for typ, name in typed_params)
        call_args = ", ".join(name for _, name in typed_params)
        wrapper = (
            f"pub fn {wrapper_name}({wrapper_params}) -> i32 {{ "
            f"unsafe {{ _CC_ITER_BOX = 0; }} {fn_name}({call_args}); "
            f"unsafe {{ _CC_ITER_BOX }} }}"
        )
        counter = "static mut _CC_ITER_BOX: i32 = 0;"
        increment = "unsafe { _CC_ITER_BOX += 1; }"
        mutated = (
            source_code[:range_start]
            + function_source[: body_open + 1]
            + " "
            + increment
            + function_source[body_open + 1:]
            + source_code[range_end:]
        )
        return counter + "\n" + mutated + "\n" + wrapper, loop_lineno, wrapper_name

    return None


def generate_iteration_count_question(
    *,
    repo_dir: Path,
    target_file: str,
    source_code: str,
    functions: list[dict[str, Any]],
    adapter: LanguageAdapter,
    public_test_cases: list[dict[str, Any]] | None = None,
    sources_by_file: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Famille (c) Comptage d'iterations : compte reellement les tours de boucle en sandbox isolee."""
    language = normalize_language(getattr(adapter, "language", "python"))

    snap_json = _snapshot_files_json(sources_by_file, target_file, source_code)

    for fn in functions:
        fn_file = str(fn.get("file") or target_file)
        fn_src = (sources_by_file or {}).get(fn_file, source_code)
        if not fn_src.strip():
            continue
        safe_rel = _safe_relpath_for_language(fn_file, language)
        if safe_rel is None:
            continue

        instrumented = (
            _instrument_loop_counter_source(fn_src, fn["name"])
            if language == "python"
            else _instrument_multilang_loop_counter(fn_src, fn, language)
        )
        if instrumented is None:
            continue
        inst_code, loop_lineno, wrapper_name = instrumented

        candidate_inputs = _candidate_inputs_for_function(fn, public_test_cases)[:8]
        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_qlc_iter_"))
        try:
            materialize_workspace_files(
                tmp_dir,
                files_snapshot_json=snap_json,
                override_relpath=safe_rel,
                override_content=inst_code,
            )
            for args in candidate_inputs:
                # Verifie d'abord que l'appel original fonctionne sans erreur d'infra
                probe = adapter.call_function(tmp_dir, safe_rel, wrapper_name, args)
                if not probe.get("ok"):
                    continue
                raw_val = probe.get("value")
                if isinstance(raw_val, bool):
                    continue
                if isinstance(raw_val, int):
                    val = raw_val
                elif isinstance(raw_val, str) and raw_val.strip().isdigit():
                    val = int(raw_val.strip())
                else:
                    continue
                if val <= 0:
                    continue

                args_txt = _format_args(args)
                ans_str = str(val)
                choices = _build_numeric_distractors(
                    ans_str,
                    extra=[str(max(0, val - 1)), str(val + 1), str(val + 2)],
                )
                return {
                    "type": "loop_iteration_count",
                    "target": {**fn, "lineno": loop_lineno},
                    "raw_prompt": (
                        f"Comptage d'itérations dans `{fn_file}` : combien de tours effectue la boucle "
                        f"(ligne {loop_lineno}) dans `{fn['name']}` pour l'appel `{fn['name']}({args_txt})` ?"
                    ),
                    "correct_answer": ans_str,
                    "explicit_choices": choices,
                    "evidence": (
                        f"Exécution instrumentée en sandbox : la boucle ligne {loop_lineno} effectue "
                        f"exactement {val} itération(s) pour `{fn['name']}({args_txt})`."
                    ),
                    "computed_by": "execution_iteration_count",
                }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    return None


def generate_nextgen_qlc_items(
    *,
    repo_dir: Path,
    target_file: str,
    source_code: str,
    functions: list[dict[str, Any]],
    adapter: LanguageAdapter,
    public_test_cases: list[dict[str, Any]] | None = None,
    sources_by_file: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Genere jusqu'a 3 questions QLC nouvelle generation (1 Mutation + 1 Chasse au bug + 1 Iterations)."""
    items: list[dict[str, Any]] = []

    q_mut = generate_mutation_question(
        repo_dir=repo_dir,
        target_file=target_file,
        source_code=source_code,
        functions=functions,
        adapter=adapter,
        public_test_cases=public_test_cases,
        sources_by_file=sources_by_file,
    )
    if q_mut:
        items.append(q_mut)

    q_bug = generate_bug_hunt_input_question(
        repo_dir=repo_dir,
        target_file=target_file,
        functions=functions,
        adapter=adapter,
        public_test_cases=public_test_cases,
    )
    if q_bug:
        items.append(q_bug)

    q_iter = generate_iteration_count_question(
        repo_dir=repo_dir,
        target_file=target_file,
        source_code=source_code,
        functions=functions,
        adapter=adapter,
        public_test_cases=public_test_cases,
        sources_by_file=sources_by_file,
    )
    if q_iter:
        items.append(q_iter)

    return items
