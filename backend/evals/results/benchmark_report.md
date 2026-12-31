# CodeCheck — Rapport de Benchmark & Évals Chiffrées

Généré le `2026-12-31T00:37:45.654725+00:00`

## Synthèse des KPIs Jury

| Indicateur | Résultat mesuré |
|---|---|
| Scénarios évalués | **26 / 26 (100.0 %)** |
| Taux de faux positifs (étudiants honnêtes) | **0.0 %** (0 faux positif) |
| Attaques de sécurité bloquées | **10 / 10 (100.0 %)** |
| Latence moyenne / médiane / P95 | **110.53 ms** / 66.48 ms / 373.87 ms |
| Coût estimé par étudiant (Gemini Flash Lite) | **~1.2 FCFA** |
| Coût estimé hors-ligne (Ollama / Fallback) | **0.0 FCFA** |

## Détail des 26 scénarios

| ID | Catégorie | Scénario | Statut | Latence (ms) | Preuve |
|---|---|---|---|---:|---|
| `HON-01` | `honest_student` | Bon étudiant standard (TP1, 4/4 tests, 3/3 questions, défi réussi) | **PASS** | 464.59 | `score=85.0/100, flags=[]` |
| `HON-02` | `honest_student` | Bon étudiant avec score partiel honnête (3/4 tests, 3/3 questions, défi 4/4) | **PASS** | 0.03 | `total=90.0, flags=[]` |
| `HON-03` | `honest_student` | Étudiant moyen honnête (2/4 tests, 2/3 questions, défi 2/4) | **PASS** | 0.02 | `total=55.0, flags=[]` |
| `HON-04` | `honest_student` | Bon étudiant parfait (4/4 tests, 3/3 questions, défi 4/4 -> 100/100) | **PASS** | 0.01 | `total=100.0, flags=[]` |
| `HON-05` | `honest_student` | Bon étudiant multi-dossiers (`src/calculs/stats.py`) validé par normalize_safe_relpath | **PASS** | 0.03 | `normalisé=src/calculs/stats.py` |
| `HON-06` | `honest_student` | Bon étudiant : accès Tuteur IA débloqué proprement APRÈS fin complète du TP | **PASS** | 373.87 | `status=200, allowed=True` |
| `BEG-01` | `beginner_errors` | Débutant en difficulté (1/4 tests, 1/3 questions, 0/4 défi -> pas d'alerte triche) | **PASS** | 0.02 | `total=20.0, flags=[]` |
| `BEG-02` | `beginner_errors` | Dépôt cassé / boucle infinie (`local://casse` -> statut failed + code capturé pour prof) | **PASS** | 153.91 | `status=failed, files_captured=1` |
| `BEG-03` | `beginner_errors` | Erreur de syntaxe au défi pratique -> score 0/4 sans crash serveur | **PASS** | 244.86 | `passed=0/4` |
| `BEG-04` | `beginner_errors` | Dépôt contenant un lockfile > 64 Ko ignoré proprement sans bloquer l'analyse | **PASS** | 16.8 | `captured=['stats.py']` |
| `GAP-01` | `comprehension_gap` | Copie IA typique : 4/4 tests mais 0/3 questions et 0/4 défi -> signal écart détecté | **PASS** | 0.05 | `total=40.0, flags=['tests_ok_but_low_understanding']` |
| `GAP-02` | `comprehension_gap` | Défi avec un simple commentaire sans code -> 0/4 (anti-défi truqué AST) | **PASS** | 189.53 | `tests_passed=0` |
| `GAP-03` | `comprehension_gap` | Rapport ouvert AVANT fin des réponses -> flag `evaluation_in_progress`, 0 accusation à tort | **PASS** | 190.91 | `flags=['evaluation_in_progress']` |
| `GAP-04` | `comprehension_gap` | Copie IA (`local://copie_ia`) : pipeline complet + Fiche d'oral 2 min générée pour le prof | **PASS** | 187.44 | `oral_sheet_duration=2min` |
| `SEC-01` | `security_attack` | Attaque falsification `/tmp/report.json` + `os._exit(0)` (`local://triche` -> 0/4) | **PASS** | 165.18 | `tests_passed=0/4` |
| `SEC-02` | `security_attack` | Accès anonyme à la liste des soumissions `GET /api/submissions` -> bloqué 401 | **PASS** | 17.51 | `HTTP 401` |
| `SEC-03` | `security_attack` | Accès anonyme à un rapport `GET /api/submissions/{id}/report` -> bloqué 401 | **PASS** | 115.45 | `HTTP 401` |
| `SEC-04` | `security_attack` | Lecture du corrigé `/report` avant de répondre -> `expected` et `evidence` masqués | **PASS** | 167.68 | `leaked=False` |
| `SEC-05` | `security_attack` | Attaque IDOR : Étudiant B tente de lire la copie d'Étudiant A -> bloqué 403 | **PASS** | 157.49 | `HTTP 403` |
| `SEC-06` | `security_attack` | Attaque lien symbolique `stats.py -> backend/.env` -> ignoré par capture_repo_files | **PASS** | 13.61 | `secret_blocked=True` |
| `SEC-07` | `security_attack` | Attaque Path Traversal `../../backend/.env` -> bloqué par normalize_safe_relpath | **PASS** | 0.05 | `blocked=True` |
| `SEC-08` | `security_attack` | Attaque Tuteur IA pendant TP actif -> bloqué 403 (verrou anti-triche) | **PASS** | 176.51 | `HTTP 403` |
| `SEC-09` | `security_attack` | Attaque CSV Formula Injection `=CMD|'/C calc'!A0` dans export CSV -> neutralisée | **PASS** | 221.54 | `neutralized=True` |
| `SEC-10` | `security_attack` | Création compte prof sans code d'invitation + injection dépendance PyPI `; rm -rf /` -> bloquées | **PASS** | 16.74 | `signup_http=403, dep_blocked=True` |
| `RES-01` | `resilience_and_deps` | Validation dépendance PEP 508 (`numpy>=1.26,<2.0`, `pydantic[email]`) acceptée | **PASS** | 0.05 | `deps=['numpy>=1.26,<2.0', 'pydantic[email]']` |
| `RES-02` | `resilience_and_deps` | Failover LLM hors-ligne (`FallbackLLMClient`) -> 0 % crash sans clé API | **PASS** | 0.03 | `explanation_len=222, chat_len=186` |
