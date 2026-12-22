import ast
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import record_agent_trace
from app.agents.challenge_agent import ChallengeEvaluatorAgent
from app.agents.diagnostic_agent import DiagnosticScoringAgent
from app.api.schemas import (
    AgentTraceItem,
    AnswersSubmit,
    AnswersSubmittedResponse,
    AssignmentCreate,
    AssignmentOut,
    ChallengeResponse,
    ChallengeResult,
    ChallengeSubmit,
    CodeFileItem,
    QuestionDetailReport,
    QuestionPublic,
    QuestionTarget,
    ReportResponse,
    ReportScores,
    SubmissionCreate,
    SubmissionCreated,
    SubmissionFilesResponse,
    SubmissionListItem,
    SubmissionStateResponse,
    TeacherValidationRequest,
)
from app.auth.security import get_optional_user, require_teacher
from app.config import (
    ASSIGNMENTS_DIR,
    CHALLENGE_TIME_LIMIT_SECONDS,
    SANDBOX_DOCKER_IMAGE,
    TEACHER_PIN,
)
from app.db.database import get_db
from app.db.models import Answer, Assignment, ClassRoom, Question, Report, Submission, User
from app.orchestrator import get_language_adapter, get_llm_client, process_submission_pipeline
from app.sandbox.image_builder import (
    DependencyValidationError,
    build_assignment_image,
    make_tp_image_tag,
    validate_dependencies,
)

router = APIRouter(prefix="/api", tags=["CodeCheck"])


def _slugify_tp_id(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    base = slug[:30] if slug else "tp"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def _serialize_assignment(a: Assignment) -> AssignmentOut:
    try:
        deps = json.loads(a.dependencies_json or "[]")
        if not isinstance(deps, list):
            deps = []
    except json.JSONDecodeError:
        deps = []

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
        dependencies=deps,
        docker_image=a.docker_image or SANDBOX_DOCKER_IMAGE,
        image_status=a.image_status or "ready",
        image_build_log=a.image_build_log,
    )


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
    return [_serialize_assignment(a) for a in rows]


