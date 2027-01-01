"""Route API protegee pour la Skills Heatmap et le plan de remediation d'une classe."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth.security import require_teacher
from app.db.database import get_db
from app.db.models import Assignment, ClassRoom, Question, Submission, User
from app.reports.skills_heatmap import build_skills_heatmap

router = APIRouter(prefix="/api", tags=["Skills Heatmap"])

SkillStatus = Literal["mastered", "developing", "at_risk", "not_evaluated"]
RemediationPriority = Literal["high", "medium"]


class SkillFilterClassOut(BaseModel):
    id: str
    code: str
    name: str


class SkillFilterAssignmentOut(BaseModel):
    id: str
    title: str
    class_code: str


class SkillColumnOut(BaseModel):
    skill_id: str
    label: str
    description: str
    evaluated_students: int
    not_evaluated_students: int
    mastered_count: int
    developing_count: int
    at_risk_count: int
    average_score: float | None = None
    status: SkillStatus
    status_label: str


class SkillCellOut(BaseModel):
    skill_id: str
    label: str
    score: float | None = None
    status: SkillStatus
    status_label: str
    passed_count: int
    total_count: int
    evidence_summary: str


class StudentSkillRowOut(BaseModel):
    student_key: str
    student_name: str
    submission_count: int
    average_score: float | None = None
    evaluated_skills_count: int
    weak_skills: list[str] = Field(default_factory=list)
    skills: dict[str, SkillCellOut] = Field(default_factory=dict)


class RemediationItemOut(BaseModel):
    skill_id: str
    label: str
    priority: RemediationPriority
    priority_label: str
    average_score: float
    evaluated_students: int
    affected_students_count: int
    at_risk_students: list[str] = Field(default_factory=list)
    developing_students: list[str] = Field(default_factory=list)
    diagnosis: str
    recommended_actions: list[str] = Field(default_factory=list)


class SkillsHeatmapResponse(BaseModel):
    class_code: str | None = None
    assignment_id: str | None = None
    available_classes: list[SkillFilterClassOut] = Field(default_factory=list)
    available_assignments: list[SkillFilterAssignmentOut] = Field(default_factory=list)
    total_submissions: int
    total_students: int
    evaluated_skills_count: int
    overall_average_score: float | None = None
    columns: list[SkillColumnOut] = Field(default_factory=list)
    rows: list[StudentSkillRowOut] = Field(default_factory=list)
    remediation_plan: list[RemediationItemOut] = Field(default_factory=list)


@router.get("/analytics/class/skills-heatmap", response_model=SkillsHeatmapResponse)
def get_class_skills_heatmap(
    class_code: str | None = Query(default=None, max_length=40),
    assignment_id: str | None = Query(default=None, max_length=50),
    teacher: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    """Renvoie la cartographie des competences et le plan de remediation pour l'enseignant connecte.

    Isolation stricte : seules les classes, TP et soumissions appartenant a `teacher.id`
    sont interroges et retournes, meme lorsqu'un `class_code` ou `assignment_id` tiers est passe.
    """
    class_code_norm = class_code.strip().upper() if class_code and class_code.strip() else None
    assignment_id_norm = assignment_id.strip() if assignment_id and assignment_id.strip() else None

    available_classes_rows = db.scalars(
        select(ClassRoom)
        .where(ClassRoom.teacher_id == teacher.id)
        .order_by(ClassRoom.code.asc())
    ).all()

    assignments_stmt = (
        select(Assignment)
        .outerjoin(ClassRoom, Assignment.class_id == ClassRoom.id)
        .where(
            Assignment.teacher_id == teacher.id,
            or_(Assignment.class_id.is_(None), ClassRoom.teacher_id == teacher.id),
        )
        .order_by(Assignment.class_code.asc(), Assignment.id.asc())
    )
    if class_code_norm:
        assignments_stmt = assignments_stmt.where(
            func.upper(Assignment.class_code) == class_code_norm
        )
    available_assignments_rows = db.scalars(assignments_stmt).all()

    subs_stmt = (
        select(Submission)
        .join(Assignment, Submission.assignment_id == Assignment.id)
        .outerjoin(ClassRoom, Assignment.class_id == ClassRoom.id)
        .where(
            Assignment.teacher_id == teacher.id,
            or_(Assignment.class_id.is_(None), ClassRoom.teacher_id == teacher.id),
        )
        .options(selectinload(Submission.questions).selectinload(Question.answer))
    )
    if class_code_norm:
        subs_stmt = subs_stmt.where(func.upper(Assignment.class_code) == class_code_norm)
    if assignment_id_norm:
        subs_stmt = subs_stmt.where(Submission.assignment_id == assignment_id_norm)

    submissions = list(db.scalars(subs_stmt).unique().all())
    heatmap = build_skills_heatmap(submissions)

    return SkillsHeatmapResponse(
        class_code=class_code_norm,
        assignment_id=assignment_id_norm,
        available_classes=[
            SkillFilterClassOut(id=c.id, code=c.code, name=c.name)
            for c in available_classes_rows
        ],
        available_assignments=[
            SkillFilterAssignmentOut(id=a.id, title=a.title, class_code=a.class_code)
            for a in available_assignments_rows
        ],
        **heatmap,
    )
