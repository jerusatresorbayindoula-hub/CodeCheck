"""Endpoint HTTP JSON-RPC MCP (/api/mcp) branché sur le serveur codecheck-mcp."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Header, Request

from mcp_server.server import handle_jsonrpc_message

router = APIRouter(prefix="/api", tags=["MCP"])


@router.post("/mcp")
async def mcp_jsonrpc_endpoint(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "JSON invalide"},
        }
    if not isinstance(body, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Requête JSON-RPC invalide (objet JSON attendu)."},
        }
    # Securite B01 + B38 : interdit le fallback CODECHECK_MCP_TOKEN sur HTTP et decharge le thread synchrone
    resp = await asyncio.to_thread(
        handle_jsonrpc_message,
        body,
        default_auth_token=authorization,
        allow_env_token=False,
    )
    return resp or {"jsonrpc": "2.0", "result": {"ok": True}}
