# CodeCheck Companion — Extension VS Code (Innovation #4)

Extension compagnon officielle de **CodeCheck**, conçue en **complément** (et jamais en remplacement) de la salle d'épreuve web verrouillée sans Copilot.

## Fonctionnalités

1. **Preuve de Travail Authentique signée (`HMAC-SHA256`)** :
   - Enregistre pendant la rédaction dans VS Code le nombre de frappes progressives, les copier-coller (`> 80` caractères), le temps actif d'édition et les fichiers modifiés.
   - Signe l'empreinte `SHA-256` des fichiers soumis avec la clé éphémère délivrée par `POST /api/companion/session` pour protéger les étudiants honnêtes.
2. **Soumission en 1 clic (`CodeCheck: Soumettre mon TP`)** :
   - Envoie les fichiers source du workspace via `POST /api/companion/submit` (mêmes garde-fous anti-ZipSlip / anti-symlink / multi-langages) et ouvre directement la salle web verrouillée (sans Copilot) pour les questions et le défi chronométré.
3. **Débriefing latéral, Diagnostics sur fichiers locaux & Tuteur IA Post-TP** :
   - Strictement verrouillé tant que le TP est actif.
   - Après la fin du TP, affiche le rapport dans le panneau latéral VS Code, surligne les erreurs directement sur les vrais fichiers (`vscode.DiagnosticCollection`) et active le **Tuteur IA Post-TP** dans l'IDE.

## Compilation et test local

```bash
cd vscode-extension
npm install
npm run compile
```

Pour lancer dans VS Code : ouvrir le dossier `vscode-extension/` dans VS Code puis appuyer sur **F5** (*Extension Development Host*).
