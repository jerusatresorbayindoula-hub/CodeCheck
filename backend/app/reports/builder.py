import json
import re
import uuid
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.config import CHALLENGE_TIME_LIMIT_SECONDS
from app.db.models import Report, Submission
from app.llm.base import LLMClient
from app.scoring.engine import compute_scores

# Filtre defensif supplementaire uniquement : la vraie separation repose sur le fait
# que submission.tests_raw_json ne contient que les resultats des tests publics.
_HIDDEN_TEST_MARKERS = ("tests_caches", "test_defi", "hidden")
_FAILED_OUTCOMES = frozenset({"failed", "error"})
_TEST_PHASES = ("call", "setup", "teardown")
_MAX_ERROR_LENGTH = 300
_DEFAULT_ERROR_MESSAGE = "Échec du test public."

_PATH_SEG_WITH_SPACES = (
    r"""[^\s\\/<>:"'|?*,;=!()\[\]]+"""
    r"""(?: (?!\\|/|[A-Za-z]:[\\/])[^\s\\/<>:"'|?*,;=!()\[\]]+)*"""
)
_QUOTED_ABS_PATH_RE = re.compile(
    r"""(['"])((?:[A-Za-z]:[\\/]|\\\\|/(?:[^/'"\r\n]+/)+)[^'"\r\n]+)\1"""
)
_WINDOWS_ABS_PATH_RE = re.compile(
    rf"""(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?:{_PATH_SEG_WITH_SPACES}[\\/])*[^\s'"`,:;)\]]+"""
)
_UNC_PATH_RE = re.compile(
    rf"""\\\\[A-Za-z0-9._-]+\\(?:{_PATH_SEG_WITH_SPACES}[\\/])*[^\s'"`,:;)\]]+"""
)
_POSIX_ABS_PATH_RE = re.compile(
    rf"""(?<![A-Za-z0-9:/._-])/(?:{_PATH_SEG_WITH_SPACES}/)+[^\s'"`,:;)\]]+"""
)
_TRACEBACK_LINE_RE = re.compile(
    r"""^\s*(?:Traceback \(most recent call last\):|File ["'].+["'], line \d+)"""
)
_CARET_LINE_RE = re.compile(r"""^\s*[~^]+\s*$""")


def _safe_filename(raw_path: object) -> str:
    if not isinstance(raw_path, str):
        return ""
    cleaned = raw_path.strip()
    if not cleaned:
        return ""
    name = cleaned.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if len(name) >= 2 and name[1] == ":" and name[0].isalpha():
        name = name[2:].strip()
    return name


def _replace_quoted_path(match: re.Match[str]) -> str:
    quote = match.group(1)
    filename = _safe_filename(match.group(2)) or "<chemin>"
    return f"{quote}{filename}{quote}"


def _replace_abs_path(match: re.Match[str]) -> str:
    return _safe_filename(match.group(0)) or "<chemin>"


def _sanitize_error_message(raw_message: object) -> str:
    if not isinstance(raw_message, str):
        return _DEFAULT_ERROR_MESSAGE

    lines = [line.strip() for line in raw_message.splitlines() if line.strip()]
    if not lines:
        return _DEFAULT_ERROR_MESSAGE

    if any(_TRACEBACK_LINE_RE.match(line) for line in lines):
        meaningful: list[str] = []
        skip_source_line = False
        for line in lines:
            if _TRACEBACK_LINE_RE.match(line):
                skip_source_line = line.lstrip().startswith("File ")
                continue
            if _CARET_LINE_RE.match(line):
                continue
            if skip_source_line:
                skip_source_line = False
                continue
            meaningful.append(line)
        candidate = meaningful[-1] if meaningful else ""
    else:
        candidate = lines[0]

    if not candidate or _TRACEBACK_LINE_RE.match(candidate):
        return _DEFAULT_ERROR_MESSAGE

    cleaned = _QUOTED_ABS_PATH_RE.sub(_replace_quoted_path, candidate)
    cleaned = _WINDOWS_ABS_PATH_RE.sub(_replace_abs_path, cleaned)
    cleaned = _UNC_PATH_RE.sub(_replace_abs_path, cleaned)
    cleaned = _POSIX_ABS_PATH_RE.sub(_replace_abs_path, cleaned)

    cleaned = cleaned.strip()
    if not cleaned:
        return _DEFAULT_ERROR_MESSAGE
    return cleaned[:_MAX_ERROR_LENGTH]


