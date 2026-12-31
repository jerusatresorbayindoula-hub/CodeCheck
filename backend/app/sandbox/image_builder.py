import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import SANDBOX_DOCKER_IMAGE
from app.db.database import SessionLocal
from app.db.models import Assignment

logger = logging.getLogger("codecheck.sandbox.image_builder")

# Validation stricte des paquets PyPI (PEP 508) : nom + extras optionnels [a,b] + bornes de version multiples
# Bloque toute URL (http://, git+), option pip (--index-url), chemin, @, espaces ou injection shell
_PKG_SPEC_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}"
    r"(?:\[[A-Za-z0-9._,-]{1,60}\])?"
    r"(?:(?:==|>=|<=|~=|!=|>|<)[A-Za-z0-9.*+_!-]{1,40}(?:,(?:==|>=|<=|~=|!=|>|<)[A-Za-z0-9.*+_!-]{1,40})*)?$"
)
MAX_DEPENDENCIES = 25


class DependencyValidationError(ValueError):
    """Erreur levee si une dependance saisie par le prof est invalide ou dangereuse."""


def validate_dependencies(raw_deps: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_deps:
        spec = item.strip()
        if not spec:
            continue
        if spec.startswith("-") or "://" in spec or "/" in spec or "\\" in spec or " " in spec:
            raise DependencyValidationError(
                f"Dépendance refusée (format non autorisé) : `{spec}`. "
                "Utilisez uniquement un nom PyPI standard (ex: numpy==2.1.3)."
            )
        if not _PKG_SPEC_RE.match(spec):
            raise DependencyValidationError(
                f"Nom de paquet PyPI invalide : `{spec}`."
            )
        key = spec.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(spec)

    if len(cleaned) > MAX_DEPENDENCIES:
        raise DependencyValidationError(
            f"Maximum {MAX_DEPENDENCIES} dépendances autorisées par TP."
        )
    return cleaned


def make_tp_image_tag(assignment_id: str) -> str:
    # B29 : suffixe sha256 anti-collision et suppression de tout tiret final apres troncature
    slug = re.sub(r"[^a-z0-9-]+", "-", assignment_id.lower()).strip("-")[:31].rstrip("-") or "custom"
    digest = hashlib.sha256(assignment_id.encode("utf-8")).hexdigest()[:8]
    return f"codecheck-tp-{slug}-{digest}:latest"


def build_assignment_image(
    assignment_id: str,
    dependencies: list[str],
    session_factory=SessionLocal,
    timeout_seconds: int = 300,
) -> dict:
    """Construit une image Docker dediee au TP avec les dependances validees par le prof.

    Toutes les executions d'etudiants sur ce TP tourneront ensuite dans cette image
    strictement en --network none et --user 1000:1000.
    """
    image_tag = make_tp_image_tag(assignment_id)
    tmp_dir: Path | None = None
    try:
        validated = validate_dependencies(dependencies)
        if not validated:
            with session_factory() as db:
                tp = db.get(Assignment, assignment_id)
                if tp:
                    tp.docker_image = SANDBOX_DOCKER_IMAGE
                    tp.image_status = "ready"
                    tp.image_build_log = "Image de base standard utilisée (aucune dépendance supplémentaire)."
                    db.commit()
            return {"status": "ready", "image": SANDBOX_DOCKER_IMAGE, "log": "Base image"}

        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_imgbuild_"))
        req_lines = "\n".join(validated) + "\n"
        (tmp_dir / "requirements.txt").write_text(req_lines, encoding="utf-8")

        dockerfile_content = (
            f"FROM {SANDBOX_DOCKER_IMAGE}\n"
            "USER root\n"
            "COPY requirements.txt /tmp/tp_requirements.txt\n"
            "RUN pip install --no-cache-dir -r /tmp/tp_requirements.txt "
            "&& rm -f /tmp/tp_requirements.txt\n"
            "USER 1000:1000\n"
            "WORKDIR /workspace\n"
        )
        (tmp_dir / "Dockerfile").write_text(dockerfile_content, encoding="utf-8")

        cmd = ["docker", "build", "-t", image_tag, str(tmp_dir)]
        logger.info("Construction image Docker dynamique pour TP %s : %s", assignment_id, validated)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )

        if proc.returncode == 0:
            log_msg = f"Image `{image_tag}` prête avec : {', '.join(validated)}."
            with session_factory() as db:
                tp = db.get(Assignment, assignment_id)
                if tp:
                    tp.docker_image = image_tag
                    tp.image_status = "ready"
                    tp.image_build_log = log_msg
                    db.commit()
            logger.info("Image Docker %s construite avec succes.", image_tag)
            return {"status": "ready", "image": image_tag, "log": log_msg}

        err_tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-600:]
        log_msg = f"Échec du build Docker ({proc.returncode}) : {err_tail or 'erreur inconnue'}"
        with session_factory() as db:
            tp = db.get(Assignment, assignment_id)
            if tp:
                tp.image_status = "failed"
                tp.image_build_log = log_msg
                db.commit()
        logger.warning("Echec build image %s : %s", image_tag, log_msg)
        return {"status": "failed", "image": SANDBOX_DOCKER_IMAGE, "log": log_msg}

    except subprocess.TimeoutExpired:
        log_msg = f"Délai dépassé ({timeout_seconds}s) lors du build Docker pour `{image_tag}`."
        with session_factory() as db:
            tp = db.get(Assignment, assignment_id)
            if tp:
                tp.image_status = "failed"
                tp.image_build_log = log_msg
                db.commit()
        return {"status": "failed", "image": SANDBOX_DOCKER_IMAGE, "log": log_msg}
    except Exception as exc:
        log_msg = f"Impossible de construire l'image Docker : {exc}"
        with session_factory() as db:
            tp = db.get(Assignment, assignment_id)
            if tp:
                tp.image_status = "failed"
                tp.image_build_log = log_msg
                db.commit()
        return {"status": "failed", "image": SANDBOX_DOCKER_IMAGE, "log": log_msg}
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
