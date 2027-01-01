"""Tests complets Partie 1 : Upload securise (dossier/ZIP) + Mode Audit de Projet Autonome + Correlation."""

from __future__ import annotations

import io
import stat
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.sandbox.upload_handler import UploadSecurityError, extract_safe_zip
from tests.conftest import make_student_headers


def _make_zip(entries: dict[str, bytes | str], symlink_entries: list[str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, data in entries.items():
            raw = data.encode("utf-8") if isinstance(data, str) else data
            zf.writestr(path, raw)
        for sym_path in symlink_entries or []:
            info = zipfile.ZipInfo(sym_path)
            info.create_system = 3  # Unix
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return buf.getvalue()


def test_upload_security_blocks_zipslip_symlinks_and_zipbomb():
    # 1. Anti-ZipSlip (traversee de repertoire ../)
    zip_slip = _make_zip({"../../etc/passwd": "root:x:0:0"})
    try:
        extract_safe_zip(zip_slip)
        assert False, "ZipSlip aurait du etre bloque"
    except UploadSecurityError as exc:
        assert "ZipSlip" in str(exc) or ".." in str(exc)

    # 2. Anti-Symlink dans ZIP
    zip_sym = _make_zip({"stats.py": "def f(): return 1\n"}, symlink_entries=["leak.py"])
    try:
        extract_safe_zip(zip_sym)
        assert False, "Symlink ZIP aurait du etre bloque"
    except UploadSecurityError as exc:
        assert "symbolique" in str(exc).lower()

    # 3. Anti-ZipBomb (> 50 fichiers)
    too_many = {f"f_{i}.py": f"x = {i}\n" for i in range(55)}
    zip_many = _make_zip(too_many)
    try:
        extract_safe_zip(zip_many)
        assert False, "Trop de fichiers aurait du etre bloque"
    except UploadSecurityError as exc:
        assert "50" in str(exc) or "fichiers" in str(exc).lower()


def test_submission_upload_zip_runs_full_tp_pipeline():
    stats_code = (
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
        "    return [n for n in notes if 0 <= n <= 20]\n"
    )
    archive = _make_zip({"mon_tp/stats.py": stats_code})

    with TestClient(app) as client:
        headers = make_student_headers("Awa Upload")
        res = client.post(
            "/api/submissions/upload",
            headers=headers,
            data={"assignment_id": "tp1", "student_name": "Awa Upload"},
            files=[("files", ("mon_tp.zip", archive, "application/zip"))],
        )
        assert res.status_code == 200, res.text
        sub_id = res.json()["submission_id"]

        state = client.get(f"/api/submissions/{sub_id}", headers=headers)
        assert state.status_code == 200
        body = state.json()
        assert body["status"] == "ready", body
        assert body["repo_url"].startswith("upload://")
        assert body["tests_total"] > 0
        assert body["tests_passed"] == body["tests_total"]


def test_autonomous_audit_3_states_security_and_prove_fix():
    with TestClient(app) as client:
        headers = make_student_headers("Moussa Audit")

        # 1. Lance le Mode Audit sur le projet demo (bugs metier + failles securite + exigence UI non verifiable)
        res = client.post(
            "/api/audit/run",
            headers=headers,
            data={"project_name": "demo_facturation", "specs_text": "", "use_demo": "true"},
        )
        assert res.status_code == 200, res.text
        audit = res.json()
        audit_id = audit["audit_id"]

        # Couverture en 3 etats verifiee :
        cov = audit["coverage_counts"]
        assert cov["verifiee"] >= 1, audit
        assert cov["en_echec"] >= 1, audit
        assert cov["non_verifiee"] >= 1, audit

        # Failles securite deterministes (0 LLM) : secret + SQLi + eval + dependances non epinglees
        rule_ids = {f["rule_id"] for f in audit["security"]["findings"]}
        assert "SEC-RCE-001" in rule_ids
        assert "SEC-SQLI-001" in rule_ids
        assert any(r.startswith("SEC-SECRET") for r in rule_ids)

        # 2. Prouver un correctif sur copie isolee (corrige bugs + retire failles)
        fixed_code = (
            '"""Version corrigee sans bugs ni failles."""\n'
            "import os\n\n"
            'API_KEY = os.getenv("DEMO_API_KEY", "")\n\n'
            "def calculer_moyenne(notes):\n"
            "    if not notes:\n"
            "        raise ValueError('liste vide')\n"
            "    return round(sum(notes) / len(notes), 2)\n\n"
            "def appliquer_remise(montant, taux):\n"
            "    if taux < 0 or taux > 100:\n"
            "        raise ValueError('taux invalide')\n"
            "    return round(montant * (1 - taux / 100), 2)\n\n"
            "def chercher_client(conn, nom):\n"
            '    return conn.execute("SELECT * FROM clients WHERE nom = ?", (nom,)).fetchall()\n'
        )
        fix_res = client.post(
            f"/api/audit/{audit_id}/prove-fix",
            headers=headers,
            json={"target_file": "facturation.py", "proposed_code": fixed_code},
        )
        assert fix_res.status_code == 200, fix_res.text
        fix_body = fix_res.json()
        assert fix_body["proved"] is True, fix_body
        assert fix_body["after"]["tests_passed"] > fix_body["before"]["tests_passed"]
        assert fix_body["after"]["security_issues"] < fix_body["before"]["security_issues"]
        assert "avant/facturation.py" in fix_body["diff"]
        assert "apres/facturation.py" in fix_body["diff"]

        # 3. Verifie que l'audit original n'a PAS ete altere
        original_after = client.get(f"/api/audit/{audit_id}", headers=headers)
        assert original_after.status_code == 200
        assert original_after.json()["tests_summary"]["passed"] == audit["tests_summary"]["passed"]


def test_audit_correlation_emits_neutral_signal_on_matching_tp_submission():
    tp_code = (
        "def moyenne(notes):\n"
        "    if not notes:\n"
        "        raise ValueError('vide')\n"
        "    return sum(notes) / len(notes)\n\n"
        "def mediane(notes):\n"
        "    if not notes:\n"
        "        raise ValueError('vide')\n"
        "    s = sorted(notes)\n"
        "    m = len(s) // 2\n"
        "    return (s[m - 1] + s[m]) / 2 if len(s) % 2 == 0 else s[m]\n\n"
        "def filtrer_valides(notes):\n"
        "    return [n for n in notes if 0 <= n <= 20]\n"
    )
    # Code avec variables renommees pour tester la normalisation AST canonique !
    renamed_tp_code = (
        "def moyenne(valeurs):\n"
        "    if not valeurs:\n"
        "        raise ValueError('vide')\n"
        "    return sum(valeurs) / len(valeurs)\n\n"
        "def mediane(valeurs):\n"
        "    if not valeurs:\n"
        "        raise ValueError('vide')\n"
        "    trie = sorted(valeurs)\n"
        "    idx = len(trie) // 2\n"
        "    return (trie[idx - 1] + trie[idx]) / 2 if len(trie) % 2 == 0 else trie[idx]\n\n"
        "def filtrer_valides(valeurs):\n"
        "    return [x for x in valeurs if 0 <= x <= 20]\n"
    )

    with TestClient(app) as client:
        headers = make_student_headers("Ibrahima Correlation")
        audit_zip = _make_zip({"stats.py": tp_code})
        r_audit = client.post(
            "/api/audit/run",
            headers=headers,
            data={
                "project_name": "pre_check_stats",
                "specs_text": "EX-01 : moyenne([10, 14, 16]) == 13.333333333333334",
            },
            files=[("files", ("stats.zip", audit_zip, "application/zip"))],
        )
        assert r_audit.status_code == 200, r_audit.text

        # Soumission officielle du TP avec variables renommees
        sub_zip = _make_zip({"stats.py": renamed_tp_code})
        r_sub = client.post(
            "/api/submissions/upload",
            headers=headers,
            data={"assignment_id": "tp1", "student_name": "Ibrahima Correlation"},
            files=[("files", ("sub.zip", sub_zip, "application/zip"))],
        )
        assert r_sub.status_code == 200, r_sub.text
        sub_id = r_sub.json()["submission_id"]

        # Termine QCM + defi pour debloquer le rapport complet
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=headers).json()
        client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=headers,
            json={"answers": [{"question_id": q["question_id"], "answer": q["choices"][0]} for q in qs]},
        )
        client.get(f"/api/submissions/{sub_id}/challenge", headers=headers)
        passing_defi = (
            renamed_tp_code
            + "\ndef _filter_none(x):\n    if not x:\n        raise ValueError('empty')\n    return [v for v in x if v is not None]\n"
        )
        client.post(
            f"/api/submissions/{sub_id}/challenge",
            headers=headers,
            json={"code": passing_defi},
        )

        # Cote etudiant : le signal de correlation anti-triche reste strictement masque
        rep_stu = client.get(f"/api/submissions/{sub_id}/report", headers=headers)
        assert rep_stu.status_code == 200, rep_stu.text
        assert "audit_correlation_signal" not in rep_stu.json()["flags"]
        assert "Signal contextuel" not in rep_stu.json()["explanation"]

        # Cote enseignant proprietaire : le signal neutre est bien visible
        from app import config

        login_prof = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        assert login_prof.status_code == 200, login_prof.text
        prof_headers = {"Authorization": f"Bearer {login_prof.json()['access_token']}"}
        rep = client.get(f"/api/submissions/{sub_id}/report", headers=prof_headers)
        assert rep.status_code == 200, rep.text
        rep_body = rep.json()
        assert "audit_correlation_signal" in rep_body["flags"]
        assert "Signal contextuel" in rep_body["explanation"]


