from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, field_validator

SubmissionStatus = Literal["queued", "testing", "analyzing", "ready", "failed"]


class AssignmentOut(BaseModel):
    id: str
    class_code: str
    teacher_name: str
    title: str
    language: str
    challenge_target_file: str
    description: str | None = None
    instructions: str | None = None
    challenge_prompt: str | None = None
    dependencies: list[str] = []
    docker_image: str = "codecheck-runner:latest"
    image_status: str = "ready"
    image_build_log: str | None = None


class AssignmentCreate(BaseModel):
    id: str | None = Field(default=None, max_length=50)
    class_code: str = Field(default="L3GL-ISI", min_length=2, max_length=40)
    title: str = Field(min_length=3, max_length=200)
    description: str = ""
    instructions: str = ""
    language: str = "python"
    challenge_target_file: str = "stats.py"
    challenge_prompt: str = ""
    dependencies: list[str] = Field(default_factory=list)


class SubmissionCreate(BaseModel):
    assignment_id: str
    repo_url: str
    student_name: str = ""

    @field_validator("repo_url")
    @classmethod
    def validate_repo_url(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned.startswith("https://github.com/") or cleaned.startswith("local://"):
            return cleaned
        raise ValueError(
            "L'URL du dépôt doit commencer par https://github.com/ (ou local:// en mode démo)."
        )


class SubmissionCreated(BaseModel):
    submission_id: str
    status: SubmissionStatus


class SubmissionStateResponse(BaseModel):
    submission_id: str
    assignment_id: str
    student_name: str
    repo_url: str
    status: SubmissionStatus
    tests_passed: int
    tests_total: int
    answers_locked: bool = False
    error: str | None = None
    created_at: datetime


class SubmissionListItem(BaseModel):
    submission_id: str
    assignment_id: str
    class_code: str | None = None
    student_name: str
    status: SubmissionStatus
    tests_passed: int
    tests_total: int
    score_total: float | None = None
    flags: list[str] = []
    teacher_validation: str | None = None
    has_code_snapshot: bool = False
    error: str | None = None
    created_at: datetime


class QuestionTarget(BaseModel):
    file: str
    function: str
    lineno: int = 1


class QuestionPublic(BaseModel):
    """Schema renvoye au navigateur : correct_answer est STRICTEMENT absente."""

    question_id: str
    type: str
    target: QuestionTarget
    text: str
    choices: list[str]
    computed_by: str
    code_snippet: str = ""
    start_lineno: int = 1


class AnswerItem(BaseModel):
    question_id: str
    answer: str


class AnswersSubmit(BaseModel):
    answers: list[AnswerItem]


class AnswersSubmittedResponse(BaseModel):
    submission_id: str
    answered: int
    correct: int
    total: int


class ChallengeResponse(BaseModel):
    prompt: str
    target_file: str
    starter_code: str
    time_limit_seconds: int = 600
    remaining_seconds: int = 600
    expired: bool = False


class ChallengeSubmit(BaseModel):
    code: str


class ChallengeResult(BaseModel):
    passed: bool
    tests_passed: int
    tests_total: int


class ReportScores(BaseModel):
    tests: float
    questions: float
    challenge: float
    total: float


class QuestionDetailReport(BaseModel):
    question_id: str
    target: QuestionTarget
    correct: bool
    expected: str
    given: str
    evidence: str | None = None
    computed_by: str


class AgentTraceItem(BaseModel):
    agent: str
    role: str
    action: str
    status: str
    duration_ms: int
    summary: str
    uses_llm: bool = False
    timestamp: str | None = None


class ReportResponse(BaseModel):
    report_id: str
    submission_id: str
    student_name: str
    status: SubmissionStatus = "ready"
    error: str | None = None
    scores: ReportScores
    details: list[QuestionDetailReport]
    explanation: str
    refactor_suggestions: list[str]
    flags: list[str]
    teacher_validation: str | None = None
    teacher_note: str | None = None
    agent_trace: list[AgentTraceItem] = []


class CodeFileItem(BaseModel):
    path: str
    content: str
    lines: int


class SubmissionFilesResponse(BaseModel):
    submission_id: str
    assignment_id: str
    student_name: str
    repo_url: str
    status: SubmissionStatus
    error: str | None = None
    target_file: str
    files: list[CodeFileItem]
    challenge_submitted_code: str | None = None


class TeacherValidationRequest(BaseModel):
    decision: Literal["approved", "oral_review_needed", "adjusted"]
    teacher_note: str = ""
