"""Agent Examinateur adaptatif (Etape 5 — vrai agent qui choisit et adapte la suite).

Principe (dossier d'audit pages 6, 9 et 14) :
- 3 outils stricts : `executer`, `interroger`, `conclure`.
- Le LLM choisit le cas, lit la reponse de l'etudiant et adapte la question suivante.
- L'etudiant repond d'abord a une question d'intention libre, conservee sans notation.
- La verite terrain vient TOUJOURS de l'execution du code (Docker `run_probe`).
- Refuse toute question sans preuve d'execution prealable, et toute fonction absente de l'AST.
- Limite stricte : max 8 etapes, minimum 3 questions avant de pouvoir conclure.
- Etat complet persiste en base (`submission.examiner_state_json`) car l'etudiant repond dans le navigateur.
- Les reponses libres sont transmises a l'enseignant sans notation automatique.
"""

import ast
import contextlib
import hashlib
import json
import os
import random
import shutil
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.agents.base import AgentStepTrace, record_agent_trace
from app.agents.question_agent import analyze_repo_python_files
from app.config import QUESTION_TIME_LIMIT_SECONDS
from app.db.models import Answer, Assignment, Question, Submission
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.llm.fallback import FallbackLLMClient
from app.sandbox.case_evaluator import values_match
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

ALLOWED_TOOLS = {"executer", "interroger", "conclure"}
MAX_STEPS = 8
MIN_QUESTIONS = 3
INTENTION_QUESTION = (
    "Après avoir lu l'énoncé, explique brièvement comment tu envisages de commencer cet exercice. "
    "Tu peux encore hésiter sur la méthode : nous souhaitons simplement connaître ton raisonnement initial."
)


def _extract_snippet(source: str, func_name: str, fallback_line: int = 1) -> tuple[str, int]:
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == func_name:
                start = max(1, node.lineno)
                end = min(len(lines), node.end_lineno or node.lineno)
                return "\n".join(lines[start - 1 : end]), start
    except SyntaxError:
        pass
    start = max(1, fallback_line - 2)
    end = min(len(lines), fallback_line + 10)
    return "\n".join(lines[start - 1 : end]), start


_INFRA_ERRORS = {
    "SandboxError",
    "ModuleLoadError",
    "InvalidTargetPath",
    "InvalidProbeArgs",
    "FileNotFoundError",
    "TimeoutError",
}


def _ensure_choices_include_answer(
    expected: str,
    raw_choices: list | None,
    seed_text: str = "",
) -> list[str]:
    """Garantit 4 choix uniques contenant toujours la vraie reponse prouvee, melanges de facon deterministe."""
    fallback_pool = ["None", "0", "True", "False", "ValueError", "TypeError", "[]"]
    exp_clean = str(expected).strip()
    cleaned: list[str] = [exp_clean]
    seen = {exp_clean, exp_clean.strip("'\"")}
    for cand in list(raw_choices or []) + fallback_pool:
        if not isinstance(cand, str):
            continue
        txt = cand.strip()
        if not txt or txt in seen or txt.strip("'\"") in seen:
            continue
        seen.add(txt)
        seen.add(txt.strip("'\""))
        cleaned.append(txt)
        if len(cleaned) == 4:
            break
    if seed_text:
        seed = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:8], 16)
        random.Random(seed).shuffle(cleaned)
    return cleaned


def _ensure_question_matches_proof(question_text: str, proof: dict) -> str:
    """Verifie que l'enonce mentionne bien l'appel exactement execute dans la preuve (evite toute derive LLM)."""
    fn = str(proof.get("function") or "")
    args = proof.get("args") or []
    args_str = ", ".join(repr(a) for a in args)
    exact_call = f"{fn}({args_str})"
    q = (question_text or "").strip()
    if not q:
        return f"Dans votre code, que renvoie (ou quelle exception lève) l'appel `{exact_call}` ?"
    # Si le LLM n'a pas repris l'appel exact (ex. a change les arguments), on ancre l'appel exact prouve !
    if fn not in q or (args_str and args_str.replace(" ", "") not in q.replace(" ", "")):
        return (
            f"Pour l'appel exact `{exact_call}` exécuté sur votre code ({proof.get('file', 'fichier')}), "
            "que renvoie (ou quelle exception lève) votre fonction ?"
        )
    return q


