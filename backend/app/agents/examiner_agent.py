"""Agent Examinateur adaptatif (Etape 5 — vrai agent qui choisit et adapte la suite).

Principe (dossier d'audit pages 6, 9 et 14) :
- 3 outils stricts : `executer`, `interroger`, `conclure`.
- Le LLM choisit le cas, lit la reponse de l'etudiant et adapte la question suivante.
- La verite terrain vient TOUJOURS de l'execution du code (Docker `run_probe`).
- Refuse toute question sans preuve d'execution prealable, et toute fonction absente de l'AST.
- Limite stricte : max 8 etapes, minimum 3 questions avant de pouvoir conclure.
- Etat complet persiste en base (`submission.examiner_state_json`) car l'etudiant repond dans le navigateur.
- Les reponses libres sont transmises a l'enseignant sans notation automatique.
"""

import ast
import hashlib
import json
import os
import random
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import AgentStepTrace, record_agent_trace
from app.agents.question_agent import analyze_repo_python_files
from app.db.models import Answer, Assignment, ExaminationEvent, Question, Submission
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.llm.fallback import FallbackLLMClient
from app.sandbox.case_evaluator import (
    classify_probe_error,
    is_usable_student_probe,
    values_match,
)
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

ALLOWED_TOOLS = {"executer", "interroger", "conclure"}
MAX_STEPS = 8
MIN_QUESTIONS = 3


def _extract_snippet(source: str, func_name: str, fallback_line: int = 1) -> tuple[str, int]:
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
                start = max(1, node.lineno)
                end = min(len(lines), node.end_lineno or node.lineno)
                return "\n".join(lines[start - 1 : end]), start
    except SyntaxError:
        pass
    start = max(1, fallback_line - 2)
    end = min(len(lines), fallback_line + 10)
    return "\n".join(lines[start - 1 : end]), start


def record_exam_event(
    db: Session,
    submission_id: str,
    event_type: str,
    *,
    source: str = "examiner",
    error_kind: str | None = None,
    payload: dict | None = None,
) -> ExaminationEvent:
    """Enregistre un evenement durable (append-only) dans le journal des preuves."""
    ev = ExaminationEvent(
        id=str(uuid.uuid4()),
        submission_id=submission_id,
        event_type=str(event_type)[:40],
        source=str(source)[:30],
        error_kind=str(error_kind)[:20] if error_kind else None,
        payload_json=json.dumps(payload or {}, ensure_ascii=False),
    )
    db.add(ev)
    return ev