def _is_hidden_test(nodeid: str, raw_path: str) -> bool:
    combined = f"{nodeid} {raw_path}".lower()
    return any(marker in combined for marker in _HIDDEN_TEST_MARKERS)


def _is_failed_item(test_item: dict) -> bool:
    outcome = test_item.get("outcome")
    if isinstance(outcome, str) and outcome in _FAILED_OUTCOMES:
        return True
    for phase_name in _TEST_PHASES:
        phase = test_item.get(phase_name)
        if isinstance(phase, dict):
            phase_outcome = phase.get("outcome")
            if isinstance(phase_outcome, str) and phase_outcome in _FAILED_OUTCOMES:
                return True
    return False


def _extract_crash(test_item: dict) -> dict:
    for phase_name in _TEST_PHASES:
        phase = test_item.get(phase_name)
        if not isinstance(phase, dict):
            continue
        phase_outcome = phase.get("outcome")
        if isinstance(phase_outcome, str) and phase_outcome in _FAILED_OUTCOMES:
            crash = phase.get("crash")
            return crash if isinstance(crash, dict) else {}

    outcome = test_item.get("outcome")
    if not (isinstance(outcome, str) and outcome in _FAILED_OUTCOMES):
        return {}

    for phase_name in _TEST_PHASES:
        phase = test_item.get(phase_name)
        if isinstance(phase, dict) and isinstance(phase.get("crash"), dict):
            return phase["crash"]
    return {}


def extract_test_errors(tests_raw_json: str | None) -> list[dict]:
    """Extrait les erreurs concises des tests publics echoues (format DockerRunner OU pytest-json-report)."""
    if not isinstance(tests_raw_json, str) or not tests_raw_json.strip():
        return []

    try:
        data = json.loads(tests_raw_json)
    except (json.JSONDecodeError, TypeError):
        return []

    if not isinstance(data, dict):
        return []

    # Format pre-extrait produit par DockerSandboxRunner.run_public_tests()
    pre_extracted = data.get("test_errors")
    if isinstance(pre_extracted, list) and pre_extracted:
        sanitized: list[dict] = []
        for item in pre_extracted:
            if not isinstance(item, dict):
                continue
            test_name = str(item.get("test") or "test_inconnu").strip()
            raw_file = str(item.get("file") or "")
            if _is_hidden_test(test_name, raw_file):
                continue
            raw_line = item.get("line")
            line_no = (
                raw_line
                if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line > 0
                else None
            )
            sanitized.append(
                {
                    "test": test_name,
                    "file": _safe_filename(raw_file),
                    "line": line_no,
                    "error": _sanitize_error_message(item.get("error")),
                }
            )
        return sanitized

    tests = data.get("tests")
    if not isinstance(tests, list):
        return []

    errors: list[dict] = []
    for item in tests:
        if not isinstance(item, dict) or not _is_failed_item(item):
            continue

        raw_nodeid = item.get("nodeid")
        nodeid = raw_nodeid.strip() if isinstance(raw_nodeid, str) else ""

        crash = _extract_crash(item)
        raw_path = crash.get("path")
        path_str = raw_path if isinstance(raw_path, str) else ""

        if _is_hidden_test(nodeid, path_str):
            continue

        test_name = nodeid.rsplit("::", 1)[-1].strip() or "test_inconnu"
        nodeid_file = nodeid.split("::", 1)[0] if nodeid else ""
        file_name = _safe_filename(path_str) or _safe_filename(nodeid_file)

        raw_line = crash.get("lineno")
        line_no = (
            raw_line
            if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line > 0
            else None
        )

        error_msg = _sanitize_error_message(crash.get("message"))

        errors.append(
            {
                "test": test_name,
                "file": file_name,
                "line": line_no,
                "error": error_msg,
            }
        )

    return errors


def _safe_nonnegative_int(value: object, default: int = 0) -> int:
    """Convertit un compteur en entier positif ou renvoie une valeur s?re."""
    if isinstance(value, bool):
        return default
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(0, result)