def _execute_in_temp_workspace(
    adapter: LanguageAdapter,
    source_code: str,
    target_file: str,
    func_name: str,
    args: list,
    files_snapshot_json: str | None = None,
) -> dict:
    """Execute la sonde sur le snapshot complet du depot etudiant (mono ou multi-dossiers) dans un dossier isole."""
    from app.languages.registry import allowed_extensions_for_language

    exts = allowed_extensions_for_language(getattr(adapter, "language", "python"))
    safe_rel = normalize_safe_relpath(target_file, require_py=False, allowed_extensions=exts)
    tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_exam_"))
    try:
        materialize_workspace_files(
            tmp_dir,
            files_snapshot_json=files_snapshot_json,
            override_relpath=safe_rel if not files_snapshot_json else None,
            override_content=source_code if not files_snapshot_json else None,
            allowed_override_extensions=exts,
        )
        # S'assure que le fichier cible existe meme si files_snapshot_json etait partiel
        if not (tmp_dir / safe_rel).exists() and source_code:
            materialize_workspace_files(
                tmp_dir,
                override_relpath=safe_rel,
                override_content=source_code,
                allowed_override_extensions=exts,
            )
        return adapter.call_function(tmp_dir, safe_rel, func_name, args)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _parse_repo_files(files_snapshot_json: str | None) -> list[dict]:
    if not files_snapshot_json:
        return []
    try:
        parsed = json.loads(files_snapshot_json)
        if isinstance(parsed, list):
            return [e for e in parsed if isinstance(e, dict) and e.get("path")]
        if isinstance(parsed, dict):
            return [{"path": str(k), "content": str(v)} for k, v in parsed.items()]
    except json.JSONDecodeError:
        pass
    return []


def _format_multi_file_context(sources_by_file: dict[str, str], max_chars: int = 4000) -> str:
    if len(sources_by_file) <= 1:
        return next(iter(sources_by_file.values()), "")[:max_chars]
    parts: list[str] = []
    used = 0
    for rel_path, content in sources_by_file.items():
        block = f"# === Fichier : {rel_path} ===\n{content}\n"
        if used + len(block) > max_chars:
            remaining = max(0, max_chars - used)
            if remaining > 80:
                parts.append(block[:remaining])
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)


def _default_state() -> dict:
    return {
        "status": "in_progress",
        "step_count": 0,
        "max_steps": MAX_STEPS,
        "min_questions": MIN_QUESTIONS,
        "intention": {"question": INTENTION_QUESTION, "answer": None},
        "proofs": {},
        "pending_question": None,
        "history": [],
        "journal": [],
        "bilan": "",
    }


def load_examiner_state(submission: Submission) -> dict:
    if not submission.examiner_state_json:
        return _default_state()
    try:
        parsed = json.loads(submission.examiner_state_json)
        if isinstance(parsed, dict) and "journal" in parsed:
            if (
                not isinstance(parsed.get("intention"), dict)
                and not parsed.get("history")
                and parsed.get("status") != "concluded"
            ):
                parsed["intention"] = {"question": INTENTION_QUESTION, "answer": None}
            intention = parsed.get("intention")
            if isinstance(intention, dict) and not str(intention.get("answer") or "").strip():
                intention["question"] = INTENTION_QUESTION
                pending = parsed.get("pending_question")
                if isinstance(pending, dict):
                    pending["served_at"] = None
                    pending["time_limit_seconds"] = QUESTION_TIME_LIMIT_SECONDS
            return parsed
    except json.JSONDecodeError:
        pass
    return _default_state()