# Detail d'un TP (utile pour suivre le build de son image Docker dynamique)
@router.get("/assignments/{assignment_id}", response_model=AssignmentOut)
def get_assignment(assignment_id: str, db: Session = Depends(get_db)):
    assignment = db.get(Assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {assignment_id}")
    return _serialize_assignment(assignment)


# Creation d'un nouveau TP reservee a l'enseignant connecte (avec build Docker dynamique optionnel)
@router.post("/assignments", response_model=AssignmentOut, status_code=201)
def create_assignment(
    payload: AssignmentCreate,
    background_tasks: BackgroundTasks,
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    tp_id = (payload.id or _slugify_tp_id(payload.title)).strip()
    if db.get(Assignment, tp_id):
        raise HTTPException(status_code=409, detail=f"Un TP avec l'identifiant `{tp_id}` existe déjà.")

    try:
        validated_deps = validate_dependencies(payload.dependencies)
    except DependencyValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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
            detail=f"La classe `{code_norm}` appartient à un autre enseignant.",
        )

    has_custom_deps = len(validated_deps) > 0
    docker_image = make_tp_image_tag(tp_id) if has_custom_deps else SANDBOX_DOCKER_IMAGE
    image_status = "building" if has_custom_deps else "ready"
    image_build_log = (
        f"Construction de l'image Docker en cours ({', '.join(validated_deps)})..."
        if has_custom_deps
        else "Image sandbox standard prête."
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
        language=payload.language.strip().lower() or "python",
        public_tests_path=str((default_tp_dir / "tests_publics").resolve()),
        hidden_tests_path=str((default_tp_dir / "tests_caches").resolve()),
        challenge_prompt=(
            payload.challenge_prompt.strip()
            or payload.instructions.strip()
            or "Modifiez la fonction principale selon les consignes du TP."
        ),
        challenge_target_file=payload.challenge_target_file.strip() or "stats.py",
        dependencies_json=json.dumps(validated_deps, ensure_ascii=False),
        docker_image=docker_image,
        image_status=image_status,
        image_build_log=image_build_log,
    )
    db.add(assignment)
    db.commit()
    db.refresh(assignment)

    if has_custom_deps:
        background_tasks.add_task(build_assignment_image, tp_id, validated_deps)

    return _serialize_assignment(assignment)


# L'etudiant soumet son repo GitHub -> on lance le pipeline multi-agent en arriere-plan
@router.post("/submissions", response_model=SubmissionCreated)
def create_submission(
    payload: SubmissionCreate,
    background_tasks: BackgroundTasks,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    assignment = db.get(Assignment, payload.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"TP introuvable : {payload.assignment_id}")

    student_name = payload.student_name.strip()
    if not student_name and current_user:
        student_name = current_user.full_name
    if not student_name:
        raise HTTPException(status_code=400, detail="Le nom de l'étudiant est requis.")

    sub_id = str(uuid.uuid4())
    submission = Submission(
        id=sub_id,
        assignment_id=payload.assignment_id,
        student_id=current_user.id if (current_user and current_user.role == "student") else None,
        student_name=student_name,
        repo_url=str(payload.repo_url),
        status="queued",
    )
    db.add(submission)
    db.commit()

    background_tasks.add_task(process_submission_pipeline, sub_id)
    return SubmissionCreated(submission_id=sub_id, status="queued")


# Vue enseignant : liste les soumissions (isolation par classe/enseignant si connecte en JWT)
@router.get("/submissions", response_model=list[SubmissionListItem])
def list_submissions(
    assignment_id: str | None = Query(default=None, description="Filtre par code TP"),
    class_code: str | None = Query(default=None, description="Filtre par code classe"),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    stmt = select(Submission, Assignment).join(
        Assignment, Submission.assignment_id == Assignment.id
    ).order_by(Submission.created_at.desc())

    if assignment_id:
        stmt = stmt.where(Submission.assignment_id == assignment_id)
    if class_code:
        stmt = stmt.where(Assignment.class_code == class_code)

    # Isolation multi-enseignants et etudiants
    if current_user is not None:
        if current_user.role == "teacher":
            stmt = stmt.where(Assignment.teacher_id == current_user.id)
        elif current_user.role == "student":
            stmt = stmt.where(Submission.student_id == current_user.id)

    rows = db.execute(stmt).all()

    result: list[SubmissionListItem] = []
    for sub, assignment in rows:
        rep = sub.report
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
                flags=json.loads(rep.flags_json) if rep else [],
                teacher_validation=rep.teacher_validation if rep else None,
                has_code_snapshot=bool(sub.files_snapshot_json or sub.source_code_snapshot),
                error=sub.error_message,
                created_at=sub.created_at,
            )
        )
    return result


# Route appelee en polling par le front pour suivre l'avancement de l'analyse
@router.get("/submissions/{submission_id}", response_model=SubmissionStateResponse)
def get_submission(submission_id: str, db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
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


# Inspection manuelle du code clone de l'etudiant (STRICTEMENT reservee a l'enseignant)
# Fonctionne aussi pour les soumissions en echec (failed / erreur syntaxe / timeout) !
@router.get("/submissions/{submission_id}/files", response_model=SubmissionFilesResponse)
def get_submission_files(
    submission_id: str,
    x_teacher_pin: str | None = Header(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    is_teacher_jwt = current_user is not None and current_user.role == "teacher"
    is_valid_pin = x_teacher_pin is not None and x_teacher_pin == TEACHER_PIN

    if not is_teacher_jwt and not is_valid_pin:
        raise HTTPException(
            status_code=403,
            detail="Accès réservé à l'enseignant pour l'inspection du code étudiant.",
        )

    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")

    assignment = db.get(Assignment, sub.assignment_id)
    if is_teacher_jwt and assignment and assignment.teacher_id and assignment.teacher_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez inspecter que le code des TP de vos propres classes.",
        )

    target_file = assignment.challenge_target_file if assignment else "main.py"
    raw_files: dict[str, str] = {}
    if sub.files_snapshot_json:
        try:
            parsed = json.loads(sub.files_snapshot_json)
            if isinstance(parsed, dict):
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


# Renvoie les 3 questions a l'etudiant (avec l'extrait exact du code, sans jamais envoyer correct_answer !)
@router.get("/submissions/{submission_id}/questions", response_model=list[QuestionPublic])
def get_questions(submission_id: str, db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    if sub.status != "ready":
        raise HTTPException(status_code=409, detail=f"Questions non disponibles (statut : {sub.status}).")

    result: list[QuestionPublic] = []
    for q in sub.questions:
        snippet, start_line = _extract_function_snippet(
            sub.source_code_snapshot, q.target_function, q.target_lineno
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
def submit_answers(submission_id: str, payload: AnswersSubmit, db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    if sub.status != "ready":
        raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

    # Interdit toute modification une fois les reponses validees
    if any(q.answer is not None for q in sub.questions):
        raise HTTPException(
            status_code=409,
            detail="Vos réponses ont déjà été enregistrées et verrouillées. Il n'est plus possible de les modifier.",
        )

    questions_map: dict[str, Question] = {q.id: q for q in sub.questions}
    answered = 0
    correct = 0

    for item in payload.answers:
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

    db.commit()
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
def get_challenge(submission_id: str, db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    assignment = db.get(Assignment, sub.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="TP introuvable.")

    if sub.challenge_started_at is None:
        sub.challenge_started_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(sub)

    remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)

    return ChallengeResponse(
        prompt=assignment.challenge_prompt,
        target_file=assignment.challenge_target_file,
        starter_code=sub.challenge_submitted_code or sub.source_code_snapshot or "",
        time_limit_seconds=CHALLENGE_TIME_LIMIT_SECONDS,
        remaining_seconds=remaining,
        expired=(remaining <= 0),
    )


# Soumission du code modifie -> ChallengeEvaluatorAgent lance les tests caches (sans fuite de logs)
@router.post("/submissions/{submission_id}/challenge", response_model=ChallengeResult)
def submit_challenge(submission_id: str, payload: ChallengeSubmit, db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")
    if sub.status != "ready":
        raise HTTPException(status_code=409, detail=f"Soumission non prête (statut : {sub.status}).")

    if sub.challenge_started_at is not None:
        remaining = _compute_challenge_remaining_seconds(sub.challenge_started_at)
        if remaining <= 0:
            raise HTTPException(
                status_code=409,
                detail="Le temps imparti pour le défi de modification est écoulé.",
            )

    assignment = db.get(Assignment, sub.assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="TP introuvable.")

    target_image = (
        assignment.docker_image
        if (assignment.image_status == "ready" and assignment.docker_image)
        else None
    )
    challenge_agent = ChallengeEvaluatorAgent(get_language_adapter(docker_image=target_image))
    res, trace = challenge_agent.evaluate(
        modified_code=payload.code,
        target_file=assignment.challenge_target_file,
        hidden_tests_dir=Path(assignment.hidden_tests_path),
    )

    passed_count = res.get("passed", 0)
    total_count = res.get("total", 0)
    sub.challenge_submitted_code = payload.code
    sub.challenge_passed = passed_count
    sub.challenge_total = total_count
    record_agent_trace(sub, trace)
    db.commit()

    return ChallengeResult(
        passed=(total_count > 0 and passed_count == total_count),
        tests_passed=passed_count,
        tests_total=total_count,
    )


# Genere et renvoie le rapport complet via DiagnosticScoringAgent (fonctionne aussi pour failed)
@router.get("/submissions/{submission_id}/report", response_model=ReportResponse)
def get_report(submission_id: str, db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Soumission introuvable.")

    diagnostic_agent = DiagnosticScoringAgent(get_llm_client())
    report = diagnostic_agent.build_report(db, sub)
    details = [
        QuestionDetailReport(
            question_id=q.id,
            target=QuestionTarget(
                file=q.target_file, function=q.target_function, lineno=q.target_lineno
            ),
            correct=bool(q.answer.is_correct) if q.answer else False,
            expected=q.correct_answer,
            given=q.answer.given_answer if q.answer else "",
            evidence=q.execution_evidence,
            computed_by=q.computed_by,
        )
        for q in sub.questions
    ]

    return ReportResponse(
        report_id=report.id,
        submission_id=sub.id,
        student_name=sub.student_name,
        status=sub.status,
        error=sub.error_message,
        scores=ReportScores(
            tests=report.score_tests,
            questions=report.score_questions,
            challenge=report.score_challenge,
            total=report.score_total,
        ),
        details=details,
        explanation=report.explanation_text,
        refactor_suggestions=json.loads(report.refactor_suggestions_json),
        flags=json.loads(report.flags_json),
        teacher_validation=report.teacher_validation,
        teacher_note=report.teacher_note,
        agent_trace=_parse_agent_trace(sub.agent_trace_json),
    )


# Validation finale reservee au prof (JWT enseignant OU header X-Teacher-Pin)
@router.post("/reports/{report_id}/validate")
def validate_report(
    report_id: str,
    payload: TeacherValidationRequest,
    x_teacher_pin: str | None = Header(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    is_teacher_jwt = current_user is not None and current_user.role == "teacher"
    is_valid_pin = x_teacher_pin is not None and x_teacher_pin == TEACHER_PIN

    if not is_teacher_jwt and not is_valid_pin:
        raise HTTPException(
            status_code=403,
            detail="Accès réservé à l'enseignant (JWT enseignant ou header X-Teacher-Pin valide requis).",
        )

    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Rapport introuvable.")

    # Si l'enseignant est connecte en JWT, on verifie que le TP lui appartient bien
    if is_teacher_jwt and report.submission:
        assignment = db.get(Assignment, report.submission.assignment_id)
        if assignment and assignment.teacher_id and assignment.teacher_id != current_user.id:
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
