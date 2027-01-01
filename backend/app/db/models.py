from datetime import date, datetime, timezone
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# LONGTEXT sous MySQL/MariaDB (evite la troncature a 64 Ko sur les gros depots), Text sous SQLite
LONG_TEXT = Text().with_variant(LONGTEXT, "mysql").with_variant(LONGTEXT, "mariadb")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# Table des utilisateurs : etudiants (GitHub OAuth) et enseignants (Email + Mot de passe)
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default="student")  # "student" | "teacher"
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(180), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    github_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    github_login: Mapped[str | None] = mapped_column(String(100), nullable=True)
    github_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    classes: Mapped[list["ClassRoom"]] = relationship(back_populates="teacher")


# Table des classes (un enseignant possede ses classes pour isoler les TP et soumissions)
class ClassRoom(Base):
    __tablename__ = "classes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    teacher_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    teacher: Mapped["User"] = relationship(back_populates="classes")


# Table des TP (chaque TP appartient a une classe / un prof)
class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    class_id: Mapped[str | None] = mapped_column(
        ForeignKey("classes.id", ondelete="SET NULL"), nullable=True
    )
    teacher_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    class_code: Mapped[str] = mapped_column(String(40))
    teacher_name: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(30), default="python")
    public_tests_path: Mapped[str] = mapped_column(String(300))
    hidden_tests_path: Mapped[str] = mapped_column(String(300))
    challenge_prompt: Mapped[str] = mapped_column(Text)
    challenge_target_file: Mapped[str] = mapped_column(String(120))
    # Cas de test evalues cote serveur via run_probe (valeurs attendues jamais envoyees dans Docker !)
    public_test_cases_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    hidden_test_cases_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    # Dependances PyPI et image Docker construite dynamiquement pour ce TP
    dependencies_json: Mapped[str] = mapped_column(Text, default="[]")
    docker_image: Mapped[str] = mapped_column(String(160), default="codecheck-runner:latest")
    image_status: Mapped[str] = mapped_column(String(20), default="ready")
    image_build_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Option prof : autoriser le Mode Audit Autonome avant rendu (0 % faux positifs pour PFE/projets longs)
    allow_self_audit: Mapped[bool] = mapped_column(Boolean, default=False)
    # Exigences du cahier des charges & tests pytest generes/valides par l'enseignant
    requirements_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    generated_tests_code: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    generated_tests_mapping_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    tests_validation_status: Mapped[str] = mapped_column(String(20), default="none")
    tests_validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# Table des soumissions d'etudiants (1 TP -> 0..* soumissions)
class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"))
    student_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    student_name: Mapped[str] = mapped_column(String(120))
    repo_url: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # On garde une copie du fichier cible pour l'afficher dans l'editeur du defi
    source_code_snapshot: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    # Snapshot multi-fichiers capture avant les tests pour inspection manuelle par le prof
    files_snapshot_json: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    # Journal structure des etapes du systeme multi-agent
    agent_trace_json: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    # Etat persiste de l'Agent Examinateur adaptatif (boucle executer/interroger/conclure)
    examiner_state_json: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)

    tests_passed: Mapped[int] = mapped_column(Integer, default=0)
    tests_total: Mapped[int] = mapped_column(Integer, default=0)
    tests_raw_json: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)

    challenge_submitted_code: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    challenge_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    challenge_attempts: Mapped[int] = mapped_column(Integer, default=0)
    challenge_passed: Mapped[int] = mapped_column(Integer, default=0)
    challenge_total: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    questions: Mapped[list["Question"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )
    report: Mapped["Report | None"] = relationship(
        back_populates="submission", uselist=False, cascade="all, delete-orphan"
    )


# Table des questions posees sur le code de l'etudiant (1 soumission -> 0..* questions)
class Question(Base):
    __tablename__ = "questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(40))
    target_file: Mapped[str] = mapped_column(String(120))
    target_function: Mapped[str] = mapped_column(String(120))
    target_lineno: Mapped[int] = mapped_column(Integer, default=1)
    prompt_text: Mapped[str] = mapped_column(Text)
    choices_json: Mapped[str] = mapped_column(Text)
    # Reste uniquement cote serveur (jamais renvoyee dans GET /questions)
    correct_answer: Mapped[str] = mapped_column(Text)
    execution_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_by: Mapped[str] = mapped_column(String(30), default="execution")

    submission: Mapped["Submission"] = relationship(back_populates="questions")
    answer: Mapped["Answer | None"] = relationship(
        back_populates="question", uselist=False, cascade="all, delete-orphan"
    )


# Reponse de l'etudiant a une question (UNIQUE sur question_id -> relation 1 a 0..1)
class Answer(Base):
    __tablename__ = "answers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), unique=True
    )
    given_answer: Mapped[str] = mapped_column(Text)
    is_correct: Mapped[bool] = mapped_column(Boolean)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    question: Mapped["Question"] = relationship(back_populates="answer")


