"""Agent de Soutenance Orale Vocale adaptative (OralDefenseAgent — PDF Innovation #5).

Principe (AI Viva Voce) :
- Genere 3 questions orales ciblees directement sur l'AST du code de l'etudiant (fonction, ligne,
  cas limite, choix d'implementation + scenario "si on injecte un bug ici").
- Recoit la reponse transcrite (micro Web Speech API ou saisie clavier).
- Si la reponse est trop courte ou floue (< 8 mots ou aucun terme technique lie au code),
  declenche UNE relance orale adaptative ciblee avant de passer a la question suivante.
- Persiste la transcription complete (questions, reponses, relances, mode voix/texte, durees)
  dans `submission.examiner_state_json["oral_defense"]` pour la Fiche d'oral 2 min du prof.
"""

from __future__ import annotations

import ast
import json
import re
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.base import AgentStepTrace, record_agent_trace
from app.agents.examiner_agent import (
    load_examiner_state,
    lock_submission_state,
    refresh_locked_submission_state,
    save_examiner_state_section,
)
from app.agents.question_agent import analyze_repo_python_files
from app.db.models import Submission
from app.llm.base import LLMClient

MIN_CLEAR_WORDS = 8


def _extract_code_keywords(source_code: str, func_name: str, programming_language: str = "python") -> set[str]:
    """Recupere les noms de variables/mot-cles importants d'une fonction pour detecter une reponse ancree dans le code."""
    keywords: set[str] = {func_name.lower()}
    if programming_language == "python":
        try:
            tree = ast.parse(source_code)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == func_name:
                    for arg in node.args.args:
                        keywords.add(arg.arg.lower())
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Name):
                            keywords.add(sub.id.lower())
                        elif isinstance(sub, ast.If):
                            keywords.update({"si", "condition", "vide", "erreur", "if", "empty", "error"})
                        elif isinstance(sub, (ast.For, ast.While, ast.ListComp)):
                            keywords.update({"boucle", "parcourt", "liste", "filtre", "loop", "iterate"})
                        elif isinstance(sub, ast.Raise):
                            keywords.update({"exception", "valueerror", "leve", "lève", "erreur", "raise"})
                    break
            return keywords
        except SyntaxError:
            pass

    # Extraction lexicale deterministe pour JS, Java, PHP, Dart, Rust (et fallback Python)
    for tok in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b", source_code or ""):
        keywords.add(tok.lower())
    if re.search(r"\b(?:if|switch|match)\b", source_code or ""):
        keywords.update({"si", "condition", "vide", "erreur", "if", "empty", "error"})
    if re.search(r"\b(?:for|while|foreach|loop)\b", source_code or ""):
        keywords.update({"boucle", "parcourt", "liste", "tableau", "loop", "iterate"})
    if re.search(r"\b(?:throw|panic!|raise)\b", source_code or ""):
        keywords.update({"exception", "erreur", "throw", "panic", "error"})
    return keywords