def save_examiner_state(submission: Submission, state: dict) -> None:
    submission.examiner_state_json = json.dumps(state, ensure_ascii=False)


_STATE_LOCKS_GUARD = threading.Lock()
_STATE_LOCKS: dict[str, tuple[threading.RLock, int]] = {}


@contextlib.contextmanager
def lock_submission_state(submission_id: str):
    with _STATE_LOCKS_GUARD:
        entry = _STATE_LOCKS.get(submission_id)
        if entry is None:
            lock = threading.RLock()
            _STATE_LOCKS[submission_id] = (lock, 1)
        else:
            lock, references = entry
            _STATE_LOCKS[submission_id] = (lock, references + 1)
    lock.acquire()
    try:
        yield lock
    finally:
        lock.release()
        with _STATE_LOCKS_GUARD:
            entry = _STATE_LOCKS.get(submission_id)
            if entry is not None:
                current_lock, references = entry
                if references <= 1:
                    _STATE_LOCKS.pop(submission_id, None)
                else:
                    _STATE_LOCKS[submission_id] = (current_lock, references - 1)


def refresh_locked_submission_state(db: Session, submission: Submission) -> dict:
    bind = db.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name and dialect_name != "sqlite":
        db.query(Submission).filter(Submission.id == submission.id).with_for_update().first()
    db.refresh(submission, attribute_names=["examiner_state_json"])
    return load_examiner_state(submission)


def save_examiner_state_section(
    db: Session,
    submission: Submission,
    *,
    examiner_state: dict | None = None,
    oral_defense: dict | None = None,
) -> dict:
    with lock_submission_state(submission.id):
        latest = refresh_locked_submission_state(db, submission)
        if examiner_state is not None:
            merged = dict(examiner_state)
            for key in (
                "oral_defense",
                "nextgen_qlc_generated",
                "bug_hunt",
                "vscode_typing_proof",
                "exam_telemetry",
            ):
                if key in latest:
                    merged[key] = latest[key]
            save_examiner_state(submission, merged)
            return merged
        if oral_defense is not None:
            latest["oral_defense"] = oral_defense
            save_examiner_state(submission, latest)
            return latest
        return latest


