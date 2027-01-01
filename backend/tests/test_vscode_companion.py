"""Tests complets pour l'Extension VS Code Compagnon (PDF Innovation #4).

Couvre :
- Session signee HMAC-SHA256 (`POST /api/companion/session`)
- Verification Preuve de Travail Authentique (progressive, collage eleve, signature falsifiee, fichier modifie)
- Soumission 1-clic depuis VS Code (`POST /api/companion/submit`) + anti-ZipSlip
- Verrou anti-triche strict sur le debriefing lateral (`GET /api/companion/submissions/{id}/debrief`)
  pendant le TP actif puis deblocage post-TP avec diagnostics fichier/ligne + Tuteur IA
- Presence de `vscode_typing_proof` dans le rapport final enseignant
"""

from __future__ import annotations

import hashlib
import hmac

from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services.typing_proof import (
    build_proof_canonical_message,
    compute_files_content_sha256,
)
from tests.conftest import make_student_headers


def _get_teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _sign_proof(
    session: dict,
    files: list[dict],
    *,
    keystrokes: int = 45,
    typed_chars: int = 60,
    pasted_chars: int = 5,
    paste_events: int = 1,
    large_paste_events: int = 0,
    deletions: int = 6,
    active_seconds: int = 4,
    files_edited: int = 1,
    override_sig: str | None = None,
) -> dict:
    sha = compute_files_content_sha256(files)
    canonical = build_proof_canonical_message(
        session_id=session["session_id"],
        assignment_id=session["assignment_id"],
        issued_at=session["issued_at"],
        content_sha256=sha,
        keystrokes=keystrokes,
        typed_chars=typed_chars,
        pasted_chars=pasted_chars,
        paste_events=paste_events,
        large_paste_events=large_paste_events,
        deletions=deletions,
        active_seconds=active_seconds,
        files_edited=files_edited,
    )
    sig = override_sig or hmac.new(
        session["proof_key"].encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return {
        "session_id": session["session_id"],
        "issued_at": session["issued_at"],
        "content_sha256": sha,
        "signature": sig,
        "keystrokes": keystrokes,
        "typed_chars": typed_chars,
        "pasted_chars": pasted_chars,
        "paste_events": paste_events,
        "large_paste_events": large_paste_events,
        "deletions": deletions,
        "active_seconds": active_seconds,
        "files_edited": files_edited,
    }


def test_vscode_companion_end_to_end_authentic_proof_and_post_tp_debrief():
    stats_code = (config.DEMO_REPOS_DIR / "bon" / "stats.py").read_text(encoding="utf-8")
    files = [{"path": "stats.py", "content": stats_code}]

    with TestClient(app) as client:
        # 1. Authentification obligatoire
        assert client.post("/api/companion/session", json={"assignment_id": "tp1"}).status_code == 401

        st_headers = make_student_headers("Mamadou VSCode")
        t_headers = _get_teacher_headers(client)

        # 2. Ouverture d'une session signee HMAC
        r_sess = client.post(
            "/api/companion/session",
            headers=st_headers,
            json={"assignment_id": "tp1"},
        )
        assert r_sess.status_code == 200, r_sess.text
        session = r_sess.json()
        assert len(session["proof_key"]) == 64

        # 3. Soumission 1-clic avec Preuve de Travail Authentique progressive signee
        proof = _sign_proof(session, files)
        r_sub = client.post(
            "/api/companion/submit",
            headers=st_headers,
            json={
                "assignment_id": "tp1",
                "student_name": "Mamadou VSCode",
                "files": files,
                "typing_proof": proof,
            },
        )
        assert r_sub.status_code == 200, r_sub.text
        body = r_sub.json()
        sub_id = body["submission_id"]
        assert body["typing_proof"]["signature_valid"] is True
        assert body["typing_proof"]["content_hash_match"] is True
        assert body["typing_proof"]["verdict_code"] == "authentic_progressive"
        assert f"/suivi/{sub_id}" in body["tracking_url"]

        # 4. PENDANT le TP actif -> debriefing lateral strictement VERROUILLE pour l'etudiant !
        r_locked = client.get(f"/api/companion/submissions/{sub_id}/debrief", headers=st_headers)
        assert r_locked.status_code == 200, r_locked.text
        locked_data = r_locked.json()
        assert locked_data["locked"] is True
        assert locked_data["tutor_allowed"] is False
        assert locked_data["scores"] is None
        assert locked_data["diagnostics"] == []

        # 5. Termine QCM + Defi dans la salle web verrouillee -> debloque le debriefing VS Code
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=st_headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=st_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in qs]},
        )
        ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=st_headers).json()
        passing_defi = (
            ch["starter_code"]
            + "\ndef _filter_none(x):\n    if not x:\n        raise ValueError('empty')\n    return [v for v in x if v is not None]\n"
        )
        client.post(f"/api/submissions/{sub_id}/challenge", headers=st_headers, json={"code": passing_defi})

        r_unlocked = client.get(f"/api/companion/submissions/{sub_id}/debrief", headers=st_headers)
        assert r_unlocked.status_code == 200, r_unlocked.text
        debrief = r_unlocked.json()
        assert debrief["locked"] is False
        assert debrief["tutor_allowed"] is True
        assert debrief["scores"]["total"] >= 0
        assert debrief["typing_proof"]["verdict_code"] == "authentic_progressive"

        # 6. Cote enseignant : la preuve de frappe est bien visible dans le rapport officiel + export PDF (A07)
        rep_prof = client.get(f"/api/submissions/{sub_id}/report", headers=t_headers).json()
        assert rep_prof["vscode_typing_proof"] is not None
        assert rep_prof["vscode_typing_proof"]["signature_valid"] is True
        assert rep_prof["vscode_typing_proof"]["verdict_code"] == "authentic_progressive"

        pdf_resp = client.get(f"/api/submissions/{sub_id}/report/pdf", headers=t_headers)
        assert pdf_resp.status_code == 200
        assert pdf_resp.headers["content-type"].startswith("application/pdf")
        assert pdf_resp.content.startswith(b"%PDF-1.4")

        # 7. A11 : rejouer la meme session consommee doit etre rejete (unverified_signature)
        r_replay = client.post(
            "/api/companion/submit",
            headers=st_headers,
            json={"assignment_id": "tp1", "files": files, "typing_proof": proof},
        )
        assert r_replay.status_code == 200
        assert r_replay.json()["typing_proof"]["signature_valid"] is False
        assert r_replay.json()["typing_proof"]["verdict_code"] == "unverified_signature"