def _build_oral_questions(
    submission: Submission,
    language: str = "fr",
    programming_language: str = "python",
) -> list[dict]:
    """Construit 3 questions orales concretes ancres dans l'AST / analyseur du depot soumis (6 langages)."""
    from app.languages.registry import allowed_extensions_for_language, get_language_spec, normalize_language

    prog_lang = normalize_language(programming_language)
    lang_exts = allowed_extensions_for_language(prog_lang)
    default_fname = get_language_spec(prog_lang).default_target_file

    files: list[dict] = []
    if submission.files_snapshot_json:
        try:
            parsed = json.loads(submission.files_snapshot_json)
            if isinstance(parsed, list):
                files = parsed
        except json.JSONDecodeError:
            files = []
    if not files and submission.source_code_snapshot:
        files = [{"path": default_fname, "content": submission.source_code_snapshot}]

    sources_by_file = {
        str(f.get("path")): str(f.get("content") or "")
        for f in files
        if str(f.get("path") or "").lower().endswith(lang_exts)
    }
    non_test_files = [
        p
        for p in sources_by_file.keys()
        if not p.rsplit("/", 1)[-1].lower().startswith("test_")
        and not p.rsplit("/", 1)[-1].lower().endswith("_test.py")
        and not p.rsplit("/", 1)[-1].lower().endswith(".test.js")
        and not p.rsplit("/", 1)[-1].lower().endswith("test.java")
        and not p.rsplit("/", 1)[-1].lower().endswith("_test.dart")
    ]
    default_file = non_test_files[0] if non_test_files else next(iter(sources_by_file.keys()), default_fname)
    default_src = sources_by_file.get(default_file, submission.source_code_snapshot or "")
    if files:
        try:
            analyzed, _ = analyze_repo_python_files(default_file, default_src, files, language=prog_lang)
        except SyntaxError:
            analyzed = []
    else:
        analyzed = []

    questions: list[dict] = []
    is_en = language == "en"
    is_wo = language == "wo"

    for idx, fn in enumerate(analyzed[:3]):
        fpath = fn.get("file", default_fname)
        fname = fn.get("name", "fonction")
        lineno = fn.get("lineno", 1)
        args = ", ".join(fn.get("args", []))
        src = sources_by_file.get(fpath, submission.source_code_snapshot or "")
        keywords = sorted(_extract_code_keywords(src, fname, programming_language=prog_lang))

        if idx == 0:
            if is_en:
                prompt = f"In `{fpath}` (line {lineno}), explain step by step how `{fname}({args})` works and what it returns."
                followup = f"Could you be more specific about the variables or conditions inside `{fname}` and give one concrete input example?"
            elif is_wo:
                prompt = f"Ci `{fpath}` (rëdd {lineno}), faramfaccel bu leer ni fonction `{fname}({args})` di doxe ak lan lay delloo."
                followup = f"Ndax mën nga leeral lu gën a leer ci variables walla conditions yi nekk ci `{fname}` te joxe benn misaal ?"
            else:
                prompt = f"Dans `{fpath}` (ligne {lineno}), expliquez à voix haute étape par étape comment fonctionne votre fonction `{fname}({args})` et ce qu'elle renvoie."
                followup = f"Pouvez-vous préciser davantage le rôle des variables ou conditions dans `{fname}` et donner un exemple concret d'entrée/sortie ?"
            category = "explication_fonction"
        elif idx == 1:
            if is_en:
                prompt = f"For `{fname}({args})` in `{fpath}` (line {lineno}), what happens on edge cases (empty input, negative or extreme values), and why did you handle it this way?"
                followup = f"What exact exception or return value would `{fname}` produce if we pass an empty or invalid input?"
            elif is_wo:
                prompt = f"Ci `{fname}({args})` ci `{fpath}` (rëdd {lineno}), lan mooy xew su ñu dugalee luy wéet (liste vide, lim yu négatif) te lu tax nga ko tëgg nii ?"
                followup = f"Ban exception walla valeur bu wér la `{fname}` di delloo su ñu dugalee luy wéet walla lu baaxul ?"
            else:
                prompt = f"Pour `{fname}({args})` dans `{fpath}` (ligne {lineno}), que se passe-t-il sur un cas limite (entrée vide, valeurs négatives ou bornes) et pourquoi avez-vous choisi cette gestion ?"
                followup = f"Quelle exception ou valeur exacte renverrait `{fname}` si on lui passe une entrée vide ou invalide ?"
            category = "cas_limites"
        else:
            if is_en:
                prompt = f"Bug-hunt oral question on `{fname}` (line {lineno}): if a subtle bug changed a boundary comparison (e.g. `<=` to `<`) or removed a guard in `{fname}`, which input would break and how would you detect it?"
                followup = f"Can you name one exact test input that would fail after that bug in `{fname}`?"
            elif is_wo:
                prompt = f"Laaj « wut bug » ci `{fname}` (rëdd {lineno}) : su bug soppee benn comparaison (`<=` mu nekk `<`) walla mu dindi benn condition ci `{fname}`, ban entrée mooy sànku te naka nga koy gise ?"
                followup = f"Ndax mën nga joxe benn misaal bu wér bu dul jaar su bug boobu amee ci `{fname}` ?"
            else:
                prompt = f"Question « chasse au bug » sur `{fname}` (ligne {lineno}) : si un bug subtil modifiait une borne (`<=` en `<`) ou supprimait une condition dans `{fname}`, quelle entrée échouerait et comment le repéreriez-vous ?"
                followup = f"Pouvez-vous citer un exemple précis d'entrée qui échouerait après ce bug dans `{fname}` ?"
            category = "impact_bug"

        questions.append(
            {
                "index": idx + 1,
                "file": fpath,
                "function": fname,
                "lineno": lineno,
                "category": category,
                "prompt": prompt,
                "followup_prompt": followup,
                "keywords": keywords[:25],
            }
        )

    if not questions:
        questions.append(
            {
                "index": 1,
                "file": "code.py",
                "function": "programme",
                "lineno": 1,
                "category": "explication_generale",
                "prompt": (
                    "Explain the overall architecture of your solution and the main edge cases you handled."
                    if is_en
                    else "Expliquez à voix haute l'architecture globale de votre solution et les principaux cas limites que vous avez traités."
                ),
                "followup_prompt": (
                    "Can you give one concrete example illustrating your logic?"
                    if is_en
                    else "Pouvez-vous donner un exemple concret illustrant votre logique ?"
                ),
                "keywords": ["fonction", "retourne", "liste", "erreur", "test"],
            }
        )
    return questions


