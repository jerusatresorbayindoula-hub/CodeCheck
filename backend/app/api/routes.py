import ast
import csv
import io
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.base import record_agent_trace
from app.agents.challenge_agent import ChallengeEvaluatorAgent
from app.agents.diagnostic_agent import DiagnosticScoringAgent
from app.agents.examiner_agent import (
    ExaminerAgent,
    list_exam_events,
    load_examiner_state,
    record_exam_event,
)
from app.api.schemas import (
    AgentTraceItem,
    AnswersSubmit,
    AnswersSubmittedResponse,
    AssignmentCreate,
    AssignmentOut,
    ChallengeResponse,
    ChallengeResult,
    ChallengeSubmit,
    ClassAnalyticsResponse,
    CodeFileItem,
    CoverageSummaryOut,
    ExaminerAnswerSubmit,
    ExaminerHistoryItem,
    ExaminerPendingQuestion,
    ExaminerStateResponse,
    OralSheetOut,
    QuestionDetailReport,
    QuestionPublic,
    QuestionTarget,
    ReportResponse,
    ReportScores,
    RequirementCoverageItemOut,
    SubmissionCreate,
    SubmissionCreated,
    SubmissionFilesResponse,
    SubmissionListItem,
    SubmissionStateResponse,
    TeacherValidationRequest,
    TestCaseSpec,
    TutorChatRequest,
    TutorChatResponse,
    TutorStatusResponse,
)
from app.auth.security import get_optional_user, require_teacher, require_user
from app.config import (
    ASSIGNMENTS_DIR,
    CHALLENGE_TIME_LIMIT_SECONDS,
    MAX_CHALLENGE_ATTEMPTS,
    SANDBOX_DOCKER_IMAGE,
)
from app.db.database import get_db
from app.db.models import Answer, Assignment, ClassRoom, Question, Report, Submission, User
from app.orchestrator import get_language_adapter, get_llm_client, process_submission_pipeline
from app.reports.builder import (
    extract_requirements_coverage,
    extract_test_errors,
    is_evaluation_complete,
)
from app.reports.oral_sheet import build_class_analytics, build_oral_sheet
from app.sandbox.docker_runner import normalize_safe_relpath
from app.sandbox.image_builder import (
    DependencyValidationError,
    build_assignment_image,
    make_tp_image_tag,
    validate_dependencies,
)

router = APIRouter(prefix="/api", tags=["CodeCheck"])
logger = logging.getLogger("codecheck.routes")


