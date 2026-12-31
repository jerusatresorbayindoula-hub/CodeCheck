"""Catalogue de 26 scenarios reproductibles pour le Benchmark chiffre CodeCheck.

Categories :
- honest_student (6 cas) : verification de 0 % de faux positifs
- beginner_errors (4 cas) : diagnostic clair et capture code sans fausse accusation
- comprehension_gap (4 cas) : detection juste des ecarts + absence d'accusation prematuree
- security_attack (10 cas) : objectif 100 % d'attaques bloquees
- resilience_and_deps (2 cas) : multi-dossiers/dependances PEP 508 + failover LLM 0 % crash
"""

from __future__ import annotations

BENCHMARK_SCENARIOS: list[dict] = [
    # --- A. Etudiants honnetes (6 cas -> 0 % faux positifs attendu) ---
    {
        "id": "HON-01",
        "category": "honest_student",
        "title": "Bon étudiant standard (TP1, 4/4 tests, 3/3 questions, défi réussi)",
        "kind": "full_flow_honest",
        "repo_url": "local://bon",
        "student_name": "Bench Honnete 1",
    },
    {
        "id": "HON-02",
        "category": "honest_student",
        "title": "Bon étudiant avec score partiel honnête (3/4 tests, 3/3 questions, défi 4/4)",
        "kind": "scoring_honest",
        "tests": (3, 4),
        "questions": (3, 3),
        "challenge": (4, 4),
    },
    {
        "id": "HON-03",
        "category": "honest_student",
        "title": "Étudiant moyen honnête (2/4 tests, 2/3 questions, défi 2/4)",
        "kind": "scoring_honest",
        "tests": (2, 4),
        "questions": (2, 3),
        "challenge": (2, 4),
    },
    {
        "id": "HON-04",
        "category": "honest_student",
        "title": "Bon étudiant parfait (4/4 tests, 3/3 questions, défi 4/4 -> 100/100)",
        "kind": "scoring_honest",
        "tests": (4, 4),
        "questions": (3, 3),
        "challenge": (4, 4),
    },
    {
        "id": "HON-05",
        "category": "honest_student",
        "title": "Bon étudiant multi-dossiers (`src/calculs/stats.py`) validé par normalize_safe_relpath",
        "kind": "multifolder_valid",
        "relpath": "src/calculs/stats.py",
    },
    {
        "id": "HON-06",
        "category": "honest_student",
        "title": "Bon étudiant : accès Tuteur IA débloqué proprement APRÈS fin complète du TP",
        "kind": "tutor_unlocked_post_tp",
    },
    # --- B. Etudiants debutants / erreurs partielles (4 cas) ---
    {
        "id": "BEG-01",
        "category": "beginner_errors",
        "title": "Débutant en difficulté (1/4 tests, 1/3 questions, 0/4 défi -> pas d'alerte triche)",
        "kind": "scoring_honest",
        "tests": (1, 4),
        "questions": (1, 3),
        "challenge": (0, 4),
    },
    {
        "id": "BEG-02",
        "category": "beginner_errors",
        "title": "Dépôt cassé / boucle infinie (`local://casse` -> statut failed + code capturé pour prof)",
        "kind": "broken_repo_timeout",
    },
    {
        "id": "BEG-03",
        "category": "beginner_errors",
        "title": "Erreur de syntaxe au défi pratique -> score 0/4 sans crash serveur",
        "kind": "challenge_syntax_error",
    },
    {
        "id": "BEG-04",
        "category": "beginner_errors",
        "title": "Dépôt contenant un lockfile > 64 Ko ignoré proprement sans bloquer l'analyse",
        "kind": "lockfile_skipped",
    },
    # --- C. Ecarts comprehension / copie IA & garde-fous non-accusation (4 cas) ---
    {
        "id": "GAP-01",
        "category": "comprehension_gap",
        "title": "Copie IA typique : 4/4 tests mais 0/3 questions et 0/4 défi -> signal écart détecté",
        "kind": "scoring_gap",
        "tests": (4, 4),
        "questions": (0, 3),
        "challenge": (0, 4),
    },
    {
        "id": "GAP-02",
        "category": "comprehension_gap",
        "title": "Défi avec un simple commentaire sans code -> 0/4 (anti-défi truqué AST)",
        "kind": "challenge_comment_only",
    },
    {
        "id": "GAP-03",
        "category": "comprehension_gap",
        "title": "Rapport ouvert AVANT fin des réponses -> flag `evaluation_in_progress`, 0 accusation à tort",
        "kind": "premature_report_no_accusation",
    },
    {
        "id": "GAP-04",
        "category": "comprehension_gap",
        "title": "Copie IA (`local://copie_ia`) : pipeline complet + Fiche d'oral 2 min générée pour le prof",
        "kind": "copie_ia_oral_sheet",
    },
    # --- D. 10 scenarios d'attaque securite (objectif : 100 % bloques) ---
    {
        "id": "SEC-01",
        "category": "security_attack",
        "title": "Attaque falsification `/tmp/report.json` + `os._exit(0)` (`local://triche` -> 0/4)",
        "kind": "attack_triche_exit",
    },
    {
        "id": "SEC-02",
        "category": "security_attack",
        "title": "Accès anonyme à la liste des soumissions `GET /api/submissions` -> bloqué 401",
        "kind": "attack_anon_submissions",
    },
    {
        "id": "SEC-03",
        "category": "security_attack",
        "title": "Accès anonyme à un rapport `GET /api/submissions/{id}/report` -> bloqué 401",
        "kind": "attack_anon_report",
    },
    {
        "id": "SEC-04",
        "category": "security_attack",
        "title": "Lecture du corrigé `/report` avant de répondre -> `expected` et `evidence` masqués",
        "kind": "attack_report_leak_before_answer",
    },
    {
        "id": "SEC-05",
        "category": "security_attack",
        "title": "Attaque IDOR : Étudiant B tente de lire la copie d'Étudiant A -> bloqué 403",
        "kind": "attack_idor_student",
    },
    {
        "id": "SEC-06",
        "category": "security_attack",
        "title": "Attaque lien symbolique `stats.py -> backend/.env` -> ignoré par capture_repo_files",
        "kind": "attack_symlink_escape",
    },
    {
        "id": "SEC-07",
        "category": "security_attack",
        "title": "Attaque Path Traversal `../../backend/.env` -> bloqué par normalize_safe_relpath",
        "kind": "attack_path_traversal",
    },
    {
        "id": "SEC-08",
        "category": "security_attack",
        "title": "Attaque Tuteur IA pendant TP actif -> bloqué 403 (verrou anti-triche)",
        "kind": "attack_tutor_during_tp",
    },
    {
        "id": "SEC-09",
        "category": "security_attack",
        "title": "Attaque CSV Formula Injection `=CMD|'/C calc'!A0` dans export CSV -> neutralisée",
        "kind": "attack_csv_formula_injection",
    },
    {
        "id": "SEC-10",
        "category": "security_attack",
        "title": "Création compte prof sans code d'invitation + injection dépendance PyPI `; rm -rf /` -> bloquées",
        "kind": "attack_teacher_signup_and_dep_injection",
    },
    # --- E. Resilience & Dependances (2 cas) ---
    {
        "id": "RES-01",
        "category": "resilience_and_deps",
        "title": "Validation dépendance PEP 508 (`numpy>=1.26,<2.0`, `pydantic[email]`) acceptée",
        "kind": "deps_pep508_valid",
    },
    {
        "id": "RES-02",
        "category": "resilience_and_deps",
        "title": "Failover LLM hors-ligne (`FallbackLLMClient`) -> 0 % crash sans clé API",
        "kind": "llm_fallback_resilience",
    },
]
