"""Client Groq (Llama 3.3 — ultra-basse latence < 300 ms pour soutenance vocale)."""

from __future__ import annotations

import httpx

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider:
    name = "groq"
    is_cloud = True

    def __init__(self, api_key: str, model: str = "llama-3.3-70b-versatile"):
        self.api_key = (api_key or "").strip()
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def complete(self, prompt: str, *, system: str = "", timeout: float = 4.0) -> tuple[str, int, int]:
        if not self.configured:
            raise RuntimeError("GROQ_API_KEY non configurée")
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = httpx.post(
            GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "messages": messages,
                "temperature": 0.2,
            },
            timeout=timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}")
        data = resp.json()
        choices = data.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
        content = msg.get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Réponse Groq vide")
        usage = data.get("usage") or {}
        return content.strip(), int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
