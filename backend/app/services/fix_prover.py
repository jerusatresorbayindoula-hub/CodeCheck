"""Service « Prouver un correctif » sur copie isolee (Spec 02 #12).

Regles de securite & integrite absolues :
1. Verrou anti-triche 403 cote etudiant tant que le TP est actif (`not is_evaluation_complete`).
2. Validation stricte des chemins relatifs (`normalize_safe_relpath`, 0 path traversal).
3. Execution UNIQUEMENT des tests publics sur une COPIE EPHEMERE (jamais de fuite de tests caches).
4. Note officielle (`submissions.tests_passed`, `reports.score_total`) et snapshot original STRICTEMENT IMMUABLES.
"""

from __future__ import annotations

import difflib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.sandbox_agent import SandboxTestAgent
from app.config import is_host_probe_allowed
from app.db.models import Assignment, FixProof, Submission, User
from app.languages.registry import (
    allowed_extensions_for_language,
    get_language_spec,
    normalize_language,
)
from app.orchestrator import get_language_adapter
from app.reports.builder import is_evaluation_complete
from app.sandbox.case_evaluator import (
    build_function_file_map,
    evaluate_cases_server_side,
    resolve_target_file_in_repo,
    values_match,
)
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

_PROBE_SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "probe.py"
_PROBE_MARKER = "___CODECHECK_PROBE_JSON___"

# A15 : bloque l'injection de hooks pytest / Python startup / fichiers de tests dans patched_files
_FORBIDDEN_FIX_FILENAMES = frozenset(
    {
        "conftest.py",
        "sitecustomize.py",
        "usercustomize.py",
        "pytest.ini",
        "pyproject.toml",
        "setup.cfg",
        "tox.ini",
        "setup.py",
    }
)


def _normalize_snapshot_key(raw_path: str) -> str:
    try:
        return normalize_safe_relpath(raw_path, require_py=False)
    except ValueError:
        cleaned = str(raw_path or "").strip().replace("\\", "/")
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        return cleaned


def _validate_fix_patch_path(raw_path: str, language: str) -> str:
    """Valide un chemin de correctif : restreint aux extensions du langage du TP et interdit hooks/tests (A15)."""
    lang_exts = allowed_extensions_for_language(language)
    clean_path = normalize_safe_relpath(
        raw_path,
        require_py=False,
        allowed_extensions=lang_exts,
    )
    parts = [p.lower() for p in clean_path.split("/")]
    basename = parts[-1]
    if basename in _FORBIDDEN_FIX_FILENAMES:
        raise ValueError(f"Modification interdite du fichier système/test : '{clean_path}'.")
    if basename.startswith("test_") or basename.endswith(
        ("_test.py", ".test.js", ".spec.js", "test.java", "test.php", "_test.dart", "_test.rs")
    ):
        raise ValueError(f"Modification interdite d'un fichier de test : '{clean_path}'.")
    if any(
        seg in {"tests", "test"} or seg.startswith(("tests_", "test_"))
        for seg in parts[:-1]
    ):
        raise ValueError(f"Modification interdite dans un dossier de tests : '{clean_path}'.")
    return clean_path


class FixProofAccessError(PermissionError):
    """Erreur 403 levee si le verrou anti-triche ou le controle d'acces bloque la requete."""


def can_user_prove_fix(db: Session, submission: Submission, user: User) -> tuple[bool, str]:
    """Determine si l'utilisateur peut utiliser « Prouver un correctif » sur cette soumission."""
    if user.role == "teacher":
        return True, "Accès enseignant autorisé (mode vérification Inspecteur)."

    if submission.student_id != user.id:
        return False, "Vous ne pouvez tester un correctif que sur vos propres soumissions."

    if not is_evaluation_complete(submission):
        return (
            False,
            "Verrou anti-triche (403) : terminez d'abord les questions et le défi avant de pouvoir prouver un correctif.",
        )

    other_subs = list(
        db.scalars(
            select(Submission).where(
                Submission.student_id == user.id,
                Submission.id != submission.id,
            )
        ).all()
    )
    for other in other_subs:
        if not is_evaluation_complete(other):
            return (
                False,
                f"Verrou anti-triche (403) : vous avez un autre TP actif en cours ({other.assignment_id}).",
            )

    return True, "Post-TP déverrouillé : vous pouvez prouver un correctif sur copie isolée sans modifier la note officielle."


