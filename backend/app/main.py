import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.api.audit_routes import router as audit_router
from app.api.companion_routes import router as companion_router
from app.api.desktop_routes import router as desktop_router
from app.api.fix_proof_routes import router as fix_proof_router
from app.api.mcp_routes import router as mcp_router
from app.api.oral_bughunt_routes import router as oral_bughunt_router
from app.api.routes import router as api_router
from app.api.skills_routes import router as skills_router
from app.api.system_routes import router as system_router
from app.api.trace_routes import router as trace_router
from app.api.webhook_routes import router as webhook_router
from app.auth.routes import router as auth_router
from app.auth.rate_limit import limiter
from app.auth.security import hash_password
from app.config import (
    ALLOW_DEMO_AUTH,
    ASSIGNMENTS_DIR,
    DEMO_TEACHER_PASSWORD as CONFIG_DEMO_PASSWORD,
    FRONTEND_ORIGIN,
    JWT_SECRET,
    TEACHER_INVITE_CODE,
    validate_production_config,
)
from app.db.database import SessionLocal, engine
from app.db.models import Assignment, ClassRoom, User
from app.observability import (
    CorrelationIdMiddleware,
    MetricsMiddleware,
    configure_logging,
)

configure_logging()
import logging
logger = logging.getLogger("codecheck")

DEMO_TEACHER_EMAIL = "prof@isi.sn"
DEMO_TEACHER_PASSWORD = CONFIG_DEMO_PASSWORD


