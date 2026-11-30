"""Defaults move to gemini-3.8-flash: requests drop deprecated sampling, prices follow the calendar."""

from datetime import UTC, datetime

import pytest
from app.ai import usage
from app.ai.sampling import sampling_options
from app.config import Settings


def test_chat_and_agent_default_to_gemini_3_8_flash():
    settings = Settings(_env_file=None)
    assert settings.chat_model == "gemini-3.8-flash"
    assert settings.agent_prompt_model == "gemini-3.8-flash"


@pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite",
                                   "models/gemini-3.8-flash", "gemini-4.0-pro"])
def test_newer_models_get_no_sampling_parameters(model):
    # Google: temperature/top_p/top_k are ignored from 3.6 Flash and 3.5 Flash-Lite on, and
    # will return HTTP 400 in later models.
    assert sampling_options(model, 0.2) == {}


@pytest.mark.parametrize("model", ["gemini-2.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview"])
def test_older_models_keep_their_temperature(model):
    assert sampling_options(model, 0.2) == {"temperature": 0.2}
    assert sampling_options(model, None) == {}


def test_requests_to_gemini_3_8_carry_no_temperature(monkeypatch):
    from app.ai import media_understanding

    captured = {}

    class Models:
        def generate_content(self, *, model, contents, config):
            captured["model"], captured["config"] = model, config
            raise RuntimeError("stop after building the request")

    monkeypatch.setattr(media_understanding.genai, "Client", lambda api_key: type("C", (), {"models": Models()})())
    settings = Settings(_env_file=None, gemini_api_key="test")
    import asyncio
    asyncio.run(media_understanding.summarize_text_with_gemini(
        prompt="hi", settings=settings, model=settings.chat_model, temperature=0.2, max_output_tokens=16,
        timeout_seconds=5, step_name="chat"))
    assert captured["model"] == "gemini-3.8-flash"
    assert captured["config"].temperature is None


def test_gemini_3_8_flash_price_changes_on_january_first():
    december = datetime(2026, 12, 15, tzinfo=UTC)
    january = datetime(2027, 1, 1, tzinfo=UTC)
    assert usage.estimate_cost_usd("gemini-3.8-flash", 1_000_000, 1_000_000, at=december) == pytest.approx(0.75 + 3.75)
    assert usage.estimate_cost_usd("gemini-3.8-flash", 1_000_000, 1_000_000, at=january) == pytest.approx(1.50 + 7.50)
    # Audio has no separate rate for this model.
    assert usage.estimate_cost_usd("gemini-3.8-flash", 1_000_000, 0, audio_prompt_tokens=1_000_000,
                                   at=december) == pytest.approx(0.75)


def test_deprecated_models_are_billed_as_their_replacements_from_december_first():
    before, after = datetime(2026, 11, 30, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)
    assert usage.estimate_cost_usd("gemini-2.5-pro", 1_000_000, 0, at=before) == pytest.approx(1.25)
    assert usage.estimate_cost_usd("gemini-2.5-pro", 1_000_000, 0, at=after) == pytest.approx(0.75)
    assert usage.estimate_cost_usd("gemini-2.5-flash", 0, 0, audio_prompt_tokens=0, at=after) == 0
    assert usage.estimate_cost_usd("gemini-2.5-flash", 1_000_000, 0, audio_prompt_tokens=1_000_000,
                                   at=after) == pytest.approx(0.30)
