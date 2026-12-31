"""Client DeepSeek (specialiste analyse & refactoring de code, API OpenAI-compatible)."""

from __future__ import annotations

import httpx

DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"


class DeepSeekProvider:
    name = "deepseek"
    is_cloud = True

    def __init__(self, api_key: str, model: str = "deepseek-chat"):
        self.api_key = (api_key or "").strip()
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def complete(self, prompt: str, *, system: str = "", timeout: float = 8.0) -> tuple[str, int, int]:
        if not self.configured:
            raise RuntimeError("DEEPSEEK_API_KEY non configurée")
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = httpx.post(
            DEEPSEEK_API_URL,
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
        text = str(data["choices"][0]["message"]["content"]).strip()
        usage = data.get("usage") or {}
        return text, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