# Charge le compte prof de demo, la classe par defaut et les TP du dossier assignments/
def seed_default_assignments() -> None:
    with SessionLocal() as db:
        # 1. Enseignant de demonstration par defaut (email + mot de passe, tolerant au multi-worker — A74)
        demo_teacher = db.scalar(select(User).where(User.email == DEMO_TEACHER_EMAIL))
        if demo_teacher is None:
            try:
                with db.begin_nested():
                    demo_teacher = User(
                        id=str(uuid.uuid4()),
                        role="teacher",
                        full_name="Prof. Diop (Démo)",
                        email=DEMO_TEACHER_EMAIL,
                        password_hash=hash_password(DEMO_TEACHER_PASSWORD),
                    )
                    db.add(demo_teacher)
                    db.flush()
            except IntegrityError:
                demo_teacher = db.scalar(select(User).where(User.email == DEMO_TEACHER_EMAIL))
        if demo_teacher is None:
            return

        # 2. Chargement des TP depuis assignments/ (ex: tp1)
        if ASSIGNMENTS_DIR.exists():
            for tp_dir in ASSIGNMENTS_DIR.iterdir():
                defi_file = tp_dir / "defi.json"
                if not (tp_dir.is_dir() and defi_file.exists()):
                    continue
                cfg = json.loads(defi_file.read_text(encoding="utf-8"))

                class_code = cfg["class_code"]
                classroom = db.scalar(select(ClassRoom).where(ClassRoom.code == class_code))
                if classroom is None:
                    try:
                        with db.begin_nested():
                            classroom = ClassRoom(
                                id=str(uuid.uuid4()),
                                code=class_code,
                                name=f"Classe {class_code} — ISI",
                                teacher_id=demo_teacher.id,
                            )
                            db.add(classroom)
                            db.flush()
                    except IntegrityError:
                        classroom = db.scalar(select(ClassRoom).where(ClassRoom.code == class_code))
                if classroom is None:
                    continue

                enonce_file = tp_dir / "enonce.md"
                enonce_text = enonce_file.read_text(encoding="utf-8") if enonce_file.exists() else ""

                existing_tp = db.get(Assignment, cfg["id"])
                pub_cases_json = json.dumps(cfg.get("public_test_cases", []), ensure_ascii=False)
                hid_cases_json = json.dumps(cfg.get("hidden_test_cases", []), ensure_ascii=False)
                if existing_tp is None:
                    try:
                        with db.begin_nested():
                            db.add(
                                Assignment(
                                    id=cfg["id"],
                                    class_id=classroom.id,
                                    teacher_id=demo_teacher.id,
                                    class_code=class_code,
                                    teacher_name=cfg["teacher_name"],
                                    title=cfg["title"],
                                    description=cfg.get("description") or cfg["title"],
                                    instructions=enonce_text or cfg["challenge_prompt"],
                                    language=cfg.get("language", "python"),
                                    public_tests_path=str((tp_dir / "tests_publics").resolve()),
                                    hidden_tests_path=str((tp_dir / "tests_caches").resolve()),
                                    challenge_prompt=cfg["challenge_prompt"],
                                    challenge_target_file=cfg["challenge_target_file"],
                                    public_test_cases_json=pub_cases_json,
                                    hidden_test_cases_json=hid_cases_json,
                                )
                            )
                            db.flush()
                    except IntegrityError:
                        existing_tp = db.get(Assignment, cfg["id"])
                if existing_tp is not None:
                    if existing_tp.teacher_id is None:
                        existing_tp.teacher_id = demo_teacher.id
                        existing_tp.class_id = classroom.id
                    if (not existing_tp.public_test_cases_json or existing_tp.public_test_cases_json == "[]") and cfg.get("public_test_cases"):
                        existing_tp.public_test_cases_json = pub_cases_json
                    if (not existing_tp.hidden_test_cases_json or existing_tp.hidden_test_cases_json == "[]") and cfg.get("hidden_test_cases"):
                        existing_tp.hidden_test_cases_json = hid_cases_json
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def _ensure_schema_columns() -> None:
    """Ajoute en douceur les nouvelles colonnes sur une base MySQL/SQLite deja existante."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())

    is_mysql_like = engine.dialect.name in {"mysql", "mariadb"}

    if "assignments" in tables:
        a_col_info = {c["name"]: str(c.get("type", "")).upper() for c in insp.get_columns("assignments")}
        a_cols = set(a_col_info.keys())
        with engine.begin() as conn:
            if "class_id" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN class_id VARCHAR(36) NULL"))
            if "teacher_id" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN teacher_id VARCHAR(36) NULL"))
            if "description" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN description TEXT NULL"))
            if "instructions" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN instructions TEXT NULL"))
            if "public_test_cases_json" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN public_test_cases_json TEXT NULL"))
            if "hidden_test_cases_json" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN hidden_test_cases_json TEXT NULL"))
            if "dependencies_json" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN dependencies_json TEXT NULL"))
            if "docker_image" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN docker_image VARCHAR(160) NULL"))
            if "image_status" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN image_status VARCHAR(20) NULL"))
            if "image_build_log" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN image_build_log TEXT NULL"))
            if "allow_self_audit" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN allow_self_audit BOOLEAN DEFAULT 0"))
            if "requirements_json" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN requirements_json TEXT NULL"))
            if "generated_tests_code" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN generated_tests_code TEXT NULL"))
            if "generated_tests_mapping_json" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN generated_tests_mapping_json TEXT NULL"))
            if "tests_validation_status" not in a_cols:
                conn.execute(
                    text("ALTER TABLE assignments ADD COLUMN tests_validation_status VARCHAR(20) DEFAULT 'none'")
                )
            if "tests_validated_at" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN tests_validated_at DATETIME NULL"))
            if is_mysql_like:
                for col_name in (
                    "public_test_cases_json",
                    "hidden_test_cases_json",
                    "requirements_json",
                    "generated_tests_code",
                    "generated_tests_mapping_json",
                ):
                    if "LONGTEXT" not in a_col_info.get(col_name, ""):
                        conn.execute(text(f"ALTER TABLE assignments MODIFY COLUMN {col_name} LONGTEXT NULL"))

    if "submissions" in tables:
        s_col_info = {c["name"]: str(c.get("type", "")).upper() for c in insp.get_columns("submissions")}
        s_cols = set(s_col_info.keys())
        with engine.begin() as conn:
            if "student_id" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN student_id VARCHAR(36) NULL"))
            if "challenge_started_at" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN challenge_started_at DATETIME NULL"))
            if "challenge_attempts" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN challenge_attempts INTEGER DEFAULT 0"))
            if "files_snapshot_json" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN files_snapshot_json TEXT NULL"))
            if "agent_trace_json" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN agent_trace_json TEXT NULL"))
            if "examiner_state_json" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN examiner_state_json TEXT NULL"))

            # Sous MySQL/MariaDB, agrandit les colonnes potentiellement volumineuses en LONGTEXT (> 64 Ko)
            if is_mysql_like:
                for col_name in (
                    "source_code_snapshot",
                    "files_snapshot_json",
                    "tests_raw_json",
                    "agent_trace_json",
                    "examiner_state_json",
                    "challenge_submitted_code",
                ):
                    if "LONGTEXT" not in s_col_info.get(col_name, ""):
                        conn.execute(text(f"ALTER TABLE submissions MODIFY COLUMN {col_name} LONGTEXT NULL"))

    if is_mysql_like:
        if "questions" in tables:
            q_info = {c["name"]: str(c.get("type", "")).upper() for c in insp.get_columns("questions")}
            if "TEXT" not in q_info.get("correct_answer", ""):
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE questions MODIFY COLUMN correct_answer TEXT NOT NULL"))
        if "answers" in tables:
            ans_info = {c["name"]: str(c.get("type", "")).upper() for c in insp.get_columns("answers")}
            if "TEXT" not in ans_info.get("given_answer", ""):
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE answers MODIFY COLUMN given_answer TEXT NOT NULL"))


def _run_alembic_migrations() -> None:
    from alembic import command
    from alembic.config import Config

    from app.config import DATABASE_URL
    from app.db.models import Base

    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
    tables = set(inspect(engine).get_table_names())
    if tables and "alembic_version" not in tables:
        Base.metadata.create_all(bind=engine)
        _ensure_schema_columns()
        command.stamp(cfg, "head")
    else:
        command.upgrade(cfg, "head")
        # Garantit la creation des tables ajoutees apres un stamp initial (ex. revoked_tokens, companion_sessions)
        Base.metadata.create_all(bind=engine)
        _ensure_schema_columns()


# Initialise les tables MySQL et les donnees de depart au lancement du serveur
@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_production_config()
    _run_alembic_migrations()
    seed_default_assignments()
    if JWT_SECRET == "codecheck-dev-secret-change-me-2026":
        logger.warning(
            "SECURITE : JWT_SECRET utilise encore la valeur par defaut ! Definissez un secret fort dans backend/.env."
        )
    if TEACHER_INVITE_CODE == "ISI-TEACHER-2026":
        logger.warning(
            "SECURITE : TEACHER_INVITE_CODE utilise encore la valeur par defaut ! Changez-le dans backend/.env."
        )
    if ALLOW_DEMO_AUTH:
        logger.warning(
            "SECURITE : ALLOW_DEMO_AUTH=true est actif (connexion etudiant demo sans OAuth). Desactivez-le hors demo."
        )
    if DEMO_TEACHER_PASSWORD == "CodeCheck2026!":
        logger.warning(
            "SECURITE : DEMO_TEACHER_PASSWORD utilise encore la valeur par defaut ! Changez-le dans backend/.env."
        )
    logger.info("CodeCheck API demarree (tables creees, prof demo et TP1 prets).")
    yield


app = FastAPI(
    title="CodeCheck API",
    version="1.0.0",
    description="API backend du projet CodeCheck — Hackathon ISI Génie Logiciel.",
    lifespan=lifespan,
)

app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(MetricsMiddleware)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# Autorise le frontend React (localhost:5173) a appeler l'API
allowed_origins = list(
    dict.fromkeys(
        [
            FRONTEND_ORIGIN,
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
        ]
    )
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(auth_router)
app.include_router(api_router)
app.include_router(audit_router)
app.include_router(oral_bughunt_router)
app.include_router(mcp_router)
app.include_router(system_router)
app.include_router(trace_router)
app.include_router(fix_proof_router)
app.include_router(skills_router)
app.include_router(companion_router)
app.include_router(desktop_router)
app.include_router(webhook_router)


# Route simple pour verifier que le serveur tourne bien
@app.get("/health", tags=["System"])
def healthcheck():
    return {"status": "ok", "service": "codecheck-backend"}
