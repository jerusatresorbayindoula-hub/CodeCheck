from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent
LOCAL_REPOS = ("bon", "casse", "copie_ia", "triche")


def main() -> int:
    missing = [
        name
        for name in LOCAL_REPOS
        if not (BACKEND_DIR / "demo_repos" / name / "stats.py").exists()
    ]
    if missing:
        print("Dépôts locaux manquants :", ", ".join(missing))
        return 1

    print("Scénario démo principal")
    print("1. Démarrer backend : cd backend && ..\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8000")
    print("2. Démarrer frontend : cd frontend && npm.cmd run dev")
    print("3. Se connecter avec le compte étudiant démo.")
    print("4. Choisir TP1 et soumettre local://bon.")
    print("5. Répondre aux questions puis terminer le défi.")
    print("6. Ouvrir le rapport.")
    print("7. Se connecter enseignant et valider le rapport.")
    print("8. Montrer une trace agent et le correctif prouvé.")
    print("Secours : local://casse pour un échec, local://copie_ia pour un signal, local://triche pour anti-triche.")
    print("Dépôts locaux vérifiés :", ", ".join(LOCAL_REPOS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
