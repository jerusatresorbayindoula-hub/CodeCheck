"""Serveur MCP officiel CodeCheck (protocole JSON-RPC 2.0 / Model Context Protocol 2024-11-05).

Utilisation en mode stdio (Antigravity, Cursor, Claude Desktop) :
    python -m mcp_server.server

Peut egalement etre pilote via HTTP JSON-RPC sur POST /api/mcp.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# Assure que `backend/` est dans sys.path quand lance directement via `python -m mcp_server.server`
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from mcp_server.tools import MCP_TOOL_DEFINITIONS, MCP_TOOLS_BY_NAME, MCPAccessError

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {
    "name": "codecheck-mcp",
    "version": "1.0.0",
}


def handle_jsonrpc_message(
    message: dict[str, Any],
    *,
    default_auth_token: str | None = None,
    allow_env_token: bool = True,
) -> dict[str, Any] | None:
    """Traite une requete MCP JSON-RPC 2.0 et retourne la reponse (ou None pour une notification)."""
    if not isinstance(message, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Requête JSON-RPC invalide (objet JSON attendu)."},
        }
    msg_id = message.get("id")
    method = message.get("method")
    raw_params = message.get("params")
    if raw_params is not None and not isinstance(raw_params, dict):
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {
                "code": -32602,
                "message": "Le champ `params` doit être un objet JSON.",
            },
        }
    params = raw_params or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        tools_payload = [
            {
                "name": t["name"],
                "description": t["description"],
                "inputSchema": t["inputSchema"],
            }
            for t in MCP_TOOL_DEFINITIONS
        ]
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": tools_payload},
        }

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        raw_arguments = params.get("arguments")
        if raw_arguments is not None and not isinstance(raw_arguments, dict):
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {
                    "code": -32602,
                    "message": "Le champ `arguments` doit être un objet JSON.",
                },
            }
        arguments = dict(raw_arguments or {})
        tool_def = MCP_TOOLS_BY_NAME.get(tool_name)
        if not tool_def:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {
                    "code": -32602,
                    "message": f"Outil MCP inconnu : {tool_name}",
                },
            }

        if default_auth_token and not arguments.get("auth_token"):
            arguments["auth_token"] = default_auth_token

        from mcp_server.tools import set_allow_env_token

        token_ctx = set_allow_env_token(allow_env_token)
        try:
            data = tool_def["handler"](**arguments)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(data, ensure_ascii=False, indent=2),
                        }
                    ],
                    "structuredContent": data,
                    "isError": False,
                },
            }
        except MCPAccessError as exc:
            err_payload = {"error": str(exc), "status_code": exc.status_code}
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(err_payload, ensure_ascii=False),
                        }
                    ],
                    "structuredContent": err_payload,
                    "isError": True,
                },
            }
        except (TypeError, ValueError, SyntaxError) as exc:
            err_payload = {"error": str(exc), "status_code": 400}
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(err_payload, ensure_ascii=False),
                        }
                    ],
                    "structuredContent": err_payload,
                    "isError": True,
                },
            }
        except Exception:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {
                    "code": -32603,
                    "message": "Erreur interne lors de l'exécution de l'outil MCP.",
                },
            }
        finally:
            token_ctx.reset()

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {
            "code": -32601,
            "message": f"Méthode MCP non supportée : {method}",
        },
    }


def run_stdio_server() -> None:
    """Boucle stdio standard MCP (ligne JSON-RPC par message sur stdin/stdout)."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "JSON invalide"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        try:
            response = handle_jsonrpc_message(msg, allow_env_token=True)
        except Exception:
            response = {
                "jsonrpc": "2.0",
                "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32603, "message": "Erreur interne MCP."},
            }
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
