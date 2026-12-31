"""Client local Ollama (Mode 100 % Hors-Ligne — 0 Internet, 0 FCFA, souverainete campus ISI)."""

from __future__ import annotations

import httpx


class OllamaProvider:
    name = "ollama"
    is_cloud = False

    def __init__(self, base_url: str = "http://localhost:11434", model: str = "qwen2.5-coder:7b"):
        self.base_url = (base_url or "http://localhost:11434").rstrip("/")
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    def probe_models(self, timeout: float = 0.3) -> tuple[bool, list[str]]:
        """Sonde rapide (< 300 ms) de la disponibilite locale d'Ollama et des modeles installes."""
        probe_base = self.base_url.replace("://localhost", "://127.0.0.1")
        try:
            resp = httpx.get(
                f"{probe_base}/api/tags",
                timeout=httpx.Timeout(connect=timeout, read=timeout, write=timeout, pool=timeout),
            )
            if resp.status_code != 200:
                return False, []
            data = resp.json()
            models = [str(m.get("name", "")) for m in data.get("models", []) if isinstance(m, dict)]
            return True, models
        except Exception:
            return False, []

    def complete(self, prompt: str, *, system: str = "", timeout: float = 12.0) -> tuple[str, int, int]:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = httpx.post(
            f"{self.base_url}/api/chat",
            json={
                "model": self.model,
                "messages": messages,
                "stream": False,
            },
            timeout=timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}")
        data = resp.json()
        text = str((data.get("message") or {}).get("content") or "").strip()
        p_tok = int(data.get("prompt_eval_count") or 0)
        c_tok = int(data.get("eval_count") or 0)
        return text, p_tok, c_tok
