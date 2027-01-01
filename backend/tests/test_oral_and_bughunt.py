"""Tests complets Partie 2 : Soutenance Orale Vocale (AI Viva Voce) + Injection de Bug AST (Bug Hunt)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import config
from app.agents.bug_hunt_agent import BugHuntAgent
from app.languages.mock_python import MockPythonAdapter
from app.main import app
from tests.conftest import make_student_headers

SAMPLE_STATS_CODE = (
    "def moyenne(notes):\n"
    "    if not notes:\n"
    "        raise ValueError('liste vide')\n"
    "    return sum(notes) / len(notes)\n\n"
    "def filtrer_valides(notes):\n"
    "    return [n for n in notes if 0 <= n <= 20]\n"
)


def _create_ready_submission(client: TestClient, headers: dict[str, str]) -> str:
    res = client.post(
        "/api/submissions",
        headers=headers,
        json={
            "assignment_id": "tp1",
            "student_name": "Fatou OralBug",
            "repo_url": "local://bon",
        },
    )
    assert res.status_code == 200, res.text
    sub_id = res.json()["submission_id"]
    state = client.get(f"/api/submissions/{sub_id}", headers=headers).json()
    assert state["status"] == "ready", state
    return sub_id


def test_bughunt_agent_injects_verified_ast_bug_and_evaluates_repair():
    agent = BugHuntAgent(MockPythonAdapter())
    hunt, trace = agent.generate_bug_hunt(
        source_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
    )
    assert trace.status == "ok"
    assert hunt["buggy_code"] != SAMPLE_STATS_CODE
    assert len(hunt["broken_symptoms"]) >= 1

    # Soumettre le code bugge tel quel -> doit echouer
    bad_eval, _ = agent.evaluate_fix(
        buggy_code=hunt["buggy_code"],
        repaired_code=hunt["buggy_code"],
        target_file="stats.py",
        verification_cases=hunt["verification_cases"],
    )
    assert bad_eval["fixed"] is False

    # Soumettre le code repare (original) -> doit passer avec diff !
    good_eval, _ = agent.evaluate_fix(
        buggy_code=hunt["buggy_code"],
        repaired_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
        verification_cases=hunt["verification_cases"],
    )
    assert good_eval["fixed"] is True
    assert good_eval["tests_passed"] == good_eval["tests_total"] > 0
    assert "bugge/stats.py" in good_eval["diff"]


def test_bughunt_api_end_to_end():
    from app.config import DEMO_REPOS_DIR

    with TestClient(app) as client:
        headers = make_student_headers("Ousmane BugHunt")
        sub_id = _create_ready_submission(client, headers)

        original_code = (DEMO_REPOS_DIR / "bon" / "stats.py").read_text(encoding="utf-8")

        r_start = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=headers)
        assert r_start.status_code == 200, r_start.text
        hunt = r_start.json()
        assert hunt["buggy_code"]
        assert len(hunt["broken_symptoms"]) >= 1

        # 1. Envoi sans correction -> fixed == False
        r_bad = client.post(
            f"/api/submissions/{sub_id}/bug-hunt/submit",
            headers=headers,
            json={"code": hunt["buggy_code"]},
        )
        assert r_bad.status_code == 200, r_bad.text
        assert r_bad.json()["fixed"] is False

        # 2. Soumet la vraie reparation (code original fonctionnel)
        r_ok = client.post(
            f"/api/submissions/{sub_id}/bug-hunt/submit",
            headers=headers,
            json={"code": original_code},
        )
        assert r_ok.status_code == 200, r_ok.text
        assert r_ok.json()["fixed"] is True
        assert r_ok.json()["diff"]


def test_oral_defense_adaptive_followup_and_teacher_oral_sheet():
    with TestClient(app) as client:
        headers = make_student_headers("Mariama VivaVoce")
        sub_id = _create_ready_submission(client, headers)

        # 1. Demarrage soutenance orale
        r_start = client.post(
            f"/api/submissions/{sub_id}/oral/start",
            headers=headers,
            json={"language": "fr"},
        )
        assert r_start.status_code == 200, r_start.text
        oral = r_start.json()
        assert oral["status"] == "in_progress"
        assert oral["total_questions"] >= 1
        assert oral["current_question"] is not None

        # 2. Reponse trop courte/floue -> declenche une relance adaptative !
        r_vague = client.post(
            f"/api/submissions/{sub_id}/oral/answer",
            headers=headers,
            json={"transcript": "ca marche bien", "input_mode": "voice", "duration_seconds": 3},
        )
        assert r_vague.status_code == 200, r_vague.text
        vague_body = r_vague.json()
        assert vague_body["awaiting_followup"] is True
        assert vague_body["needs_followup"] is True

        # 3. Repond clairement a toutes les questions restantes jusqu'a conclusion
        cur = vague_body
        safety = 0
        while cur["status"] != "completed" and safety < 10:
            safety += 1
            fn = (cur["current_question"] or {}).get("function", "fonction")
            resp = client.post(
                f"/api/submissions/{sub_id}/oral/answer",
                headers=headers,
                json={
                    "transcript": (
                        f"Dans ma fonction {fn}, je verifie d'abord si la liste de notes est vide pour lever "
                        "une ValueError, puis je calcule le resultat sur les valeurs valides entre 0 et 20."
                    ),
                    "input_mode": "voice",
                    "duration_seconds": 18,
                },
            )
            assert resp.status_code == 200, resp.text
            cur = resp.json()

        assert cur["status"] == "completed"
        assert len(cur["transcript"]) >= cur["total_questions"] + 1

        # 4. Le prof voit la transcription vocale dans la Fiche d'oral 2 min !
        login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        assert login.status_code == 200
        teacher_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        rep = client.get(f"/api/submissions/{sub_id}/report", headers=teacher_headers)
        assert rep.status_code == 200, rep.text
        free_answers = rep.json()["oral_sheet"]["free_text_answers"]
        assert any("[Soutenance orale" in item["question"] for item in free_answers)


def test_bughunt_rejects_infra_baseline_and_mutations_and_marks_eval_infra_error():
    import pytest

    class _InfraBaselineAdapter:
        supports_server_side_cases = True

        def call_function(self, _repo_dir, _target_file, _func_name, _args):
            return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}

    # 1. Baseline entierement en erreur technique -> ValueError propre (jamais stockee dans verification_cases)
    with pytest.raises(ValueError, match="référence fiable"):
        BugHuntAgent(_InfraBaselineAdapter()).generate_bug_hunt(
            source_code=SAMPLE_STATS_CODE,
            target_file="stats.py",
        )

    # 2. Mutation qui provoque un TimeoutError sandbox -> ignoree (jamais retenue comme bug verifie)
    class _TimeoutMutantAdapter:
        supports_server_side_cases = True

        def call_function(self, repo_dir, target_file, func_name, args):
            src = (repo_dir / target_file).read_text(encoding="utf-8")
            # La 1re mutation (<=/<) renvoie TimeoutError sandbox : doit etre rejetee !
            if "0 < n <= 20" in src or "0 <= n < 20" in src:
                return {"ok": False, "value": None, "exception": "TimeoutError", "error_kind": "timeout"}
            return {"ok": True, "value": "10", "exception": None}

    with pytest.raises(ValueError):
        BugHuntAgent(_TimeoutMutantAdapter()).generate_bug_hunt(
            source_code=SAMPLE_STATS_CODE,
            target_file="stats.py",
        )

    # 3. Panne technique pendant evaluate_fix() -> status="infra_error", fixed=False, trace="error"
    eval_res, trace = BugHuntAgent(_InfraBaselineAdapter()).evaluate_fix(
        buggy_code=SAMPLE_STATS_CODE,
        repaired_code=SAMPLE_STATS_CODE,
        target_file="stats.py",
        verification_cases=[
            {"function": "moyenne", "args": [[10, 20]], "expected_ok": True, "expected_value": "15.0"}
        ],
    )
    assert eval_res["status"] == "infra_error"
    assert eval_res["fixed"] is False
    assert eval_res["infra_errors"] == 1
    assert trace.status == "error"


def test_challenge_and_bughunt_preserve_score_and_attempts_on_infra_error():
    from unittest.mock import patch

    with TestClient(app) as client:
        headers = make_student_headers("Preserve Score")
        sub_id = _create_ready_submission(client, headers)

        ch = client.get(f"/api/submissions/{sub_id}/challenge", headers=headers).json()
        # 1er essai reussi partiel/complet en mode mock
        ok_code = (
            "def moyenne(notes):\n"
            "    if any(n is None for n in notes):\n"
            "        notes = [n for n in notes if n is not None]\n"
            "    if not notes:\n"
            "        raise ValueError('vide')\n"
            "    return sum(notes) / len(notes)\n"
        )
        r1 = client.post(f"/api/submissions/{sub_id}/challenge", headers=headers, json={"code": ok_code})
        assert r1.status_code == 200 and r1.json()["tests_passed"] == 4

        # 2e essai victime d'une panne sandbox -> ne doit NI ecraser 4/4 NI consommer un essai !
        class _BrokenAdapter(MockPythonAdapter):
            def run_challenge_tests(self, **_kwargs):
                return {"status": "error", "passed": 0, "total": 0}

        with patch("app.api.routes.get_language_adapter", return_value=_BrokenAdapter()):
            r2 = client.post(f"/api/submissions/{sub_id}/challenge", headers=headers, json={"code": ch["starter_code"]})
        assert r2.status_code == 200
        assert r2.json()["tests_passed"] == 4
        assert r2.json()["tests_total"] == 4
        ch_after = client.get(f"/api/submissions/{sub_id}/challenge", headers=headers).json()
        assert ch_after["attempts_used"] == 1

        # Bug Hunt : panne technique dans evaluate_fix ne consomme pas attempts_used et n'ecrase pas 4/4
        r_start = client.post(f"/api/submissions/{sub_id}/bug-hunt/start", headers=headers)
        assert r_start.status_code == 200

        class _InfraEvalAdapter:
            supports_server_side_cases = True

            def call_function(self, _repo_dir, _target_file, _func_name, _args):
                return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}

        with patch("app.api.oral_bughunt_routes.get_language_adapter", return_value=_InfraEvalAdapter()):
            r_bh = client.post(
                f"/api/submissions/{sub_id}/bug-hunt/submit",
                headers=headers,
                json={"code": ch["starter_code"]},
            )
        assert r_bh.status_code == 200
        body = r_bh.json()
        assert body["status"] == "infra_error"
        assert body["attempts_used"] == 0
        assert body["fixed"] is False
