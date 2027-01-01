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


def test_generator_filters_infra_and_timeout_all_branches_keeps_student_timeout_and_4_choices(tmp_path):
    from unittest.mock import patch

    from app.agents.question_agent import ASTQuestionAgent
    from app.llm.fallback import FallbackLLMClient
    from app.questions.generator import generate_qlc_questions

    fns = [
        {"file": "stats.py", "name": "moyenne", "args": ["notes"], "lineno": 1, "importance": 5},
        {"file": "stats.py", "name": "filtrer_valides", "args": ["notes"], "lineno": 5, "importance": 4},
    ]

    class _SeqAdapter:
        def __init__(self, responses):
            self._responses = list(responses)
            self._idx = 0

        def call_function(self, _repo_dir, _target_file, _fn, _args):
            res = self._responses[self._idx % len(self._responses)]
            self._idx += 1
            return dict(res)

    class _SparseLLM(FallbackLLMClient):
        def format_question(self, _code, raw_prompt, computed_answer):
            return {"text": raw_prompt, "choices": [computed_answer, computed_answer], "correct_answer": computed_answer}

    bad_probes = [
        {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"},
        {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "timeout"},
        {"ok": False, "value": None, "exception": "FileNotFoundError", "error_kind": "infra"},
        {"ok": False, "value": None, "exception": "ResultTooLarge", "error_kind": "infra"},
    ]
    student_timeout = {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "student"}

    # 1. Branche configured_probes : ignore toutes erreurs infra/timeout, garde TimeoutError metier
    cfg_probes = [
        {"function": "moyenne", "args": [[1]], "prompt": "p1"},
        {"function": "moyenne", "args": [[2]], "prompt": "p2"},
        {"function": "moyenne", "args": [[3]], "prompt": "p3"},
    ]
    with patch("app.questions.generator._load_assignment_probes", return_value=cfg_probes):
        qs_cfg = generate_qlc_questions(
            tmp_path, "stats.py", "def moyenne(notes): pass", fns,
            _SeqAdapter([bad_probes[0], bad_probes[1], student_timeout]),
            _SparseLLM(), assignment_id="tp1",
        )
    assert len(qs_cfg) == 1
    assert qs_cfg[0]["correct_answer"] == "TimeoutError"
    import json as _json
    choices = _json.loads(qs_cfg[0]["choices_json"])
    assert len(choices) == 4 and len(set(choices)) == 4 and "TimeoutError" in choices

    # 2. Branche public_test_cases (inclut tp2-panier sans probes chargees)
    pub_cases = [
        {"function": "moyenne", "args": [[1]]},
        {"function": "moyenne", "args": [[2]]},
        {"function": "moyenne", "args": [[3]]},
    ]
    with patch("app.questions.generator._load_assignment_probes", return_value=[]):
        qs_pub = generate_qlc_questions(
            tmp_path, "stats.py", "def moyenne(notes): pass", fns,
            _SeqAdapter([bad_probes[2], bad_probes[3], {"ok": True, "value": "99", "exception": None}]),
            _SparseLLM(), assignment_id="tp2-panier", public_test_cases=pub_cases,
        )
    assert len(qs_pub) == 1
    assert qs_pub[0]["correct_answer"] == "99"

    # 3. Branche defaut tp1 : ignore infra/timeout, garde seulement les reponses valides
    with patch("app.questions.generator._load_assignment_probes", return_value=[]):
        qs_def = generate_qlc_questions(
            tmp_path, "stats.py", "def moyenne(notes): pass", fns,
            _SeqAdapter([bad_probes[0], bad_probes[1], {"ok": True, "value": "[10, 15]", "exception": None}]),
            _SparseLLM(), assignment_id="tp1",
        )
    assert len(qs_def) == 1
    assert qs_def[0]["correct_answer"] == "[10, 15]"

    # 4. ASTQuestionAgent retourne status="error" clair si toutes les sondes echouent techniquement
    agent = ASTQuestionAgent(_SeqAdapter(bad_probes), _SparseLLM())
    with patch("app.questions.generator._load_assignment_probes", return_value=[]):
        qs_empty, trace = agent.analyze_and_generate(
            tmp_path, "stats.py", "def moyenne(notes):\n    return sum(notes)\n", "tp1"
        )
    assert qs_empty == []
    assert trace.status == "error"
    assert "erreur technique" in trace.summary.lower()