def _load_original_files(sub: Submission, assignment: Assignment) -> dict[str, str]:
    files_map: dict[str, str] = {}
    if sub.files_snapshot_json:
        try:
            parsed = json.loads(sub.files_snapshot_json)
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict) and item.get("path"):
                        norm_key = _normalize_snapshot_key(str(item["path"]))
                        if norm_key:
                            files_map[norm_key] = str(item.get("content") or "")
            elif isinstance(parsed, dict):
                for k, v in parsed.items():
                    norm_key = _normalize_snapshot_key(str(k))
                    if norm_key:
                        files_map[norm_key] = str(v)
        except json.JSONDecodeError:
            pass
    if not files_map and sub.source_code_snapshot:
        target = (assignment.challenge_target_file or "").strip()
        if not target or target.lower() == "auto":
            resolved_from_raw = ""
            if sub.tests_raw_json:
                try:
                    raw_t = json.loads(sub.tests_raw_json)
                    if isinstance(raw_t, dict) and raw_t.get("resolved_target_file"):
                        resolved_from_raw = str(raw_t["resolved_target_file"]).strip()
                except json.JSONDecodeError:
                    pass
            if resolved_from_raw and resolved_from_raw.lower() != "auto":
                target = resolved_from_raw
            else:
                target = get_language_spec(assignment.language or "python").default_target_file
        files_map[_normalize_snapshot_key(target)] = sub.source_code_snapshot
    return files_map