# Rapport final pour l'enseignant (UNIQUE sur submission_id -> relation 1 a 0..1)
class Report(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), unique=True
    )
    score_tests: Mapped[float] = mapped_column(Float)
    score_questions: Mapped[float] = mapped_column(Float)
    score_challenge: Mapped[float] = mapped_column(Float)
    score_total: Mapped[float] = mapped_column(Float)
    flags_json: Mapped[str] = mapped_column(Text, default="[]")
    explanation_text: Mapped[str] = mapped_column(Text, default="")
    refactor_suggestions_json: Mapped[str] = mapped_column(Text, default="[]")

    # Validation humaine finale par le prof
    teacher_validation: Mapped[str | None] = mapped_column(String(30), nullable=True)
    teacher_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    submission: Mapped["Submission"] = relationship(back_populates="report")


# Mode Audit de Projet Autonome (upload dossier/ZIP + cahier des charges + securite + correctif)
class ProjectAudit(Base):
    __tablename__ = "project_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    project_name: Mapped[str] = mapped_column(String(160))
    source_type: Mapped[str] = mapped_column(String(30), default="upload")  # "upload" | "demo" | "github"
    specs_text: Mapped[str] = mapped_column(LONG_TEXT, default="")
    files_snapshot_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    result_json: Mapped[str] = mapped_column(LONG_TEXT, default="{}")
    agent_trace_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    overall_score: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Empreinte legere enregistree a chaque Audit Autonome pour correlation anti-triche TP (0 LLM)
class AuditFingerprint(Base):
    __tablename__ = "audit_fingerprints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    audit_id: Mapped[str] = mapped_column(ForeignKey("project_audits.id", ondelete="CASCADE"))
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    ast_hash: Mapped[str] = mapped_column(String(64), default="")
    canonical_ast: Mapped[str] = mapped_column(LONG_TEXT, default="")
    signatures_json: Mapped[str] = mapped_column(Text, default="[]")
    spec_ngrams_json: Mapped[str] = mapped_column(LONG_TEXT, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Preuves de correctifs executes sur copie isolee sans jamais alterer la note officielle (#12)
class FixProof(Base):
    __tablename__ = "fix_proofs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    submission_id: Mapped[str | None] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), nullable=True
    )
    audit_id: Mapped[str | None] = mapped_column(
        ForeignKey("project_audits.id", ondelete="CASCADE"), nullable=True
    )
    author_user_id: Mapped[str] = mapped_column(String(36))
    author_role: Mapped[str] = mapped_column(String(20), default="student")
    patched_files_json: Mapped[str] = mapped_column(LONG_TEXT, default="{}")
    unified_diff: Mapped[str] = mapped_column(LONG_TEXT, default="")
    before_passed: Mapped[int] = mapped_column(Integer, default=0)
    before_total: Mapped[int] = mapped_column(Integer, default=0)
    after_passed: Mapped[int] = mapped_column(Integer, default=0)
    after_total: Mapped[int] = mapped_column(Integer, default=0)
    security_fixed_count: Mapped[int] = mapped_column(Integer, default=0)
    is_proven_green: Mapped[bool] = mapped_column(Boolean, default=False)
    execution_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Sessions VS Code Compagnon persistees pour garantie d'usage unique (anti-rejeu HMAC — A11)
class CompanionSession(Base):
    __tablename__ = "companion_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    assignment_id: Mapped[str] = mapped_column(String(50))
    issued_at: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[int] = mapped_column(Integer)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submission_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SandboxUsage(Base):
    __tablename__ = "sandbox_usage"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    usage_date: Mapped[date] = mapped_column(Date, primary_key=True)
    executions: Mapped[int] = mapped_column(Integer, default=0)


class GitHubWebhookMapping(Base):
    __tablename__ = "github_webhook_mappings"

    repository_full_name: Mapped[str] = mapped_column(String(300), primary_key=True)
    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE")
    )
    student_github_login: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