class ExaminerAgent:
    """Agent Examinateur adaptatif : boucle (executer -> interroger -> lire reponse -> conclure)."""

    name = "ExaminerAgent"
    role = "Mini-soutenance adaptative pilotée par outils (executer, interroger, conclure)"

    def __init__(self, adapter: LanguageAdapter, llm: LLMClient):
        self.adapter = adapter
        self.llm = llm
        self._fallback_llm = FallbackLLMClient()

    def _safe_decide(
        self,
        code: str,
        functions: list[dict],
        journal: list[dict],
        proofs: dict[str, dict],
        min_questions: int,
        seed_key: str,
    ) -> dict:
        """Appelle le LLM et bascule proprement sur le decideur secours si le JSON est invalide."""
        try:
            decision = self.llm.decide_examiner_step(
                code=code,
                functions=functions,
                journal=journal,
                proofs=proofs,
                min_questions=min_questions,
                seed_key=seed_key,
            )
            if isinstance(decision, dict) and isinstance(decision.get("outil"), str):
                return decision
        except Exception:
            pass
        return self._fallback_llm.decide_examiner_step(
            code=code,
            functions=functions,
            journal=journal,
            proofs=proofs,
            min_questions=min_questions,
            seed_key=seed_key,
        )

    def advance_until_question_or_done(
        self,
        db: Session,
        submission: Submission,
        assignment: Assignment,
        stamp_served_at: bool = False,
    ) -> dict:
        """Fait avancer la boucle d'agent jusqu'a produire une question a poser ou conclure."""
        with lock_submission_state(submission.id):
            state = refresh_locked_submission_state(db, submission)
        if state["status"] == "concluded":
            return state

        intention = state.get("intention")
        if isinstance(intention, dict) and not str(intention.get("answer") or "").strip():
            save_examiner_state_section(db, submission, examiner_state=state)
            db.commit()
            return state

        pending = state.get("pending_question")
        if pending is not None:
            if stamp_served_at and isinstance(pending, dict) and not pending.get("served_at"):
                pending["served_at"] = datetime.now(timezone.utc).isoformat()
                pending["time_limit_seconds"] = int(
                    pending.get("time_limit_seconds") or QUESTION_TIME_LIMIT_SECONDS
                )
                save_examiner_state_section(db, submission, examiner_state=state)
                db.commit()
            return state

        from app.languages.registry import (
            allowed_extensions_for_language,
            get_language_spec,
            normalize_language,
        )

        tp_lang = normalize_language(getattr(assignment, "language", "python"))
        lang_exts = allowed_extensions_for_language(tp_lang)
        lang_spec = get_language_spec(tp_lang)
        source_code = submission.source_code_snapshot or ""
        target_file = assignment.challenge_target_file
        if not target_file or target_file.strip().lower() == "auto":
            if submission.tests_raw_json:
                try:
                    raw_t = json.loads(submission.tests_raw_json)
                    if isinstance(raw_t, dict) and raw_t.get("resolved_target_file"):
                        target_file = str(raw_t["resolved_target_file"])
                except json.JSONDecodeError:
                    pass
        repo_files = _parse_repo_files(submission.files_snapshot_json)
        if not target_file or target_file.strip().lower() == "auto":
            first_src = next(
                (e["path"] for e in repo_files if str(e.get("path", "")).lower().endswith(lang_exts)),
                lang_spec.default_target_file,
            )
            target_file = str(first_src)
        functions, sources_by_file = analyze_repo_python_files(
            target_file=target_file,
            target_source=source_code,
            repo_files=repo_files,
            language=tp_lang,
        )
        # Attache les arguments reels des public_test_cases du TP prof sur chaque fonction (TP custom !)
        try:
            pub_cases = json.loads(getattr(assignment, "public_test_cases_json", None) or "[]")
            if not isinstance(pub_cases, list):
                pub_cases = []
        except json.JSONDecodeError:
            pub_cases = []
        cases_by_fn: dict[str, list[list]] = {}
        for c in pub_cases:
            if isinstance(c, dict) and c.get("function") and isinstance(c.get("args"), list):
                cases_by_fn.setdefault(str(c["function"]), []).append(c["args"])
        for fn in functions:
            if fn["name"] in cases_by_fn:
                fn["sample_args"] = cases_by_fn[fn["name"]]
        # B60 : preserve la fonction la plus importante en cas de doublon multi-fichiers
        fn_map: dict[str, dict] = {}
        for f in functions:
            fn_map.setdefault(f["name"], f)
        combined_code = _format_multi_file_context(sources_by_file) or source_code

        if not fn_map:
            state["status"] = "concluded"
            state["bilan"] = f"Aucune fonction {lang_spec.label} analysable pour mener l'entretien."
            save_examiner_state_section(db, submission, examiner_state=state)
            db.commit()
            return state

        t0 = time.perf_counter()
        consecutive_errors = 0

        while state["step_count"] < state["max_steps"]:
            state["step_count"] += 1
            if consecutive_errors >= 2:
                # Si le LLM echoue 2 fois de suite (outil invalide/hallucination), bascule proprement
                choix = self._fallback_llm.decide_examiner_step(
                    code=combined_code,
                    functions=functions,
                    journal=state["journal"],
                    proofs=state["proofs"],
                    min_questions=state["min_questions"],
                    seed_key=submission.id,
                )
            else:
                choix = self._safe_decide(
                    code=combined_code,
                    functions=functions,
                    journal=state["journal"],
                    proofs=state["proofs"],
                    min_questions=state["min_questions"],
                    seed_key=submission.id,
                )

            outil = str(choix.get("outil") or "").strip().lower()

            if outil not in ALLOWED_TOOLS:
                consecutive_errors += 1
                state["journal"].append(
                    {"step": state["step_count"], "choix": choix, "resultat": "outil inconnu"}
                )
                continue

            if outil == "executer":
                fn_name = str(choix.get("fonction") or "").strip()
                if fn_name not in fn_map:
                    consecutive_errors += 1
                    state["journal"].append(
                        {
                            "step": state["step_count"],
                            "choix": choix,
                            "resultat": "fonction absente du code",
                        }
                    )
                    continue

                raw_args = choix.get("args")
                args = raw_args if isinstance(raw_args, list) else []
                fn_file = fn_map[fn_name].get("file") or target_file
                fn_source = sources_by_file.get(fn_file, source_code)
                probe = _execute_in_temp_workspace(
                    self.adapter,
                    fn_source,
                    fn_file,
                    fn_name,
                    args,
                    files_snapshot_json=submission.files_snapshot_json,
                )
                result_val = str(probe["value"]) if probe.get("ok") else str(probe.get("exception") or "Error")
                # Ne transforme JAMAIS une erreur d'infrastructure sandbox en "bonne reponse" de QCM !
                if not probe.get("ok") and result_val in _INFRA_ERRORS:
                    consecutive_errors += 1
                    state["journal"].append(
                        {
                            "step": state["step_count"],
                            "choix": choix,
                            "resultat": f"erreur technique sandbox ({result_val}), choisissez un autre cas",
                        }
                    )
                    continue
                pkey = f"p{len(state['proofs']) + 1}"
                state["proofs"][pkey] = {
                    "function": fn_name,
                    "file": fn_file,
                    "args": args,
                    "ok": bool(probe.get("ok")),
                    "result": result_val,
                    "evidence": probe.get("evidence") or f"{fn_name}({args}) -> {result_val}",
                    "lineno": fn_map[fn_name].get("lineno", 1),
                }
                consecutive_errors = 0
                state["journal"].append(
                    {
                        "step": state["step_count"],
                        "choix": choix,
                        "resultat": {"preuve": pkey, "resultat": result_val, "evidence": state["proofs"][pkey]["evidence"]},
                    }
                )
                continue

            if outil == "interroger":
                pkey = str(choix.get("preuve") or "").strip()
                asked_keys = {h.get("proof_key") for h in state["history"] if isinstance(h, dict)}
                if pkey not in state["proofs"]:
                    consecutive_errors += 1
                    state["journal"].append(
                        {
                            "step": state["step_count"],
                            "choix": choix,
                            "resultat": "exécute d'abord le cas : pas de question sans preuve",
                        }
                    )
                    continue
                if pkey in asked_keys:
                    # B29 : interdit de reposer une question sur une preuve deja interrogee
                    consecutive_errors += 1
                    state["journal"].append(
                        {
                            "step": state["step_count"],
                            "choix": choix,
                            "resultat": f"preuve `{pkey}` déjà interrogée : choisissez ou exécutez un nouveau cas",
                        }
                    )
                    continue

                proof = state["proofs"][pkey]
                proof_file = proof.get("file") or target_file
                proof_source = sources_by_file.get(proof_file, source_code)
                free_text = bool(choix.get("free_text", False))
                question_text = _ensure_question_matches_proof(
                    str(choix.get("question") or "").strip(), proof
                )

                choices = (
                    []
                    if free_text
                    else _ensure_choices_include_answer(
                        proof["result"],
                        choix.get("choices"),
                        seed_text=f"{submission.id}|{pkey}|{proof['result']}",
                    )
                )
                snippet, start_line = _extract_snippet(proof_source, proof["function"], proof.get("lineno", 1))
                q_id = f"exam-{len(state['history']) + 1}"

                state["pending_question"] = {
                    "id": q_id,
                    "proof_key": pkey,
                    "function": proof["function"],
                    "file": proof_file,
                    "lineno": proof.get("lineno", 1),
                    "question": question_text,
                    "choices": choices,
                    "free_text": free_text,
                    "reason": str(choix.get("raison") or ""),
                    "code_snippet": snippet,
                    "start_lineno": start_line,
                    "served_at": datetime.now(timezone.utc).isoformat() if stamp_served_at else None,
                    "time_limit_seconds": QUESTION_TIME_LIMIT_SECONDS,
                }
                state["journal"].append(
                    {
                        "step": state["step_count"],
                        "choix": choix,
                        "resultat": {"en_attente_reponse": q_id, "preuve": pkey},
                    }
                )
                save_examiner_state_section(db, submission, examiner_state=state)
                db.commit()
                return state

            # outil == "conclure"
            answered_count = len(state["history"])
            if answered_count < state["min_questions"]:
                consecutive_errors += 1
                remaining = state["min_questions"] - answered_count
                state["journal"].append(
                    {
                        "step": state["step_count"],
                        "choix": choix,
                        "resultat": f"encore {remaining} question(s) avant de conclure",
                    }
                )
                continue

            state["status"] = "concluded"
            state["pending_question"] = None
            state["bilan"] = str(choix.get("bilan") or "Entretien adaptatif terminé.")
            state["journal"].append(
                {"step": state["step_count"], "choix": choix, "resultat": {"bilan": state["bilan"]}}
            )
            self._finalize_interview(db, submission, state, int((time.perf_counter() - t0) * 1000))
            return state

        # Plafond max_steps atteint : conclusion propre garantie
        state["status"] = "concluded"
        state["pending_question"] = None
        if not state["bilan"]:
            state["bilan"] = "Entretien terminé (limite d'étapes atteinte) : points à revoir à l'oral."
        self._finalize_interview(db, submission, state, int((time.perf_counter() - t0) * 1000))
        return state

    def submit_answer(
        self,
        db: Session,
        submission: Submission,
        assignment: Assignment,
        given_answer: str,
        free_text_note: str = "",
        stamp_served_at: bool = False,
    ) -> dict:
        with lock_submission_state(submission.id):
            return self._submit_answer_locked(
                db,
                submission,
                assignment,
                given_answer,
                free_text_note=free_text_note,
                stamp_served_at=stamp_served_at,
            )

    def _submit_answer_locked(
        self,
        db: Session,
        submission: Submission,
        assignment: Assignment,
        given_answer: str,
        free_text_note: str = "",
        stamp_served_at: bool = False,
    ) -> dict:
        """Enregistre la reponse de l'etudiant a la question en cours et relance l'agent pour la suite."""
        state = refresh_locked_submission_state(db, submission)
        if state["status"] == "concluded":
            return state

        intention = state.get("intention")
        if isinstance(intention, dict) and not str(intention.get("answer") or "").strip():
            intention["answer"] = given_answer.strip()
            intention["answered_at"] = datetime.now(timezone.utc).isoformat()
            save_examiner_state_section(db, submission, examiner_state=state)
            db.commit()
            return self.advance_until_question_or_done(
                db, submission, assignment, stamp_served_at=stamp_served_at
            )

        pending = state.get("pending_question")
        if pending is None:
            return state

        pkey = pending["proof_key"]
        proof = state["proofs"].get(pkey, {})
        expected = str(proof.get("result") or "")
        is_free_text = bool(pending.get("free_text", False))

        answered_at = datetime.now(timezone.utc)
        time_limit = int(pending.get("time_limit_seconds") or QUESTION_TIME_LIMIT_SECONDS)
        elapsed_seconds: int | None = None
        is_late = False
        raw_served_at = pending.get("served_at")
        if isinstance(raw_served_at, str) and raw_served_at.strip():
            try:
                served_dt = datetime.fromisoformat(raw_served_at)
                if served_dt.tzinfo is None:
                    served_dt = served_dt.replace(tzinfo=timezone.utc)
                elapsed_seconds = max(0, int((answered_at - served_dt).total_seconds()))
                is_late = elapsed_seconds > time_limit
            except ValueError:
                elapsed_seconds = None
                is_late = False

        if is_free_text:
            # Reponse libre transmise a l'enseignant SANS notation automatique (page 9)
            is_correct = None
        else:
            probe_like = {
                "ok": bool(proof.get("ok", True)),
                "value": expected if proof.get("ok", True) else None,
                "exception": None if proof.get("ok", True) else expected,
            }
            is_correct = values_match(
                probe_like,
                given_answer.strip(),
                is_exception=(not bool(proof.get("ok", True))),
            ) or given_answer.strip() == expected.strip()

        entry = {
            "id": pending["id"],
            "proof_key": pkey,
            "file": pending["file"],
            "function": pending["function"],
            "lineno": pending["lineno"],
            "question": pending["question"],
            "evidence": proof.get("evidence"),
            "expected": expected,
            "given": given_answer.strip(),
            "free_text": is_free_text,
            "free_text_note": free_text_note.strip(),
            "is_correct": is_correct,
            "reason": pending.get("reason", ""),
            "served_at": raw_served_at,
            "answered_at": answered_at.isoformat(),
            "time_limit_seconds": time_limit,
            "elapsed_seconds": elapsed_seconds,
            "is_late": is_late,
        }
        state["history"].append(entry)
        state["pending_question"] = None

        # Met a jour la derniere entree `interroger` dans le journal pour que le LLM lise la reponse !
        for j_item in reversed(state["journal"]):
            if (
                isinstance(j_item.get("choix"), dict)
                and j_item["choix"].get("outil") == "interroger"
                and isinstance(j_item.get("resultat"), dict)
                and j_item["resultat"].get("en_attente_reponse") == pending["id"]
            ):
                j_item["resultat"] = {
                    "reponse": given_answer.strip(),
                    "juste": is_correct,
                    "free_text": is_free_text,
                }
                break

        save_examiner_state_section(db, submission, examiner_state=state)
        db.commit()

        # Fait decider la suite par l'agent (cas plus simple, nouveau cas ou conclusion)
        return self.advance_until_question_or_done(
            db, submission, assignment, stamp_served_at=stamp_served_at
        )

    def _finalize_interview(
        self, db: Session, submission: Submission, state: dict, duration_ms: int
    ) -> None:
        """Persiste la conclusion et synchronise les questions/reponses verifiees pour le scoring 40/30/30."""
        with lock_submission_state(submission.id):
            save_examiner_state_section(db, submission, examiner_state=state)

        # Synchronise les questions notees (non-libres) avec la table Question/Answer
        # uniquement si l'etudiant n'avait pas deja repondu via le QCM classique de secours
        scored_items = [h for h in state["history"] if not h.get("free_text")]
        if scored_items and not any(q.answer is not None for q in submission.questions):
            for existing_q in list(submission.questions):
                db.delete(existing_q)
            db.flush()

            for item in scored_items:
                q = Question(
                    id=str(uuid.uuid4()),
                    submission_id=submission.id,
                    type="adaptive_examiner",
                    target_file=item["file"],
                    target_function=item["function"],
                    target_lineno=int(item.get("lineno") or 1),
                    prompt_text=item["question"],
                    choices_json=json.dumps([item["expected"], item["given"]], ensure_ascii=False),
                    correct_answer=item["expected"],
                    execution_evidence=item.get("evidence"),
                    computed_by="execution",
                )
                db.add(q)
                db.flush()
                db.add(
                    Answer(
                        id=str(uuid.uuid4()),
                        question_id=q.id,
                        given_answer=item["given"],
                        is_correct=bool(item.get("is_correct")),
                    )
                )

        record_agent_trace(
            submission,
            AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="adaptive_interview",
                status="ok",
                duration_ms=duration_ms,
                summary=(
                    f"Entretien adaptatif conclu en {state['step_count']} étape(s) "
                    f"({len(state['history'])} question(s), {len(state['proofs'])} preuve(s) exécutée(s)). "
                    f"Bilan : {state['bilan']}"
                ),
                uses_llm=bool(getattr(self.llm, "is_remote_llm", False)),
            ),
        )
        db.commit()
