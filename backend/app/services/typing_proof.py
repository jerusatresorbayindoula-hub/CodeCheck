"""Service de Preuve de Travail Authentique signee pour l'Extension VS Code Compagnon (PDF #4).

Role :
- Delivre une session signee (HMAC-SHA256) lorsque l'etudiant commence a coder dans VS Code.
- Verifie la signature HMAC + l'integrite SHA-256 des fichiers soumis en 1 clic.
- Evalue de maniere 100 % deterministe (0 LLM) la dynamique de redaction
  (frappe progressive vs gros copier-coller) pour produire un signal contextuel neutre
  qui protege les etudiants honnetes.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any

from app import config

SESSION_TTL_SECONDS = 6 * 3600  # 6 heures (une seance complete de TP)


def _derive_session_proof_key(session_id: str, user_id: str, assignment_id: str, issued_at: int) -> str:
    """Derive une cle HMAC ephemere liee a (session_id, user_id, assignment_id, issued_at) sans etat RAM requis."""
    msg = f"cc-vscode-key|{session_id}|{user_id}|{assignment_id}|{issued_at}".encode("utf-8")
    return hmac.new(config.JWT_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def create_companion_session(user_id: str, assignment_id: str) -> dict[str, Any]:
    """Cree un jeton de session signe permettant a l'extension VS Code de signer sa telemetrie."""
    session_id = secrets.token_hex(16)
    issued_at = int(time.time())
    expires_at = issued_at + SESSION_TTL_SECONDS
    proof_key = _derive_session_proof_key(session_id, user_id, assignment_id, issued_at)
    return {
        "session_id": session_id,
        "assignment_id": assignment_id,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "proof_key": proof_key,
        "algorithm": "HMAC-SHA256",
    }


