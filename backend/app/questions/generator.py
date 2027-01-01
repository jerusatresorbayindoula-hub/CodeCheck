import hashlib
import json
import random
import uuid
from pathlib import Path

from app.config import ASSIGNMENTS_DIR
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.sandbox.case_evaluator import is_usable_student_probe

_FALLBACK_DISTRACTORS = ("None", "0", "True", "False", "ValueError", "TypeError", "[]")


def _ensure_four_unique_choices(
    raw_choices: list | None,
    correct_answer: str,
    seed_text: str,
) -> list[str]:
    """Garantit exactement 4 choix uniques contenant la vraie reponse calculee."""
    answer_clean = str(correct_answer).strip()
    choices: list[str] = [answer_clean]
    seen = {answer_clean}
    for cand in list(raw_choices or []) + list(_FALLBACK_DISTRACTORS):
        if not isinstance(cand, str):
            continue
        cleaned = cand.strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        choices.append(cleaned)
        if len(choices) == 4:
            break
    return _shuffle_choices(choices, seed_text)


# Melange les choix de maniere deterministe pour que la bonne reponse ne soit pas toujours la 1re
def _shuffle_choices(choices: list[str], seed_text: str) -> list[str]:
    shuffled = list(choices)
    seed = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:8], 16)
    random.Random(seed).shuffle(shuffled)
    return shuffled


