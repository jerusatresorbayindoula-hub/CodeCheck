"""Endpoint HTTP JSON-RPC MCP (/api/mcp) branché sur le serveur codecheck-mcp."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Request

from mcp_server.server import handle_jsonrpc_message

router = APIRouter(prefix="/api", tags=["MCP"])


@router.post("/mcp")
async def mcp_jsonrpc_endpoint(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    body = await request.json()
    resp = handle_jsonrpc_message(body, default_auth_token=authorization)
    return resp or {"jsonrpc": "2.0", "result": {"ok": True}}
