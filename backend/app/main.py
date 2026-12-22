import json
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, select, text

from app.api.routes import router as api_router
from app.auth.routes import router as auth_router
from app.auth.security import hash_password
from app.config import ASSIGNMENTS_DIR, FRONTEND_ORIGIN
from app.db.database import SessionLocal, engine
from app.db.models import Assignment, Base, ClassRoom, User

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("codecheck")

DEMO_TEACHER_EMAIL = "prof@isi.sn"
DEMO_TEACHER_PASSWORD = "CodeCheck2026!"


# Charge le compte prof de demo, la classe par defaut et les TP du dossier assignments/
def seed_default_assignments() -> None:
    with SessionLocal() as db:
        # 1. Enseignant de demonstration par defaut (email + mot de passe)
        demo_teacher = db.scalar(select(User).where(User.email == DEMO_TEACHER_EMAIL))
        if demo_teacher is None:
            demo_teacher = User(
                id=str(uuid.uuid4()),
                role="teacher",
                full_name="Prof. Diop (Démo)",
                email=DEMO_TEACHER_EMAIL,
                password_hash=hash_password(DEMO_TEACHER_PASSWORD),
            )
            db.add(demo_teacher)
            db.flush()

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
                    classroom = ClassRoom(
                        id=str(uuid.uuid4()),
                        code=class_code,
                        name=f"Classe {class_code} — ISI",
                        teacher_id=demo_teacher.id,
                    )
                    db.add(classroom)
                    db.flush()

                enonce_file = tp_dir / "enonce.md"
                enonce_text = enonce_file.read_text(encoding="utf-8") if enonce_file.exists() else ""

                existing_tp = db.get(Assignment, cfg["id"])
                if existing_tp is None:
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
                        )
                    )
                elif existing_tp.teacher_id is None:
                    existing_tp.teacher_id = demo_teacher.id
                    existing_tp.class_id = classroom.id
        db.commit()


def _ensure_schema_columns() -> None:
    """Ajoute en douceur les nouvelles colonnes sur une base MySQL/SQLite deja existante."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())

    if "assignments" in tables:
        a_cols = {c["name"] for c in insp.get_columns("assignments")}
        with engine.begin() as conn:
            if "dependencies_json" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN dependencies_json TEXT NULL"))
            if "docker_image" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN docker_image VARCHAR(160) NULL"))
            if "image_status" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN image_status VARCHAR(20) NULL"))
            if "image_build_log" not in a_cols:
                conn.execute(text("ALTER TABLE assignments ADD COLUMN image_build_log TEXT NULL"))

    if "submissions" in tables:
        s_cols = {c["name"] for c in insp.get_columns("submissions")}
        with engine.begin() as conn:
            if "challenge_started_at" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN challenge_started_at DATETIME NULL"))
            if "files_snapshot_json" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN files_snapshot_json TEXT NULL"))
            if "agent_trace_json" not in s_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN agent_trace_json TEXT NULL"))


# Initialise les tables MySQL et les donnees de depart au lancement du serveur
@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_schema_columns()
    seed_default_assignments()
    logger.info("CodeCheck API demarree (tables creees, prof demo et TP1 prets).")
    yield


app = FastAPI(
    title="CodeCheck API",
    version="1.0.0",
    description="API backend du projet CodeCheck — Hackathon ISI Génie Logiciel.",
    lifespan=lifespan,
)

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
)

app.include_router(auth_router)
app.include_router(api_router)


# Route simple pour verifier que le serveur tourne bien
@app.get("/health", tags=["System"])
def healthcheck():
    return {"status": "ok", "service": "codecheck-backend"}