def test_spec_audit_fail_closed_zero_tests_score_and_second_failure_reason():
    from app.agents.spec_audit_agent import SpecAuditAgent

    class _InfraErrorAdapter:
        supports_server_side_cases = True

        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxError",
                "error_kind": "infra",
                "error": "ValueError leaked in stderr",
            }

    files = [{"path": "mod.py", "content": "def calc(x):\n    return x\n"}]
    specs = "EX-01 : calc([]) doit lever ValueError\n"

    # 1. Erreur infra dont stderr contient "ValueError" -> JAMAIS verifiee, classee non_verifiee, score test=0/60
    report, traces = SpecAuditAgent(_InfraErrorAdapter()).audit_project(files=files, specs_text=specs)
    assert report["requirements"][0]["status"] == "non_verifiee"
    assert report["coverage_counts"] == {"verifiee": 0, "en_echec": 0, "non_verifiee": 1}
    assert report["tests_summary"]["total"] == 0
    # Aucune faille statique -> 40.0 max (0/60 test points tant que 0 test execute !)
    assert report["overall_score"] == 40.0
    assert traces[-1].status == "error"

    # 2. Premier test OK, deuxieme en echec -> reason_fr cite bien le 2e test echoue
    class _PassThenFailAdapter:
        supports_server_side_cases = True

        def call_function(self, _repo_dir, _target_file, _func_name, args):
            if args == [1]:
                return {"ok": True, "value": "2", "exception": None}
            return {"ok": True, "value": "999", "exception": None}

    specs_two = "EX-01 : calc(1) == 2 et calc(2) == 4\n"
    report2, _ = SpecAuditAgent(_PassThenFailAdapter()).audit_project(files=files, specs_text=specs_two)
    req2 = report2["requirements"][0]
    assert req2["status"] == "en_echec"
    assert "999" in req2["reason_fr"]
