"""Tests complements Spec 01 (#18) : correlation multi-comptes (same_account=False) & 0 % faux positifs avec allow_self_audit."""

from __future__ import annotations

import io
import uuid
import zipfile

from fastapi.testclient import TestClient

from app import config
from app.main import app
from tests.conftest import make_student_headers


def _make_zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, content in entries.items():
            zf.writestr(path, content.encode("utf-8"))
    return buf.getvalue()


def test_spec01_cross_account_correlation_and_allow_self_audit_zero_false_positives():
    code_a = (
        "def calcul_spec(donnees):\n"
        "    if not donnees:\n"
        "        raise ValueError('vide')\n"
        "    return sum(donnees) / len(donnees)\n"
    )
    code_b_renamed = (
        "def calcul_spec(valeurs):\n"
        "    if not valeurs:\n"
        "        raise ValueError('vide')\n"
        "    return sum(valeurs) / len(valeurs)\n"
    )

    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        t_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        user_b = make_student_headers("Camarade Auditeur")
        user_a = make_student_headers("Etudiant Soumetteur")

        # 1. Utilisateur B audite le code en Mode Audit Autonome
        r_aud = client.post(
            "/api/audit/run",
            headers=user_b,
            data={"project_name": "audit_cross", "specs_text": "EX-01 : calcul_spec([10, 20]) == 15.0"},
            files=[("files", ("proj.zip", _make_zip({"module.py": code_a}), "application/zip"))],
        )
        assert r_aud.status_code == 200

        # 2. TP classique (allow_self_audit=False) : Utilisateur A soumet le code renomme -> signal detecte avec same_account=False !
        pub_cases = [{"name": "test_calcul", "function": "calcul_spec", "args": [[10, 20]], "expected": "15.0"}]
        tp_strict_id = f"tp-strict-{uuid.uuid4().hex[:6]}"
        r_tp1 = client.post(
            "/api/assignments",
            headers=t_headers,
            json={
                "id": tp_strict_id,
                "class_code": "L3GL-ISI",
                "title": "TP Strict Correlation",
                "challenge_target_file": "module.py",
                "public_test_cases": pub_cases,
                "allow_self_audit": False,
            },
        )
        assert r_tp1.status_code == 201, r_tp1.text
        assert r_tp1.json()["allow_self_audit"] is False

        sub1 = client.post(
            "/api/submissions/upload",
            headers=user_a,
            data={"assignment_id": tp_strict_id, "student_name": "Etudiant Soumetteur"},
            files=[("files", ("sub1.zip", _make_zip({"module.py": code_b_renamed}), "application/zip"))],
        ).json()["submission_id"]

        # Etudiant bloque sur /audit-signals (403)
        assert client.get(f"/api/submissions/{sub1}/audit-signals", headers=user_a).status_code == 403

        # Enseignant voit le signal neutre multi-comptes (same_account == False)
        sig_strict = client.get(f"/api/submissions/{sub1}/audit-signals", headers=t_headers)
        assert sig_strict.status_code == 200, sig_strict.text
        sig_body = sig_strict.json()
        assert sig_body["count"] >= 1
        assert any(s["same_account"] is False and s["ast_similarity_pct"] >= 80 for s in sig_body["signals"])

        # 3. TP PFE avec allow_self_audit=True -> 0 signal (0 % faux positifs garanti !)
        tp_pfe_id = f"tp-pfe-{uuid.uuid4().hex[:6]}"
        r_tp2 = client.post(
            "/api/assignments",
            headers=t_headers,
            json={
                "id": tp_pfe_id,
                "class_code": "L3GL-ISI",
                "title": "Projet PFE Auto-Audit Autorise",
                "challenge_target_file": "module.py",
                "public_test_cases": pub_cases,
                "allow_self_audit": True,
            },
        )
        assert r_tp2.status_code == 201
        assert r_tp2.json()["allow_self_audit"] is True

        sub2 = client.post(
            "/api/submissions/upload",
            headers=user_a,
            data={"assignment_id": tp_pfe_id, "student_name": "Etudiant Soumetteur"},
            files=[("files", ("sub2.zip", _make_zip({"module.py": code_b_renamed}), "application/zip"))],
        ).json()["submission_id"]

        sig_pfe = client.get(f"/api/submissions/{sub2}/audit-signals", headers=t_headers)
        assert sig_pfe.status_code == 200
        assert sig_pfe.json()["allow_self_audit"] is True
        assert sig_pfe.json()["count"] == 0
        assert sig_pfe.json()["signals"] == []