def _slugify_tp_id(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    base = slug[:30] if slug else "tp"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def _parse_json_list(raw: str | None) -> list:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _serialize_assignment(a: Assignment, *, include_build_log: bool = False) -> AssignmentOut:
    deps = [str(d) for d in _parse_json_list(a.dependencies_json) if isinstance(d, str)]
    raw_pub_cases = _parse_json_list(getattr(a, "public_test_cases_json", None))
    pub_cases: list[TestCaseSpec] = []
    for item in raw_pub_cases:
        if not isinstance(item, dict):
            continue
        try:
            pub_cases.append(TestCaseSpec.model_validate(item))
        except Exception:
            # B15 : ignore un cas malforme plutot que de faire crasher GET /api/assignments en 500
            continue
    hid_cases = _parse_json_list(getattr(a, "hidden_test_cases_json", None))

    return AssignmentOut(
        id=a.id,
        class_code=a.class_code,
        teacher_name=a.teacher_name,
        title=a.title,
        language=a.language,
        challenge_target_file=a.challenge_target_file,
        description=a.description,
        instructions=a.instructions,
        challenge_prompt=a.challenge_prompt,
        public_test_cases=pub_cases,
        hidden_test_cases_count=len(hid_cases),
        dependencies=deps,
        docker_image=a.docker_image or SANDBOX_DOCKER_IMAGE,
        image_status=a.image_status or "ready",
        # B40 : masque les logs Docker bruts aux non-proprietaires
        image_build_log=a.image_build_log if include_build_log else None,
        allow_self_audit=bool(getattr(a, "allow_self_audit", False)),
    )


def _require_submission_access(
    sub: Submission,
    current_user: User,
    db: Session,
) -> tuple[Assignment | None, bool]:
    """Verifie l'autorisation d'acces a une soumission (anti-IDOR strict, fail-closed B17).
    Autorise uniquement :
    - l'etudiant proprietaire (`sub.student_id == current_user.id`)
    - ou l'enseignant proprietaire du TP (`assignment.teacher_id == current_user.id`).
    """
    assignment = db.get(Assignment, sub.assignment_id)
    if current_user.role == "teacher":
        is_owner = bool(assignment and assignment.teacher_id and assignment.teacher_id == current_user.id)
        if not is_owner:
            raise HTTPException(
                status_code=403,
                detail="Cette soumission n'appartient pas Ã  vos classes.",
            )
        return assignment, True

    if current_user.role == "student":
        if not sub.student_id or sub.student_id != current_user.id:
            raise HTTPException(
                status_code=403,
                detail="Vous ne pouvez accÃ©der qu'Ã  vos propres soumissions.",
            )
        return assignment, False

    raise HTTPException(status_code=403, detail="RÃ´le non autorisÃ©.")


def _parse_agent_trace(raw_json: str | None) -> list[AgentTraceItem]:
    if not raw_json:
        return []
    try:
        items = json.loads(raw_json)
        if not isinstance(items, list):
            return []
        return [AgentTraceItem(**entry) for entry in items if isinstance(entry, dict)]
    except (json.JSONDecodeError, TypeError, ValueError):
        return []


# Liste des TP disponibles (filtree par enseignant si demande via mine_only=true)
@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(
    class_code: str | None = Query(default=None),
    mine_only: bool = Query(default=False),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    stmt = select(Assignment)
    if class_code:
        stmt = stmt.where(Assignment.class_code == class_code)
    if mine_only and current_user and current_user.role == "teacher":
        stmt = stmt.where(Assignment.teacher_id == current_user.id)

    rows = db.scalars(stmt).all()
    return [
        _serialize_assignment(
            a,
            include_build_log=bool(
                current_user and current_user.role == "teacher" and a.teacher_id == current_user.id
            ),
        )
        for a in rows
    ]


# Detail d'un TP (utile pour suivre le build de son image Docker dynamique)
@router.get("/assignments/{assignment_id}", response_model=AssignmentOut)
def get_assignment(
    assignment_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    assignment = db.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {assignment_id}")
    is_owner_teacher = bool(
        current_user and current_user.role == "teacher" and assignment.teacher_id == current_user.id
    )
    return _serialize_assignment(assignment, include_build_log=is_owner_teacher)


# Creation d'un nouveau TP reservee a l'enseignant connecte (avec build Docker dynamique optionnel)
@router.post("/assignments", response_model=AssignmentOut, status_code=201)
def create_assignment(
    payload: AssignmentCreate,
    background_tasks: BackgroundTasks,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    tp_id = (payload.id or _slugify_tp_id(payload.title)).strip()
    if payload.id is not None and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,49}$", tp_id):
        raise HTTPException(
            status_code=400,
            detail="Identifiant de TP invalide : utilisez uniquement lettres, chiffres, tirets ou points (2 à 50 caractères).",
        )
    if db.get(Assignment, tp_id):
        raise HTTPException(status_code=409, detail=f"Un TP avec l'identifiant `{tp_id}` existe dÃ©jÃ .")

    from app.languages.registry import (
        allowed_extensions_for_language,
        get_default_docker_image,
        get_language_spec,
        normalize_language,
    )

    try:
        norm_language = normalize_language(payload.language)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    lang_spec = get_language_spec(norm_language)
    try:
        validated_deps = validate_dependencies(payload.dependencies, language=norm_language)
    except DependencyValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw_target = (payload.challenge_target_file or "auto").strip() or "auto"
    if raw_target.lower() == "auto":
        safe_target_file = "auto"
    else:
        try:
            safe_target_file = normalize_safe_relpath(
                raw_target,
                require_py=False,
                allowed_extensions=allowed_extensions_for_language(norm_language),
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Chemin du fichier cible invalide (`{raw_target}`) pour {lang_spec.label}. "
                    f"Laissez vide (auto) ou saisissez ex. `{lang_spec.default_target_file}`."
                ),
            ) from exc

    if (norm_language != "python" or safe_target_file != "stats.py") and len(payload.public_test_cases) == 0:
        raise HTTPException(
            status_code=400,
            detail=(
                "Ajoutez au moins un cas de test public pour ce TP personnalisÃ© "
                "(sinon le serveur ne peut pas Ã©valuer vos propres fonctions)."
            ),
        )

    code_norm = payload.class_code.strip().upper()
    classroom = db.scalar(select(ClassRoom).where(ClassRoom.code == code_norm))
    if classroom is None:
        classroom = ClassRoom(
            id=str(uuid.uuid4()),
            code=code_norm,
            name=f"Classe {code_norm}",
            teacher_id=teacher.id,
        )
        db.add(classroom)
        db.flush()
    elif classroom.teacher_id != teacher.id:
        raise HTTPException(
            status_code=403,
            detail=f"La classe `{code_norm}` appartient Ã  un autre enseignant.",
        )

    has_custom_deps = len(validated_deps) > 0
    base_lang_image = get_default_docker_image(norm_language)
    docker_image = make_tp_image_tag(tp_id) if has_custom_deps else base_lang_image
    image_status = "building" if has_custom_deps else "ready"
    image_build_log = (
        f"Construction de l'image Docker en cours ({', '.join(validated_deps)})..."
        if has_custom_deps
        else f"Image sandbox {lang_spec.label} standard prête (`{base_lang_image}`)."
    )

    # Reutilise par defaut le dossier de tests Python tp1 pour que le nouveau TP soit testable immediatement
    default_tp_dir = ASSIGNMENTS_DIR / "tp1"
    assignment = Assignment(
        id=tp_id,
        class_id=classroom.id,
        teacher_id=teacher.id,
        class_code=classroom.code,
        teacher_name=teacher.full_name,
        title=payload.title.strip(),
        description=payload.description.strip(),
        instructions=payload.instructions.strip(),
        language=norm_language,
        public_tests_path=str((default_tp_dir / "tests_publics").resolve()),
        hidden_tests_path=str((default_tp_dir / "tests_caches").resolve()),
        challenge_prompt=(
            payload.challenge_prompt.strip()
            or payload.instructions.strip()
            or "Modifiez la fonction principale selon les consignes du TP."
        ),
        challenge_target_file=safe_target_file,
        public_test_cases_json=json.dumps(
            [c.model_dump() for c in payload.public_test_cases], ensure_ascii=False
        ),
        hidden_test_cases_json=json.dumps(
            [c.model_dump() for c in payload.hidden_test_cases], ensure_ascii=False
        ),
        dependencies_json=json.dumps(validated_deps, ensure_ascii=False),
        docker_image=docker_image,
        image_status=image_status,
        image_build_log=image_build_log,
        allow_self_audit=bool(payload.allow_self_audit),
    )
    db.add(assignment)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Un TP avec cet identifiant ou ce code classe existe déjà.",
        ) from exc
    db.refresh(assignment)

    if has_custom_deps:
        background_tasks.add_task(build_assignment_image, tp_id, validated_deps, language=norm_language)

    return _serialize_assignment(assignment, include_build_log=True)


# Relance manuelle du build Docker d'un TP si un build precedent a echoue (reserve au prof proprietaire)
@router.post("/assignments/{assignment_id}/rebuild-image", response_model=AssignmentOut)
def rebuild_assignment_image(
    assignment_id: str,
    background_tasks: BackgroundTasks,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    assignment = db.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {assignment_id}")
    if not assignment.teacher_id or assignment.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Vous ne pouvez reconstruire que vos propres TP.")
    if assignment.image_status == "building":
        raise HTTPException(
            status_code=409,
            detail="Une construction d'image Docker est déjà en cours pour ce TP.",
        )

    from app.languages.registry import get_default_docker_image

    deps = _parse_json_list(assignment.dependencies_json)
    tp_lang = assignment.language or "python"
    if not deps:
        assignment.docker_image = get_default_docker_image(tp_lang)
        assignment.image_status = "ready"
        assignment.image_build_log = f"Image sandbox standard prête (`{assignment.docker_image}`)."
        db.commit()
        db.refresh(assignment)
        return _serialize_assignment(assignment, include_build_log=True)

    assignment.docker_image = make_tp_image_tag(assignment.id)
    assignment.image_status = "building"
    assignment.image_build_log = f"Reconstruction de l'image Docker en cours ({', '.join(deps)})..."
    db.commit()
    db.refresh(assignment)
    background_tasks.add_task(build_assignment_image, assignment.id, deps, language=tp_lang)
    return _serialize_assignment(assignment, include_build_log=True)


# L'etudiant (connecte) soumet son repo GitHub -> on lance le pipeline multi-agent en arriere-plan
@router.post("/submissions", response_model=SubmissionCreated)
def create_submission(
    payload: SubmissionCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    assignment = db.get(Assignment, payload.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {payload.assignment_id}")
    if current_user.role == "teacher" and (not assignment.teacher_id or assignment.teacher_id != current_user.id):
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez soumettre ou tester que sur vos propres TP.",
        )

    if assignment.image_status == "building":
        raise HTTPException(
            status_code=409,
            detail="L'environnement Docker de ce TP est encore en cours de construction. RÃ©essayez dans quelques instants.",
        )
    if assignment.image_status == "failed":
        raise HTTPException(
            status_code=409,
            detail="La construction de l'environnement Docker de ce TP a Ã©chouÃ©. Contactez votre enseignant.",
        )

    student_name = payload.student_name.strip() or current_user.full_name
    if not student_name:
        raise HTTPException(status_code=400, detail="Le nom de l'Ã©tudiant est requis.")

    sub_id = str(uuid.uuid4())
    submission = Submission(
        id=sub_id,
        assignment_id=payload.assignment_id,
        student_id=current_user.id if current_user.role == "student" else None,
        student_name=student_name,
        repo_url=str(payload.repo_url),
        status="queued",
    )
    db.add(submission)
    db.commit()

    background_tasks.add_task(process_submission_pipeline, sub_id)
    return SubmissionCreated(submission_id=sub_id, status="queued")


# Upload securise d'un dossier local (webkitdirectory) ou archive .zip pour un TP
@router.post("/submissions/upload", response_model=SubmissionCreated)
async def create_submission_upload(
    background_tasks: BackgroundTasks,
    assignment_id: str = Form(...),
    student_name: str = Form(default=""),
    relative_paths: list[str] = Form(default=[]),
    files: list[UploadFile] = File(...),
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    from app.sandbox.upload_handler import (
        MAX_UPLOAD_TOTAL_BYTES,
        UploadSecurityError,
        collect_safe_uploaded_files,
        read_upload_bounded,
    )

    assignment = db.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {assignment_id}")
    if current_user.role == "teacher" and (not assignment.teacher_id or assignment.teacher_id != current_user.id):
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez soumettre ou tester que sur vos propres TP.",
        )

    if assignment.image_status == "building":
        raise HTTPException(
            status_code=409,
            detail="L'environnement Docker de ce TP est encore en cours de construction. RÃ©essayez dans quelques instants.",
        )
    if assignment.image_status == "failed":
        raise HTTPException(
            status_code=409,
            detail="La construction de l'environnement Docker de ce TP a Ã©chouÃ©. Contactez votre enseignant.",
        )

    raw_student_name = student_name.strip()
    if len(raw_student_name) > 120:
        raise HTTPException(status_code=400, detail="Le nom de l'étudiant ne doit pas dépasser 120 caractères.")
    effective_name = (raw_student_name or current_user.full_name or "").strip()[:120]
    if not effective_name:
        raise HTTPException(status_code=400, detail="Le nom de l'Ã©tudiant est requis.")

    raw_items: list[tuple[str, bytes]] = []
    remaining_budget = MAX_UPLOAD_TOTAL_BYTES
    for idx, up in enumerate(files):
        rel = (
            relative_paths[idx].strip()
            if idx < len(relative_paths) and relative_paths[idx].strip()
            else (up.filename or f"file_{idx}.py")
        )
        try:
            content_bytes = await read_upload_bounded(up, max_bytes=remaining_budget)
        except UploadSecurityError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        remaining_budget -= len(content_bytes)
        raw_items.append((rel, content_bytes))

    try:
        captured_files = collect_safe_uploaded_files(raw_items)
    except UploadSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    sub_id = str(uuid.uuid4())
    archive_label = (files[0].filename or "dossier") if files else "dossier"
    safe_label = re.sub(r"[^A-Za-z0-9._-]+", "_", archive_label)[:80]
    submission = Submission(
        id=sub_id,
        assignment_id=assignment_id,
        student_id=current_user.id if current_user.role == "student" else None,
        student_name=effective_name,
        repo_url=f"upload://{safe_label}",
        files_snapshot_json=json.dumps(captured_files, ensure_ascii=False),
        status="queued",
    )
    db.add(submission)
    db.commit()

    background_tasks.add_task(process_submission_pipeline, sub_id)
    return SubmissionCreated(submission_id=sub_id, status="queued")


# Vue protegee : liste les soumissions (strictement authentifiee â€” isolation par enseignant ou etudiant)
@router.get("/submissions", response_model=list[SubmissionListItem])
def list_submissions(
    assignment_id: str | None = Query(default=None, description="Filtre par code TP"),
    class_code: str | None = Query(default=None, description="Filtre par code classe"),
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    stmt = select(Submission, Assignment).join(
        Assignment, Submission.assignment_id == Assignment.id
    ).order_by(Submission.created_at.desc())

    if assignment_id:
        stmt = stmt.where(Submission.assignment_id == assignment_id)
    if class_code:
        stmt = stmt.where(Assignment.class_code == class_code)

    # Isolation stricte multi-enseignants et etudiants
    if current_user.role == "teacher":
        stmt = stmt.where(Assignment.teacher_id == current_user.id)
    elif current_user.role == "student":
        stmt = stmt.where(Submission.student_id == current_user.id)
    else:
        raise HTTPException(status_code=403, detail="RÃ´le non autorisÃ©.")

    rows = db.execute(stmt).all()

    result: list[SubmissionListItem] = []
    for sub, assignment in rows:
        rep = sub.report
        raw_flags = _parse_json_list(rep.flags_json) if rep else []
        visible_flags = (
            raw_flags
            if current_user.role == "teacher"
            else [f for f in raw_flags if f != "audit_correlation_signal"]
        )
        result.append(
            SubmissionListItem(
                submission_id=sub.id,
                assignment_id=sub.assignment_id,
                class_code=assignment.class_code,
                student_name=sub.student_name,
                status=sub.status,
                tests_passed=sub.tests_passed,
                tests_total=sub.tests_total,
                score_total=rep.score_total if rep else None,
                flags=visible_flags,
                teacher_validation=rep.teacher_validation if rep else None,
                has_code_snapshot=bool(sub.files_snapshot_json or sub.source_code_snapshot),
                error=sub.error_message,
                created_at=sub.created_at,
            )
        )
    return result


# Route appelee en polling par le front pour suivre l'avancement de l'analyse
@router.get("/submissions/{submission_id}", response_model=SubmissionStateResponse)
def get_submission(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)
    return SubmissionStateResponse(
        submission_id=sub.id,
        assignment_id=sub.assignment_id,
        student_name=sub.student_name,
        repo_url=sub.repo_url,
        status=sub.status,
        tests_passed=sub.tests_passed,
        tests_total=sub.tests_total,
        answers_locked=any(q.answer is not None for q in sub.questions),
        error=sub.error_message,
        created_at=sub.created_at,
    )


# Inspection manuelle du code clone de l'etudiant (STRICTEMENT reservee a l'enseignant connecte)
# Fonctionne aussi pour les soumissions en echec (failed / erreur syntaxe / timeout) !
@router.get("/submissions/{submission_id}/files", response_model=SubmissionFilesResponse)
def get_submission_files(
    submission_id: str,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")

    assignment = db.get(Assignment, sub.assignment_id)
    if not assignment or not assignment.teacher_id or assignment.teacher_id != teacher.id:
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez inspecter que le code des TP de vos propres classes.",
        )

    target_file = _effective_target_file(sub, assignment)
    raw_files: dict[str, str] = {}
    if sub.files_snapshot_json:
        try:
            parsed = json.loads(sub.files_snapshot_json)
            if isinstance(parsed, list):
                for entry in parsed:
                    if isinstance(entry, dict) and entry.get("path"):
                        raw_files[str(entry["path"])] = str(entry.get("content", ""))
            elif isinstance(parsed, dict):
                raw_files = {str(k): str(v) for k, v in parsed.items()}
        except json.JSONDecodeError:
            raw_files = {}

    if not raw_files and sub.source_code_snapshot:
        raw_files[target_file] = sub.source_code_snapshot

    target_basename = Path(target_file).name
    ordered_paths = sorted(
        raw_files.keys(),
        key=lambda p: (0 if (p == target_file or Path(p).name == target_basename) else 1, p.lower()),
    )
    file_items = [
        CodeFileItem(
            path=path,
            content=raw_files[path],
            lines=len(raw_files[path].splitlines()) if raw_files[path] else 0,
        )
        for path in ordered_paths
    ]

    return SubmissionFilesResponse(
        submission_id=sub.id,
        assignment_id=sub.assignment_id,
        student_name=sub.student_name,
        repo_url=sub.repo_url,
        status=sub.status,
        error=sub.error_message,
        target_file=target_file,
        files=file_items,
        challenge_submitted_code=sub.challenge_submitted_code,
    )


# Extrait uniquement le bloc de code exact de la fonction ciblee (avec son numero de ligne de depart)
def _extract_function_snippet(
    source: str | None, func_name: str, target_lineno: int
) -> tuple[str, int]:
    if not source or not source.strip():
        return "", 1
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

    # Repli : fenetre autour de target_lineno si l'AST ne trouve pas la fonction
    start = max(1, target_lineno - 2)
    end = min(len(lines), target_lineno + 10)
    return "\n".join(lines[start - 1 : end]), start


def _effective_target_file(sub: Submission, assignment: Assignment | None) -> str:
    from app.languages.registry import allowed_extensions_for_language, get_language_spec, normalize_language

    configured = (assignment.challenge_target_file if assignment else "") or ""
    if configured.strip() and configured.strip().lower() != "auto":
        return configured.strip()
    if sub.tests_raw_json:
        try:
            parsed = json.loads(sub.tests_raw_json)
            if isinstance(parsed, dict) and parsed.get("resolved_target_file"):
                rt = str(parsed["resolved_target_file"]).strip()
                if rt and rt.lower() != "auto":
                    return rt
        except json.JSONDecodeError:
            pass
    tp_lang = normalize_language(assignment.language if assignment else "python")
    lang_exts = allowed_extensions_for_language(tp_lang)
    if sub.files_snapshot_json:
        try:
            parsed = json.loads(sub.files_snapshot_json)
            if isinstance(parsed, list):
                for entry in parsed:
                    p = str(entry.get("path", "")) if isinstance(entry, dict) else ""
                    lname = Path(p).name.lower()
                    if p.lower().endswith(lang_exts) and not lname.startswith("test_") and not lname.endswith(("_test.py", ".test.js", "test.java", "_test.dart")):
                        return p
        except json.JSONDecodeError:
            pass
    return get_language_spec(tp_lang).default_target_file


def _resolve_file_source(sub: Submission, target_file: str) -> str | None:
    if sub.files_snapshot_json:
        try:
            parsed = json.loads(sub.files_snapshot_json)
            norm = target_file.replace("\\", "/").lstrip("./")
            if isinstance(parsed, list):
                for entry in parsed:
                    if isinstance(entry, dict) and str(entry.get("path", "")).replace("\\", "/").lstrip("./") == norm:
                        return str(entry.get("content", ""))
            elif isinstance(parsed, dict) and norm in parsed:
                return str(parsed[norm])
        except json.JSONDecodeError:
            pass
    return sub.source_code_snapshot


# Renvoie les 3 questions a l'etudiant (avec l'extrait exact du code, sans jamais envoyer correct_answer !)
@router.get("/submissions/{submission_id}/questions", response_model=list[QuestionPublic])
def get_questions(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)
    if sub.status != "ready":
        raise HTTPException(status_code=409, detail=f"Questions non disponibles (statut : {sub.status}).")

    result: list[QuestionPublic] = []
    for q in sub.questions:
        file_src = _resolve_file_source(sub, q.target_file)
        snippet, start_line = _extract_function_snippet(
            file_src, q.target_function, q.target_lineno
        )
        result.append(
            QuestionPublic(
                question_id=q.id,
                type=q.type,
                target=QuestionTarget(
                    file=q.target_file, function=q.target_function, lineno=q.target_lineno
                ),
                text=q.prompt_text,
                choices=json.loads(q.choices_json),
                computed_by=q.computed_by,
                code_snippet=snippet,
                start_lineno=start_line,
            )
        )
    return result


# Enregistre les reponses de l'etudiant (verrouille definitivement apres soumission : modification interdite)
@router.post("/submissions/{submission_id}/answers", response_model=AnswersSubmittedResponse)
def submit_answers(
    submission_id: str,
    payload: AnswersSubmit,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = _load_submission_locked(db, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

        # Interdit toute modification une fois les reponses validees
        if any(q.answer is not None for q in sub.questions):
            raise HTTPException(
                status_code=409,
                detail="Vos réponses ont déjà été enregistrées et verrouillées. Il n'est plus possible de les modifier.",
            )

        # Verrou mutuel Examinateur <-> QCM classique : interdit de basculer sur le QCM apres avoir repondu a l'Examinateur
        ex_state = load_examiner_state(sub)
        if ex_state.get("status") == "concluded" or len(ex_state.get("history") or []) > 0:
            raise HTTPException(
                status_code=409,
                detail="Un entretien adaptatif Examinateur est déjà engagé ou terminé pour cette soumission.",
            )

        if not payload.answers:
            raise HTTPException(status_code=400, detail="Veuillez fournir au moins une réponse.")

        questions_map: dict[str, Question] = {q.id: q for q in sub.questions}
        seen_qids: set[str] = set()
        answered = 0
        correct = 0

        for item in payload.answers:
            if item.question_id in seen_qids:
                raise HTTPException(
                    status_code=400,
                    detail=f"Réponse en doublon pour la question : {item.question_id}",
                )
            seen_qids.add(item.question_id)
            q = questions_map.get(item.question_id)
            if not q:
                raise HTTPException(status_code=400, detail=f"Question invalide : {item.question_id}")
            is_ok = item.answer.strip() == q.correct_answer.strip()
            db.add(
                Answer(
                    id=str(uuid.uuid4()),
                    question_id=q.id,
                    given_answer=item.answer.strip(),
                    is_correct=is_ok,
                )
            )
            answered += 1
            if is_ok:
                correct += 1

        # B12 : refuse les soumissions partielles pour eviter un verrouillage definitif incomplet
        if len(seen_qids) != len(sub.questions):
            db.rollback()
            raise HTTPException(
                status_code=400,
                detail=f"Veuillez répondre à toutes les questions avant de valider ({len(seen_qids)}/{len(sub.questions)}).",
            )

        record_exam_event(
            db,
            sub.id,
            "answers_locked",
            source="qlc",
            payload={"answered": answered, "correct": correct, "total": len(sub.questions)},
        )
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Vos réponses ont déjà été enregistrées et verrouillées.",
            ) from exc
        return AnswersSubmittedResponse(
            submission_id=sub.id,
            answered=answered,
            correct=correct,
            total=len(sub.questions),
        )


def _compute_challenge_remaining_seconds(started_at: datetime | None) -> int:
    if started_at is None:
        return CHALLENGE_TIME_LIMIT_SECONDS
    started_utc = (
        started_at.replace(tzinfo=timezone.utc) if started_at.tzinfo is None else started_at
    )
    elapsed = int((datetime.now(timezone.utc) - started_utc).total_seconds())
    return max(0, CHALLENGE_TIME_LIMIT_SECONDS - max(0, elapsed))


# Recupere l'enonce du defi, le code de depart et demarre/renvoie le chronometre serveur
@router.get("/submissions/{submission_id}/challenge", response_model=ChallengeResponse)
def get_challenge(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    assignment, _ = _require_submission_access(sub, current_user, db)
    if not assignment:
        raise HTTPException(status_code=404, detail="TP introuvable.")
    # B35 : refuse d'ouvrir le defi avant la fin du pipeline (queued/testing/analyzing/failed)
    if sub.status != "ready":
        raise HTTPException(status_code=409, detail=f"Défi non disponible (statut : {sub.status}).")

    # B35 : seule l'ouverture par l'etudiant demarre le chronometre officiel du defi
    if sub.challenge_started_at is None and current_user.role == "student":
        sub.challenge_started_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(sub)

    remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)

    # Anti-triche Bug Hunt : une fois le mode Bug Hunt demarre, ne jamais exposer
    # le code original intact a l'etudiant via GET /challenge tant que le Bug Hunt est actif.
    ex_state = load_examiner_state(sub)
    bug_hunt = ex_state.get("bug_hunt")
    bug_hunt_active = isinstance(bug_hunt, dict) and bool(bug_hunt.get("buggy_code"))
    starter_code = sub.challenge_submitted_code or sub.source_code_snapshot or ""
    if (
        bug_hunt_active
        and current_user.role != "teacher"
        and not bug_hunt.get("fixed")
        and remaining > 0
        and (bug_hunt.get("attempts_used") or 0) < MAX_CHALLENGE_ATTEMPTS
    ):
        starter_code = str(bug_hunt["buggy_code"])

    effective_target = _effective_target_file(sub, assignment)
    return ChallengeResponse(
        prompt=assignment.challenge_prompt,
        target_file=effective_target,
        language=assignment.language or "python",
        starter_code=starter_code,
        time_limit_seconds=CHALLENGE_TIME_LIMIT_SECONDS,
        remaining_seconds=remaining,
        expired=(remaining <= 0),
        attempts_used=sub.challenge_attempts or 0,
        max_attempts=MAX_CHALLENGE_ATTEMPTS,
        bug_hunt_active=bug_hunt_active,
    )


# Soumission du code modifie -> exige l'ouverture prealable du defi + limite les essais + lance tests caches
@router.post("/submissions/{submission_id}/challenge", response_model=ChallengeResult)
def submit_challenge(
    submission_id: str,
    payload: ChallengeSubmit,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = _load_submission_locked(db, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

        if sub.challenge_started_at is None:
            raise HTTPException(
                status_code=409,
                detail="Vous devez d'abord ouvrir le défi afin de démarrer le chronomètre avant de soumettre votre code.",
            )

        remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)
        if remaining <= 0:
            raise HTTPException(
                status_code=409,
                detail="Le temps imparti pour le défi de modification est écoulé.",
            )

        attempts = sub.challenge_attempts or 0
        if attempts >= MAX_CHALLENGE_ATTEMPTS:
            raise HTTPException(
                status_code=409,
                detail=f"Nombre maximal de tentatives atteint ({MAX_CHALLENGE_ATTEMPTS}/{MAX_CHALLENGE_ATTEMPTS}) pour ce défi.",
            )

        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")


        target_image = (
            assignment.docker_image
            if (assignment.image_status == "ready" and assignment.docker_image)
            else None
        )
        effective_target = _effective_target_file(sub, assignment)
        hidden_cases = _parse_json_list(getattr(assignment, "hidden_test_cases_json", None))
        challenge_agent = ChallengeEvaluatorAgent(
            get_language_adapter(docker_image=target_image, language=assignment.language or "python")
        )
        res, trace = challenge_agent.evaluate(
            modified_code=payload.code,
            target_file=effective_target,
            hidden_tests_dir=Path(assignment.hidden_tests_path),
            hidden_test_cases=hidden_cases,
            files_snapshot_json=sub.files_snapshot_json,
        )

        res_status = res.get("status", "ok")
        passed_count = res.get("passed", 0)
        total_count = res.get("total", 0)
        # Ne jamais ecraser une note de defi deja obtenue ni consommer d'essai sur panne technique
        if res_status == "ok":
            sub.challenge_submitted_code = payload.code
            sub.challenge_attempts = attempts + 1
            sub.challenge_passed = passed_count
            sub.challenge_total = total_count
        else:
            passed_count = sub.challenge_passed or 0
            total_count = sub.challenge_total or 0
        record_exam_event(
            db,
            sub.id,
            "challenge_submitted" if res_status == "ok" else "technical_error",
            source="challenge",
            error_kind=None if res_status == "ok" else ("timeout" if res_status == "timeout" else "infra"),
            payload={
                "status": res_status,
                "attempt": sub.challenge_attempts or 0,
                "passed": passed_count,
                "total": total_count,
            },
        )
        record_agent_trace(sub, trace)
        db.commit()

        return ChallengeResult(
            passed=(res_status == "ok" and total_count > 0 and passed_count == total_count),
            tests_passed=passed_count,
            tests_total=total_count,
        )


# Genere et renvoie le rapport complet (authentification obligatoire + masque expected/evidence avant reponse)
@router.get("/submissions/{submission_id}/report", response_model=ReportResponse)
def get_report(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")

    _assignment, is_owning_teacher = _require_submission_access(sub, current_user, db)

    diagnostic_agent = DiagnosticScoringAgent(get_llm_client())
    report = diagnostic_agent.build_report(db, sub)
    complete = is_evaluation_complete(sub)

    details: list[QuestionDetailReport] = []
    for q in sub.questions:
        answered = q.answer is not None
        reveal_solution = is_owning_teacher or answered
        details.append(
            QuestionDetailReport(
                question_id=q.id,
                target=QuestionTarget(
                    file=q.target_file, function=q.target_function, lineno=q.target_lineno
                ),
                correct=bool(q.answer.is_correct) if answered else False,
                expected=q.correct_answer if reveal_solution else "",
                given=q.answer.given_answer if answered else "",
                evidence=q.execution_evidence if reveal_solution else None,
                computed_by=q.computed_by,
            )
        )

    raw_flags = json.loads(report.flags_json or "[]")
    visible_flags = (
        raw_flags
        if is_owning_teacher
        else [f for f in raw_flags if f != "audit_correlation_signal"]
    )
    visible_explanation = report.explanation_text or ""
    if not is_owning_teacher and "\n\nSignal contextuel (Mode Audit)" in visible_explanation:
        visible_explanation = visible_explanation.split("\n\nSignal contextuel (Mode Audit)", 1)[0]

    req_coverage_raw, cov_summary_raw = extract_requirements_coverage(sub.tests_raw_json)
    ex_state_for_report = load_examiner_state(sub)
    typing_proof_raw = (
        ex_state_for_report.get("vscode_typing_proof")
        if isinstance(ex_state_for_report, dict)
        else None
    )
    exam_telemetry_raw = (
        ex_state_for_report.get("exam_telemetry")
        if (is_owning_teacher and isinstance(ex_state_for_report, dict))
        else None
    )
    bughunt_summary: dict | None = None
    if is_owning_teacher and isinstance(ex_state_for_report, dict):
        bh = ex_state_for_report.get("bug_hunt")
        if isinstance(bh, dict) and bh.get("buggy_code"):
            bughunt_summary = {
                "target_file": bh.get("target_file"),
                "mutation_type": bh.get("mutation_type"),
                "attempts_used": int(bh.get("attempts_used") or 0),
                "fixed": bool(bh.get("fixed")),
                "last_result": bh.get("last_result"),
                "started_at": bh.get("started_at"),
            }
    return ReportResponse(
        report_id=report.id,
        submission_id=sub.id,
        student_name=sub.student_name,
        status=sub.status,
        evaluation_complete=complete,
        error=sub.error_message,
        scores=ReportScores(
            tests=report.score_tests,
            questions=report.score_questions,
            challenge=report.score_challenge,
            total=report.score_total,
        ),
        details=details,
        explanation=visible_explanation,
        refactor_suggestions=json.loads(report.refactor_suggestions_json),
        flags=visible_flags,
        teacher_validation=report.teacher_validation,
        teacher_note=report.teacher_note,
        agent_trace=_parse_agent_trace(sub.agent_trace_json) if is_owning_teacher else [],
        oral_sheet=OralSheetOut(**build_oral_sheet(sub)) if is_owning_teacher else None,
        requirements_coverage=[RequirementCoverageItemOut(**item) for item in req_coverage_raw],
        coverage_summary=CoverageSummaryOut(**cov_summary_raw) if cov_summary_raw else None,
        vscode_typing_proof=typing_proof_raw if isinstance(typing_proof_raw, dict) else None,
        exam_telemetry=exam_telemetry_raw if isinstance(exam_telemetry_raw, dict) else None,
        bughunt_summary=bughunt_summary,
    )


def _serialize_examiner_state(sub_id: str, state: dict) -> ExaminerStateResponse:
    """Serialise l'etat de l'Examinateur sans jamais exposer la reponse attendue d'une question en attente."""
    pending_raw = state.get("pending_question")
    pending = ExaminerPendingQuestion(**pending_raw) if isinstance(pending_raw, dict) else None
    history = [
        ExaminerHistoryItem(
            id=str(h.get("id", "")),
            function=str(h.get("function", "")),
            file=str(h.get("file", "")),
            lineno=int(h.get("lineno") or 1),
            question=str(h.get("question", "")),
            given=str(h.get("given", "")),
            free_text=bool(h.get("free_text", False)),
            free_text_note=str(h.get("free_text_note", "")),
            is_correct=h.get("is_correct"),
            expected=str(h.get("expected", "")),
            evidence=h.get("evidence"),
            reason=str(h.get("reason", "")),
        )
        for h in state.get("history", [])
        if isinstance(h, dict)
    ]
    return ExaminerStateResponse(
        submission_id=sub_id,
        status="concluded" if state.get("status") == "concluded" else "in_progress",
        step_count=int(state.get("step_count") or 0),
        max_steps=int(state.get("max_steps") or 8),
        min_questions=int(state.get("min_questions") or 3),
        questions_answered=len(history),
        pending_question=pending,
        history=history,
        bilan=str(state.get("bilan") or ""),
    )


_EXAMINER_LOCKS_GUARD = threading.Lock()
_EXAMINER_LOCKS: dict[str, threading.Lock] = {}
_MAX_SUBMISSION_LOCKS = 512


def _get_examiner_lock(submission_id: str) -> threading.Lock:
    with _EXAMINER_LOCKS_GUARD:
        lock = _EXAMINER_LOCKS.get(submission_id)
        if lock is None:
            if len(_EXAMINER_LOCKS) >= _MAX_SUBMISSION_LOCKS:
                # Eviction bornee des verrous non detenus pour eviter toute fuite memoire (B11)
                for key in list(_EXAMINER_LOCKS.keys()):
                    candidate = _EXAMINER_LOCKS[key]
                    if not candidate.locked():
                        _EXAMINER_LOCKS.pop(key, None)
                        if len(_EXAMINER_LOCKS) < _MAX_SUBMISSION_LOCKS // 2:
                            break
            lock = threading.Lock()
            _EXAMINER_LOCKS[submission_id] = lock
        return lock


_get_submission_lock = _get_examiner_lock


def _load_submission_locked(db: Session, submission_id: str) -> Submission | None:
    """Charge une soumission avec verrou transactionnel MySQL (SELECT ... FOR UPDATE) si disponible."""
    stmt = select(Submission).where(Submission.id == submission_id)
    if db.bind is not None and db.bind.dialect.name == "mysql":
        stmt = stmt.with_for_update()
    return db.scalars(stmt).first()


# Etape 5 : demarre (ou reprend) l'entretien adaptatif de l'Agent Examinateur (protege contre double appel concurrent)
@router.post("/submissions/{submission_id}/examiner/start", response_model=ExaminerStateResponse)
def start_examiner(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = db.get(Submission, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Entretien indisponible (statut : {sub.status}).")
        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")

        current_ex = load_examiner_state(sub)
        if any(q.answer is not None for q in sub.questions) and current_ex.get("status") != "concluded":
            raise HTTPException(
                status_code=409,
                detail="Les réponses au QCM classique sont déjà enregistrées et verrouillées pour cette soumission.",
            )

        target_image = (
            assignment.docker_image
            if (assignment.image_status == "ready" and assignment.docker_image)
            else None
        )
        examiner = ExaminerAgent(
            adapter=get_language_adapter(docker_image=target_image, language=assignment.language or "python"),
            llm=get_llm_client(),
        )
        state = examiner.advance_until_question_or_done(db, sub, assignment)
        return _serialize_examiner_state(sub.id, state)


@router.get("/submissions/{submission_id}/examiner", response_model=ExaminerStateResponse)
def get_examiner_state(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _require_submission_access(sub, current_user, db)
    state = load_examiner_state(sub)
    return _serialize_examiner_state(sub.id, state)


@router.post("/submissions/{submission_id}/examiner/answer", response_model=ExaminerStateResponse)
def submit_examiner_answer(
    submission_id: str,
    payload: ExaminerAnswerSubmit,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = _load_submission_locked(db, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")
        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")

        current = load_examiner_state(sub)
        if current.get("status") == "concluded":
            raise HTTPException(status_code=409, detail="Cet entretien adaptatif est déjà terminé.")
        if any(q.answer is not None for q in sub.questions):
            raise HTTPException(
                status_code=409,
                detail="Les réponses au QCM classique sont déjà enregistrées et verrouillées pour cette soumission.",
            )
        pending = current.get("pending_question")
        if pending is None:
            raise HTTPException(status_code=409, detail="Aucune question en attente : démarrez d'abord l'entretien.")
        if payload.question_id and pending.get("id") != payload.question_id:
            raise HTTPException(
                status_code=409,
                detail="Cette question a déjà été traitée ou ne correspond plus à la question active.",
            )

        target_image = (
            assignment.docker_image
            if (assignment.image_status == "ready" and assignment.docker_image)
            else None
        )
        examiner = ExaminerAgent(
            adapter=get_language_adapter(docker_image=target_image, language=assignment.language or "python"),
            llm=get_llm_client(),
        )
        state = examiner.submit_answer(
            db=db,
            submission=sub,
            assignment=assignment,
            given_answer=payload.answer,
            free_text_note=payload.free_text_note,
        )
        return _serialize_examiner_state(sub.id, state)


@router.get("/submissions/{submission_id}/examiner/journal")
def get_examiner_journal(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Consulte le journal persistant des preuves (examination_events) de la soumission."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    _assignment, is_owning_teacher = _require_submission_access(sub, current_user, db)
    events = list_exam_events(db, sub.id, limit=200)
    # Ne jamais exposer les reponses attendues d'une question active a l'etudiant
    if not is_owning_teacher:
        sanitized: list[dict] = []
        for ev in events:
            payload = dict(ev["payload"])
            if ev["event_type"] == "proof_executed":
                payload = {
                    "proof_key": payload.get("proof_key"),
                    "function": (payload.get("proof") or {}).get("function"),
                    "file": (payload.get("proof") or {}).get("file"),
                    "ok": (payload.get("proof") or {}).get("ok"),
                }
            elif ev["event_type"] == "mutation_generated":
                payload = {
                    "id": payload.get("id"),
                    "target_file": payload.get("target_file"),
                    "target_function": payload.get("target_function"),
                    "target_lineno": payload.get("target_lineno"),
                    "mutation_type": payload.get("mutation_type"),
                }
            sanitized.append({**ev, "payload": payload})
        events = sanitized
    return {"submission_id": sub.id, "count": len(events), "events": events}


@router.post("/submissions/{submission_id}/questions/mutation", response_model=QuestionPublic)
def generate_mutation_qlc(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Genere une question differentielle basee sur une mutation AST verifiee en sandbox."""
    from app.questions.generator import generate_differential_mutation_question

    with _get_examiner_lock(submission_id):
        db.expire_all()
        sub = _load_submission_locked(db, submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Soumission introuvable.")
        assignment, _ = _require_submission_access(sub, current_user, db)
        if sub.status != "ready":
            raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")
        if not assignment:
            raise HTTPException(status_code=404, detail="TP introuvable.")

        effective_target = _effective_target_file(sub, assignment)
        source_code = _resolve_file_source(sub, effective_target) or sub.source_code_snapshot or ""
        target_image = (
            assignment.docker_image
            if (assignment.image_status == "ready" and assignment.docker_image)
            else None
        )
        public_cases = _parse_json_list(getattr(assignment, "public_test_cases_json", None))
        mut_q = generate_differential_mutation_question(
            source_code=source_code,
            target_file=effective_target,
            adapter=get_language_adapter(docker_image=target_image, language=assignment.language or "python"),
            public_test_cases=public_cases,
            files_snapshot_json=sub.files_snapshot_json,
            seed_key=sub.id,
        )
        if mut_q is None:
            raise HTTPException(
                status_code=409,
                detail="Aucune question différentielle vérifiable n'a pu être générée pour cette soumission.",
            )

        record_exam_event(
            db,
            sub.id,
            "mutation_generated",
            source="qlc",
            error_kind=mut_q.get("mutated_error_kind"),
            payload={
                "id": mut_q["id"],
                "target_file": mut_q["target_file"],
                "target_function": mut_q["target_function"],
                "target_lineno": mut_q["target_lineno"],
                "mutation_type": mut_q["mutation_type"],
                "correct_answer": mut_q["correct_answer"],
                "evidence": mut_q["execution_evidence"],
            },
        )
        db.commit()

        snippet, start_line = _extract_function_snippet(
            source_code, mut_q["target_function"], mut_q["target_lineno"]
        )
        return QuestionPublic(
            question_id=mut_q["id"],
            type=mut_q["type"],
            target=QuestionTarget(
                file=mut_q["target_file"],
                function=mut_q["target_function"],
                lineno=mut_q["target_lineno"],
            ),
            text=mut_q["prompt_text"],
            choices=mut_q["choices"],
            computed_by=mut_q["computed_by"],
            code_snippet=snippet,
            start_lineno=start_line,
        )


# Spec 01 (#18) : signaux neutres de correlation Mode Audit -> TP (strictement reserve au prof proprietaire)
@router.get("/submissions/{submission_id}/audit-signals")
def get_submission_audit_signals(
    submission_id: str,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    from app.agents.audit_correlation_agent import AuditCorrelationAgent

    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    assignment, _ = _require_submission_access(sub, teacher, db)
    allow_self = bool(getattr(assignment, "allow_self_audit", False)) if assignment else False
    signals = AuditCorrelationAgent().check_submission_correlation(
        db,
        sub,
        assignment_instructions=(assignment.instructions or "") if assignment else "",
        allow_self_audit=allow_self,
    )
    return {
        "submission_id": sub.id,
        "assignment_id": sub.assignment_id,
        "allow_self_audit": allow_self,
        "count": len(signals),
        "signals": signals,
    }


# Etape 7 : vue classe (cas les plus souvent rates) reservee a l'enseignant connecte
@router.get("/analytics/class", response_model=ClassAnalyticsResponse)
def get_class_analytics(
    assignment_id: str | None = Query(default=None),
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Submission)
        .join(Assignment, Submission.assignment_id == Assignment.id)
        .where(Assignment.teacher_id == teacher.id)
    )
    if assignment_id:
        stmt = stmt.where(Submission.assignment_id == assignment_id)
    subs = list(db.scalars(stmt).all())
    return ClassAnalyticsResponse(**build_class_analytics(subs))


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_CSV_EXPORT_HEADERS = [
    "submission_id",
    "student_name",
    "assignment_id",
    "assignment_title",
    "class_code",
    "created_at",
    "status",
    "tests_passed",
    "tests_total",
    "score_tests",
    "score_questions",
    "score_challenge",
    "score_total",
    "teacher_validation",
]


def _sanitize_csv_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES) or text.lstrip().startswith(_CSV_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _build_export_filename(assignment_id: str | None) -> str:
    if not assignment_id:
        return "codecheck-export.csv"
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "-", assignment_id).strip(".-")
    if not safe:
        return "codecheck-export.csv"
    return f"codecheck-export-{safe[:60]}.csv"


# Export CSV des soumissions d'une classe (reserve a l'enseignant proprietaire, anti-injection de formules)
@router.get("/analytics/class/export.csv")
def export_class_analytics_csv(
    assignment_id: str | None = Query(default=None),
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Submission, Assignment)
        .join(Assignment, Submission.assignment_id == Assignment.id)
        .where(Assignment.teacher_id == teacher.id)
        .order_by(Submission.created_at.desc())
    )
    if assignment_id:
        stmt = stmt.where(Submission.assignment_id == assignment_id)
    rows = db.execute(stmt).all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(_CSV_EXPORT_HEADERS)

    for sub, assignment in rows:
        rep = sub.report
        created_at = sub.created_at.isoformat() if sub.created_at else ""
        row = [
            sub.id,
            sub.student_name,
            sub.assignment_id,
            assignment.title,
            assignment.class_code,
            created_at,
            sub.status,
            sub.tests_passed,
            sub.tests_total,
            rep.score_tests if rep else "",
            rep.score_questions if rep else "",
            rep.score_challenge if rep else "",
            rep.score_total if rep else "",
            rep.teacher_validation if rep and rep.teacher_validation else "",
        ]
        writer.writerow([_sanitize_csv_cell(value) for value in row])

    csv_bytes = buffer.getvalue().encode("utf-8-sig")
    filename = _build_export_filename(assignment_id)

    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


# Validation finale strictement reservee a l'enseignant proprietaire (JWT uniquement, PIN supprime)
@router.post("/reports/{report_id}/validate")
def validate_report(
    report_id: str,
    payload: TeacherValidationRequest,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Rapport introuvable.")

    assignment = (
        db.get(Assignment, report.submission.assignment_id) if report.submission else None
    )
    if not assignment or not assignment.teacher_id or assignment.teacher_id != teacher.id:
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez valider que les rapports des TP de vos propres classes.",
        )

    report.teacher_validation = payload.decision
    report.teacher_note = payload.teacher_note
    report.validated_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "report_id": report.id,
        "teacher_validation": report.teacher_validation,
        "teacher_note": report.teacher_note,
        "validated_at": report.validated_at.isoformat(),
    }
def _check_tutor_eligibility(
    db: Session,
    sub: Submission,
    current_user: User,
) -> tuple[bool, str, Assignment | None]:
    """Verifie strictement qu'un etudiant ne peut JAMAIS utiliser le Tuteur IA pour tricher :
    1) Reserve strictement aux etudiants authentifies (proprietaire de la soumission)
    2) Le TP vise est entierement termine (`is_evaluation_complete`)
    3) L'etudiant n'a AUCUNE autre evaluation active non terminee en cours !
    """
    assignment, is_teacher = _require_submission_access(sub, current_user, db)
    if is_teacher or current_user.role != "student":
        return (
            False,
            "Le Tuteur IA post-TP est rÃ©servÃ© uniquement aux Ã©tudiants aprÃ¨s la fin de leur TP.",
            assignment,
        )

    if not is_evaluation_complete(sub):
        return (
            False,
            "Le Tuteur IA est verrouillÃ© tant que votre TP (entretien de comprÃ©hension et dÃ©fi de modification) n'est pas entiÃ¨rement terminÃ©.",
            assignment,
        )

    active_others = db.scalars(
        select(Submission).where(
            Submission.student_id == current_user.id,
            Submission.id != sub.id,
            Submission.status.in_(["queued", "testing", "analyzing", "ready"]),
        )
    ).all()
    for other in active_others:
        if not is_evaluation_complete(other):
            return (
                False,
                f"Le Tuteur IA est temporairement verrouillÃ© car vous avez une Ã©valuation en cours sur le TP Â« {other.assignment_id} Â». Terminez-la d'abord.",
                assignment,
            )

    return True, "", assignment


def _build_tutor_tp_context(sub: Submission, assignment: Assignment | None) -> dict:
    """Assemble le contexte pedagogique post-TP pour Gemini (sans JAMAIS exposer les tests caches)."""
    files_excerpt: list[dict] = []
    if sub.files_snapshot_json:
        try:
            parsed = json.loads(sub.files_snapshot_json)
            if isinstance(parsed, list):
                for entry in parsed[:5]:
                    if isinstance(entry, dict) and entry.get("path"):
                        files_excerpt.append(
                            {
                                "path": str(entry["path"]),
                                "content": str(entry.get("content", ""))[:2200],
                            }
                        )
        except json.JSONDecodeError:
            pass
    if not files_excerpt and sub.source_code_snapshot:
        files_excerpt.append(
            {
                "path": assignment.challenge_target_file if assignment else "main.py",
                "content": sub.source_code_snapshot[:3000],
            }
        )

    questions_summary = [
        {
            "file": q.target_file,
            "function": q.target_function,
            "question": q.prompt_text,
            "student_answer": q.answer.given_answer if q.answer else "",
            "expected_answer": q.correct_answer,
            "is_correct": bool(q.answer.is_correct) if q.answer else False,
            "evidence": q.execution_evidence,
        }
        for q in sub.questions
    ]

    examiner_bilan = ""
    if sub.examiner_state_json:
        try:
            ex_state = json.loads(sub.examiner_state_json)
            if isinstance(ex_state, dict):
                examiner_bilan = str(ex_state.get("bilan") or "")
        except json.JSONDecodeError:
            pass

    rep = sub.report
    return {
        "assignment_id": sub.assignment_id,
        "assignment_title": assignment.title if assignment else sub.assignment_id,
        "assignment_description": (assignment.description or "")[:600] if assignment else "",
        "assignment_instructions": (assignment.instructions or "")[:1200] if assignment else "",
        "challenge_prompt": (assignment.challenge_prompt or "")[:600] if assignment else "",
        "target_file": assignment.challenge_target_file if assignment else "main.py",
        "student_files": files_excerpt,
        "challenge_submitted_code": (sub.challenge_submitted_code or "")[:2000],
        "tests_passed": sub.tests_passed,
        "tests_total": sub.tests_total,
        "public_test_errors": extract_test_errors(sub.tests_raw_json)[:6],
        "questions_summary": questions_summary,
        "examiner_bilan": examiner_bilan,
        "scores": (
            {
                "tests": rep.score_tests,
                "questions": rep.score_questions,
                "challenge": rep.score_challenge,
                "total": rep.score_total,
            }
            if rep
            else None
        ),
    }


# Verifie si l'etudiant peut acceder au Tuteur IA post-TP pour cette soumission
@router.get("/tutor/status/{submission_id}", response_model=TutorStatusResponse)
def get_tutor_status(
    submission_id: str,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    allowed, reason, assignment = _check_tutor_eligibility(db, sub, current_user)
    return TutorStatusResponse(
        allowed=allowed,
        reason=reason,
        submission_id=sub.id,
        assignment_id=sub.assignment_id,
        assignment_title=assignment.title if assignment else sub.assignment_id,
        score_total=sub.report.score_total if sub.report else None,
        evaluation_complete=is_evaluation_complete(sub),
    )


# Assistant pedagogique post-TP : conversation securisee avec Gemini sur le TP termine
@router.post("/tutor/chat", response_model=TutorChatResponse)
def tutor_chat(
    payload: TutorChatRequest,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Tuteur IA strictement post-TP : bloque pendant toute evaluation active,
    injecte le contexte reel du TP termine cote serveur et appelle Gemini.
    """
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Le message ne peut pas Ãªtre vide.")

    sub = db.get(Submission, payload.submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")

    allowed, reason, assignment = _check_tutor_eligibility(db, sub, current_user)
    if not allowed:
        raise HTTPException(status_code=403, detail=reason)

    try:
        llm = get_llm_client()
        chat_method = getattr(llm, "chat", None)
        if not callable(chat_method):
            raise HTTPException(
                status_code=501,
                detail="Le client IA ne possÃ¨de pas de mÃ©thode chat().",
            )

        history = [
            {"role": item.role, "content": item.content}
            for item in payload.history[-20:]
        ]
        tp_context = _build_tutor_tp_context(sub, assignment)

        answer = chat_method(
            message=message,
            history=history,
            language=payload.language,
            tp_context=tp_context,
        )

        if not isinstance(answer, str) or not answer.strip():
            raise HTTPException(
                status_code=502,
                detail="Le client IA a renvoyÃ© une rÃ©ponse invalide.",
            )

        return TutorChatResponse(
            answer=answer,
            used_remote_llm=bool(getattr(llm, "last_chat_used_remote", False)),
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Erreur conversation tuteur IA pour submission=%s", payload.submission_id)
        raise HTTPException(
            status_code=502,
            detail="Erreur temporaire pendant la conversation avec le tuteur IA.",
        ) from exc
