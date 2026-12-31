# Serveur / Plugin MCP CodeCheck (`codecheck-mcp`)

Ce serveur **100 % Python** expose le cœur métier CodeCheck via le protocole standard **Model Context Protocol (MCP / JSON-RPC 2.0)** pour **Antigravity, Cursor et Claude Desktop** — en mode **stdio** ou via l'endpoint HTTP `POST /api/mcp`.

## Outils exposés

### Outils Enseignant (JWT enseignant requis + isolation par classe)
- `list_flagged_submissions` : liste les soumissions signalées (alertes, écarts compréhension, échecs).
- `inspect_submission_code` : inspecte les fichiers sources capturés d'une copie.
- `get_oral_sheet` : retourne la **Fiche d'oral de 2 minutes** d'une soumission.
- `create_tp_with_sandbox` : crée un nouveau TP avec tests serveur et dépendances PyPI validées.
- `get_class_analytics` : analytics de classe (moyenne, écarts, cas les plus souvent ratés).

### Outils Étudiant Post-TP (protégés par le verrou anti-triche serveur `403`)
- `get_my_tp_feedback` : bilan pédagogique et pistes d'amélioration **uniquement après la fin du TP**.
- `run_practice_sandbox` : exécute un exercice de remédiation en sandbox **uniquement après la fin du TP**.

## Connexion dans Antigravity / Cursor / Claude Desktop

Copiez le bloc de `mcp_config.example.json` dans votre configuration MCP et renseignez `CODECHECK_MCP_TOKEN` avec votre jeton JWT CodeCheck (ou passez `auth_token` dans l'appel d'outil).

```bash
cd backend
python -m mcp_server.server
```
