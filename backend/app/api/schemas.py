from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

SubmissionStatus = Literal["queued", "testing", "analyzing", "ready", "failed"]


class TestCaseSpec(BaseModel):
    name: str = ""
    function: str = Field(min_length=1, max_length=120)
    args: list[Any] = Field(default_factory=list)
    expected: Any
    is_exception: bool = False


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
    public_test_cases: list[TestCaseSpec] = []
    hidden_test_cases_count: int = 0
    dependencies: list[str] = []
    docker_image: str = "codecheck-runner:latest"
    image_status: str = "ready"
    image_build_log: str | None = None
    allow_self_audit: bool = False


class AssignmentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str | None = Field(default=None, max_length=50)
    class_code: str = Field(default="L3GL-ISI", min_length=2, max_length=40)
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=10_000)
    instructions: str = Field(default="", max_length=100_000)
    language: str = Field(default="python", min_length=1, max_length=30)
    challenge_target_file: str = Field(default="stats.py", min_length=1, max_length=120)
    challenge_prompt: str = Field(default="", max_length=20_000)
    public_test_cases: list[TestCaseSpec] = Field(default_factory=list, max_length=100)
    hidden_test_cases: list[TestCaseSpec] = Field(default_factory=list, max_length=100)
    dependencies: list[str] = Field(default_factory=list, max_length=30)
    allow_self_audit: bool = False


class SubmissionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    assignment_id: str = Field(min_length=1, max_length=50)
    repo_url: str = Field(min_length=1, max_length=500)
    student_name: str = Field(default="", max_length=120)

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
    question_id: str = Field(min_length=1, max_length=64)
    answer: str = Field(max_length=2000)


class AnswersSubmit(BaseModel):
    answers: list[AnswerItem] = Field(max_length=50)


class AnswersSubmittedResponse(BaseModel):
    submission_id: str
    answered: int
    correct: int
    total: int


class ChallengeResponse(BaseModel):
    prompt: str
    target_file: str
    language: str = "python"
    starter_code: str
    time_limit_seconds: int = 60
    remaining_seconds: int = 60
    expired: bool = False
    attempts_used: int = 0
    max_attempts: int = 3
    bug_hunt_active: bool = False


class ChallengeSubmit(BaseModel):
    code: str = Field(max_length=200_000)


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


class ExaminerPendingQuestion(BaseModel):
    id: str
    proof_key: str
    function: str
    file: str
    lineno: int = 1
    question: str
    choices: list[str] = []
    free_text: bool = False
    reason: str = ""
    code_snippet: str = ""
    start_lineno: int = 1


class ExaminerHistoryItem(BaseModel):
    id: str
    function: str
    file: str
    lineno: int = 1
    question: str
    given: str
    free_text: bool = False
    free_text_note: str = ""
    is_correct: bool | None = None
    expected: str = ""
    evidence: str | None = None
    reason: str = ""


class ExaminerStateResponse(BaseModel):
    submission_id: str
    status: Literal["in_progress", "concluded"]
    step_count: int
    max_steps: int
    min_questions: int
    questions_answered: int
    pending_question: ExaminerPendingQuestion | None = None
    history: list[ExaminerHistoryItem] = []
    bilan: str = ""


class ExaminerAnswerSubmit(BaseModel):
    answer: str = Field(min_length=1, max_length=1000)
    free_text_note: str = Field(default="", max_length=1000)


class OralSheetPoint(BaseModel):
    file: str
    function: str
    lineno: int = 1
    evidence: str
    issue: str
    suggested_question: str


class FreeTextAnswerItem(BaseModel):
    function: str
    lineno: int = 1
    question: str
    answer: str
    note: str = ""
    evidence: str | None = None


class OralSheetOut(BaseModel):
    duration_minutes: int = 2
    summary: str
    points: list[OralSheetPoint] = []
    free_text_answers: list[FreeTextAnswerItem] = []


class ClassMissedCase(BaseModel):
    function: str
    case: str
    missed_count: int


class ClassAnalyticsResponse(BaseModel):
    total_submissions: int
    completed_evaluations: int
    average_score: float | None = None
    oral_review_recommended_count: int
    most_missed_cases: list[ClassMissedCase] = []


class RequirementTestResultOut(BaseModel):
    test: str
    outcome: str
    error: str | None = None


class RequirementCoverageCountsOut(BaseModel):
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    unknown: int = 0


class RequirementCoverageItemOut(BaseModel):
    id: str
    title: str
    verifiable: bool = True
    status: Literal["verified", "failed", "unverified"]
    label: str
    reason: str = ""
    tests: list[RequirementTestResultOut] = []
    missing_tests: list[str] = []
    counts: RequirementCoverageCountsOut = Field(default_factory=RequirementCoverageCountsOut)


class CoverageSummaryOut(BaseModel):
    total: int = 0
    verified: int = 0
    failed: int = 0
    unverified: int = 0


class ReportResponse(BaseModel):
    report_id: str
    submission_id: str
    student_name: str
    status: SubmissionStatus = "ready"
    evaluation_complete: bool = True
    error: str | None = None
    scores: ReportScores
    details: list[QuestionDetailReport]
    explanation: str
    refactor_suggestions: list[str]
    flags: list[str]
    teacher_validation: str | None = None
    teacher_note: str | None = None
    agent_trace: list[AgentTraceItem] = []
    oral_sheet: OralSheetOut | None = None
    requirements_coverage: list[RequirementCoverageItemOut] = []
    coverage_summary: CoverageSummaryOut | None = None
    vscode_typing_proof: dict[str, Any] | None = None
    exam_telemetry: dict[str, Any] | None = None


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
    teacher_note: str = Field(default="", max_length=2000)


class TutorChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class TutorChatRequest(BaseModel):
    submission_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    history: list[TutorChatMessage] = Field(default_factory=list, max_length=20)
    language: Literal["fr", "en", "wo"] = "fr"


class TutorChatResponse(BaseModel):
    answer: str
    used_remote_llm: bool = True


class TutorStatusResponse(BaseModel):
    allowed: bool
    reason: str = ""
    submission_id: str
    assignment_id: str
    assignment_title: str = ""
    score_total: float | None = None
    evaluation_complete: bool = False
