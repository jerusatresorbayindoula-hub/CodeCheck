import json
import uuid
from pathlib import Path

from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient


# Prepare les 3 questions de comprehension a partir des resultats d'execution en sandbox
def generate_qlc_questions(
    repo_dir: Path,
    target_file: str,
    source_code: str,
    functions: list[dict],
    adapter: LanguageAdapter,
    llm: LLMClient,
) -> list[dict]:
    if not functions:
        return []

    by_name = {f["name"]: f for f in functions}
    primary = by_name.get("moyenne", functions[0])
    fname = primary["name"]

    # On execute la fonction dans la sandbox sur un cas normal, un cas limite, et filtrer_valides
    probe_normal = adapter.call_function(repo_dir, target_file, fname, [[10, 14, 16]])
    probe_edge = adapter.call_function(repo_dir, target_file, fname, [[]])
    probe_filter = adapter.call_function(repo_dir, target_file, "filtrer_valides", [[-2, 10, 25, 15]])

    ans_normal = probe_normal["value"] if probe_normal["ok"] else probe_normal["exception"]
    ans_edge = probe_edge["value"] if probe_edge["ok"] else probe_edge["exception"]
    ans_filter = probe_filter["value"] if probe_filter["ok"] else probe_filter["exception"]

    raw_items = [
        {
            "type": "predict_output",
            "raw_prompt": f"Dans votre fichier {target_file}, que renvoie `{fname}([10, 14, 16])` ?",
            "correct_answer": str(ans_normal),
            "evidence": probe_normal.get("evidence", f"{fname}([10, 14, 16]) -> {ans_normal}"),
            "computed_by": "execution",
        },
        {
            "type": "edge_case",
            "raw_prompt": f"Dans votre fonction `{fname}`, que se passe-t-il si on appelle `{fname}([])` ?",
            "correct_answer": str(ans_edge),
            "evidence": probe_edge.get("evidence", f"{fname}([]) -> {ans_edge}"),
            "computed_by": "execution",
        },
        {
            "type": "predict_output",
            "raw_prompt": f"Dans votre fichier {target_file}, que renvoie `filtrer_valides([-2, 10, 25, 15])` ?",
            "correct_answer": str(ans_filter),
            "evidence": probe_filter.get("evidence", f"filtrer_valides([-2, 10, 25, 15]) -> {ans_filter}"),
            "computed_by": "execution",
        },
    ]

    questions: list[dict] = []
    for item in raw_items:
        formatted = llm.format_question(source_code, item["raw_prompt"], item["correct_answer"])
        # On s'assure que la bonne reponse calculee est toujours presente dans les choix
        choices = list(dict.fromkeys(formatted["choices"]))
        if item["correct_answer"] not in choices:
            choices = choices[:3] + [item["correct_answer"]]

        questions.append(
            {
                "id": str(uuid.uuid4()),
                "type": item["type"],
                "target_file": primary["file"],
                "target_function": fname,
                "target_lineno": primary["lineno"],
                "prompt_text": formatted["text"],
                "choices_json": json.dumps(choices, ensure_ascii=False),
                "correct_answer": item["correct_answer"],
                "execution_evidence": item["evidence"],
                "computed_by": item["computed_by"],
            }
        )

    return questions
