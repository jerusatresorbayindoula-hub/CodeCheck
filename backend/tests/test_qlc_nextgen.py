"""Tests complets pour les Questions QLC Nouvelle Generation (PDF Innovation #8 — SIGCSE).

Verifie les 3 familles prouvees par execution isolee en sandbox :
1. `mutation_impact` (Mutation d'operateur ligne N -> changement de sortie prouve)
2. `bug_hunt_input` (Chasse au bug -> 1 appel qui leve une exception + 3 appels qui reussissent)
3. `loop_iteration_count` (Comptage d'iterations instrumente, meme avec return anticipe)
4. Endpoint `POST /api/submissions/{id}/questions/nextgen` + verrou anti-triche 409 apres soumission
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app import config
from app.analysis.ast_analyzer import analyze_python_source
from app.languages.mock_python import MockPythonAdapter
from app.main import app
from app.questions.qlc_nextgen import (
    generate_bug_hunt_input_question,
    generate_iteration_count_question,
    generate_mutation_question,
    generate_nextgen_qlc_items,
)
from tests.conftest import make_student_headers

SAMPLE_CODE = """
def moyenne(notes):
    if not notes:
        raise ValueError("liste vide")
    total = 0
    for n in notes:
        total = total + n
    return round(total / len(notes), 2)

def filtrer_valides(notes):
    res = []
    for n in notes:
        if 0 <= n <= 20:
            res.append(n)
    return res

def chercher_premier_negatif(notes):
    for n in notes:
        if n < 0:
            return n
    return None
"""


def _get_teacher_headers(client: TestClient) -> dict[str, str]:
    res = client.post(
        "/api/auth/login",
        json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_qlc_nextgen_all_three_families_proved_by_execution(tmp_path: Path):
    src_file = tmp_path / "stats.py"
    src_file.write_text(SAMPLE_CODE, encoding="utf-8")
    adapter = MockPythonAdapter()
    functions = analyze_python_source(SAMPLE_CODE, "stats.py")

    # 1. Famille Mutation (`mutation_impact`)
    q_mut = generate_mutation_question(
        repo_dir=tmp_path,
        target_file="stats.py",
        source_code=SAMPLE_CODE,
        functions=functions,
        adapter=adapter,
        sources_by_file={"stats.py": SAMPLE_CODE},
    )
    assert q_mut is not None
    assert q_mut["type"] == "mutation_impact"
    assert q_mut["computed_by"] == "execution_mutation"
    assert q_mut["correct_answer"] in q_mut["explicit_choices"]
    assert len(set(q_mut["explicit_choices"])) == 4
    assert "Mutation" in q_mut["raw_prompt"]

    # 2. Famille Chasse au bug (`bug_hunt_input`)
    q_bug = generate_bug_hunt_input_question(
        repo_dir=tmp_path,
        target_file="stats.py",
        functions=functions,
        adapter=adapter,
    )
    assert q_bug is not None
    assert q_bug["type"] == "bug_hunt_input"
    assert q_bug["computed_by"] == "execution_bug_hunt"
    assert q_bug["correct_answer"] == "moyenne([])"
    assert q_bug["correct_answer"] in q_bug["explicit_choices"]
    assert len(set(q_bug["explicit_choices"])) == 4

    # 3. Famille Comptage d'iterations (`loop_iteration_count`), y compris return anticipe !
    early_fn = [f for f in functions if f["name"] == "chercher_premier_negatif"]
    q_iter = generate_iteration_count_question(
        repo_dir=tmp_path,
        target_file="stats.py",
        source_code=SAMPLE_CODE,
        functions=early_fn,
        adapter=adapter,
        public_test_cases=[{"function": "chercher_premier_negatif", "args": [[10, 5, -3, 8, -1]]}],
        sources_by_file={"stats.py": SAMPLE_CODE},
    )
    assert q_iter is not None
    assert q_iter["type"] == "loop_iteration_count"
    assert q_iter["computed_by"] == "execution_iteration_count"
    # S'arrete au 3e element (-3) donc EXACTEMENT 3 tours de boucle !
    assert q_iter["correct_answer"] == "3"
    assert "3" in q_iter["explicit_choices"]
    assert len(set(q_iter["explicit_choices"])) == 4

    # Suite complete des 3 familles
    suite = generate_nextgen_qlc_items(
        repo_dir=tmp_path,
        target_file="stats.py",
        source_code=SAMPLE_CODE,
        functions=functions,
        adapter=adapter,
        sources_by_file={"stats.py": SAMPLE_CODE},
    )
    assert {q["type"] for q in suite} == {"mutation_impact", "bug_hunt_input", "loop_iteration_count"}


def test_qlc_nextgen_api_endpoint_lifecycle_and_lock():
    with TestClient(app) as client:
        st_headers = make_student_headers("Aissata QLCNextGen")
        t_headers = _get_teacher_headers(client)

        sub_id = client.post(
            "/api/submissions",
            headers=st_headers,
            json={"assignment_id": "tp1", "student_name": "Aissata QLCNextGen", "repo_url": "local://bon"},
        ).json()["submission_id"]

        # 1. Activation QLC Nouvelle Generation -> 3 questions prouvees, 0 fuite de correct_answer
        r_ng = client.post(f"/api/submissions/{sub_id}/questions/nextgen", headers=st_headers)
        assert r_ng.status_code == 200, r_ng.text
        qs = r_ng.json()
        assert len(qs) == 3
        types = {q["type"] for q in qs}
        assert len(types.intersection({"mutation_impact", "bug_hunt_input", "loop_iteration_count"})) >= 2
        for q in qs:
            assert "correct_answer" not in q
            assert len(q["choices"]) == 4

        # 2. Reponse correcte via verite terrain prof -> 3/3
        rep_prof = client.get(f"/api/submissions/{sub_id}/report", headers=t_headers).json()
        expected_map = {d["question_id"]: d["expected"] for d in rep_prof["details"]}
        r_ans = client.post(
            f"/api/submissions/{sub_id}/answers",
            headers=st_headers,
            json={"answers": [{"question_id": q["question_id"], "answer": expected_map[q["question_id"]]} for q in qs]},
        )
        assert r_ans.status_code == 200, r_ans.text
        assert r_ans.json()["correct"] == 3

        # 3. Apres soumission des reponses -> regeneration strictement bloquee (409)
        r_locked = client.post(f"/api/submissions/{sub_id}/questions/nextgen", headers=st_headers)
        assert r_locked.status_code == 409
