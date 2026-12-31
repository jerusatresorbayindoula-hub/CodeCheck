# CodeCheck Desktop — Salle d'Examen Verrouillée & Cockpit Prof Local (Innovation #20)

Application Desktop légère **100 % Python (`pywebview`)** qui encapsule directement le frontend React/Vite existant sans aucune réécriture.

## Installation

```bash
pip install -r desktop/requirements.txt
```

## Lancement des 2 modes

1. **Sélecteur de mode (écran d'accueil Desktop)** :
   ```bash
   python desktop/app.py
   ```
2. **Mode Salle d'Examen Verrouillée (plein écran + détection native `Alt+Tab` / perte de focus)** :
   ```bash
   python desktop/app.py --mode exam --url http://localhost:5173 --api http://localhost:8000
   ```
3. **Mode Cockpit Prof Local (détection Docker + 6 images, import dossiers hors-ligne, exports CSV/PDF en 1 clic)** :
   ```bash
   python desktop/app.py --mode cockpit --url http://localhost:5173 --api http://localhost:8000
   ```
