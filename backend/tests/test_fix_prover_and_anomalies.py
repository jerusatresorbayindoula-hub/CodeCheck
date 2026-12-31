"""Tests complets Spec 02 : Anomalies regroupees, « Prouver un correctif » (403, immutabilite, anti-traversal)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import config
from app.db.database import SessionLocal
from app.db.models import Report, Submission
from app.main import app
from app.services.anomaly_grouping import group_test_anomalies
from tests.conftest import make_student_headers


def test_anomaly_grouping_clusters_3_identical_errors_into_1_cluster():
    errors = [
        {"test": "test_vide_1", "file": "stats.py", "line": 12, "error": "ZeroDivisionError: division by zero"},
        {"test": "test_vide_2", "file": "stats.py", "line": 12, "error": "ZeroDivisionError: division by zero"},
        {"test": "test_vide_3", "file": "stats.py", "line": 12, "error": "ZeroDivisionError: division by zero"},
        {"test": "test_borne", "file": "stats.py", "line": 25, "error": "AssertionError: assert [10] == [10, 20]"},
    ]
    clusters = group_test_anomalies(errors)
    assert len(clusters) == 2
    assert clusters[0]["exception_type"] == "ZeroDivisionError"
    assert clusters[0]["count"] == 3
    assert len(clusters[0]["affected_tests"]) == 3


def test_prove_fix_enforces_403_during_active_tp_blocks_traversal_and_keeps_score_immutable():
    with TestClient(app) as client:
        st_headers = make_student_headers("Samba FixProver")
        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "Samba FixProver", "repo_url": "local://bon"},
        ).json()["submission_id"]

        # 1. PENDANT TP actif -> etudiant bloque 403 !
        r_locked = client.post(
            f"/api/submissions/{sub_id}/prove-fix",
            headers=st_headers,
            json={"patched_files": {"stats.py": "def moyenne(n): return 0\n"}},
        )
        assert r_locked.status_code == 403

        # 2. Termine QCM + defi -> debloque post-TP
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

        # Genere le rapport officiel et note les valeurs officielles figees
        rep_before = client.get(f"/api/submissions/{sub_id}/report", headers=st_headers).json()
        official_score_before = rep_before["scores"]["total"]

        # 3. Tentative de path traversal -> 400 strictement bloque !
        r_trav = client.post(
            f"/api/submissions/{sub_id}/prove-fix",
            headers=st_headers,
            json={"patched_files": {"../etc/passwd": "hacked"}},
        )
        assert r_trav.status_code == 400

        # 4. Vrai correctif prouve sur copie isolee -> 200 + diff + score officiel IMMUABLE !
        patched_code = (
            "def moyenne(notes):\n"
            "    if not notes:\n"
            "        raise ValueError('liste vide')\n"
            "    return sum(notes) / len(notes)\n\n"
            "def mediane(notes):\n"
            "    if not notes:\n"
            "        raise ValueError('liste vide')\n"
            "    s = sorted(notes)\n"
            "    m = len(s) // 2\n"
            "    return (s[m - 1] + s[m]) / 2 if len(s) % 2 == 0 else s[m]\n\n"
            "def filtrer_valides(notes):\n"
            "    return [n for n in notes if 0 <= n <= 20]\n\n"
            "def mention(note):\n"
            "    if note >= 16:\n"
            "        return 'Très bien'\n"
            "    return 'Passable'\n"
        )
        r_ok = client.post(
            f"/api/submissions/{sub_id}/prove-fix",
            headers=st_headers,
            json={"patched_files": {"stats.py": patched_code}},
        )
        assert r_ok.status_code == 200, r_ok.text
        proof = r_ok.json()
        assert proof["is_proven_green"] is True
        assert proof["after"]["passed"] == proof["after"]["total"] > 0
        assert proof["immutable_official_score"] == official_score_before

        # Verifie en base que le score officiel n'a PAS bouge d'un millimetre
        with SessionLocal() as db:
            rep_db = db.query(Report).filter(Report.submission_id == sub_id).first()
            sub_db = db.get(Submission, sub_id)
            assert rep_db is not None and rep_db.score_total == official_score_before
            assert sub_db is not None

        # 5. GET /fix-proofs renvoie l'historique et autorise aussi le prof
        login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        t_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        r_hist = client.get(f"/api/submissions/{sub_id}/fix-proofs", headers=t_headers)
        assert r_hist.status_code == 200
        assert r_hist.json()["can_prove_fix"] is True
        assert len(r_hist.json()["fix_proofs"]) >= 1
