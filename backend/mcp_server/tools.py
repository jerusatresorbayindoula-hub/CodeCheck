"""Outils MCP CodeCheck partageant directement le coeur metier Python (DB, RBAC, Sandbox, Anti-triche).

Outils Enseignant (JWT teacher requis + isolation proprietaire) :
1. list_flagged_submissions
2. inspect_submission_code
3. get_oral_sheet
4. create_tp_with_sandbox
5. get_class_analytics

Outils Etudiant Post-TP (proteges par le meme verrou anti-triche serveur 403) :
6. get_my_tp_feedback
7. run_practice_sandbox
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import TestCaseSpec
from app.auth.security import decode_access_token
from app.config import ASSIGNMENTS_DIR, SANDBOX_DOCKER_IMAGE, is_host_probe_allowed
from app.db.database import SessionLocal
from app.db.models import Assignment, ClassRoom, Submission, User
from app.orchestrator import get_language_adapter, get_llm_client
from app.reports.builder import build_or_refresh_report, extract_test_errors, is_evaluation_complete
from app.reports.oral_sheet import build_class_analytics, build_oral_sheet
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath
from app.sandbox.image_builder import (
    DependencyValidationError,
    build_assignment_image,
    make_tp_image_tag,
    validate_dependencies,
)

_PROBE_SCRIPT = Path(__file__).resolve().parents[1] / "docker" / "probe.py"
_PROBE_MARKER = "___CODECHECK_PROBE_JSON___"
_ALLOW_ENV_TOKEN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "_ALLOW_ENV_TOKEN", default=True
)
_MCP_BUILD_SEMAPHORE = threading.BoundedSemaphore(2)


def _run_bounded_image_build(assignment_id: str, deps: list[str], language: str) -> None:
    with _MCP_BUILD_SEMAPHORE:
        build_assignment_image(assignment_id, deps, language=language)


def _require_str_param(value: Any, field_name: str, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"Le paramètre `{field_name}` doit être une chaîne de caractères.")
    return value


class _EnvTokenGuard:
    def __init__(self, token: contextvars.Token[bool]) -> None:
        self._token = token

    def reset(self) -> None:
        _ALLOW_ENV_TOKEN.reset(self._token)


def set_allow_env_token(allowed: bool) -> _EnvTokenGuard:
    """Controle si CODECHECK_MCP_TOKEN de l'environnement peut etre utilise (desactive en HTTP)."""
    return _EnvTokenGuard(_ALLOW_ENV_TOKEN.set(bool(allowed)))


class MCPAccessError(PermissionError):
    """Erreur d'authentification, d'autorisation ou de verrou anti-triche (401/403)."""

    def __init__(self, message: str, status_code: int = 403):
        super().__init__(message)
        self.status_code = status_code