def extract_requirements_coverage(tests_raw_json: str | None) -> tuple[list[dict], dict | None]:
    """Extrait de maniere defensive la couverture 3 etats depuis tests_raw_json.

    Compatible avec les anciennes soumissions (renvoie ([], None) si absent) et
    assainit tous les messages d'erreur afin de ne jamais fuiter de chemin hote.
    """
    if not isinstance(tests_raw_json, str) or not tests_raw_json.strip():
        return [], None

    try:
        data = json.loads(tests_raw_json)
    except (json.JSONDecodeError, TypeError):
        return [], None

    if not isinstance(data, dict):
        return [], None

    raw_items = data.get("requirements_coverage")
    if not isinstance(raw_items, list):
        return [], None

    cleaned_items: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        cleaned_tests: list[dict] = []
        raw_tests = item.get("tests")
        if isinstance(raw_tests, list):
            for t in raw_tests:
                if not isinstance(t, dict):
                    continue
                t_name = str(t.get("test") or "").strip()
                if _is_hidden_test(t_name, ""):
                    continue
                t_entry: dict = {
                    "test": t_name,
                    "outcome": str(t.get("outcome") or "unknown").strip().lower(),
                }
                if isinstance(t.get("error"), str) and t["error"].strip():
                    t_entry["error"] = _sanitize_error_message(t["error"])
                cleaned_tests.append(t_entry)

        raw_counts = item.get("counts") if isinstance(item.get("counts"), dict) else {}
        cleaned_items.append(
            {
                "id": str(item.get("id")),
                "title": str(item.get("title") or item.get("id")),
                "verifiable": bool(item.get("verifiable", True)),
                "status": str(item.get("status") or "unverified"),
                "label": str(item.get("label") or "Non vérifiée"),
                "reason": str(item.get("reason") or ""),
                "tests": cleaned_tests,
                "missing_tests": [
                    str(m) for m in (item.get("missing_tests") or []) if isinstance(m, str)
                ],
                "counts": {
                    "total": _safe_nonnegative_int(raw_counts.get("total", len(cleaned_tests)), len(cleaned_tests)),
                    "passed": _safe_nonnegative_int(raw_counts.get("passed", 0)),
                    "failed": _safe_nonnegative_int(raw_counts.get("failed", 0)),
                    "skipped": _safe_nonnegative_int(raw_counts.get("skipped", 0)),
                    "unknown": _safe_nonnegative_int(raw_counts.get("unknown", 0)),
                },
            }
        )

    raw_summary = data.get("coverage_summary")
    summary: dict | None = None
    if isinstance(raw_summary, dict):
        summary = {
            "total": _safe_nonnegative_int(raw_summary.get("total", len(cleaned_items)), len(cleaned_items)),
            "verified": _safe_nonnegative_int(raw_summary.get("verified", 0)),
            "failed": _safe_nonnegative_int(raw_summary.get("failed", 0)),
            "unverified": _safe_nonnegative_int(raw_summary.get("unverified", 0)),
        }
    elif cleaned_items:
        summary = {
            "total": len(cleaned_items),
            "verified": sum(1 for i in cleaned_items if i["status"] == "verified"),
            "failed": sum(1 for i in cleaned_items if i["status"] == "failed"),
            "unverified": sum(1 for i in cleaned_items if i["status"] == "unverified"),
        }

    return cleaned_items, summary


def is_evaluation_complete(submission: Submission) -> bool:
    """Retourne True uniquement lorsque la soumission a echoue OU que QCM/Examinateur et defi sont termines."""
    if submission.status == "failed":
        return True
    examiner_done = False
    if submission.examiner_state_json:
        try:
            ex_state = json.loads(submission.examiner_state_json)
            examiner_done = isinstance(ex_state, dict) and ex_state.get("status") == "concluded"
        except json.JSONDecodeError:
            examiner_done = False
    questions_done = (
        examiner_done
        or len(submission.questions) == 0
        or all(q.answer is not None for q in submission.questions)
    )
    challenge_expired = False
    if submission.challenge_started_at is not None:
        started_utc = (
            submission.challenge_started_at.replace(tzinfo=timezone.utc)
            if submission.challenge_started_at.tzinfo is None
            else submission.challenge_started_at
        )
        elapsed = (datetime.now(timezone.utc) - started_utc).total_seconds()
        challenge_expired = elapsed >= CHALLENGE_TIME_LIMIT_SECONDS

    challenge_done = (
        submission.challenge_submitted_code is not None
        or submission.challenge_total > 0
        or challenge_expired
    )
    return questions_done and challenge_done


