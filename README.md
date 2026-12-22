# CodeCheck — Backend API (FastAPI + MySQL + Sandbox Docker)

Backend du projet **CodeCheck** dans le dossier `backend/` (Hackathon ISI — Génie Logiciel).

## 1. Prérequis
- **Python 3.11+**
- **MySQL** (ex. Laragon) :
  ```sql
  CREATE DATABASE IF NOT EXISTS codecheck CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
  ```
- **Docker Desktop** (pour la sandbox isolée `--network none`) :
  ```bash
  cd backend
  docker build -t codecheck-runner:latest -f docker/Dockerfile.runner docker
  ```

## 2. Lancer le backend en local
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy ..\.env.example .env
uvicorn app.main:app --reload
```
Ouvrir Swagger UI : `http://localhost:8000/docs`

## 3. Lancer les tests
```bash
cd backend
pytest -v
```
