"""Tests complets Spec 03 : Routeur Multi-LLMs, Failover 429 < 1s, Circuit Breaker 60s & Mode Hors-Ligne Ollama."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import config
from app.llm.router import MultiLLMRouter, reset_shared_router
from app.main import app
from tests.conftest import make_student_headers


class _FakeProvider:
    def __init__(self, name: str, *, is_cloud: bool = True, fail_with: str | None = None, answer: str = "OK"):
        self.name = name
        self.model = f"{name}-test-model"
        self.is_cloud = is_cloud
        self.configured = True
        self.fail_with = fail_with
        self.answer = answer
        self.calls = 0

    def complete(self, prompt: str, *, system: str = "", timeout: float = 5.0) -> tuple[str, int, int]:
        self.calls += 1
        if self.fail_with:
            raise RuntimeError(self.fail_with)
        return self.answer, 200, 100


def test_router_failover_on_429_and_tracks_failover_chain():
    groq = _FakeProvider("groq", fail_with="HTTP 429")
    gemini = _FakeProvider("gemini", answer="Réponse rapide Gemini")
    ollama = _FakeProvider("ollama", is_cloud=False, answer="Ollama local")

    router = MultiLLMRouter(mode="auto", providers={"groq": groq, "gemini": gemini, "ollama": ollama})
    res = router.complete("Explique cette boucle", task_type="voice_oral")

    assert res.provider == "gemini"
    assert res.text == "Réponse rapide Gemini"
    assert res.failover_chain == ["groq:HTTP 429", "gemini:ok"]
    assert res.estimated_cost_fcfa >= 0.0
    assert groq.calls == 1
    assert gemini.calls == 1


def test_router_circuit_breaker_skips_broken_provider_after_2_failures():
    groq = _FakeProvider("groq", fail_with="HTTP 503")
    gemini = _FakeProvider("gemini", answer="OK Gemini")

    router = MultiLLMRouter(
        mode="auto",
        providers={"groq": groq, "gemini": gemini},
        cooldown_seconds=60.0,
    )
    # 2 echecs consecutifs -> ouvre le circuit breaker
    router.complete("Call 1", task_type="voice_oral")
    router.complete("Call 2", task_type="voice_oral")
    assert groq.calls == 2

    # 3e appel -> groq est saute immediatement (cooldown) sans appel reseau !
    res3 = router.complete("Call 3", task_type="voice_oral")
    assert groq.calls == 2
    assert res3.provider == "gemini"
    assert "groq:cooldown" in res3.failover_chain


def test_router_zero_crash_when_all_providers_fail():
    groq = _FakeProvider("groq", fail_with="Timeout")
    gemini = _FakeProvider("gemini", fail_with="HTTP 429")
    ollama = _FakeProvider("ollama", is_cloud=False, fail_with="Connection refused")

    router = MultiLLMRouter(mode="auto", providers={"groq": groq, "gemini": gemini, "ollama": ollama})
    res = router.complete("Explique ValueError", task_type="voice_oral")

    assert res.provider == "fallback"
    assert res.estimated_cost_fcfa == 0.0
    assert bool(res.text.strip())
    assert res.failover_chain[-1] == "fallback:ok"


def test_router_offline_mode_makes_zero_cloud_calls():
    groq = _FakeProvider("groq", is_cloud=True, answer="Cloud Groq")
    gemini = _FakeProvider("gemini", is_cloud=True, answer="Cloud Gemini")
    deepseek = _FakeProvider("deepseek", is_cloud=True, answer="Cloud DeepSeek")
    ollama = _FakeProvider("ollama", is_cloud=False, answer="Réponse 100% locale Ollama")

    router = MultiLLMRouter(
        mode="offline",
        providers={"groq": groq, "gemini": gemini, "deepseek": deepseek, "ollama": ollama},
    )
    res = router.complete("Analyse ce code Python", task_type="code_analysis")

    assert res.provider == "ollama"
    assert res.text == "Réponse 100% locale Ollama"
    assert res.estimated_cost_fcfa == 0.0
    assert groq.calls == 0
    assert gemini.calls == 0
    assert deepseek.calls == 0
    assert ollama.calls == 1


def test_system_llm_health_and_mode_switch_api():
    reset_shared_router()
    with TestClient(app) as client:
        # 1. Health exige une authentification (B02)
        r_unauth = client.get("/api/system/llm-health")
        assert r_unauth.status_code == 401

        st_headers = make_student_headers("Eleve LLM")
        r_health = client.get("/api/system/llm-health", headers=st_headers)
        assert r_health.status_code == 200, r_health.text
        body = r_health.json()
        assert body["mode"] in {"auto", "offline", "single"}
        assert any(p["provider"] == "fallback" for p in body["providers"])
        assert "text" not in (body.get("last_call") or {})

        # 2. Etudiant bloque sur /api/system/llm-mode (403)
        r_denied = client.post("/api/system/llm-mode", headers=st_headers, json={"mode": "offline"})
        assert r_denied.status_code == 403

        # 3. Enseignant bascule en 1 clic -> offline puis retour auto
        login = client.post(
            "/api/auth/login",
            json={"email": "prof@isi.sn", "password": config.DEMO_TEACHER_PASSWORD},
        )
        t_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        r_off = client.post("/api/system/llm-mode", headers=t_headers, json={"mode": "offline"})
        assert r_off.status_code == 200, r_off.text
        assert r_off.json()["mode"] == "offline"

        r_auto = client.post("/api/system/llm-mode", headers=t_headers, json={"mode": "auto"})
        assert r_auto.status_code == 200
        assert r_auto.json()["mode"] == "auto"
    reset_shared_router()
