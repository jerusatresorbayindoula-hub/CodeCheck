"""Cartographie deterministe des competences (Skills Heatmap) et plan de remediation.

Module metier pur (0 LLM, 0 dependance HTTP) :
- Agrege les preuves objectives deja presentes sur les soumissions
  (tests publics, QCM corriges, entretien adaptatif evalue, defi chronometre,
  structures AST et exceptions de tests regroupees).
- Une competence sans donnee reste explicitement en statut "not_evaluated"
  ("non évalué") avec score=None, jamais 0 %.
- Genere un plan de remediation priorise uniquement pour les competences
  reellement evaluees et fragiles/a travailler.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.agents.examiner_agent import load_examiner_state
from app.analysis.ast_analyzer import analyze_python_source
from app.db.models import Submission
from app.reports.builder import extract_test_errors
from app.services.anomaly_grouping import group_test_anomalies

STATUS_NOT_EVALUATED = "not_evaluated"
STATUS_MASTERED = "mastered"
STATUS_DEVELOPING = "developing"
STATUS_AT_RISK = "at_risk"

STATUS_LABELS: dict[str, str] = {
    STATUS_NOT_EVALUATED: "non évalué",
    STATUS_MASTERED: "maîtrisé",
    STATUS_DEVELOPING: "fragile",
    STATUS_AT_RISK: "à travailler",
}

MASTERED_THRESHOLD = 80.0
DEVELOPING_THRESHOLD = 50.0

_EXCEPTION_TYPES = frozenset(
    {
        "ZeroDivisionError",
        "ValueError",
        "TypeError",
        "IndexError",
        "KeyError",
        "AttributeError",
        "SyntaxError",
    }
)


@dataclass(frozen=True)
class _SkillDef:
    skill_id: str
    label: str
    description: str
    actions: tuple[str, ...]


SKILLS_CATALOG: tuple[_SkillDef, ...] = (
    _SkillDef(
        skill_id="tests_fonctionnels",
        label="Tests fonctionnels",
        description="Capacité à implémenter une solution conforme aux cas de test publics.",
        actions=(
            "Reprendre en séance les cas de test publics les plus fréquemment en échec.",
            "Faire vérifier aux étudiants les entrées/sorties attendues avant soumission.",
            "Proposer une checklist de vérification rapide (signature, type de retour, valeurs nulles).",
        ),
    ),
    _SkillDef(
        skill_id="prediction_resultat",
        label="Prédiction de résultat",
        description="Capacité à tracer mentalement l'exécution de son propre code.",
        actions=(
            "Organiser un exercice de trace pas à pas au tableau sur une fonction du TP.",
            "Demander aux étudiants de prédire la sortie avant d'exécuter un jeu d'essai simple.",
        ),
    ),
    _SkillDef(
        skill_id="cas_limites",
        label="Cas limites",
        description="Gestion et anticipation des entrées vides, négatives ou extrêmes.",
        actions=(
            "Faire lister collectivement les cas limites avant de coder (liste vide, 0, négatif, doublon).",
            "Ajouter un court exercice dédié aux bornes et aux entrées invalides.",
        ),
    ),
    _SkillDef(
        skill_id="boucles_iterations",
        label="Boucles & itérations",
        description="Compréhension et maîtrise des fonctions contenant des boucles for/while.",
        actions=(
            "Revoir le parcours de collection (accumulateur, indice, condition d'arrêt).",
            "Faire dérouler une boucle sur un exemple court de 3 éléments pour clarifier chaque itération.",
        ),
    ),
    _SkillDef(
        skill_id="conditions_bornes",
        label="Conditions & bornes",
        description="Compréhension et maîtrise des branchements conditionnels et comparaisons.",
        actions=(
            "Travailler la distinction entre bornes strictes et inclusives (< vs <=, > vs >=).",
            "Faire rédiger une table de vérité simple pour les conditions composées.",
        ),
    ),
    _SkillDef(
        skill_id="gestion_exceptions",
        label="Gestion des exceptions",
        description="Prévention et traitement des erreurs d'exécution et blocs try/except.",
        actions=(
            "Revoir les exceptions les plus fréquentes (ZeroDivisionError, ValueError, TypeError, IndexError).",
            "Montrer comment poser une garde explicite avant une opération sensible.",
        ),
    ),
    _SkillDef(
        skill_id="modification_code",
        label="Modification en direct (défi)",
        description="Capacité à adapter son propre code sous contrainte sur des tests cachés.",
        actions=(
            "Proposer un mini-défi chronométré de modification ciblée sur un TP déjà résolu.",
            "Encourager la lecture attentive de l'énoncé et le test mental de la modification avant validation.",
        ),
    ),
)

_SKILL_BY_ID: dict[str, _SkillDef] = {s.skill_id: s for s in SKILLS_CATALOG}


@dataclass
class _Counter:
    passed: int = 0
    total: int = 0

    def add(self, passed: int, total: int) -> None:
        if total <= 0:
            return
        self.passed += max(0, passed)
        self.total += total

    def record(self, ok: bool) -> None:
        self.total += 1
        if ok:
            self.passed += 1


def _classify_score(score: float | None) -> str:
    if score is None:
        return STATUS_NOT_EVALUATED
    if score >= MASTERED_THRESHOLD:
        return STATUS_MASTERED
    if score >= DEVELOPING_THRESHOLD:
        return STATUS_DEVELOPING
    return STATUS_AT_RISK


def _norm_path(path: str | None) -> str:
    return (path or "").replace("\\", "/").lstrip("./").strip()


def _extract_ast_features(submission: Submission) -> tuple[dict[tuple[str, str], dict], dict[str, dict]]:
    """Indexe les metriques AST (loops, ifs, trys) par (fichier, fonction) et par nom de fonction."""
    sources: dict[str, str] = {}
    if submission.files_snapshot_json:
        try:
            parsed = json.loads(submission.files_snapshot_json)
            if isinstance(parsed, list):
                for entry in parsed:
                    if isinstance(entry, dict) and entry.get("path"):
                        p = _norm_path(str(entry["path"]))
                        if p.endswith(".py"):
                            sources[p] = str(entry.get("content") or "")
            elif isinstance(parsed, dict):
                for k, v in parsed.items():
                    p = _norm_path(str(k))
                    if p.endswith(".py"):
                        sources[p] = str(v or "")
        except (json.JSONDecodeError, TypeError):
            sources = {}

    if not sources and submission.source_code_snapshot:
        sources["__default__.py"] = str(submission.source_code_snapshot)

    by_path_fn: dict[tuple[str, str], dict] = {}
    by_fn: dict[str, dict] = {}

    for path, src in sources.items():
        if not src.strip():
            continue
        try:
            funcs = analyze_python_source(src, filename=path)
        except SyntaxError:
            continue
        for fn in funcs:
            name = str(fn.get("name") or "")
            if not name:
                continue
            by_path_fn[(path, name)] = fn
            by_fn.setdefault(name, fn)

    return by_path_fn, by_fn


def _lookup_ast(
    by_path_fn: dict[tuple[str, str], dict],
    by_fn: dict[str, dict],
    target_file: str | None,
    target_function: str | None,
) -> dict | None:
    fn_name = (target_function or "").strip()
    if not fn_name:
        return None
    norm = _norm_path(target_file)
    if norm and (norm, fn_name) in by_path_fn:
        return by_path_fn[(norm, fn_name)]
    return by_fn.get(fn_name)


def _record_ast_and_type_evidence(
    counters: dict[str, _Counter],
    *,
    is_correct: bool,
    q_type: str | None,
    target_file: str | None,
    target_function: str | None,
    by_path_fn: dict[tuple[str, str], dict],
    by_fn: dict[str, dict],
    evidence_text: str = "",
) -> None:
    q_type_norm = (q_type or "").strip().lower()
    if q_type_norm == "edge_case":
        counters["cas_limites"].record(is_correct)
    elif q_type_norm == "predict_output":
        counters["prediction_resultat"].record(is_correct)

    fn_info = _lookup_ast(by_path_fn, by_fn, target_file, target_function)
    if fn_info is not None:
        if int(fn_info.get("loops") or 0) > 0:
            counters["boucles_iterations"].record(is_correct)
        if int(fn_info.get("ifs") or 0) > 0:
            counters["conditions_bornes"].record(is_correct)
        if int(fn_info.get("trys") or 0) > 0:
            counters["gestion_exceptions"].record(is_correct)

    ev_lower = (evidence_text or "").lower()
    if q_type_norm == "edge_case" and any(
        exc.lower() in ev_lower for exc in _EXCEPTION_TYPES
    ):
        if fn_info is None or int(fn_info.get("trys") or 0) == 0:
            counters["gestion_exceptions"].record(is_correct)


def _build_cell(skill: _SkillDef, counter: _Counter) -> dict[str, Any]:
    if counter.total <= 0:
        return {
            "skill_id": skill.skill_id,
            "label": skill.label,
            "score": None,
            "status": STATUS_NOT_EVALUATED,
            "status_label": STATUS_LABELS[STATUS_NOT_EVALUATED],
            "passed_count": 0,
            "total_count": 0,
            "evidence_summary": "Aucune donnée évaluée.",
        }

    score = round(100.0 * (counter.passed / counter.total), 1)
    status = _classify_score(score)
    return {
        "skill_id": skill.skill_id,
        "label": skill.label,
        "score": score,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "passed_count": counter.passed,
        "total_count": counter.total,
        "evidence_summary": f"{counter.passed}/{counter.total} élément(s) validé(s).",
    }


def _build_remediation_plan(
    columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    plan: list[dict[str, Any]] = []

    for col in columns:
        evaluated = int(col["evaluated_students"])
        avg_score = col["average_score"]
        if evaluated <= 0 or avg_score is None:
            continue

        sid = col["skill_id"]
        at_risk_students = sorted(
            r["student_name"]
            for r in rows
            if r["skills"][sid]["status"] == STATUS_AT_RISK
        )
        developing_students = sorted(
            r["student_name"]
            for r in rows
            if r["skills"][sid]["status"] == STATUS_DEVELOPING
        )
        affected_count = len(at_risk_students) + len(developing_students)

        if affected_count == 0 and avg_score >= MASTERED_THRESHOLD:
            continue

        is_high = avg_score < DEVELOPING_THRESHOLD or (len(at_risk_students) * 2 >= evaluated and len(at_risk_students) > 0)
        priority = "high" if is_high else "medium"
        priority_label = "Haute" if is_high else "Moyenne"

        skill_def = _SKILL_BY_ID[sid]
        diagnosis = (
            f"Taux moyen de {avg_score} % sur {evaluated} étudiant(s) évalué(s) : "
            f"{len(at_risk_students)} à travailler, {len(developing_students)} fragile(s)."
        )

        plan.append(
            {
                "skill_id": sid,
                "label": col["label"],
                "priority": priority,
                "priority_label": priority_label,
                "average_score": avg_score,
                "evaluated_students": evaluated,
                "affected_students_count": affected_count,
                "at_risk_students": at_risk_students,
                "developing_students": developing_students,
                "diagnosis": diagnosis,
                "recommended_actions": list(skill_def.actions),
            }
        )

    plan.sort(
        key=lambda item: (
            0 if item["priority"] == "high" else 1,
            item["average_score"],
            -len(item["at_risk_students"]),
            item["skill_id"],
        )
    )
    return plan


def build_skills_heatmap(submissions: list[Submission]) -> dict[str, Any]:
    """Construit la cartographie etudiants x competences et le plan de remediation.

    Aucune donnee sensible (code source, email, mot de passe, bonne reponse)
    n'est incluse dans la structure retournee.
    """
    student_buckets: dict[str, dict[str, Any]] = {}

    for sub in submissions:
        student_name = (sub.student_name or "Étudiant inconnu").strip() or "Étudiant inconnu"
        student_key = (
            f"id:{sub.student_id}"
            if sub.student_id
            else f"name:{student_name.lower()}"
        )
        bucket = student_buckets.get(student_key)
        if bucket is None:
            bucket = {
                "student_key": student_key,
                "student_name": student_name,
                "submission_count": 0,
                "counters": {s.skill_id: _Counter() for s in SKILLS_CATALOG},
            }
            student_buckets[student_key] = bucket

        bucket["submission_count"] += 1
        counters: dict[str, _Counter] = bucket["counters"]
        by_path_fn, by_fn = _extract_ast_features(sub)

        # 1. Tests fonctionnels (uniquement si des tests ont reellement ete executes)
        tests_total = int(sub.tests_total or 0)
        tests_passed = min(max(0, int(sub.tests_passed or 0)), tests_total) if tests_total > 0 else 0
        if tests_total > 0:
            counters["tests_fonctionnels"].add(tests_passed, tests_total)

        # 2. Defi chronometre (uniquement si des cas ont reellement ete evalues)
        challenge_total = int(sub.challenge_total or 0)
        challenge_passed = (
            min(max(0, int(sub.challenge_passed or 0)), challenge_total)
            if challenge_total > 0
            else 0
        )
        if challenge_total > 0:
            counters["modification_code"].add(challenge_passed, challenge_total)

        # 3. Questions QCM deja repondues
        for q in sub.questions or []:
            if q.answer is None:
                continue
            _record_ast_and_type_evidence(
                counters,
                is_correct=bool(q.answer.is_correct),
                q_type=q.type,
                target_file=q.target_file,
                target_function=q.target_function,
                by_path_fn=by_path_fn,
                by_fn=by_fn,
                evidence_text=q.execution_evidence or q.correct_answer or "",
            )

        # 4. Historique evalue de l'Agent Examinateur (exclut les reponses libres non auto-notees)
        exam_state = load_examiner_state(sub)
        for entry in exam_state.get("history", []) or []:
            if not isinstance(entry, dict):
                continue
            is_correct = entry.get("is_correct")
            if not isinstance(is_correct, bool):
                continue
            _record_ast_and_type_evidence(
                counters,
                is_correct=is_correct,
                q_type=entry.get("type") or "predict_output",
                target_file=entry.get("file"),
                target_function=entry.get("function"),
                by_path_fn=by_path_fn,
                by_fn=by_fn,
                evidence_text=str(entry.get("evidence") or ""),
            )

        # 5. Signaux objectifs d'exceptions issus des tests publics en echec
        test_errors = extract_test_errors(sub.tests_raw_json)
        if test_errors:
            clusters = group_test_anomalies(test_errors)
            for cluster in clusters:
                exc_type = str(cluster.get("exception_type") or "")
                count = int(cluster.get("count") or 0)
                if exc_type in _EXCEPTION_TYPES and count > 0:
                    counters["gestion_exceptions"].add(0, count)
        elif tests_total > 0 and tests_passed == tests_total:
            # Ne valide gestion_exceptions que si le code comporte effectivement un bloc try
            has_try = any(int(info.get("trys") or 0) > 0 for info in by_fn.values())
            if has_try:
                counters["gestion_exceptions"].record(True)

    # Construction des lignes etudiants
    rows: list[dict[str, Any]] = []
    for bucket in student_buckets.values():
        cells: dict[str, dict[str, Any]] = {}
        eval_scores: list[float] = []
        weak_skills: list[str] = []

        for skill in SKILLS_CATALOG:
            cell = _build_cell(skill, bucket["counters"][skill.skill_id])
            cells[skill.skill_id] = cell
            if cell["score"] is not None:
                eval_scores.append(cell["score"])
            if cell["status"] in (STATUS_AT_RISK, STATUS_DEVELOPING):
                weak_skills.append(skill.skill_id)

        avg_score = (
            round(sum(eval_scores) / len(eval_scores), 1) if eval_scores else None
        )
        rows.append(
            {
                "student_key": bucket["student_key"],
                "student_name": bucket["student_name"],
                "submission_count": bucket["submission_count"],
                "average_score": avg_score,
                "evaluated_skills_count": len(eval_scores),
                "weak_skills": weak_skills,
                "skills": cells,
            }
        )

    # Tri : etudiants les plus en difficulte en premier, "non evalue" en dernier
    rows.sort(
        key=lambda r: (
            1 if r["average_score"] is None else 0,
            r["average_score"] if r["average_score"] is not None else 0.0,
            r["student_name"].lower(),
        )
    )

    # Construction des colonnes (synthese par competence sur la classe)
    columns: list[dict[str, Any]] = []
    col_averages: list[float] = []
    for skill in SKILLS_CATALOG:
        sid = skill.skill_id
        scores = [
            r["skills"][sid]["score"]
            for r in rows
            if r["skills"][sid]["score"] is not None
        ]
        mastered = sum(1 for r in rows if r["skills"][sid]["status"] == STATUS_MASTERED)
        developing = sum(1 for r in rows if r["skills"][sid]["status"] == STATUS_DEVELOPING)
        at_risk = sum(1 for r in rows if r["skills"][sid]["status"] == STATUS_AT_RISK)
        not_eval = sum(1 for r in rows if r["skills"][sid]["status"] == STATUS_NOT_EVALUATED)

        avg_score = round(sum(scores) / len(scores), 1) if scores else None
        status = _classify_score(avg_score)
        if avg_score is not None:
            col_averages.append(avg_score)

        columns.append(
            {
                "skill_id": sid,
                "label": skill.label,
                "description": skill.description,
                "evaluated_students": len(scores),
                "not_evaluated_students": not_eval,
                "mastered_count": mastered,
                "developing_count": developing,
                "at_risk_count": at_risk,
                "average_score": avg_score,
                "status": status,
                "status_label": STATUS_LABELS[status],
            }
        )

    overall_avg = (
        round(sum(col_averages) / len(col_averages), 1) if col_averages else None
    )
    remediation_plan = _build_remediation_plan(columns, rows)

    return {
        "total_submissions": len(submissions),
        "total_students": len(rows),
        "evaluated_skills_count": len(col_averages),
        "overall_average_score": overall_avg,
        "columns": columns,
        "rows": rows,
        "remediation_plan": remediation_plan,
    }
