"""Routes systeme pour la sante du Routeur Multi-LLMs et le basculement 1 clic Mode Hors-Ligne Ollama."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.security import require_teacher, require_user
from app.db.models import User
from app.languages.registry import list_supported_languages
from app.llm.router import get_shared_router
from app.observability import get_metrics

router = APIRouter(prefix="/api/system", tags=["Système & Multi-LLM"])


@router.get("/languages")
def get_supported_languages():
    """Retourne les 6 langages supportes par la sandbox Docker CodeCheck (Python, JS/Node, Java, PHP, Dart, Rust)."""
    return {"languages": list_supported_languages()}


@router.get("/metrics")
def get_system_metrics(_teacher: User = Depends(require_teacher)):
    return get_metrics()


class LLMModeUpdate(BaseModel):
    mode: str = Field(..., pattern="^(auto|offline|single)$")


@router.get("/llm-health")
def get_llm_health(_user: User = Depends(require_user)):
    """Sonde rapide de l'etat des providers Multi-LLMs et d'Ollama local (< 300 ms)."""
    return get_shared_router().get_health(probe_ollama=True)


@router.post("/llm-mode")
def update_llm_mode(
    payload: LLMModeUpdate,
    _teacher: User = Depends(require_teacher),
):
    """Bascule en 1 clic entre mode 'auto' (cloud + failover) et 'offline' (100 % Ollama local, 0 Internet)."""
    router_inst = get_shared_router()
    try:
        active_mode = router_inst.set_mode(payload.mode)
        router_inst.mode_overridden_at_runtime = True
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "mode": active_mode,
        "health": router_inst.get_health(probe_ollama=True),
    }
