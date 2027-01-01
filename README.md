<div align="center">

# CodeCheck

**Vérifier que l'étudiant comprend vraiment le code qu'il rend.**

*L'IA mène l'entretien. Le code exécuté dit qui a raison. L'enseignant décide.*

Hackathon Agents IA — ISI 2026

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-TypeScript-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Sandbox-Docker-2496ED?logo=docker&logoColor=white)
![Tests](https://img.shields.io/badge/tests-212%20passed-brightgreen)

</div>

---

## Le problème

Un code qui passe les tests ne prouve pas que son auteur le comprend. Avec les assistants IA, un étudiant peut rendre un TP parfait sans savoir l'expliquer. Les enseignants n'ont ni le temps de mener un oral avec chaque étudiant, ni un moyen fiable de détecter l'écart entre *« ça marche »* et *« je sais pourquoi ça marche »*.

## La solution

CodeCheck mesure la **compréhension réelle** à partir de **preuves d'exécution**, pas d'opinions :

1. **Exécution isolée** du code soumis dans une sandbox Docker durcie.
2. **Questions générées depuis le code de l'étudiant** (QCM, soutenance orale, mutations, chasse au bug, comptage d'itérations). Chaque bonne réponse est **prouvée par exécution** côté serveur.
3. **Défi chronométré** sur tests cachés (modification de code ou *Bug Hunt*).
4. **Rapport explicable** que l'enseignant valide, ajuste ou renvoie à l'oral.

Aucune note n'est décidée par un modèle seul : le LLM reformule et dialogue, l'exécution tranche, l'humain décide.

---

## Fonctionnalités

