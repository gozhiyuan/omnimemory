"""Non-secret settings come from omnimemory.yaml; credentials stay in the environment."""

import logging

import pytest
from app.config import Settings
from pydantic import ValidationError


def _settings(tmp_path, monkeypatch, text: str, **env: str) -> Settings:
    path = tmp_path / "omnimemory.yaml"
    path.write_text(text)
    monkeypatch.setenv("OMNIMEMORY_CONFIG", str(path))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Settings(_env_file=None)


def test_grouped_yaml_values_map_to_settings(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch, """
vlm:
  provider: none
  temperature: 0.1
gemini:
  model: gemini-test
video:
  understanding:
    max_duration_sec: 90
ai_monthly_budget_usd: 12.5
""")
    assert settings.vlm_provider == "none"
    assert settings.vlm_temperature == 0.1
    assert settings.gemini_model == "gemini-test"
    assert settings.video_understanding_max_duration_sec == 90
    assert settings.ai_monthly_budget_usd == 12.5


def test_environment_overrides_yaml_and_says_so(tmp_path, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        settings = _settings(tmp_path, monkeypatch, "gemini:\n  model: from-yaml\n", GEMINI_MODEL="from-env")
    assert settings.gemini_model == "from-env"
    assert "GEMINI_MODEL" in caplog.text


def test_secrets_are_refused_in_yaml(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match=r"gemini_api_key.*\.env"):
        _settings(tmp_path, monkeypatch, "gemini:\n  api_key: sk-live\n")


def test_unknown_key_is_an_error_with_a_suggestion(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match=r"vlm_temprature.*vlm_temperature"):
        _settings(tmp_path, monkeypatch, "vlm:\n  temprature: 0.1\n")


def test_the_same_setting_twice_is_an_error(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="vlm_provider"):
        _settings(tmp_path, monkeypatch, "vlm_provider: none\nvlm:\n  provider: gemini\n")


@pytest.mark.parametrize("text", [
    "vlm_provider: none\nvlm_provider: gemini\n",
    "vlm:\n  provider: none\n  provider: gemini\n",
    "vlm: {provider: none}\nvlm: {temperature: 0.1}\n",
])
def test_duplicate_yaml_keys_fail_before_construction(tmp_path, monkeypatch, text):
    with pytest.raises(ValueError, match="is set more than once"):
        _settings(tmp_path, monkeypatch, text)


def test_invalid_values_still_fail_validation(tmp_path, monkeypatch):
    with pytest.raises(ValidationError):
        _settings(tmp_path, monkeypatch, "vlm:\n  provider: openai\n")


def test_language_hints_accept_a_list(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch, "ocr:\n  language_hints: [en, zh]\n")
    assert settings.ocr_language_hints == ["en", "zh"]


def test_top_level_must_be_a_mapping(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="mapping"):
        _settings(tmp_path, monkeypatch, "- vlm_provider\n")


def test_an_explicit_missing_file_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIMEMORY_CONFIG", str(tmp_path / "absent.yaml"))
    with pytest.raises(ValueError, match="absent.yaml"):
        Settings(_env_file=None)


def test_an_empty_path_means_no_file(monkeypatch):
    monkeypatch.setenv("OMNIMEMORY_CONFIG", "")
    assert Settings(_env_file=None).vlm_provider == "gemini"
