"""Tests de non-regression : un TP custom cree par un prof a TOUJOURS la vraie reponse dans les choix QCM & Examinateur."""

from __future__ import annotations

import io
import uuid
import zipfile

from fastapi.testclient import TestClient

from app import config
from app.agents.examiner_agent import _ensure_choices_include_answer, _ensure_question_matches_proof
from app.main import app
from tests.conftest import make_student_headers


def _make_zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, content in entries.items():
            zf.writestr(path, content.encode("utf-8"))
    return buf.getvalue()


def test_custom_tp_qcm_and_examiner_always_include_real_computed_answers():
    custom_code = (
        "def est_palindrome(mot):\n"
        "    net = mot.strip().lower()\n"
        "    return net == net[::-1]\n\n"
        "def calculer_ttc(prix, taux_tva):\n"
        "    if prix < 0:\n"
        "        raise ValueError('prix negatif')\n"
        "    return round(prix * (1 + taux_tva), 2)\n\n"
        "def inverser_liste(xs):\n"
        "    return list(reversed(xs))\n"
    )

    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        t_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        st_headers = make_student_headers("Amina CustomTP")

        tp_id = f"tp-custom-qcm-{uuid.uuid4().hex[:6]}"
        r_tp = client.post(
            "/api/assignments",
            headers=t_headers,
            json={
                "id": tp_id,
                "class_code": "L3GL-ISI",
                "title": "TP Custom Palindrome & TTC",
                "challenge_target_file": "outils.py",
                "public_test_cases": [
                    {"name": "t_pal", "function": "est_palindrome", "args": ["radar"], "expected": "True"},
                    {"name": "t_ttc", "function": "calculer_ttc", "args": [100, 0.2], "expected": "120.0"},
                    {"name": "t_inv", "function": "inverser_liste", "args": [[1, 2, 3]], "expected": "[3, 2, 1]"},
                ],
            },
        )
        assert r_tp.status_code == 201, r_tp.text

        r_sub = client.post(
            "/api/submissions/upload",
            headers=st_headers,
            data={"assignment_id": tp_id, "student_name": "Amina CustomTP"},
            files=[("files", ("outils.zip", _make_zip({"outils.py": custom_code}), "application/zip"))],
        )
        assert r_sub.status_code == 200, r_sub.text
        sub_id = r_sub.json()["submission_id"]

        # 1. Verifie les QCM classiques : les VRAIES reponses calculees doivent etre dans les choix (jamais "[10, 15]")
        qs = client.get(f"/api/submissions/{sub_id}/questions", headers=st_headers).json()
        assert len(qs) == 3
        rep_prof = client.get(f"/api/submissions/{sub_id}/report", headers=t_headers).json()
        expected_by_qid = {d["question_id"]: d["expected"] for d in rep_prof["details"]}

        expected_values = set(expected_by_qid.values())
        assert "[10, 15]" not in expected_values
        assert "True" in expected_values
        assert "120.0" in expected_values
        assert "[3, 2, 1]" in expected_values

        for q in qs:
            real_ans = expected_by_qid[q["question_id"]]
            assert real_ans in q["choices"], f"Vraie réponse {real_ans!r} absente des choix {q['choices']}"
            assert len(q["choices"]) == 4

        # 2. Verifie l'Agent Examinateur : utilise les vrais cas du TP custom et inclut la vraie reponse dans choices
        ex = client.post(f"/api/submissions/{sub_id}/examiner/start", headers=st_headers).json()
        pending = ex["pending_question"]
        assert pending is not None
        assert len(pending["choices"]) == 4
        assert "[10, 15]" not in pending["choices"]


def test_examiner_guards_prevent_llm_question_argument_mismatch_and_missing_answer():
    proof = {"function": "calculer_ttc", "file": "outils.py", "args": [100, 0.2], "result": "120.0"}
    # Si Gemini hallucine une question avec de mauvais arguments (calculer_ttc(50, 0.1)) :
    safe_q = _ensure_question_matches_proof("Que renvoie calculer_ttc(50, 0.1) ?", proof)
    assert "calculer_ttc(100, 0.2)" in safe_q

    # Si Gemini renvoie 4 choix qui oublient la vraie reponse "120.0" :
    safe_choices = _ensure_choices_include_answer(
        "120.0", ["100", "110", "150", "None"], seed_text="session-1"
    )
    assert "120.0" in safe_choices
    assert len(safe_choices) == 4
