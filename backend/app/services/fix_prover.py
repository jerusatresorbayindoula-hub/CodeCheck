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

from app.config import is_host_probe_allowed
from app.db.models import Assignment, FixProof, Submission, User
from app.orchestrator import get_language_adapter
from app.reports.builder import is_evaluation_complete
from app.sandbox.case_evaluator import evaluate_cases_server_side, values_match
from app.sandbox.docker_runner import materialize_workspace_files, normalize_safe_relpath

_PROBE_SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "probe.py"
_PROBE_MARKER = "___CODECHECK_PROBE_JSON___"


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
                        files_map[str(item["path"])] = str(item.get("content") or "")
            elif isinstance(parsed, dict):
                for k, v in parsed.items():
                    files_map[str(k)] = str(v)
        except json.JSONDecodeError:
            pass
    if not files_map and sub.source_code_snapshot:
        target = assignment.challenge_target_file
        if not target or target.lower() == "auto":
            target = "stats.py"
        files_map[target] = sub.source_code_snapshot
    return files_map


def _run_public_cases_on_dir(
    adapter,
    workspace_dir: Path,
    target_file: str,
    public_tests_dir: Path,
    public_cases: list[dict],
) -> tuple[int, int]:
    """Execute les tests publics (Docker si actif, sinon sonde Python bornee sur les cas publics)."""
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
        target_path = (workspace_dir / target_file).resolve()
        for case in public_cases:
            fn = str(case.get("function") or "")
            args = case.get("args") or []
            if not target_path.exists() or not _PROBE_SCRIPT.exists():
                continue
            try:
                proc = subprocess.run(
                    [sys.executable, str(_PROBE_SCRIPT), str(target_path), fn, json.dumps(args), "3"],
                    cwd=str(workspace_dir),
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                out = proc.stdout or ""
                if _PROBE_MARKER in out:
                    line = out.split(_PROBE_MARKER, 1)[1].strip().splitlines()[0]
                    probe = json.loads(line)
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

    # Valide strictement TOUS les chemins contre path traversal
    safe_patches: dict[str, str] = {}
    for raw_path, content in patched_files.items():
        clean_path = normalize_safe_relpath(raw_path, require_py=False)
        safe_patches[clean_path] = str(content)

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
        target_file = next(iter(safe_patches.keys()), next(iter(original_map.keys()), "stats.py"))

    target_image = (
        assignment.docker_image
        if (assignment.image_status == "ready" and assignment.docker_image)
        else None
    )
    adapter = get_language_adapter(docker_image=target_image)

    t0 = time.perf_counter()
    tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_fixproof_"))
    try:
        merged_snapshot_list = [{"path": k, "content": v} for k, v in merged_map.items()]
        materialize_workspace_files(
            tmp_dir,
            files_snapshot_json=json.dumps(merged_snapshot_list, ensure_ascii=False),
        )
        after_passed, after_total = _run_public_cases_on_dir(
            adapter,
            tmp_dir,
            target_file,
            Path(assignment.public_tests_path),
            public_cases,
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
