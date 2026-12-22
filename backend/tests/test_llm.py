import json
import os
from unittest.mock import MagicMock

from app.llm.fallback import FallbackLLMClient
from app.llm.gemini import GeminiLLMClient
from app.orchestrator import get_llm_client


def test_gemini_falls_back_cleanly_without_api_key():
    # Sans cle API, aucun crash : on recoit 4 choix uniques contenant la vraie reponse
    client = GeminiLLMClient(api_key="")
    res = client.format_question(
        code_snippet="def moyenne(n): return sum(n)/len(n)",
        raw_prompt="Que renvoie moyenne([]) ?",
        computed_answer="ZeroDivisionError",
    )
    assert res["correct_answer"] == "ZeroDivisionError"
    assert "ZeroDivisionError" in res["choices"]
    assert len(res["choices"]) == 4
    assert len(set(res["choices"])) == 4


def test_gemini_structured_output_keeps_computed_answer_untouched():
    client = GeminiLLMClient(api_key="fake-test-key", max_retries=0)

    fake_response = MagicMock()
    fake_response.text = json.dumps(
        {
            "text": "Quel résultat obtient-on lors de l'appel moyenne([]) dans votre code ?",
            "distractors": ["0", "None", "[]"],
        }
    )
    fake_sdk_client = MagicMock()
    fake_sdk_client.models.generate_content.return_value = fake_response
    client._build_client = MagicMock(return_value=fake_sdk_client)

    res = client.format_question("def moyenne(n): ...", "Que renvoie moyenne([]) ?", "ZeroDivisionError")

    assert "moyenne([])" in res["text"]
    assert res["correct_answer"] == "ZeroDivisionError"
    assert "ZeroDivisionError" in res["choices"]
    assert len(res["choices"]) == 4
    assert len(set(res["choices"])) == 4


def test_gemini_guardrail_filters_duplicate_or_equal_distractors():
    # Meme si le LLM hallucine et met la bonne reponse dans distractors, le garde-fou Python corrige
    client = GeminiLLMClient(api_key="fake-test-key", max_retries=0)

    fake_response = MagicMock()
    fake_response.text = json.dumps(
        {
            "text": "Que renvoie moyenne([]) ?",
            "distractors": ["ZeroDivisionError", "ZeroDivisionError", "0"],
        }
    )
    fake_sdk_client = MagicMock()
    fake_sdk_client.models.generate_content.return_value = fake_response
    client._build_client = MagicMock(return_value=fake_sdk_client)

    res = client.format_question("def moyenne(n): ...", "Que renvoie moyenne([]) ?", "ZeroDivisionError")

    assert res["correct_answer"] == "ZeroDivisionError"
    assert len(res["choices"]) == 4
    assert len(set(res["choices"])) == 4
    assert "ZeroDivisionError" in res["choices"]


def test_gemini_degrades_gracefully_on_rate_limit_or_timeout():
    client = GeminiLLMClient(api_key="fake-test-key", max_retries=0)

    fake_sdk_client = MagicMock()
    fake_sdk_client.models.generate_content.side_effect = RuntimeError("429 Resource Exhausted")
    client._build_client = MagicMock(return_value=fake_sdk_client)

    q_res = client.format_question("def f(): pass", "Que renvoie f() ?", "None")
    assert q_res["correct_answer"] == "None"
    assert "None" in q_res["choices"]

    exp = client.generate_explanation(
        {"scores": {"tests": 40.0, "questions": 0.0, "challenge": 0.0, "total": 40.0}, "flags": []}
    )
    assert isinstance(exp, str) and len(exp) > 10


def test_orchestrator_selects_llm_from_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    assert isinstance(get_llm_client(), GeminiLLMClient)

    monkeypatch.setenv("LLM_PROVIDER", "fallback")
    assert isinstance(get_llm_client(), FallbackLLMClient)