def _resolve_user(db: Session, auth_token: str | None) -> User:
    if auth_token is not None and not isinstance(auth_token, str):
        raise MCPAccessError("Jeton JWT invalide.", status_code=401)
    env_token = os.getenv("CODECHECK_MCP_TOKEN") if _ALLOW_ENV_TOKEN.get() else None
    token = (auth_token or env_token or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise MCPAccessError(
            "Authentification requise : fournissez `auth_token` ou configurez `CODECHECK_MCP_TOKEN`.",
            status_code=401,
        )
    try:
        payload = decode_access_token(token)
    except Exception as exc:
        raise MCPAccessError("Jeton JWT invalide ou expiré.", status_code=401) from exc

    user_id = payload.get("sub")
    user = db.get(User, user_id) if user_id else None
    if not user:
        raise MCPAccessError("Utilisateur introuvable pour ce jeton JWT.", status_code=401)
    return user


def _require_teacher_user(db: Session, auth_token: str | None) -> User:
    user = _resolve_user(db, auth_token)
    if user.role != "teacher":
        raise MCPAccessError("Outil réservé aux enseignants authentifiés.", status_code=403)
    return user


def _require_teacher_submission(db: Session, teacher: User, submission_id: str) -> tuple[Submission, Assignment]:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise ValueError(f"Soumission introuvable : {submission_id}")
    assignment = db.get(Assignment, sub.assignment_id)
    if not assignment or assignment.teacher_id != teacher.id:
        raise MCPAccessError("Accès refusé : cette soumission appartient à une autre classe.", status_code=403)
    return sub, assignment


def _require_student_post_tp(db: Session, user: User, submission_id: str) -> tuple[Submission, Assignment]:
    """Applique EXACTEMENT le meme verrou anti-triche 403 que le Tuteur IA post-TP."""
    sub = db.get(Submission, submission_id)
    if not sub:
        raise ValueError(f"Soumission introuvable : {submission_id}")
    assignment = db.get(Assignment, sub.assignment_id)
    if not assignment:
        raise ValueError("TP introuvable.")

    if user.role == "teacher":
        raise MCPAccessError(
            "Les outils post-TP étudiant sont réservés aux comptes étudiants.",
            status_code=403,
        )
    if sub.student_id != user.id:
        raise MCPAccessError(
            "Accès refusé : vous ne pouvez consulter que vos propres soumissions.",
            status_code=403,
        )
    if not is_evaluation_complete(sub):
        raise MCPAccessError(
            "Verrou anti-triche actif (403) : terminez vos questions et le défi pratique avant d'utiliser les outils post-TP.",
            status_code=403,
        )

    # Verifie qu'aucune autre soumission active de l'etudiant n'est en cours
    other_subs = list(
        db.scalars(
            select(Submission).where(
                Submission.student_id == user.id,
                Submission.id != sub.id,
            )
        ).all()
    )
    for other in other_subs:
        if not is_evaluation_complete(other):
            raise MCPAccessError(
                f"Verrou anti-triche actif (403) : vous avez un autre TP en cours ({other.assignment_id}).",
                status_code=403,
            )
    return sub, assignment


# =====================================================================
# OUTILS ENSEIGNANT
# =====================================================================


def tool_list_flagged_submissions(
    *,
    auth_token: str | None = None,
    assignment_id: str | None = None,
    class_code: str | None = None,
    include_all: bool = False,
) -> dict[str, Any]:
    with SessionLocal() as db:
        teacher = _require_teacher_user(db, auth_token)
        stmt = (
            select(Submission, Assignment)
            .join(Assignment, Submission.assignment_id == Assignment.id)
            .where(Assignment.teacher_id == teacher.id)
            .order_by(Submission.created_at.desc())
        )
        if assignment_id:
            stmt = stmt.where(Submission.assignment_id == assignment_id)
        if class_code:
            stmt = stmt.where(Assignment.class_code == class_code)

        items: list[dict] = []
        for sub, assign in db.execute(stmt).all():
            rep = sub.report
            flags = json.loads(rep.flags_json or "[]") if rep else []
            is_flagged = bool(flags) or sub.status == "failed"
            if not include_all and not is_flagged:
                continue
            items.append(
                {
                    "submission_id": sub.id,
                    "student_name": sub.student_name,
                    "assignment_id": sub.assignment_id,
                    "class_code": assign.class_code,
                    "status": sub.status,
                    "tests": f"{sub.tests_passed}/{sub.tests_total}",
                    "score_total": rep.score_total if rep else None,
                    "flags": flags,
                    "teacher_validation": rep.teacher_validation if rep else None,
                    "error": sub.error_message,
                }
            )
        return {"teacher": teacher.full_name, "count": len(items), "submissions": items}


def tool_inspect_submission_code(
    *,
    submission_id: str,
    auth_token: str | None = None,
) -> dict[str, Any]:
    with SessionLocal() as db:
        teacher = _require_teacher_user(db, auth_token)
        sub, assign = _require_teacher_submission(db, teacher, submission_id)

        files: list[dict] = []
        if sub.files_snapshot_json:
            try:
                parsed = json.loads(sub.files_snapshot_json)
                if isinstance(parsed, list):
                    files = parsed
            except json.JSONDecodeError:
                files = []
        if not files and sub.source_code_snapshot:
            files = [
                {
                    "path": assign.challenge_target_file or "stats.py",
                    "content": sub.source_code_snapshot,
                    "lines": len(sub.source_code_snapshot.splitlines()),
                }
            ]

        return {
            "submission_id": sub.id,
            "student_name": sub.student_name,
            "assignment_id": sub.assignment_id,
            "status": sub.status,
            "files_count": len(files),
            "files": files,
        }


def tool_get_oral_sheet(
    *,
    submission_id: str,
    auth_token: str | None = None,
) -> dict[str, Any]:
    with SessionLocal() as db:
        teacher = _require_teacher_user(db, auth_token)
        sub, _assign = _require_teacher_submission(db, teacher, submission_id)
        sheet = build_oral_sheet(sub)
        return {
            "submission_id": sub.id,
            "student_name": sub.student_name,
            "assignment_id": sub.assignment_id,
            "oral_sheet": sheet,
        }


def tool_create_tp_with_sandbox(
    *,
    title: str,
    class_code: str,
    language: str = "python",
    description: str = "",
    instructions: str = "",
    challenge_prompt: str = "",
    challenge_target_file: str = "auto",
    dependencies: list[str] | None = None,
    public_test_cases: list[dict] | None = None,
    hidden_test_cases: list[dict] | None = None,
    auth_token: str | None = None,
) -> dict[str, Any]:
    from app.languages.registry import (
        allowed_extensions_for_language,
        get_default_docker_image,
        normalize_language,
    )

    with SessionLocal() as db:
        teacher = _require_teacher_user(db, auth_token)
        # A48 : validation stricte des types string/liste avant .strip() pour eviter AttributeError (-32603)
        title_str = _require_str_param(title, "title")
        class_code_str = _require_str_param(class_code, "class_code")
        language_str = _require_str_param(language, "language", default="python")
        description_str = _require_str_param(description, "description")
        instructions_str = _require_str_param(instructions, "instructions")
        challenge_prompt_str = _require_str_param(challenge_prompt, "challenge_prompt")
        target_file_str = _require_str_param(challenge_target_file, "challenge_target_file", default="auto")

        if dependencies is not None and not isinstance(dependencies, list):
            raise ValueError("Le paramètre `dependencies` doit être une liste de chaînes.")
        if public_test_cases is not None and not isinstance(public_test_cases, list):
            raise ValueError("Le paramètre `public_test_cases` doit être une liste.")
        if hidden_test_cases is not None and not isinstance(hidden_test_cases, list):
            raise ValueError("Le paramètre `hidden_test_cases` doit être une liste.")
        if len(public_test_cases or []) > 100 or len(hidden_test_cases or []) > 100:
            raise ValueError("Nombre maximal de cas de test dépassé (maximum 100 par catégorie).")

        norm_lang = normalize_language(language_str)
        try:
            validated_deps = validate_dependencies(dependencies or [], language=norm_lang)
        except DependencyValidationError as exc:
            raise ValueError(str(exc)) from exc

        title_clean = title_str.strip()
        if len(title_clean) < 3 or len(title_clean) > 200:
            raise ValueError("Le titre du TP doit contenir entre 3 et 200 caractères.")

        code_norm = class_code_str.strip().upper()
        if len(code_norm) < 2 or len(code_norm) > 40:
            raise ValueError("Le code classe doit contenir entre 2 et 40 caractères.")

        # Validation stricte des cas de test publics et caches via TestCaseSpec (B15)
        try:
            validated_pub = [TestCaseSpec.model_validate(c).model_dump() for c in (public_test_cases or [])]
            validated_hid = [TestCaseSpec.model_validate(c).model_dump() for c in (hidden_test_cases or [])]
        except Exception as exc:
            raise ValueError(f"Format de cas de test invalide : {exc}") from exc

        safe_target = (target_file_str or "auto").strip() or "auto"
        if safe_target.lower() != "auto":
            safe_target = normalize_safe_relpath(
                safe_target,
                require_py=False,
                allowed_extensions=allowed_extensions_for_language(norm_lang),
            )
            if len(safe_target) > 120:
                raise ValueError("Chemin du fichier cible trop long (max 120 caractères).")

        # A48 : garde-fou public_test_cases multi-langages / TP personnalises (aligne sur routes.py:274-281)
        if (norm_lang != "python" or safe_target not in {"auto", "stats.py"}) and len(validated_pub) == 0:
            raise ValueError(
                "Ajoutez au moins un cas de test public pour ce TP personnalisé "
                "(sinon le serveur ne peut pas évaluer vos propres fonctions)."
            )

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
            raise MCPAccessError(f"La classe `{code_norm}` appartient à un autre enseignant.", status_code=403)

        slug = re.sub(r"[^a-z0-9]+", "-", title_clean.lower()).strip("-")[:32] or "tp"
        tp_id = f"{slug}-{uuid.uuid4().hex[:6]}"

        has_deps = len(validated_deps) > 0
        base_lang_image = get_default_docker_image(norm_lang)
        default_tp_dir = ASSIGNMENTS_DIR / "tp1"
        assignment = Assignment(
            id=tp_id,
            class_id=classroom.id,
            teacher_id=teacher.id,
            class_code=classroom.code,
            teacher_name=teacher.full_name,
            title=title_clean,
            description=description_str.strip() or title_clean,
            instructions=instructions_str.strip() or description_str.strip(),
            language=norm_lang,
            public_tests_path=str((default_tp_dir / "tests_publics").resolve()),
            hidden_tests_path=str((default_tp_dir / "tests_caches").resolve()),
            challenge_prompt=(
                challenge_prompt_str.strip()
                or instructions_str.strip()
                or "Modifiez la fonction principale."
            ),
            challenge_target_file=safe_target,
            public_test_cases_json=json.dumps(validated_pub, ensure_ascii=False),
            hidden_test_cases_json=json.dumps(validated_hid, ensure_ascii=False),
            dependencies_json=json.dumps(validated_deps, ensure_ascii=False),
            docker_image=make_tp_image_tag(tp_id) if has_deps else base_lang_image,
            image_status="ready" if not has_deps else "building",
            image_build_log=(
                f"Image sandbox prête (`{base_lang_image}`)."
                if not has_deps
                else f"Dépendances enregistrées : {', '.join(validated_deps)}"
            ),
        )
        db.add(assignment)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ValueError("Conflit lors de la création du TP (code classe ou identifiant déjà utilisé).") from exc

        if has_deps:
            # A48 : daemon=True + semaphore borne pour ne jamais bloquer l'arret du serveur MCP stdio
            threading.Thread(
                target=_run_bounded_image_build,
                args=(assignment.id, validated_deps, norm_lang),
                daemon=True,
            ).start()

        return {
            "assignment_id": assignment.id,
            "title": assignment.title,
            "language": assignment.language,
            "class_code": assignment.class_code,
            "challenge_target_file": assignment.challenge_target_file,
            "dependencies": validated_deps,
            "docker_image": assignment.docker_image,
            "image_status": assignment.image_status,
        }


def tool_get_class_analytics(
    *,
    assignment_id: str | None = None,
    auth_token: str | None = None,
) -> dict[str, Any]:
    with SessionLocal() as db:
        teacher = _require_teacher_user(db, auth_token)
        stmt = (
            select(Submission)
            .join(Assignment, Submission.assignment_id == Assignment.id)
            .where(Assignment.teacher_id == teacher.id)
        )
        if assignment_id:
            stmt = stmt.where(Submission.assignment_id == assignment_id)
        subs = list(db.scalars(stmt).all())
        return build_class_analytics(subs)


# =====================================================================
# OUTILS ETUDIANT POST-TP (PROTEGES PAR VERROU ANTI-TRICHE 403)
# =====================================================================


def tool_get_my_tp_feedback(
    *,
    submission_id: str,
    auth_token: str | None = None,
) -> dict[str, Any]:
    with SessionLocal() as db:
        user = _resolve_user(db, auth_token)
        sub, assign = _require_student_post_tp(db, user, submission_id)
        report = build_or_refresh_report(db, sub, get_llm_client())
        raw_flags = json.loads(report.flags_json or "[]")
        student_flags = [f for f in raw_flags if f != "audit_correlation_signal"]
        student_explanation = report.explanation_text or ""
        if "\n\nSignal contextuel (Mode Audit)" in student_explanation:
            student_explanation = student_explanation.split("\n\nSignal contextuel (Mode Audit)", 1)[0]
        return {
            "submission_id": sub.id,
            "assignment_id": assign.id,
            "assignment_title": assign.title,
            "scores": {
                "tests": report.score_tests,
                "questions": report.score_questions,
                "challenge": report.score_challenge,
                "total": report.score_total,
            },
            "flags": student_flags,
            "explanation": student_explanation,
            "refactor_suggestions": json.loads(report.refactor_suggestions_json or "[]"),
            "public_test_errors": extract_test_errors(sub.tests_raw_json),
        }


def tool_run_practice_sandbox(
    *,
    submission_id: str,
    code: str,
    target_file: str | None = None,
    function_name: str = "",
    args: list | None = None,
    auth_token: str | None = None,
) -> dict[str, Any]:
    from app.analysis.multilang_analyzer import analyze_source
    from app.languages.registry import (
        allowed_extensions_for_language,
        get_language_spec,
        normalize_language,
    )

    with SessionLocal() as db:
        user = _resolve_user(db, auth_token)
        sub, assign = _require_student_post_tp(db, user, submission_id)

        if not isinstance(code, str) or len(code.encode("utf-8")) > 200_000:
            raise ValueError("Le code soumis dépasse la taille maximale autorisée (200 Ko).")
        if target_file is not None and not isinstance(target_file, str):
            raise ValueError("Le paramètre `target_file` doit être une chaîne de caractères.")
        if function_name is not None and not isinstance(function_name, str):
            raise ValueError("Le paramètre `function_name` doit être une chaîne de caractères.")
        if args is not None and not isinstance(args, list):
            raise ValueError("Le paramètre `args` doit être une liste JSON.")

        tp_lang = normalize_language(assign.language or "python")
        lang_spec = get_language_spec(tp_lang)
        lang_exts = allowed_extensions_for_language(tp_lang)

        raw_target = (target_file or "").strip()
        if not raw_target:
            raw_target = "practice.py" if tp_lang == "python" else lang_spec.default_target_file
        safe_rel = normalize_safe_relpath(
            raw_target,
            require_py=False,
            allowed_extensions=lang_exts,
        )
        target_image = (
            assign.docker_image
            if (assign.image_status == "ready" and assign.docker_image)
            else None
        )
        adapter = get_language_adapter(docker_image=target_image, language=tp_lang)

        fn_clean = (function_name or "").strip()
        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_mcp_practice_"))
        try:
            materialize_workspace_files(
                tmp_dir,
                files_snapshot_json=sub.files_snapshot_json,
                override_relpath=safe_rel,
                override_content=code,
                allowed_override_extensions=lang_exts,
            )
            if not fn_clean:
                if tp_lang == "python":
                    import ast

                    ast.parse(code)
                    return {
                        "ok": True,
                        "target_file": safe_rel,
                        "language": tp_lang,
                        "mode": "syntax_check",
                        "message": "Syntaxe Python valide. Passez `function_name` et `args` pour exécuter un cas en sandbox.",
                    }
                detected_funcs = analyze_source(code, safe_rel, language=tp_lang)
                return {
                    "ok": True,
                    "target_file": safe_rel,
                    "language": tp_lang,
                    "mode": "static_analysis",
                    "functions": [f["name"] for f in detected_funcs],
                    "message": (
                        f"Analyse statique {lang_spec.label} effectuée ({len(detected_funcs)} fonction(s) détectée(s)). "
                        "Passez `function_name` et `args` pour exécuter un cas en sandbox."
                    ),
                }

            if getattr(adapter, "supports_server_side_cases", False) or tp_lang != "python":
                probe = adapter.call_function(tmp_dir, safe_rel, fn_clean, args or [])
            else:
                if not is_host_probe_allowed():
                    raise MCPAccessError(
                        "Exécution hors Docker désactivée par sécurité : activez LANGUAGE_ADAPTER=docker.",
                        status_code=403,
                    )
                marker = f"___CODECHECK_PROBE_{secrets.token_hex(12)}___"
                env = os.environ.copy()
                env["CODECHECK_PROBE_MARKER"] = marker
                try:
                    proc = subprocess.run(
                        [
                            sys.executable,
                            str(_PROBE_SCRIPT),
                            str((tmp_dir / safe_rel).resolve()),
                            fn_clean,
                            json.dumps(args or []),
                            "3",
                        ],
                        cwd=str(tmp_dir),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    out = proc.stdout or ""
                    if marker in out:
                        tail = out.rsplit(marker, 1)[1].strip()
                        lines = tail.splitlines()
                        probe = (
                            json.loads(lines[0])
                            if lines
                            else {"ok": False, "value": None, "exception": "ExecutionError"}
                        )
                    else:
                        probe = {"ok": False, "value": None, "exception": "ExecutionError"}
                except subprocess.TimeoutExpired:
                    probe = {"ok": False, "value": None, "exception": "TimeoutError"}
                except (json.JSONDecodeError, OSError, ValueError) as exc:
                    probe = {"ok": False, "value": None, "exception": type(exc).__name__}

            return {
                "ok": bool(probe.get("ok")),
                "target_file": safe_rel,
                "language": tp_lang,
                "function": fn_clean,
                "args": args or [],
                "value": probe.get("value"),
                "exception": probe.get("exception"),
            }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# Registre declaratif MCP (schemas JSON conformes a la spec Model Context Protocol)
MCP_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_flagged_submissions",
        "description": "[Enseignant] Liste les soumissions signalées (alertes, écarts ou échecs) des classes de l'enseignant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "auth_token": {"type": "string", "description": "JWT enseignant (optionnel si CODECHECK_MCP_TOKEN défini)."},
                "assignment_id": {"type": "string", "description": "Filtre optionnel par ID de TP."},
                "class_code": {"type": "string", "description": "Filtre optionnel par code classe."},
                "include_all": {"type": "boolean", "default": False},
            },
        },
        "handler": tool_list_flagged_submissions,
    },
    {
        "name": "inspect_submission_code",
        "description": "[Enseignant] Inspecte les fichiers sources capturés d'une soumission étudiante (multi-fichiers sécurisé).",
        "inputSchema": {
            "type": "object",
            "required": ["submission_id"],
            "properties": {
                "submission_id": {"type": "string"},
                "auth_token": {"type": "string"},
            },
        },
        "handler": tool_inspect_submission_code,
    },
    {
        "name": "get_oral_sheet",
        "description": "[Enseignant] Récupère la Fiche d'oral de 2 minutes d'une soumission (points concrets, preuves et transcriptions).",
        "inputSchema": {
            "type": "object",
            "required": ["submission_id"],
            "properties": {
                "submission_id": {"type": "string"},
                "auth_token": {"type": "string"},
            },
        },
        "handler": tool_get_oral_sheet,
    },
    {
        "name": "create_tp_with_sandbox",
        "description": "[Enseignant] Crée un nouveau TP CodeCheck avec tests serveur et dépendances PyPI validées.",
        "inputSchema": {
            "type": "object",
            "required": ["title", "class_code"],
            "properties": {
                "title": {"type": "string"},
                "class_code": {"type": "string"},
                "language": {
                    "type": "string",
                    "enum": ["python", "javascript", "java", "php", "dart", "rust"],
                    "default": "python",
                },
                "description": {"type": "string"},
                "instructions": {"type": "string"},
                "challenge_prompt": {"type": "string"},
                "challenge_target_file": {"type": "string", "default": "auto"},
                "dependencies": {"type": "array", "items": {"type": "string"}},
                "public_test_cases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["function", "expected"],
                        "properties": {
                            "name": {"type": "string"},
                            "function": {"type": "string"},
                            "args": {"type": "array"},
                            "expected": {},
                            "is_exception": {"type": "boolean"},
                        },
                    },
                },
                "hidden_test_cases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["function", "expected"],
                        "properties": {
                            "name": {"type": "string"},
                            "function": {"type": "string"},
                            "args": {"type": "array"},
                            "expected": {},
                            "is_exception": {"type": "boolean"},
                        },
                    },
                },
                "auth_token": {"type": "string"},
            },
        },
        "handler": tool_create_tp_with_sandbox,
    },
    {
        "name": "get_class_analytics",
        "description": "[Enseignant] Retourne les analytics de classe (moyenne, écarts compréhension, cas les plus ratés).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "assignment_id": {"type": "string"},
                "auth_token": {"type": "string"},
            },
        },
        "handler": tool_get_class_analytics,
    },
    {
        "name": "get_my_tp_feedback",
        "description": "[Étudiant Post-TP · Verrou anti-triche 403] Retourne le bilan pédagogique, les lacunes et pistes d'amélioration après la fin du TP.",
        "inputSchema": {
            "type": "object",
            "required": ["submission_id"],
            "properties": {
                "submission_id": {"type": "string"},
                "auth_token": {"type": "string"},
            },
        },
        "handler": tool_get_my_tp_feedback,
    },
    {
        "name": "run_practice_sandbox",
        "description": "[Étudiant Post-TP · Verrou anti-triche 403] Exécute un essai ou micro-exercice de remédiation en sandbox isolée après la fin du TP.",
        "inputSchema": {
            "type": "object",
            "required": ["submission_id", "code"],
            "properties": {
                "submission_id": {"type": "string"},
                "code": {"type": "string"},
                "target_file": {"type": "string", "default": "practice.py"},
                "function_name": {"type": "string"},
                "args": {"type": "array"},
                "auth_token": {"type": "string"},
            },
        },
        "handler": tool_run_practice_sandbox,
    },
]

MCP_TOOLS_BY_NAME = {t["name"]: t for t in MCP_TOOL_DEFINITIONS}