def test_vscode_companion_detects_tampered_proof_high_paste_and_path_traversal():
    stats_code = (config.DEMO_REPOS_DIR / "bon" / "stats.py").read_text(encoding="utf-8")
    files = [{"path": "stats.py", "content": stats_code}]

    with TestClient(app) as client:
        st_headers = make_student_headers("Fatou Security")
        session = client.post(
            "/api/companion/session",
            headers=st_headers,
            json={"assignment_id": "tp1"},
        ).json()

        # 1. Signature falsifiee -> unverified_signature
        bad_proof = _sign_proof(session, files, override_sig="0" * 64)
        r_bad = client.post(
            "/api/companion/submit",
            headers=st_headers,
            json={"assignment_id": "tp1", "files": files, "typing_proof": bad_proof},
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["typing_proof"]["signature_valid"] is False
        assert r_bad.json()["typing_proof"]["verdict_code"] == "unverified_signature"

        # 2. Gros copier-coller (signature valide) -> signal contextuel neutre high_paste_ratio
        paste_proof = _sign_proof(
            session,
            files,
            keystrokes=5,
            typed_chars=12,
            pasted_chars=650,
            paste_events=3,
            large_paste_events=3,
            active_seconds=3,
        )
        r_paste = client.post(
            "/api/companion/submit",
            headers=st_headers,
            json={"assignment_id": "tp1", "files": files, "typing_proof": paste_proof},
        )
        assert r_paste.status_code == 200
        assert r_paste.json()["typing_proof"]["signature_valid"] is True
        assert r_paste.json()["typing_proof"]["verdict_code"] == "high_paste_ratio"

        # 3. Path traversal bloque (400)
        r_trav = client.post(
            "/api/companion/submit",
            headers=st_headers,
            json={"assignment_id": "tp1", "files": [{"path": "../evil.py", "content": "x = 1\n"}]},
        )
        assert r_trav.status_code == 400