# Cree ou met a jour le rapport final d'une soumission dans la base
def build_or_refresh_report(db: Session, submission: Submission, llm: LLMClient) -> Report:
    correct_count = sum(1 for q in submission.questions if q.answer and q.answer.is_correct)
    complete = is_evaluation_complete(submission)

    # Calcul deterministe de la note finale (40/30/30) et des flags objectifs
    calc = compute_scores(
        tests_passed=submission.tests_passed,
        tests_total=submission.tests_total,
        questions_correct=correct_count,
        questions_total=len(submission.questions),
        challenge_passed=submission.challenge_passed,
        challenge_total=submission.challenge_total,
    )

    test_errors = extract_test_errors(submission.tests_raw_json)
    suggestions = [
        "Gérer explicitement les listes vides (ex. lever ValueError au lieu de ZeroDivisionError).",
        "Ajouter des docstrings courtes sur chaque fonction pour clarifier le comportement attendu.",
    ]

    # Un rapport consulte avant la fin des questions et du defi ne doit JAMAIS accuser a tort
    if not complete:
        effective_flags = ["evaluation_in_progress"]
        explanation = (
            "Évaluation en cours : les questions ciblées et/ou le défi pratique "
            "n'ont pas encore été terminés. Aucune conclusion pédagogique n'est "
            "tirée tant que le parcours n'est pas complet."
        )
    else:
        effective_flags = list(calc["flags"])
        # Correlation anti-triche a posteriori avec les audits autonomes (signal neutre uniquement)
        try:
            from app.agents.audit_correlation_agent import AuditCorrelationAgent
            from app.db.models import Assignment

            assignment_obj = db.get(Assignment, submission.assignment_id)
            corr_matches = AuditCorrelationAgent().check_submission_correlation(
                db,
                submission,
                assignment_instructions=(assignment_obj.instructions or "") if assignment_obj else "",
                allow_self_audit=bool(getattr(assignment_obj, "allow_self_audit", False)) if assignment_obj else False,
            )
            if corr_matches and "audit_correlation_signal" not in effective_flags:
                effective_flags.append("audit_correlation_signal")
        except Exception:
            corr_matches = []

        report_existing = submission.report
        prev_flags = json.loads(report_existing.flags_json or "[]") if report_existing else []
        scores_unchanged = (
            report_existing is not None
            and "evaluation_in_progress" not in prev_flags
            and set(prev_flags) == set(effective_flags)
            and report_existing.score_tests == calc["scores"]["tests"]
            and report_existing.score_questions == calc["scores"]["questions"]
            and report_existing.score_challenge == calc["scores"]["challenge"]
            and bool((report_existing.explanation_text or "").strip())
        )
        if scores_unchanged:
            explanation = report_existing.explanation_text
        else:
            explanation = llm.generate_explanation(
                {
                    "scores": calc["scores"],
                    "flags": effective_flags,
                    "test_errors": test_errors,
                }
            )
            if corr_matches:
                explanation = f"{explanation}\n\n{corr_matches[0]['signal_fr']}"

    report = submission.report
    if report is None:
        report = Report(
            id=str(uuid.uuid4()),
            submission_id=submission.id,
            score_tests=calc["scores"]["tests"],
            score_questions=calc["scores"]["questions"],
            score_challenge=calc["scores"]["challenge"],
            score_total=calc["scores"]["total"],
            flags_json=json.dumps(effective_flags, ensure_ascii=False),
            explanation_text=explanation,
            refactor_suggestions_json=json.dumps(suggestions, ensure_ascii=False),
        )
        db.add(report)
    else:
        report.score_tests = calc["scores"]["tests"]
        report.score_questions = calc["scores"]["questions"]
        report.score_challenge = calc["scores"]["challenge"]
        report.score_total = calc["scores"]["total"]
        report.flags_json = json.dumps(effective_flags, ensure_ascii=False)
        report.explanation_text = explanation
        report.refactor_suggestions_json = json.dumps(suggestions, ensure_ascii=False)

    db.commit()
    db.refresh(report)
    return report
