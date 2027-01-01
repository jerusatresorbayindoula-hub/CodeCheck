"""Fiche d'oral de 2 minutes et vue classe (Etape 7 — dossier d'audit pages 6 et 10).

Pour chaque etudiant a revoir, l'enseignant recoit au maximum 3 points concrets :
- fonction & ligne concernee,
- preuve d'execution reelle,
- question directe a poser a l'oral en 2 minutes.
Et au niveau de la classe, les cas / fonctions les plus souvent rates.
"""

import json
from collections import Counter

from app.agents.examiner_agent import load_examiner_state
from app.db.models import Submission
from app.reports.builder import extract_test_errors


def build_oral_sheet(submission: Submission) -> dict:
    """Construit la fiche d'oral de 2 minutes (3 points max + reponses libres non auto-notees)."""
    points: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    # 1. Priorite aux questions ratees (preuves d'execution exactes)
    for q in submission.questions:
        if q.answer is not None and not q.answer.is_correct:
            key = (q.target_function, q.execution_evidence or "")
            if key in seen_keys:
                continue
            seen_keys.add(key)
            points.append(
                {
                    "file": q.target_file,
                    "function": q.target_function,
                    "lineno": q.target_lineno,
                    "evidence": q.execution_evidence or f"Attendu : {q.correct_answer}",
                    "issue": f"Réponse donnée : « {q.answer.given_answer} » au lieu de « {q.correct_answer} ».",
                    "suggested_question": (
                        f"Ligne {q.target_lineno} dans `{q.target_file}`, pouvez-vous tracer pas à pas "
                        f"`{q.target_function}()` pour expliquer pourquoi l'exécution produit `{q.correct_answer}` ?"
                    ),
                }
            )
            if len(points) == 3:
                break

    # 2. Complet par les erreurs de tests publics s'il reste de la place
    if len(points) < 3:
        for err in extract_test_errors(submission.tests_raw_json):
            fn = err.get("test") or "fonction"
            key = (fn, err.get("error") or "")
            if key in seen_keys:
                continue
            seen_keys.add(key)
            points.append(
                {
                    "file": err.get("file") or "",
                    "function": fn,
                    "lineno": err.get("line") or 1,
                    "evidence": err.get("error") or "Échec de test public",
                    "issue": f"Test public `{fn}` en échec.",
                    "suggested_question": (
                        f"Pourquoi votre code échoue-t-il sur le cas `{fn}` ({err.get('error')}) "
                        "et comment le corrigeriez-vous ?"
                    ),
                }
            )
            if len(points) == 3:
                break

    # 3. Complet par le defi si non reussi
    if len(points) < 3 and submission.challenge_total > 0 and submission.challenge_passed < submission.challenge_total:
        points.append(
            {
                "file": submission.questions[0].target_file if submission.questions else "fichier cible",
                "function": "défi pratique",
                "lineno": 1,
                "evidence": f"Défi chronométré : {submission.challenge_passed}/{submission.challenge_total} cas validés.",
                "issue": "Modification en direct partiellement réussie ou échouée.",
                "suggested_question": (
                    "Expliquez la modification que vous avez tentée pendant le défi chronométré "
                    "et quel cas limite vous a posé problème."
                ),
            }
        )

    # Reponses libres de l'Examinateur + transcription de la Soutenance Orale Vocale
    exam_state = load_examiner_state(submission)
    free_text_answers = [
        {
            "function": h.get("function", ""),
            "lineno": h.get("lineno", 1),
            "question": h.get("question", ""),
            "answer": h.get("given", ""),
            "note": h.get("free_text_note", ""),
            "evidence": h.get("evidence", ""),
        }
        for h in exam_state.get("history", [])
        if h.get("free_text") or h.get("free_text_note")
    ]
    intention = exam_state.get("intention")
    if isinstance(intention, dict) and str(intention.get("answer") or "").strip():
        free_text_answers.insert(
            0,
            {
                "function": "Question d'intention",
                "lineno": 1,
                "question": intention.get("question", ""),
                "answer": intention["answer"],
                "note": "Réponse libre, non notée automatiquement.",
                "evidence": None,
            },
        )

    oral_defense = exam_state.get("oral_defense")
    if isinstance(oral_defense, dict):
        for turn in oral_defense.get("transcript", []):
            mode_tag = "Voix" if turn.get("input_mode") == "voice" else "Texte"
            free_text_answers.append(
                {
                    "function": turn.get("function", ""),
                    "lineno": turn.get("lineno", 1),
                    "question": f"[Soutenance orale · {mode_tag}] {turn.get('question', '')}",
                    "answer": turn.get("student_transcript", ""),
                    "note": (
                        f"Relance déclenchée : {turn['triggered_followup']}"
                        if turn.get("triggered_followup")
                        else ("Réponse à relance" if turn.get("is_followup") else "Réponse directe")
                    ),
                    "evidence": f"{turn.get('file', '')}:{turn.get('lineno', 1)}",
                }
            )

    return {
        "duration_minutes": 2,
        "summary": exam_state.get("bilan") or (
            f"{len(points)} point(s) concret(s) à vérifier en 2 minutes."
            if points
            else "Aucun point bloquant détecté : validation directe possible."
        ),
        "points": points[:3],
        "free_text_answers": free_text_answers,
    }


def build_class_analytics(submissions: list[Submission]) -> dict:
    """Agrege les resultats de la classe pour montrer les cas les plus souvent rates."""
    total = len(submissions)
    scores: list[float] = []
    gap_count = 0
    missed_counter: Counter[tuple[str, str]] = Counter()

    for sub in submissions:
        if sub.report is not None:
            flags = json.loads(sub.report.flags_json or "[]")
            if "evaluation_in_progress" not in flags:
                scores.append(float(sub.report.score_total))
            if "tests_ok_but_low_understanding" in flags:
                gap_count += 1

        for q in sub.questions:
            if q.answer is not None and not q.answer.is_correct:
                label = q.execution_evidence or f"{q.target_function}() (ligne {q.target_lineno})"
                missed_counter[(q.target_function, label)] += 1

    most_missed = [
        {
            "function": fn,
            "case": label,
            "missed_count": count,
        }
        for (fn, label), count in missed_counter.most_common(5)
    ]

    avg_score = round(sum(scores) / len(scores), 1) if scores else None
    return {
        "total_submissions": total,
        "completed_evaluations": len(scores),
        "average_score": avg_score,
        "oral_review_recommended_count": gap_count,
        "most_missed_cases": most_missed,
    }