def list_exam_events(db: Session, submission_id: str, limit: int = 100) -> list[dict]:
    """Retourne les evenements du journal des preuves dans l'ordre chronologique."""
    rows = db.scalars(
        select(ExaminationEvent)
        .where(ExaminationEvent.submission_id == submission_id)
        .order_by(ExaminationEvent.created_at.asc())
        .limit(max(1, min(limit, 500)))
    ).all()
    out: list[dict] = []
    for r in rows:
        try:
            payload = json.loads(r.payload_json or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except json.JSONDecodeError:
            payload = {}
        out.append(
            {
                "id": r.id,
                "event_type": r.event_type,
                "source": r.source,
                "error_kind": r.error_kind,
                "payload": payload,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return out


def recover_examiner_state_from_journal(db: Session, submission: Submission) -> dict:
    """Reconstruit un etat d'examen minimal depuis `examination_events` si le JSON est corrompu/absent.
    N'invente JAMAIS aucune preuve qui n'a pas ete effectivement enregistree.
    """
    state = _default_state()
    events = list_exam_events(db, submission.id, limit=500)
    if not events:
        return state

    state["recovered_from_journal"] = True
    pending: dict | None = None
    for ev in events:
        etype = ev["event_type"]
        payload = ev["payload"]
        if ev["source"] != "examiner":
            continue
        if etype == "proof_executed" and isinstance(payload.get("proof_key"), str) and isinstance(payload.get("proof"), dict):
            state["proofs"][payload["proof_key"]] = payload["proof"]
        elif etype == "question_asked" and isinstance(payload.get("question"), dict):
            pending = payload["question"]
        elif etype == "answer_submitted" and isinstance(payload.get("entry"), dict):
            state["history"].append(payload["entry"])
            pending = None
        elif etype == "interview_concluded":
            state["status"] = "concluded"
            state["bilan"] = str(payload.get("bilan") or state["bilan"])
            if payload.get("technical_failure"):
                state["technical_failure"] = True
            pending = None

    if state["status"] != "concluded":
        state["pending_question"] = pending
    return state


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
            return parsed
    except json.JSONDecodeError:
        pass
    return _default_state()


def save_examiner_state(submission: Submission, state: dict) -> None:
    submission.examiner_state_json = json.dumps(state, ensure_ascii=False)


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
    ) -> dict:
        """Fait avancer la boucle d'agent jusqu'a produire une question a poser ou conclure."""
        state = load_examiner_state(submission)
        # Reprise sure depuis le journal persistant si examiner_state_json est absent/corrompu
        if not submission.examiner_state_json or (
            not state.get("proofs") and not state.get("history") and state.get("pending_question") is None
        ):
            recovered = recover_examiner_state_from_journal(db, submission)
            if recovered.get("proofs") or recovered.get("history") or recovered.get("pending_question"):
                state = recovered
                save_examiner_state(submission, state)
                record_exam_event(
                    db,
                    submission.id,
                    "session_resumed",
                    source="examiner",
                    payload={
                        "proofs_recovered": len(state["proofs"]),
                        "history_recovered": len(state["history"]),
                        "has_pending_question": state.get("pending_question") is not None,
                    },
                )
                db.commit()
        if state["status"] == "concluded" or state.get("pending_question") is not None:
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
            save_examiner_state(submission, state)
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
                probe_err_kind = classify_probe_error(probe)
                result_val = str(probe["value"]) if probe.get("ok") else str(probe.get("exception") or "Error")
                # Ne transforme JAMAIS une erreur d'infrastructure ou un timeout sandbox en "bonne reponse" !
                if not is_usable_student_probe(probe):
                    consecutive_errors += 1
                    record_exam_event(
                        db,
                        submission.id,
                        "technical_error",
                        source="examiner",
                        error_kind=probe_err_kind,
                        payload={
                            "step": state["step_count"],
                            "function": fn_name,
                            "file": fn_file,
                            "exception": result_val,
                        },
                    )
                    state["journal"].append(
                        {
                            "step": state["step_count"],
                            "choix": choix,
                            "resultat": (
                                f"erreur technique sandbox ({probe_err_kind}:{result_val}), "
                                "choisissez un autre cas"
                            ),
                        }
                    )
                    continue
                pkey = f"p{len(state['proofs']) + 1}"
                state["proofs"][pkey] = {
                    "function": fn_name,
                    "file": fn_file,
                    "args": args,
                    "ok": bool(probe.get("ok")),
                    "error_kind": probe_err_kind,
                    "result": result_val,
                    "evidence": probe.get("evidence") or f"{fn_name}({args}) -> {result_val}",
                    "lineno": fn_map[fn_name].get("lineno", 1),
                }
                record_exam_event(
                    db,
                    submission.id,
                    "proof_executed",
                    source="examiner",
                    error_kind=probe_err_kind,
                    payload={"proof_key": pkey, "proof": state["proofs"][pkey]},
                )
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
                }
                state["journal"].append(
                    {
                        "step": state["step_count"],
                        "choix": choix,
                        "resultat": {"en_attente_reponse": q_id, "preuve": pkey},
                    }
                )
                record_exam_event(
                    db,
                    submission.id,
                    "question_asked",
                    source="examiner",
                    payload={"question": state["pending_question"]},
                )
                save_examiner_state(submission, state)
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

        # Plafond max_steps atteint : distinguer un arret technique d'une conclusion normale
        state["status"] = "concluded"
        state["pending_question"] = None
        if len(state["history"]) == 0 and len(state["proofs"]) == 0:
            state["technical_failure"] = True
            state["bilan"] = (
                "Entretien interrompu : erreur technique répétée lors de l'exécution dans la sandbox."
            )
        elif not state["bilan"]:
            state["bilan"] = "Entretien terminé (limite d'étapes atteinte) : points à revoir à l'oral."
        self._finalize_interview(
            db,
            submission,
            state,
            int((time.perf_counter() - t0) * 1000),
            trace_status="error" if state.get("technical_failure") else "ok",
        )
        return state

    def submit_answer(
        self,
        db: Session,
        submission: Submission,
        assignment: Assignment,
        given_answer: str,
        free_text_note: str = "",
    ) -> dict:
        """Enregistre la reponse de l'etudiant a la question en cours et relance l'agent pour la suite."""
        state = load_examiner_state(submission)
        pending = state.get("pending_question")
        if state["status"] == "concluded" or pending is None:
            return state

        pkey = pending["proof_key"]
        proof = state["proofs"].get(pkey, {})
        expected = str(proof.get("result") or "")
        is_free_text = bool(pending.get("free_text", False))

        if is_free_text:
            # Reponse libre transmise a l'enseignant SANS notation automatique (page 9)
            is_correct = None
        else:
            proof_ok = bool(proof.get("ok", True))
            probe_like = {
                "ok": proof_ok,
                "value": expected if proof_ok else None,
                "exception": None if proof_ok else expected,
            }
            if not proof_ok and proof.get("error_kind") is not None:
                probe_like["error_kind"] = proof["error_kind"]
            # Respecte strictement le fail-closed de values_match (aucun contournement par egalite brute)
            is_correct = values_match(
                probe_like,
                given_answer.strip(),
                is_exception=(not proof_ok),
            )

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
        }
        state["history"].append(entry)
        state["pending_question"] = None
        record_exam_event(
            db,
            submission.id,
            "answer_submitted",
            source="examiner",
            error_kind=None if is_free_text else proof.get("error_kind"),
            payload={"entry": entry},
        )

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

        save_examiner_state(submission, state)
        db.commit()

        # Fait decider la suite par l'agent (cas plus simple, nouveau cas ou conclusion)
        return self.advance_until_question_or_done(db, submission, assignment)

    def _finalize_interview(
        self,
        db: Session,
        submission: Submission,
        state: dict,
        duration_ms: int,
        trace_status: str = "ok",
    ) -> None:
        """Persiste la conclusion et synchronise les questions/reponses verifiees pour le scoring 40/30/30."""
        save_examiner_state(submission, state)

        # Synchronise les questions notees (non-libres) avec la table Question/Answer
        # uniquement si l'etudiant n'avait pas deja repondu via le QCM classique de secours
        scored_items = [h for h in state["history"] if not h.get("free_text")]
        if state["history"] and not any(q.answer is not None for q in submission.questions):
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

        record_exam_event(
            db,
            submission.id,
            "interview_concluded",
            source="examiner",
            error_kind="infra" if state.get("technical_failure") else None,
            payload={
                "bilan": state.get("bilan", ""),
                "technical_failure": bool(state.get("technical_failure")),
                "questions_answered": len(state["history"]),
                "proofs_count": len(state["proofs"]),
            },
        )
        record_agent_trace(
            submission,
            AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="adaptive_interview",
                status=trace_status,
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
