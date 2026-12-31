import hashlib
import json
import random
import uuid
from pathlib import Path

from app.config import ASSIGNMENTS_DIR
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient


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

    by_name = {f["name"]: f for f in functions}
    primary = by_name.get("moyenne", functions[0])
    fname = primary["name"]
    secondary = by_name.get("filtrer_valides", primary)

    configured_probes = _load_assignment_probes(assignment_id)
    raw_items: list[dict] = []

    if configured_probes:
        for spec in configured_probes[:3]:
            fn_name = spec["function"]
            target_fn = by_name.get(fn_name, primary)
            fn_file = target_fn.get("file") or target_file
            probe_args = spec["args"]
            probe_res = adapter.call_function(repo_dir, fn_file, fn_name, probe_args)
            ans = probe_res["value"] if probe_res["ok"] else probe_res["exception"]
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
    elif public_test_cases and assignment_id not in {"tp1", "tp2-panier"}:
        # Pour tout nouveau TP cree dynamiquement par un prof, on sonde directement SES propres cas !
        infra_errors = {"SandboxError", "ModuleLoadError", "InvalidTargetPath", "InvalidProbeArgs"}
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
    else:
        # Sondes par defaut pour TP1 (stats.py : moyenne + filtrer_valides)
        primary_file = primary.get("file") or target_file
        secondary_file = secondary.get("file") or target_file
        probe_normal = adapter.call_function(repo_dir, primary_file, fname, [[10, 14, 16]])
        probe_edge = adapter.call_function(repo_dir, primary_file, fname, [[]])
        probe_filter = adapter.call_function(
            repo_dir, secondary_file, secondary["name"], [[-2, 10, 25, 15]]
        )

        ans_normal = probe_normal["value"] if probe_normal["ok"] else probe_normal["exception"]
        ans_edge = probe_edge["value"] if probe_edge["ok"] else probe_edge["exception"]
        ans_filter = probe_filter["value"] if probe_filter["ok"] else probe_filter["exception"]

        raw_items = [
            {
                "type": "predict_output",
                "target": primary,
                "raw_prompt": f"Dans votre fichier {primary_file}, que renvoie `{fname}([10, 14, 16])` ?",
                "correct_answer": str(ans_normal),
                "evidence": probe_normal.get("evidence", f"{fname}([10, 14, 16]) -> {ans_normal}"),
                "computed_by": "execution",
            },
            {
                "type": "edge_case",
                "target": primary,
                "raw_prompt": f"Dans votre fonction `{fname}`, que se passe-t-il si on appelle `{fname}([])` ?",
                "correct_answer": str(ans_edge),
                "evidence": probe_edge.get("evidence", f"{fname}([]) -> {ans_edge}"),
                "computed_by": "execution",
            },
            {
                "type": "predict_output",
                "target": secondary,
                "raw_prompt": f"Dans votre fichier {secondary_file}, que renvoie `{secondary['name']}([-2, 10, 25, 15])` ?",
                "correct_answer": str(ans_filter),
                "evidence": probe_filter.get(
                    "evidence", f"{secondary['name']}([-2, 10, 25, 15]) -> {ans_filter}"
                ),
                "computed_by": "execution",
            },
        ]

    questions: list[dict] = []
    for item in raw_items:
        target_fn = item["target"]
        fn_source = (sources_by_file or {}).get(target_fn["file"], source_code)
        formatted = llm.format_question(fn_source, item["raw_prompt"], item["correct_answer"])
        # On s'assure que la bonne reponse calculee est toujours presente dans les choix
        choices = list(dict.fromkeys(formatted["choices"]))
        if item["correct_answer"] not in choices:
            choices = choices[:3] + [item["correct_answer"]]
        choices = _shuffle_choices(choices, f"{item['raw_prompt']}|{item['correct_answer']}")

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