def _run_public_cases_on_dir(
    adapter,
    workspace_dir: Path,
    target_file: str,
    public_tests_dir: Path,
    public_cases: list[dict],
    *,
    assignment: Assignment | None = None,
) -> tuple[int, int]:
    """Execute les tests publics (suite pytest validee, Docker, ou sonde Python bornee multi-fichiers)."""
    # B29 & A18 : supporte les TP Python avec suite pytest validee par l'enseignant
    if (
        assignment is not None
        and normalize_language(assignment.language or "python") == "python"
        and (getattr(assignment, "tests_validation_status", "none") or "none").strip().lower() == "validated"
        and getattr(assignment, "generated_tests_code", None)
        and getattr(adapter, "runner", None) is not None
    ):
        try:
            mapping = json.loads(getattr(assignment, "generated_tests_mapping_json", None) or "[]")
            if not isinstance(mapping, list):
                mapping = []
        except json.JSONDecodeError:
            mapping = []
        res, _ = SandboxTestAgent(adapter).run_public_tests(
            repo_dir=workspace_dir,
            public_tests_dir=public_tests_dir,
            target_file=target_file,
            public_test_cases=public_cases,
            validated_tests_code=assignment.generated_tests_code,
            validated_tests_mapping=mapping,
            tests_validation_status=assignment.tests_validation_status,
        )
        return int(res.get("passed", 0)), int(res.get("total", 0))

    if public_cases:
        if getattr(adapter, "supports_server_side_cases", False):
            res = evaluate_cases_server_side(adapter, workspace_dir, target_file, public_cases)
            return int(res.get("passed", 0)), int(res.get("total", 0))

        # Mode test / hors-Docker : execute reellement chaque cas public via probe.py borne (tests uniquement)
        if not is_host_probe_allowed():
            raise ValueError(
                "Exécution de correctif hors Docker désactivée par sécurité (activez LANGUAGE_ADAPTER=docker)."
            )
        passed = 0
        total = len(public_cases)
        fn_file_map = build_function_file_map(workspace_dir)
        for case in public_cases:
            fn = str(case.get("function") or "")
            args = case.get("args") or []
            resolved_rel = fn_file_map.get(fn) or target_file
            target_path = (workspace_dir / resolved_rel).resolve()
            if (
                not target_path.exists()
                or not target_path.is_relative_to(workspace_dir.resolve())
                or not _PROBE_SCRIPT.exists()
            ):
                continue
            try:
                marker = f"___CC_FP_PROBE_{secrets.token_hex(12)}___"
                env = os.environ.copy()
                env["CODECHECK_PROBE_MARKER"] = marker
                proc = subprocess.run(
                    [sys.executable, str(_PROBE_SCRIPT), str(target_path), fn, json.dumps(args), "3"],
                    cwd=str(workspace_dir),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                out = proc.stdout or ""
                if marker in out:
                    lines = out.rsplit(marker, 1)[1].strip().splitlines()
                    probe = json.loads(lines[0]) if lines else {"ok": False, "value": None, "exception": "ExecutionError"}
                else:
                    probe = {"ok": False, "value": None, "exception": "ExecutionError"}
            except Exception as exc:
                probe = {"ok": False, "value": None, "exception": type(exc).__name__}

            if case.get("expected_exception"):
                ok = values_match(probe, case["expected_exception"], is_exception=True)
            else:
                ok = values_match(probe, case.get("expected"), is_exception=bool(case.get("is_exception")))
            if ok:
                passed += 1
        return passed, total

    res = adapter.run_tests(workspace_dir, public_tests_dir)
    return int(res.get("passed", 0)), int(res.get("total", 0))


def prove_submission_fix(
    db: Session,
    *,
    submission: Submission,
    assignment: Assignment,
    user: User,
    patched_files: dict[str, str],
) -> dict[str, Any]:
    """Teste un patch sur une copie isolee et persiste la preuve dans fix_proofs (note officielle immuable)."""
    allowed, reason = can_user_prove_fix(db, submission, user)
    if not allowed:
        raise FixProofAccessError(reason)

    if not patched_files:
        raise ValueError("Aucun fichier modifié fourni dans `patched_files`.")
    if len(patched_files) > 20:
        raise ValueError("Trop de fichiers dans le correctif (maximum 20).")

    tp_lang = normalize_language(assignment.language or "python")

    # Valide strictement TOUS les chemins contre path traversal, hooks pytest/tests et bornes de taille (B19 & A15)
    safe_patches: dict[str, str] = {}
    total_patch_bytes = 0
    for raw_path, content in patched_files.items():
        clean_path = _validate_fix_patch_path(raw_path, tp_lang)
        content_str = str(content)
        size = len(content_str.encode("utf-8"))
        if size > 200_000:
            raise ValueError(f"Fichier '{clean_path}' trop volumineux (max 200 Ko).")
        total_patch_bytes += size
        if total_patch_bytes > 1_000_000:
            raise ValueError("Taille totale du correctif dépassée (max 1 Mo).")
        safe_patches[clean_path] = content_str

    original_map = _load_original_files(submission, assignment)
    merged_map = dict(original_map)
    merged_map.update(safe_patches)

    # Calcule le diff unifie pour tous les fichiers modifies
    diff_chunks: list[str] = []
    for rel_path, new_code in safe_patches.items():
        old_code = original_map.get(rel_path, "")
        chunk = list(
            difflib.unified_diff(
                old_code.splitlines(),
                new_code.splitlines(),
                fromfile=f"a/{rel_path}",
                tofile=f"b/{rel_path}",
                lineterm="",
            )
        )
        if chunk:
            diff_chunks.append("\n".join(chunk))
    unified_diff = "\n".join(diff_chunks)

    try:
        public_cases = json.loads(assignment.public_test_cases_json or "[]")
        if not isinstance(public_cases, list):
            public_cases = []
    except json.JSONDecodeError:
        public_cases = []

    target_file = assignment.challenge_target_file
    if not target_file or target_file.lower() == "auto":
        if submission.tests_raw_json:
            try:
                raw_t = json.loads(submission.tests_raw_json)
                if isinstance(raw_t, dict) and raw_t.get("resolved_target_file"):
                    target_file = str(raw_t["resolved_target_file"])
            except json.JSONDecodeError:
                pass
    if not target_file or target_file.lower() == "auto":
        default_file = get_language_spec(tp_lang).default_target_file
        target_file = next(iter(safe_patches.keys()), next(iter(original_map.keys()), default_file))

    target_image = (
        assignment.docker_image
        if (assignment.image_status == "ready" and assignment.docker_image)
        else None
    )
    adapter = get_language_adapter(docker_image=target_image, language=tp_lang)

    t0 = time.perf_counter()
    tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_fixproof_"))
    try:
        merged_snapshot_list = [{"path": k, "content": v} for k, v in merged_map.items()]
        materialize_workspace_files(
            tmp_dir,
            files_snapshot_json=json.dumps(merged_snapshot_list, ensure_ascii=False),
        )
        effective_target = resolve_target_file_in_repo(tmp_dir, target_file, public_cases, language=tp_lang) or target_file
        after_passed, after_total = _run_public_cases_on_dir(
            adapter,
            tmp_dir,
            effective_target,
            Path(assignment.public_tests_path),
            public_cases,
            assignment=assignment,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    execution_ms = max(1, int((time.perf_counter() - t0) * 1000))
    before_passed = int(submission.tests_passed or 0)
    before_total = int(submission.tests_total or after_total)
    is_proven_green = after_total > 0 and after_passed == after_total

    proof = FixProof(
        id=f"fp_{uuid.uuid4().hex[:12]}",
        submission_id=submission.id,
        audit_id=None,
        author_user_id=user.id,
        author_role=user.role,
        patched_files_json=json.dumps(safe_patches, ensure_ascii=False),
        unified_diff=unified_diff,
        before_passed=before_passed,
        before_total=before_total,
        after_passed=after_passed,
        after_total=after_total,
        security_fixed_count=0,
        is_proven_green=is_proven_green,
        execution_ms=execution_ms,
    )
    db.add(proof)
    db.commit()
    db.refresh(proof)

    official_score = submission.report.score_total if submission.report else None
    return {
        "proof_id": proof.id,
        "immutable_official_score": official_score,
        "before": {"passed": before_passed, "total": before_total},
        "after": {"passed": after_passed, "total": after_total},
        "is_proven_green": is_proven_green,
        "unified_diff": unified_diff,
        "execution_ms": execution_ms,
        "created_at": proof.created_at.isoformat() if proof.created_at else None,
    }
