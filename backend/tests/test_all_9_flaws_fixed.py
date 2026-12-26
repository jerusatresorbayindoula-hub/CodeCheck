"""Verification automatisee des 9 failles exactes des pages 4-5 du dossier d'audit."""

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.agents.sandbox_agent import capture_repo_files
from app.languages.mock_python import MockPythonAdapter
from app.main import app


def test_faille_3_commentaire_seul_dans_defi_obtient_zero():
    """Page 4 : un simple commentaire '# is not None ValueError' ne doit JAMAIS obtenir 4/4."""
    adapter = MockPythonAdapter()
    res = adapter.run_challenge_tests(
        modified_code="# is not None ValueError\n",
        target_file="stats.py",
        hidden_tests_dir=Path("assignments/tp1/tests_caches"),
    )
    assert res["passed"] == 0


def test_faille_6_gros_depot_avec_package_lock_ne_bloque_pas():
    """Page 5 : un gros package-lock.json (> 120 Ko) est ignore et un gros fichier .py est tronque proprement."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "stats.py").write_text("def moyenne(n): return sum(n)/len(n)\n", encoding="utf-8")
        (root / "package-lock.json").write_text('{"lock": "' + ("x" * 150_000) + '"}', encoding="utf-8")
        (root / "big_data.py").write_text("# " + ("a" * 120_000), encoding="utf-8")

        captured = capture_repo_files(root)
        paths = [f["path"] for f in captured]
        assert "package-lock.json" not in paths
        assert "stats.py" in paths
        big = next(f for f in captured if f["path"] == "big_data.py")
        assert len(big["content"]) <= 70_000
        assert "tronqué" in big["content"]


def test_faille_9_anonyme_bloque_sur_rapport_dun_etudiant_connecte():
    """Page 5 : un visiteur anonyme ne peut pas lire les notes d'un etudiant connecte."""
    from tests.conftest import make_student_headers

    with TestClient(app) as client:
        student_headers = make_student_headers("Etudiant Protege")
        sub_id = client.post(
            "/api/submissions",
            headers=student_headers,
            json={"assignment_id": "tp1", "repo_url": "local://bon", "student_name": "Etudiant Protege"},
        ).json()["submission_id"]

        # Anonyme -> 401 refuse !
        assert client.get(f"/api/submissions/{sub_id}/report").status_code == 401
        # Proprietaire connecte -> 200 autorise !
        assert client.get(f"/api/submissions/{sub_id}/report", headers=student_headers).status_code == 200