| Domaine | Capacités |
|---|---|
| **Évaluation** | Tests publics, défi sur tests cachés, entretien adaptatif, soutenance orale vocale, questions QLC nouvelle génération (impact de mutation, entrée déclenchante, nombre d'itérations) |
| **Bug Hunt** | Bug subtil injecté par mutation AST, à retrouver et corriger dans le temps imparti |
| **Multi-langages** | Python, JavaScript/Node.js, Java, PHP, Dart, Rust — une image Docker dédiée par langage |
| **Mode Audit** | Analyse d'un projet `.zip`/dossier/dépôt GitHub face à son cahier des charges, diagnostics groupés, *« Prouver un correctif »* avec diff avant/après |
| **Anti-triche** | Verrous inter-modes, corrélation audit ↔ soumission, preuve de frappe VS Code signée (HMAC), télémétrie Salle d'Examen |
| **Multi-LLM** | Routeur Gemini · Groq · DeepSeek · Claude · OpenAI · Ollama (hors-ligne), failover et circuit-breaker |
| **Observabilité** | Graphe multi-agent en direct (SSE), traces par agent |
| **Enseignant** | Espace classe, création de TP, inspection du code, validation, export CSV/PDF |

### Écosystème

- **Application web** (`frontend/`) — étudiants et enseignants.
- **Extension VS Code « Compagnon »** (`vscode-extension/`) — preuve de frappe, soumission en un clic, débriefing latéral.
- **Application Desktop** (`desktop/`) — Salle d'Examen plein écran (détection Alt+Tab) et Cockpit Professeur.
- **Serveur MCP** (`backend/mcp_server/`) — pilotage depuis Antigravity, Cursor ou Claude Desktop.

---

## Architecture

```mermaid
flowchart LR
    E[Étudiant] --> W[Web React]
    E --> V[Extension VS Code]
    E --> D[Desktop Exam]
    P[Enseignant] --> W
    P --> K[Cockpit Desktop]
    P --> M[Client MCP]
    W & V & D & K & M --> API[API FastAPI]
    API --> AG[Agents : Orchestrateur · Sandbox · Questions · Examinateur · Bug Hunt · Oral]
    AG --> LLM[Routeur multi-LLM]
    AG --> SB[(Sandbox Docker<br/>--network none · read-only · non-root)]
    API --> DB[(MySQL / MariaDB)]
```

### Structure du dépôt

```
backend/            API FastAPI, agents, sandbox, LLM, rapports, serveur MCP, tests
  app/agents/       Orchestrateur, sandbox, examinateur, bug hunt, soutenance orale…
  app/sandbox/      Exécution Docker, évaluation serveur, import sécurisé
  app/languages/    Adaptateurs multi-langages
  app/llm/          Routeur multi-LLM et fournisseurs
  app/questions/    Générateur de questions et QLC nouvelle génération
  docker/           Dockerfiles et sondes d'exécution par langage
frontend/           React + TypeScript (Vite)
vscode-extension/   Extension Compagnon
desktop/            Salle d'Examen et Cockpit Professeur (pywebview)
```

---

## Sécurité de la sandbox

Tout code étudiant s'exécute dans un conteneur éphémère :

- `--network none` — aucun accès réseau
- `--read-only` + `--tmpfs /tmp` (`nosuid,nodev`, `noexec` hors Rust)
- `--user 1000:1000` — sans privilèges, `--cap-drop ALL`, `no-new-privileges`
- `--memory 256m --cpus 1.0 --pids-limit 64`
- délai strict avec suppression forcée du conteneur
- marqueurs aléatoires (nonce) isolés du code étudiant, résultats comparés **côté serveur**

---

## Démarrage rapide

### Prérequis

Python 3.11+, Node.js 20+, Docker, MySQL/MariaDB (SQLite possible en test).

### 1. Base de données

```sql
CREATE DATABASE IF NOT EXISTS codecheck CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 2. Images sandbox

```bash
cd backend/docker
docker build -f Dockerfile.runner -t codecheck-runner:latest .
# Autres langages (Node, Java, PHP, Dart, Rust) :
./build_sandboxes.sh            # Windows : .\build_sandboxes.ps1
```

### 3. Configuration

```bash
copy .env.example backend\.env        # Linux/macOS : cp .env.example backend/.env
```

| Variable | Rôle |
|---|---|
| `DATABASE_URL` | ex. `mysql+pymysql://root:@127.0.0.1:3306/codecheck` |
| `LANGUAGE_ADAPTER` | `docker` (recommandé) ou `mock` (démo locale uniquement) |
| `LLM_PROVIDER` | `gemini`, `router`… ; clés `GEMINI_API_KEY`, etc. |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | Connexion étudiant GitHub OAuth (optionnel) |
| `TEACHER_INVITE_CODE` | Protège la création de comptes enseignants |
| `DEMO_TEACHER_PASSWORD` | À changer en production |

> **Ne jamais committer `backend/.env`.**

### 4. Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate               # Linux/macOS : source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

En production avec `REDIS_URL`, lancez aussi le worker durable :

```bash
cd backend
rq worker codecheck --url %REDIS_URL%
```

API interactive : <http://localhost:8000/docs>

### 5. Frontend

```bash
cd frontend
npm install
npm run dev
```

Pour vérifier le scénario de démonstration hors ligne :

```bash
cd backend
python demo_scenario.py
```

Interface : <http://localhost:5173>

### 6. Modules optionnels

```bash
# Extension VS Code
cd vscode-extension && npm install && npm run compile

# Application Desktop
cd desktop && pip install -r requirements.txt && python app.py --mode exam
```

---

## Mode démo hors-ligne

Sans internet, les dépôts locaux `local://bon`, `local://copie_ia` et `local://casse` fonctionnent dans la vraie sandbox Docker (`LANGUAGE_ADAPTER=docker`). En mode `mock`, tout dépôt externe est explicitement refusé : aucune analyse n'est simulée à l'insu de l'utilisateur.

---

## Tests et qualité

```bash
cd backend && python -m pytest -q          # 212 passés, 1 ignoré
cd frontend && npx tsc --noEmit && npm run build
cd vscode-extension && npm run compile
```

---

## Principes de conception

- **Preuve avant opinion** : les réponses attendues viennent de l'exécution, jamais du LLM.
- **L'humain décide** : l'enseignant valide, ajuste ou convoque à l'oral.
- **Explicabilité** : chaque score renvoie à une exigence, un test ou une trace d'agent.
- **Moindre privilège** : sandbox sans réseau, sans droits, sans persistance.

---

<div align="center">

Projet réalisé pour le **Hackathon Agents IA — ISI 2026**

</div>