def _is_answer_vague(transcript: str, keywords: list[str]) -> bool:
    words = re.findall(r"[A-Za-zÀ-ÿ0-9_]+", (transcript or "").lower())
    if len(words) < MIN_CLEAR_WORDS:
        return True
    word_set = set(words)
    kw_hits = sum(1 for k in keywords if k in word_set)
    # Si tres court (< 14 mots) et aucun mot technique lie a la fonction, on relance
    if len(words) < 14 and kw_hits == 0:
        return True
    return False


class OralDefenseAgent:
    """Pilote la soutenance orale vocale adaptative et persiste la transcription pour l'enseignant."""

    name = "OralDefenseAgent"
    role = "Soutenance orale vocale adaptative (AI Viva Voce) avec relances et transcription prof"

    def __init__(self, llm: LLMClient | None = None):
        self.llm = llm

    def start_or_resume(
        self,
        db: Session,
        submission: Submission,
        *,
        language: str = "fr",
        programming_language: str | None = None,
    ) -> dict:
        with lock_submission_state(submission.id):
            return self._start_or_resume_locked(
                db,
                submission,
                language=language,
                programming_language=programming_language,
            )

    def _start_or_resume_locked(
        self,
        db: Session,
        submission: Submission,
        *,
        language: str,
        programming_language: str | None,
    ) -> dict:
        state = refresh_locked_submission_state(db, submission)
        oral = state.get("oral_defense")
        if isinstance(oral, dict) and oral.get("questions"):
            return self._public_view(submission.id, oral)

        resolved_prog_lang = programming_language
        if not resolved_prog_lang:
            from app.db.models import Assignment

            assign = db.get(Assignment, submission.assignment_id)
            resolved_prog_lang = (assign.language if assign else "python") or "python"

        questions = _build_oral_questions(
            submission,
            language=language,
            programming_language=resolved_prog_lang,
        )
        oral = {
            "status": "in_progress",
            "language": language,
            "current_index": 0,
            "awaiting_followup": False,
            "questions": questions,
            "transcript": [],
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "summary_fr": "",
        }
        state["oral_defense"] = oral
        save_examiner_state_section(db, submission, oral_defense=oral)
        record_agent_trace(
            submission,
            AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="start_oral_defense",
                status="ok",
                duration_ms=5,
                summary=f"Soutenance orale démarrée ({len(questions)} question(s) ciblée(s) sur l'AST).",
                uses_llm=False,
            ),
        )
        db.commit()
        return self._public_view(submission.id, oral)

    def submit_answer(
        self,
        db: Session,
        submission: Submission,
        *,
        transcript: str,
        input_mode: str = "voice",
        duration_seconds: int = 0,
    ) -> dict:
        with lock_submission_state(submission.id):
            return self._submit_answer_locked(
                db,
                submission,
                transcript=transcript,
                input_mode=input_mode,
                duration_seconds=duration_seconds,
            )

    def _submit_answer_locked(
        self,
        db: Session,
        submission: Submission,
        *,
        transcript: str,
        input_mode: str,
        duration_seconds: int,
    ) -> dict:
        t0 = time.perf_counter()
        state = refresh_locked_submission_state(db, submission)
        oral = state.get("oral_defense")
        if not isinstance(oral, dict) or not oral.get("questions"):
            oral = self.start_or_resume(db, submission)
            state = refresh_locked_submission_state(db, submission)
            oral = state["oral_defense"]

        if oral.get("status") == "completed":
            return self._public_view(submission.id, oral)

        cleaned = (transcript or "").strip()
        if not cleaned:
            raise ValueError("La réponse orale/transcrite ne peut pas être vide.")

        idx = int(oral.get("current_index", 0))
        questions = oral["questions"]
        if idx < 0 or idx >= len(questions):
            oral["status"] = "completed"
            state["oral_defense"] = oral
            save_examiner_state_section(db, submission, oral_defense=oral)
            db.commit()
            return self._public_view(submission.id, oral)
        q = questions[idx]
        awaiting_followup = bool(oral.get("awaiting_followup", False))

        # Si 1re reponse trop courte/floue -> relance orale adaptative !
        if not awaiting_followup and _is_answer_vague(cleaned, q.get("keywords", [])):
            followup_text = q["followup_prompt"]
            oral["transcript"].append(
                {
                    "question_index": q["index"],
                    "file": q["file"],
                    "function": q["function"],
                    "lineno": q["lineno"],
                    "question": q["prompt"],
                    "student_transcript": cleaned,
                    "input_mode": input_mode,
                    "duration_seconds": max(0, int(duration_seconds)),
                    "is_followup": False,
                    "triggered_followup": followup_text,
                    "answered_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            oral["awaiting_followup"] = True
            state["oral_defense"] = oral
            save_examiner_state_section(db, submission, oral_defense=oral)
            db.commit()
            return self._public_view(submission.id, oral, last_feedback=followup_text, needs_followup=True)

        # Reponse claire (ou reponse a la relance) -> enregistre et passe a la question suivante
        oral["transcript"].append(
            {
                "question_index": q["index"],
                "file": q["file"],
                "function": q["function"],
                "lineno": q["lineno"],
                "question": q["followup_prompt"] if awaiting_followup else q["prompt"],
                "student_transcript": cleaned,
                "input_mode": input_mode,
                "duration_seconds": max(0, int(duration_seconds)),
                "is_followup": awaiting_followup,
                "triggered_followup": None,
                "answered_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        oral["awaiting_followup"] = False
        oral["current_index"] = idx + 1

        if oral["current_index"] >= len(questions):
            oral["status"] = "completed"
            oral["completed_at"] = datetime.now(timezone.utc).isoformat()
            voice_turns = sum(1 for t in oral["transcript"] if t.get("input_mode") == "voice")
            followups_count = sum(1 for t in oral["transcript"] if t.get("triggered_followup"))
            oral["summary_fr"] = (
                f"Soutenance orale terminée ({len(questions)} question(s), {len(oral['transcript'])} échange(s), "
                f"{voice_turns} réponse(s) vocale(s), {followups_count} relance(s) adaptative(s)). "
                "Transcription complète transmise dans la Fiche d'oral de l'enseignant."
            )
            duration_ms = int((time.perf_counter() - t0) * 1000)
            record_agent_trace(
                submission,
                AgentStepTrace(
                    agent=self.name,
                    role=self.role,
                    action="conclude_oral_defense",
                    status="ok",
                    duration_ms=duration_ms,
                    summary=oral["summary_fr"],
                    uses_llm=False,
                ),
            )

        state["oral_defense"] = oral
        save_examiner_state_section(db, submission, oral_defense=oral)
        db.commit()
        return self._public_view(
            submission.id,
            oral,
            last_feedback=(
                oral["summary_fr"]
                if oral["status"] == "completed"
                else "Réponse enregistrée. Passons à la question suivante."
            ),
            needs_followup=False,
        )

    def get_state(self, submission: Submission) -> dict:
        state = load_examiner_state(submission)
        oral = state.get("oral_defense")
        if not isinstance(oral, dict) or not oral.get("questions"):
            return {
                "submission_id": submission.id,
                "status": "not_started",
                "current_index": 0,
                "total_questions": 0,
                "awaiting_followup": False,
                "current_question": None,
                "transcript": [],
                "summary_fr": "",
                "needs_followup": False,
                "last_feedback": "",
            }
        return self._public_view(submission.id, oral)

    def _public_view(
        self,
        submission_id: str,
        oral: dict,
        *,
        last_feedback: str = "",
        needs_followup: bool = False,
    ) -> dict:
        questions = oral.get("questions", [])
        idx = int(oral.get("current_index", 0))
        awaiting = bool(oral.get("awaiting_followup", False))
        current_q = None
        if oral.get("status") != "completed" and 0 <= idx < len(questions):
            raw_q = questions[idx]
            current_q = {
                "index": raw_q["index"],
                "file": raw_q["file"],
                "function": raw_q["function"],
                "lineno": raw_q["lineno"],
                "category": raw_q["category"],
                "prompt": raw_q["followup_prompt"] if awaiting else raw_q["prompt"],
                "is_followup": awaiting,
            }
        return {
            "submission_id": submission_id,
            "status": oral.get("status", "in_progress"),
            "language": oral.get("language", "fr"),
            "current_index": idx,
            "total_questions": len(questions),
            "awaiting_followup": awaiting,
            "current_question": current_q,
            "transcript": oral.get("transcript", []),
            "summary_fr": oral.get("summary_fr", ""),
            "needs_followup": needs_followup or awaiting,
            "last_feedback": last_feedback,
        }
