import hashlib
import json
import random
import uuid
from pathlib import Path

from app.config import ASSIGNMENTS_DIR
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.questions.qlc_nextgen import generate_nextgen_qlc_items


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
    qlc_mode: str = "standard",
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

    if qlc_mode == "nextgen":
        # Mode QLC Nouvelle Generation (PDF #8) : Mutation + Chasse au bug + Comptage d'iterations prouves
        raw_items.extend(
            generate_nextgen_qlc_items(
                repo_dir=repo_dir,
                target_file=target_file,
                source_code=source_code,
                functions=functions,
                adapter=adapter,
                public_test_cases=public_test_cases,
                sources_by_file=sources_by_file,
            )
        )

    if len(raw_items) < 3 and configured_probes:
        for spec in configured_probes[: 3 - len(raw_items)]:
            fn_name = spec["function"]
            # B26 : ignore toute sonde configuree sur une fonction absente du depot soumis
            if fn_name not in by_name:
                continue
            target_fn = by_name[fn_name]
            fn_file = target_fn.get("file") or target_file
            probe_args = spec["args"]
            probe_res = adapter.call_function(repo_dir, fn_file, fn_name, probe_args)
            ans = probe_res["value"] if probe_res["ok"] else probe_res["exception"]
            if not probe_res.get("ok") and str(ans) in infra_errors:
                continue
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
    elif len(raw_items) < 3 and public_test_cases and assignment_id not in {"tp1", "tp2-panier"}:
        # Pour tout nouveau TP cree dynamiquement par un prof, on sonde directement SES propres cas !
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
            ans = probe_res["value"] if probe_res["ok"] else probe_res["exception"]
            if not probe_res.get("ok") and str(ans) in infra_errors:
                continue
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
    elif len(raw_items) < 3:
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
            if len(raw_items) >= 3:
                break
            probe_res = adapter.call_function(repo_dir, fn_file, fn_name, probe_args)
            ans = probe_res["value"] if probe_res["ok"] else probe_res["exception"]
            if not probe_res.get("ok") and str(ans) in infra_errors:
                continue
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

    # Si un TP dispose de moins de 3 questions classiques (ex. 1 ou 2 cas publics),
    # complete automatiquement avec les QLC Nouvelle Generation prouvees en sandbox !
    if qlc_mode != "nextgen" and len(raw_items) < 3:
        extra_nextgen = generate_nextgen_qlc_items(
            repo_dir=repo_dir,
            target_file=target_file,
            source_code=source_code,
            functions=functions,
            adapter=adapter,
            public_test_cases=public_test_cases,
            sources_by_file=sources_by_file,
        )
        for ng_item in extra_nextgen:
            if len(raw_items) >= 3:
                break
            raw_items.append(ng_item)

    questions: list[dict] = []
    for item in raw_items:
        target_fn = item["target"]
        fn_source = (sources_by_file or {}).get(target_fn["file"], source_code)
        explicit_choices = item.get("explicit_choices")
        if isinstance(explicit_choices, list) and len(explicit_choices) >= 2:
            prompt_text = item["raw_prompt"]
            choices = list(dict.fromkeys(str(c) for c in explicit_choices))
        else:
            formatted = llm.format_question(fn_source, item["raw_prompt"], item["correct_answer"])
            prompt_text = formatted["text"]
            choices = list(dict.fromkeys(formatted["choices"]))
        # On s'assure que la bonne reponse calculee est toujours presente dans les choix
        if item["correct_answer"] not in choices:
            choices = choices[:3] + [item["correct_answer"]]
        choices = _shuffle_choices(choices, f"{item['raw_prompt']}|{item['correct_answer']}")

        questions.append(
            {
                "id": str(uuid.uuid4()),
                "type": item["type"],
                "target_file": target_fn["file"],
                "target_function": target_fn["name"],
                "target_lineno": target_fn["lineno"],
                "prompt_text": prompt_text,
                "choices_json": json.dumps(choices, ensure_ascii=False),
                "correct_answer": item["correct_answer"],
                "execution_evidence": item["evidence"],
                "computed_by": item["computed_by"],
            }
        )

    return questions
