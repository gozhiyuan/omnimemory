"""AI cost estimates: current list prices, audio priced separately, thinking billed as output."""

from types import SimpleNamespace

import httpx
import pytest
from app import vectorstore
from app.ai import usage
from app.config import Settings
from app.embedding_profiles import EmbeddingProfile


def _response(prompt=0, output=0, thoughts=None, details=None, total=None):
    meta = SimpleNamespace(prompt_token_count=prompt, candidates_token_count=output,
                           thoughts_token_count=thoughts, prompt_tokens_details=details,
                           total_token_count=total)
    return SimpleNamespace(usage_metadata=meta)


def test_default_model_uses_current_list_prices():
    # gemini-2.5-flash-lite: $0.10 per 1M input tokens, $0.40 per 1M output tokens.
    assert usage.estimate_cost_usd("gemini-2.5-flash-lite", 1_000_000, 1_000_000) == pytest.approx(0.50)
    assert usage.estimate_cost_usd("gemini-embedding-001", 1_000_000, 0) == pytest.approx(0.15)
    assert usage.estimate_cost_usd("text-embedding-3-small", 1_000_000, 0) == pytest.approx(0.02)


def test_retired_models_are_unpriced_rather_than_guessed():
    assert usage.estimate_cost_usd("gemini-1.5-flash", 1000, 1000) is None


def test_audio_input_is_priced_at_the_audio_rate():
    response = _response(prompt=1_000_000, output=0, details=[
        SimpleNamespace(modality="AUDIO", token_count=800_000),
        SimpleNamespace(modality="TEXT", token_count=200_000),
    ])
    counted = usage.extract_usage_metadata(response)
    assert counted["audio_prompt_tokens"] == 800_000
    cost = usage.estimate_cost_usd("gemini-2.5-flash-lite", counted["prompt_tokens"], counted["output_tokens"],
                                   audio_prompt_tokens=counted["audio_prompt_tokens"])
    # 800k audio at $0.30 + 200k text at $0.10
    assert cost == pytest.approx(0.24 + 0.02)


def test_modality_can_arrive_as_an_enum():
    enum_like = SimpleNamespace(name="AUDIO", value=4)
    counted = usage.extract_usage_metadata(_response(prompt=10, details=[SimpleNamespace(modality=enum_like, token_count=10)]))
    assert counted["audio_prompt_tokens"] == 10


def test_thinking_tokens_are_billed_as_output():
    counted = usage.extract_usage_metadata(_response(prompt=100, output=50, thoughts=400, total=550))
    assert counted["output_tokens"] == 450 and counted["total_tokens"] == 550


def test_openai_embeddings_count_toward_the_budget(monkeypatch):
    events = []
    monkeypatch.setattr(usage, "log_ai_usage_event", lambda **event: events.append(event))

    def handler(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}],
                                         "usage": {"prompt_tokens": 500_000, "total_tokens": 500_000}})

    monkeypatch.setattr(vectorstore, "_openai_http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(vectorstore, "get_settings", lambda: Settings(_env_file=None, openai_api_key="sk-test",
                                                                      embedding_batch_size=10))
    profile = EmbeddingProfile(provider="openai", model="text-embedding-3-small", dimension=2)
    vectorstore._openai_embed(["hello"], profile, user_id="00000000-0000-0000-0000-000000000001", item_id=None,
                              step_name="embedding")
    assert len(events) == 1
    assert events[0]["provider"] == "openai" and events[0]["prompt_tokens"] == 500_000
    assert events[0]["cost_usd"] == pytest.approx(0.01)