def compute_files_content_sha256(files: list[dict[str, Any]]) -> str:
    """Calcule un hash SHA-256 canonique et deterministe sur la liste de fichiers {path, content}."""
    h = hashlib.sha256()
    normalized = sorted(
        (
            str(item.get("path") or "").replace("\\", "/").lstrip("./"),
            str(item.get("content") or "").replace("\r\n", "\n"),
        )
        for item in files
        if isinstance(item, dict) and item.get("path")
    )
    for rel_path, content in normalized:
        h.update(rel_path.encode("utf-8"))
        h.update(b"\x00")
        h.update(content.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def build_proof_canonical_message(
    *,
    session_id: str,
    assignment_id: str,
    issued_at: int,
    content_sha256: str,
    keystrokes: int,
    typed_chars: int,
    pasted_chars: int,
    paste_events: int,
    large_paste_events: int,
    deletions: int,
    active_seconds: int,
    files_edited: int,
) -> str:
    """Format canonique signe en HMAC-SHA256 par l'extension VS Code et verifie par le serveur."""
    return "|".join(
        [
            "v1",
            session_id,
            assignment_id,
            str(issued_at),
            content_sha256,
            str(keystrokes),
            str(typed_chars),
            str(pasted_chars),
            str(paste_events),
            str(large_paste_events),
            str(deletions),
            str(active_seconds),
            str(files_edited),
        ]
    )


def verify_and_summarize_typing_proof(
    *,
    raw_proof: dict[str, Any] | None,
    user_id: str,
    assignment_id: str,
    submitted_files: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Verifie la signature HMAC + hash des fichiers et produit un resume neutre et factuel."""
    if not raw_proof or not isinstance(raw_proof, dict):
        return None

    session_id = str(raw_proof.get("session_id") or "").strip()
    try:
        issued_at = int(raw_proof.get("issued_at") or 0)
        keystrokes = max(0, int(raw_proof.get("keystrokes") or 0))
        typed_chars = max(0, int(raw_proof.get("typed_chars") or 0))
        pasted_chars = max(0, int(raw_proof.get("pasted_chars") or 0))
        paste_events = max(0, int(raw_proof.get("paste_events") or 0))
        large_paste_events = max(0, int(raw_proof.get("large_paste_events") or 0))
        deletions = max(0, int(raw_proof.get("deletions") or 0))
        active_seconds = max(0, int(raw_proof.get("active_seconds") or 0))
        files_edited = max(0, int(raw_proof.get("files_edited") or 0))
    except (TypeError, ValueError):
        return {
            "source": "vscode_companion",
            "signature_valid": False,
            "content_hash_match": False,
            "verdict_code": "unverified_signature",
            "summary_fr": "Preuve de frappe VS Code malformée (non prise en compte).",
        }

    client_sha256 = str(raw_proof.get("content_sha256") or "").strip().lower()
    client_sig = str(raw_proof.get("signature") or "").strip().lower()
    server_sha256 = compute_files_content_sha256(submitted_files)
    content_hash_match = bool(client_sha256) and hmac.compare_digest(client_sha256, server_sha256)

    now = int(time.time())
    not_expired = issued_at > 0 and (now - issued_at) <= SESSION_TTL_SECONDS and (issued_at - now) <= 300

    signature_valid = False
    if session_id and client_sig and not_expired:
        expected_key = _derive_session_proof_key(session_id, user_id, assignment_id, issued_at)
        canonical = build_proof_canonical_message(
            session_id=session_id,
            assignment_id=assignment_id,
            issued_at=issued_at,
            content_sha256=client_sha256,
            keystrokes=keystrokes,
            typed_chars=typed_chars,
            pasted_chars=pasted_chars,
            paste_events=paste_events,
            large_paste_events=large_paste_events,
            deletions=deletions,
            active_seconds=active_seconds,
            files_edited=files_edited,
        )
        expected_sig = hmac.new(
            expected_key.encode("utf-8"),
            canonical.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        signature_valid = hmac.compare_digest(client_sig, expected_sig)

    total_inserted = typed_chars + pasted_chars
    paste_ratio = round(pasted_chars / total_inserted, 3) if total_inserted > 0 else 0.0

    if not signature_valid or not content_hash_match:
        verdict_code = "unverified_signature"
        summary_fr = (
            "Preuve de rédaction VS Code non vérifiée (signature expirée/invalide ou fichiers modifiés après signature)."
        )
    elif typed_chars >= 40 and paste_ratio <= 0.35 and large_paste_events <= 1:
        verdict_code = "authentic_progressive"
        summary_fr = (
            f"Preuve de Travail Authentique vérifiée (VS Code) : rédaction progressive "
            f"({keystrokes} frappes, {typed_chars} car. saisis, ratio collage {int(paste_ratio * 100)} %, "
            f"{active_seconds}s d'édition active)."
        )
    elif paste_ratio >= 0.70 or large_paste_events >= 3:
        verdict_code = "high_paste_ratio"
        summary_fr = (
            f"Signal contextuel VS Code (non accusatoire) : forte proportion de copier-coller observée "
            f"({int(paste_ratio * 100)} %, {large_paste_events} collage(s) > 80 car. sur {active_seconds}s)."
        )
    else:
        verdict_code = "mixed_editing"
        summary_fr = (
            f"Rédaction mixte vérifiée (VS Code) : {keystrokes} frappes, {typed_chars} car. saisis, "
            f"{pasted_chars} car. collés ({int(paste_ratio * 100)} %), {active_seconds}s actives."
        )

    return {
        "source": "vscode_companion",
        "session_id": session_id[:32],
        "signature_valid": signature_valid,
        "content_hash_match": content_hash_match,
        "keystrokes": keystrokes,
        "typed_chars": typed_chars,
        "pasted_chars": pasted_chars,
        "paste_events": paste_events,
        "large_paste_events": large_paste_events,
        "deletions": deletions,
        "active_seconds": active_seconds,
        "files_edited": files_edited,
        "paste_ratio": paste_ratio,
        "verdict_code": verdict_code,
        "summary_fr": summary_fr,
        "verified_at": now,
    }