# Charge les sondes configurees dans assignments/<tp>/defi.json si elles existent
def _load_assignment_probes(assignment_id: str | None) -> list[dict]:
    if not assignment_id or not ASSIGNMENTS_DIR.exists():
        return []
    for tp_dir in ASSIGNMENTS_DIR.iterdir():
        defi_file = tp_dir / "defi.json"
        if not (tp_dir.is_dir() and defi_file.exists()):
            continue
        try:
            cfg = json.loads(defi_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        if cfg.get("id") == assignment_id:
            probes = cfg.get("probes") or []
            # On ne retient que les sondes au format explicite {"function", "args", "prompt"}
            explicit = [p for p in probes if isinstance(p, dict) and "args" in p and "prompt" in p]
            return explicit
    return []


# Prepare les 3 questions de comprehension a partir des resultats d'execution en sandbox
def generate_qlc_questions(
    repo_dir: Path,
    target_file: str,
    source_code: str,
    functions: list[dict],
    adapter: LanguageAdapter,
    llm: LLMClient,
    assignment_id: str | None = None,
    public_test_cases: list[dict] | None = None,
    sources_by_file: dict[str, str] | None = None,
) -> list[dict]:
    if not functions:
        return []

    # B60 : preserve la fonction la plus importante en cas de doublon multi-fichiers
    by_name: dict[str, dict] = {}
    for f in functions:
        by_name.setdefault(f["name"], f)
    primary = by_name.get("moyenne", functions[0])
    fname = primary["name"]
    secondary = by_name.get("filtrer_valides", primary)
    infra_errors = {
        "SandboxError",
        "ModuleLoadError",
        "InvalidTargetPath",
        "InvalidProbeArgs",
        "TimeoutError",
        "FileNotFoundError",
    }

    configured_probes = _load_assignment_probes(assignment_id)
    raw_items: list[dict] = []

    if configured_probes:
        for spec in configured_probes[:3]:
            fn_name = spec["function"]
            # B26 : ignore toute sonde configuree sur une fonction absente du depot soumis
            if fn_name not in by_name:
                continue
            target_fn = by_name[fn_name]
            fn_file = target_fn.get("file") or target_file
            probe_args = spec["args"]
            probe_res = adapter.call_function(repo_dir, fn_file, fn_name, probe_args)
            if not is_usable_student_probe(probe_res):
                continue
            ans = probe_res["value"] if probe_res.get("ok") else probe_res.get("exception")
            args_txt = ", ".join(repr(a) for a in probe_args)
            raw_items.append(
                {
                    "type": spec.get("type", "predict_output"),
                    "target": target_fn,
                    "raw_prompt": spec["prompt"],
                    "correct_answer": str(ans),
                    "evidence": probe_res.get("evidence", f"{fn_name}({args_txt}) -> {ans}"),
                    "computed_by": "execution",
                }
            )
    elif public_test_cases and assignment_id != "tp1":
        # Pour tout TP non-tp1 (y compris tp2-panier sans probes chargees), on sonde SES propres cas
        for spec in public_test_cases:
            if len(raw_items) >= 3:
                break
            fn_name = str(spec.get("function") or fname)
            if fn_name not in by_name:
                continue
            target_fn = by_name[fn_name]
            fn_file = target_fn.get("file") or target_file
            probe_args = spec.get("args") if isinstance(spec.get("args"), list) else []
            probe_res = adapter.call_function(repo_dir, fn_file, fn_name, probe_args)
            if not is_usable_student_probe(probe_res):
                continue
            ans = probe_res["value"] if probe_res.get("ok") else probe_res.get("exception")
            args_txt = ", ".join(repr(a) for a in probe_args)
            raw_items.append(
                {
                    "type": "edge_case" if spec.get("is_exception") else "predict_output",
                    "target": target_fn,
                    "raw_prompt": f"Dans votre fichier {fn_file}, que renvoie (ou quelle exception lève) `{fn_name}({args_txt})` ?",
                    "correct_answer": str(ans),
                    "evidence": probe_res.get("evidence", f"{fn_name}({args_txt}) -> {ans}"),
                    "computed_by": "execution",
                }
            )
    else:
        # Sondes par defaut pour TP1 (stats.py : moyenne + filtrer_valides)
        primary_file = primary.get("file") or target_file
        secondary_file = secondary.get("file") or target_file
        default_specs = [
            (
                "predict_output",
                primary,
                primary_file,
                fname,
                [[10, 14, 16]],
                f"Dans votre fichier {primary_file}, que renvoie `{fname}([10, 14, 16])` ?",
            ),
            (
                "edge_case",
                primary,
                primary_file,
                fname,
                [[]],
                f"Dans votre fonction `{fname}`, que se passe-t-il si on appelle `{fname}([])` ?",
            ),
            (
                "predict_output",
                secondary,
                secondary_file,
                secondary["name"],
                [[-2, 10, 25, 15]],
                f"Dans votre fichier {secondary_file}, que renvoie `{secondary['name']}([-2, 10, 25, 15])` ?",
            ),
        ]
        for q_type, target_fn, fn_file, fn_name, probe_args, prompt_txt in default_specs:
            probe_res = adapter.call_function(repo_dir, fn_file, fn_name, probe_args)
            if not is_usable_student_probe(probe_res):
                continue
            ans = probe_res["value"] if probe_res.get("ok") else probe_res.get("exception")
            args_txt = ", ".join(repr(a) for a in probe_args)
            raw_items.append(
                {
                    "type": q_type,
                    "target": target_fn,
                    "raw_prompt": prompt_txt,
                    "correct_answer": str(ans),
                    "evidence": probe_res.get("evidence", f"{fn_name}({args_txt}) -> {ans}"),
                    "computed_by": "execution",
                }
            )

    questions: list[dict] = []
    for item in raw_items:
        target_fn = item["target"]
        fn_source = (sources_by_file or {}).get(target_fn["file"], source_code)
        formatted = llm.format_question(fn_source, item["raw_prompt"], item["correct_answer"])
        # Garantit exactement 4 choix uniques contenant toujours la vraie reponse calculee
        choices = _ensure_four_unique_choices(
            formatted.get("choices"),
            item["correct_answer"],
            f"{item['raw_prompt']}|{item['correct_answer']}",
        )

        target_fn = item["target"]
        questions.append(
            {
                "id": str(uuid.uuid4()),
                "type": item["type"],
                "target_file": target_fn["file"],
                "target_function": target_fn["name"],
                "target_lineno": target_fn["lineno"],
                "prompt_text": formatted["text"],
                "choices_json": json.dumps(choices, ensure_ascii=False),
                "correct_answer": item["correct_answer"],
                "execution_evidence": item["evidence"],
                "computed_by": item["computed_by"],
            }
        )

    return questions


def generate_differential_mutation_question(
    *,
    source_code: str,
    target_file: str,
    adapter: LanguageAdapter,
    public_test_cases: list[dict] | None = None,
    files_snapshot_json: str | None = None,
    seed_key: str = "",
) -> dict | None:
    """Genere une QLC differentielle basee sur une mutation AST verifiee en sandbox.

    Principe :
    - Reutilise `_generate_ast_mutations()` et `_discover_probe_cases()` (aucune duplication).
    - Compare une execution de reference et une execution mutee via `adapter.call_function()`.
    - Ignore strictement toute erreur technique (`infra`) ou `timeout` sandbox.
    - Retourne None si aucune divergence comportementale fiable n'est trouvee.
    """
    import ast
    import shutil
    import tempfile

    from app.agents.bug_hunt_agent import _discover_probe_cases, _generate_ast_mutations
    from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

    if not source_code or not source_code.strip():
        return None
    try:
        safe_rel = normalize_safe_relpath(target_file, require_py=True)
    except ValueError:
        return None

    mutations = _generate_ast_mutations(source_code)
    if not mutations:
        return None

    # Dedoublonne les mutations syntaxiquement valides
    valid_mutations: list[dict] = []
    seen_codes: set[str] = set()
    for mut in mutations:
        mut_code = mut.get("code") or ""
        if not mut_code or mut_code in seen_codes:
            continue
        try:
            ast.parse(mut_code)
        except SyntaxError:
            continue
        seen_codes.add(mut_code)
        valid_mutations.append(mut)

    if not valid_mutations:
        return None

    # Variation deterministe par etudiant
    if seed_key:
        offset = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16) % len(valid_mutations)
        valid_mutations = valid_mutations[offset:] + valid_mutations[:offset]

    probe_cases = _discover_probe_cases(source_code, public_test_cases)[:8]
    if not probe_cases:
        return None

    tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_mutqlc_"))
    try:
        materialize_workspace_files(
            tmp_dir,
            files_snapshot_json=files_snapshot_json,
            override_relpath=safe_rel,
            override_content=source_code,
        )
        baseline: list[tuple[dict, dict]] = []
        for case in probe_cases:
            res = adapter.call_function(tmp_dir, safe_rel, case["function"], case["args"])
            if not is_usable_student_probe(res):
                continue
            baseline.append((case, res))

        if not baseline:
            return None

        for mut in valid_mutations:
            materialize_workspace_files(
                tmp_dir,
                files_snapshot_json=files_snapshot_json,
                override_relpath=safe_rel,
                override_content=mut["code"],
            )
            for case, orig_res in baseline:
                mut_res = adapter.call_function(tmp_dir, safe_rel, case["function"], case["args"])
                if not is_usable_student_probe(mut_res):
                    continue
                orig_ok = bool(orig_res.get("ok"))
                mut_ok = bool(mut_res.get("ok"))
                orig_ans = str(orig_res.get("value") if orig_ok else orig_res.get("exception"))
                mut_ans = str(mut_res.get("value") if mut_ok else mut_res.get("exception"))
                if orig_ok == mut_ok and orig_ans == mut_ans:
                    continue

                fn_name = case["function"]
                args_txt = ", ".join(repr(a) for a in case["args"])
                lineno = int(mut.get("lineno") or 1)
                desc = str(mut.get("description_prof") or "Mutation AST appliquée")
                prompt_text = (
                    f"Question différentielle ({safe_rel}, ligne {lineno}) : "
                    f"si on modifie votre code ({desc}), que renvoie (ou quelle exception lève) "
                    f"maintenant l'appel `{fn_name}({args_txt})` ?"
                )
                choices = _ensure_four_unique_choices(
                    [mut_ans, orig_ans],
                    mut_ans,
                    f"{seed_key}|{safe_rel}|{lineno}|{fn_name}|{args_txt}|{mut_ans}",
                )
                evidence = (
                    f"original: {fn_name}({args_txt}) -> {orig_ans} | "
                    f"mutant (ligne {lineno}, {mut.get('mutation_type', 'ast')}): "
                    f"{fn_name}({args_txt}) -> {mut_ans}"
                )
                return {
                    "id": str(uuid.uuid4()),
                    "type": "differential_mutation",
                    "target_file": safe_rel,
                    "target_function": fn_name,
                    "target_lineno": lineno,
                    "mutation_type": str(mut.get("mutation_type") or "ast"),
                    "mutation_description": desc,
                    "prompt_text": prompt_text,
                    "choices": choices,
                    "choices_json": json.dumps(choices, ensure_ascii=False),
                    "correct_answer": mut_ans,
                    "original_answer": orig_ans,
                    "mutated_ok": mut_ok,
                    "mutated_error_kind": None if mut_ok else str(mut_res.get("error_kind") or "student"),
                    "execution_evidence": evidence,
                    "computed_by": "execution_mutation",
                }
        return None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
