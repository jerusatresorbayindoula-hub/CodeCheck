"""Adaptateurs BYOK Universite (OpenAI et Anthropic Claude — optionnels si cles presentes)."""

from __future__ import annotations

import httpx


class OpenAIProvider:
    name = "openai"
    is_cloud = True

    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.api_key = (api_key or "").strip()
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def complete(self, prompt: str, *, system: str = "", timeout: float = 8.0) -> tuple[str, int, int]:
        if not self.configured:
            raise RuntimeError("OPENAI_API_KEY non configurée")
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={"model": self.model, "messages": messages, "temperature": 0.2},
            timeout=timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}")
        data = resp.json()
        choices = data.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
        content = msg.get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Réponse OpenAI vide")
        usage = data.get("usage") or {}
        return content.strip(), int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


class AnthropicProvider:
    name = "claude"
    is_cloud = True

    def __init__(self, api_key: str, model: str = "claude-3-5-haiku-latest"):
        self.api_key = (api_key or "").strip()
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def complete(self, prompt: str, *, system: str = "", timeout: float = 8.0) -> tuple[str, int, int]:
        if not self.configured:
            raise RuntimeError("ANTHROPIC_API_KEY non configurée")
        payload: dict = {
            "model": self.model,
            "max_tokens": 1024,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system

        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}")
        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(
            b.get("text", "") for b in blocks if isinstance(b, dict) and isinstance(b.get("text"), str)
        ).strip()
        if not text:
            raise RuntimeError("Réponse Anthropic vide")
        usage = data.get("usage") or {}
        return text, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
