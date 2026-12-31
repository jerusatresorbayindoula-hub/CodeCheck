"""Routeur Multi-LLMs CodeCheck avec Failover Automatique, Circuit Breaker 60s & Mode Hors-Ligne Ollama (#22).

Implemente integralement l'interface `LLMClient` afin qu'aucun agent existant ne change son contrat,
tout en offrant :
- Routage optimal par `TaskType` (`voice_oral`, `code_analysis`, `tutor`, `offline_exam`, `default`).
- Circuit breaker leger en memoire : apres 2 erreurs consecutives -> cooldown 60s (< 5ms sur appel suivant).
- Etancheite stricte du mode `offline` : 0 appel reseau cloud sortant (Ollama local -> Fallback).
- Estimation du cout reel en FCFA et chaine de failover (`failover_chain`) pour observabilite.
- 0 % crash garanti grace au fallback final vers `FallbackLLMClient`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any

from app import config
from app.llm.base import LLMResponse, TaskType
from app.llm.fallback import FallbackLLMClient
from app.llm.gemini import GeminiLLMClient
from app.llm.providers.byok_client import AnthropicProvider, OpenAIProvider
from app.llm.providers.deepseek_client import DeepSeekProvider
from app.llm.providers.groq_client import GroqProvider
from app.llm.providers.ollama_client import OllamaProvider

logger = logging.getLogger("codecheck.llm.router")

# Ordre de priorite par tache (Spec 03 Section 3)
TASK_ROUTING_TABLE: dict[str, tuple[list[str], float]] = {
    "voice_oral": (["groq", "gemini", "ollama", "fallback"], 4.0),
    "code_analysis": (["gemini", "deepseek", "openai", "claude", "ollama", "fallback"], 8.0),
    "tutor": (["gemini", "groq", "claude", "ollama", "fallback"], 8.0),
    "default": (["gemini", "groq", "deepseek", "openai", "claude", "ollama", "fallback"], 8.0),
    "offline_exam": (["ollama", "fallback"], 12.0),
}

# Cout approximatif en FCFA pour 1000 tokens (entree + sortie)
_COST_FCFA_PER_1K_TOKENS: dict[str, float] = {
    "gemini": 0.50,
    "groq": 0.38,
    "deepseek": 0.45,
    "openai": 1.10,
    "claude": 1.50,
    "ollama": 0.0,
    "fallback": 0.0,
}

CIRCUIT_BREAKER_THRESHOLD = 2
CIRCUIT_BREAKER_COOLDOWN_SEC = 60.0


class _GeminiProviderAdapter:
    name = "gemini"
    is_cloud = True

    def __init__(self, api_key: str, model: str):
        self.api_key = (api_key or "").strip()
        self.model = model
        self._client = GeminiLLMClient(api_key=self.api_key, model=self.model) if self.api_key else None

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self._client is not None)

    def complete(self, prompt: str, *, system: str = "", timeout: float = 8.0) -> tuple[str, int, int]:
        if not self.configured or self._client is None:
            raise RuntimeError("GEMINI_API_KEY non configurée")
        full = f"{system}\n\n{prompt}".strip() if system else prompt
        ans = self._client.chat(message=full, history=[], language="fr")
        if not ans or not ans.strip():
            raise RuntimeError("Réponse Gemini vide")
        est_in = max(1, len(full) // 4)
        est_out = max(1, len(ans) // 4)
        return ans.strip(), est_in, est_out


class MultiLLMRouter:
    """Routeur Multi-LLMs avec failover < 1 s, circuit breaker 60 s et mode hors-ligne Ollama."""

    def __init__(
        self,
        *,
        mode: str | None = None,
        default_provider: str | None = None,
        providers: dict[str, Any] | None = None,
        cooldown_seconds: float = CIRCUIT_BREAKER_COOLDOWN_SEC,
    ):
        self.mode: str = (mode or config.CODECHECK_LLM_MODE or "auto").strip().lower()
        if self.mode not in {"auto", "offline", "single"}:
            self.mode = "auto"
        self.default_provider = (default_provider or config.CODECHECK_DEFAULT_PROVIDER or "gemini").strip().lower()
        self.cooldown_seconds = cooldown_seconds
        self.fallback = FallbackLLMClient()

        if providers is not None:
            self.providers = dict(providers)
        else:
            self.providers = {
                "gemini": _GeminiProviderAdapter(config.GEMINI_API_KEY, config.GEMINI_MODEL),
                "groq": GroqProvider(config.GROQ_API_KEY, config.GROQ_MODEL),
                "deepseek": DeepSeekProvider(config.DEEPSEEK_API_KEY, config.DEEPSEEK_MODEL),
                "openai": OpenAIProvider(config.OPENAI_API_KEY, config.OPENAI_MODEL),
                "claude": AnthropicProvider(config.ANTHROPIC_API_KEY, config.ANTHROPIC_MODEL),
                "ollama": OllamaProvider(config.OLLAMA_BASE_URL, config.OLLAMA_MODEL),
            }

        # Etat circuit breaker & metriques par provider
        self._failures: dict[str, int] = {}
        self._cooldown_until: dict[str, float] = {}
        self._latencies: dict[str, list[int]] = {}
        self.last_response: LLMResponse | None = None

    @property
    def is_remote_llm(self) -> bool:
        if self.mode == "offline":
            return False
        return any(
            getattr(p, "is_cloud", False) and getattr(p, "configured", False)
            for p in self.providers.values()
        )

    def set_mode(self, new_mode: str) -> str:
        cleaned = (new_mode or "").strip().lower()
        if cleaned not in {"auto", "offline", "single"}:
            raise ValueError("Mode LLM invalide : utilisez 'auto', 'offline' ou 'single'.")
        self.mode = cleaned
        return self.mode

    def _is_in_cooldown(self, name: str) -> bool:
        until = self._cooldown_until.get(name, 0.0)
        if until <= 0:
            return False
        if time.monotonic() >= until:
            # Cooldown expire -> re-essai autorise
            self._cooldown_until.pop(name, None)
            self._failures[name] = 0
            return False
        return True

    def _record_failure(self, name: str) -> None:
        count = self._failures.get(name, 0) + 1
        self._failures[name] = count
        if count >= CIRCUIT_BREAKER_THRESHOLD:
            self._cooldown_until[name] = time.monotonic() + self.cooldown_seconds
            logger.warning(
                "Circuit breaker ouvert pour %s (%d échecs consécutifs -> cooldown %.0fs)",
                name,
                count,
                self.cooldown_seconds,
            )

    def _record_success(self, name: str, latency_ms: int) -> None:
        self._failures[name] = 0
        self._cooldown_until.pop(name, None)
        bucket = self._latencies.setdefault(name, [])
        bucket.append(latency_ms)
        if len(bucket) > 20:
            del bucket[:-20]

    def _estimate_cost(self, provider_name: str, prompt_tokens: int, completion_tokens: int) -> float:
        rate = _COST_FCFA_PER_1K_TOKENS.get(provider_name, 0.0)
        total_tok = max(0, prompt_tokens) + max(0, completion_tokens)
        return round((total_tok / 1000.0) * rate, 3)

    def _resolve_chain(self, task_type: TaskType) -> tuple[list[str], float]:
        if self.mode == "offline" or task_type == "offline_exam":
            return ["ollama", "fallback"], 12.0
        if self.mode == "single":
            return [self.default_provider, "fallback"], 8.0
        chain, timeout = TASK_ROUTING_TABLE.get(task_type, TASK_ROUTING_TABLE["default"])
        return list(chain), timeout

    def complete(
        self,
        prompt: str,
        *,
        task_type: TaskType = "default",
        system: str = "",
        fallback_text: str | None = None,
    ) -> LLMResponse:
        """Execute une completion avec routage par tache, circuit breaker et failover automatique."""
        chain, timeout = self._resolve_chain(task_type)
        failover_chain: list[str] = []

        for name in chain:
            if name == "fallback":
                break
            provider = self.providers.get(name)
            if provider is None:
                continue

            # Etanchéité stricte du mode hors-ligne : 0 requete reseau cloud !
            if self.mode == "offline" and getattr(provider, "is_cloud", True):
                continue

            if not getattr(provider, "configured", False):
                continue

            if self._is_in_cooldown(name):
                failover_chain.append(f"{name}:cooldown")
                continue

            t0 = time.perf_counter()
            try:
                text, p_tok, c_tok = provider.complete(prompt, system=system, timeout=timeout)
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                self._record_success(name, latency_ms)
                failover_chain.append(f"{name}:ok")
                resp = LLMResponse(
                    text=text,
                    provider=name,
                    model=str(getattr(provider, "model", name)),
                    latency_ms=latency_ms,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    estimated_cost_fcfa=self._estimate_cost(name, p_tok, c_tok),
                    failover_chain=failover_chain,
                )
                self.last_response = resp
                return resp
            except Exception as exc:
                self._record_failure(name)
                err_code = str(exc).strip()[:40] or type(exc).__name__
                failover_chain.append(f"{name}:{err_code}")
                logger.info("Failover LLM depuis %s (%s)", name, err_code)

        # Dernier recours garanti : 0 % crash !
        t0 = time.perf_counter()
        fb_text = fallback_text if fallback_text is not None else self.fallback.chat(prompt, [], language="fr")
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        failover_chain.append("fallback:ok")
        resp = LLMResponse(
            text=fb_text,
            provider="fallback",
            model="deterministic-fallback",
            latency_ms=latency_ms,
            estimated_cost_fcfa=0.0,
            failover_chain=failover_chain,
        )
        self.last_response = resp
        return resp

    # --- Implementation complete du protocole LLMClient (100 % retrocompatible) ---

    def chat(
        self,
        message: str,
        history: list[dict],
        language: str = "fr",
        tp_context: dict | None = None,
    ) -> str:
        fb_answer = self.fallback.chat(message, history, language=language, tp_context=tp_context)
        context_str = f"Contexte TP : {tp_context}\n" if tp_context else ""
        hist_str = "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')}" for m in (history or [])[-4:])
        prompt = f"{context_str}{hist_str}\nUtilisateur ({language}) : {message}".strip()
        res = self.complete(
            prompt,
            task_type="tutor",
            system=f"Tu es un tuteur pédagogique Python bienveillant répondant en langue '{language}'.",
            fallback_text=fb_answer,
        )
        return res.text

    def format_question(self, code_snippet: str, raw_prompt: str, computed_answer: str) -> dict:
        # La verite terrain reste 100 % deterministe : delegation sure a Fallback si hors-ligne
        return self.fallback.format_question(code_snippet, raw_prompt, computed_answer)

    def generate_explanation(self, report_facts: dict) -> str:
        fb_exp = self.fallback.generate_explanation(report_facts)
        prompt = (
            "Rédige un bilan pédagogique concis (2-3 phrases neutres, sans jamais accuser de triche) "
            f"en français à partir de ces faits vérifiés : {report_facts}"
        )
        res = self.complete(prompt, task_type="code_analysis", fallback_text=fb_exp)
        return res.text

    def decide_examiner_step(
        self,
        code: str,
        functions: list[dict],
        journal: list[dict],
        proofs: dict[str, dict],
        min_questions: int = 3,
        seed_key: str = "",
    ) -> dict:
        # Utilise Gemini directement si configure et mode != offline, sinon Fallback deterministe
        gem = self.providers.get("gemini")
        if self.mode != "offline" and isinstance(gem, _GeminiProviderAdapter) and gem.configured and gem._client:
            if not self._is_in_cooldown("gemini"):
                try:
                    t0 = time.perf_counter()
                    decision = gem._client.decide_examiner_step(
                        code, functions, journal, proofs, min_questions=min_questions, seed_key=seed_key
                    )
                    self._record_success("gemini", max(1, int((time.perf_counter() - t0) * 1000)))
                    return decision
                except Exception:
                    self._record_failure("gemini")
        return self.fallback.decide_examiner_step(
            code, functions, journal, proofs, min_questions=min_questions, seed_key=seed_key
        )

    def get_health(self, probe_ollama: bool = True) -> dict[str, Any]:
        """Retourne l'etat en direct de tous les providers pour GET /api/system/llm-health."""
        ollama_up = False
        ollama_models: list[str] = []
        ollama = self.providers.get("ollama")
        if probe_ollama and isinstance(ollama, OllamaProvider):
            ollama_up, ollama_models = ollama.probe_models(timeout=0.3)

        items: list[dict[str, Any]] = []
        active_provider = "fallback"

        for name in ("gemini", "groq", "deepseek", "openai", "claude", "ollama"):
            prov = self.providers.get(name)
            if prov is None:
                continue
            is_cloud = bool(getattr(prov, "is_cloud", True))
            configured = bool(getattr(prov, "configured", False))
            in_cd = self._is_in_cooldown(name)

            if self.mode == "offline" and is_cloud:
                status = "offline_disabled"
            elif name == "ollama":
                status = "cooldown" if in_cd else ("ready" if ollama_up else "offline_unreachable")
            elif not configured:
                status = "unconfigured"
            elif in_cd:
                status = "cooldown"
            else:
                status = "ready"

            if active_provider == "fallback" and status == "ready":
                active_provider = name

            lats = self._latencies.get(name, [])
            avg_lat = round(sum(lats) / len(lats), 1) if lats else None
            items.append(
                {
                    "provider": name,
                    "model": str(getattr(prov, "model", "")),
                    "is_cloud": is_cloud,
                    "status": status,
                    "avg_latency_ms": avg_lat,
                    "consecutive_failures": self._failures.get(name, 0),
                }
            )

        items.append(
            {
                "provider": "fallback",
                "model": "deterministic-fallback",
                "is_cloud": False,
                "status": "ready",
                "avg_latency_ms": 1.0,
                "consecutive_failures": 0,
            }
        )

        return {
            "mode": self.mode,
            "active_provider": active_provider,
            "ollama_reachable": ollama_up,
            "ollama_models": ollama_models,
            "providers": items,
            "last_call": asdict(self.last_response) if self.last_response else None,
        }


_SHARED_ROUTER: MultiLLMRouter | None = None


def get_shared_router() -> MultiLLMRouter:
    global _SHARED_ROUTER
    if _SHARED_ROUTER is None:
        _SHARED_ROUTER = MultiLLMRouter()
    return _SHARED_ROUTER


def reset_shared_router() -> None:
    global _SHARED_ROUTER
    _SHARED_ROUTER = None
