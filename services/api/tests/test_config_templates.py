"""Every setting is documented in exactly one template, so templates cannot drift."""

import re
from pathlib import Path

import yaml
from app import config_file
from app.config import Settings

ROOT = Path(__file__).resolve().parents[3]
ENV_KEY = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.MULTILINE)


def env_keys(path: Path) -> set[str]:
    return set(ENV_KEY.findall(path.read_text()))


def env_name(field: str) -> str:
    alias = Settings.model_fields[field].alias
    return (alias or field).upper()


def yaml_template() -> dict:
    return config_file.flatten(yaml.safe_load((ROOT / "omnimemory.example.yaml").read_text()))


def documented_fields() -> set[str]:
    return set(Settings.model_fields) - config_file.INTERNAL_FIELDS


def test_every_field_is_classified_once():
    env_owned = config_file.SECRET_FIELDS | config_file.DEPLOYMENT_FIELDS | config_file.INTERNAL_FIELDS
    assert env_owned <= set(Settings.model_fields), env_owned - set(Settings.model_fields)
    assert not config_file.SECRET_FIELDS & config_file.DEPLOYMENT_FIELDS


def test_yaml_template_lists_every_non_environment_setting_with_its_default():
    template = {config_file.field_for(key): value for key, value in yaml_template().items()}
    expected = documented_fields() - config_file.SECRET_FIELDS - config_file.DEPLOYMENT_FIELDS
    assert set(template) == expected, {
        "missing": sorted(expected - set(template)), "unexpected": sorted(set(template) - expected)}
    defaults = Settings.model_construct()
    for field, value in template.items():
        assert config_file.coerce(field, value) == getattr(defaults, field), field


def test_yaml_template_loads_through_validated_settings(monkeypatch):
    # model_construct() above skips validation; a copied template must also pass it.
    monkeypatch.setenv("OMNIMEMORY_CONFIG", str(ROOT / "omnimemory.example.yaml"))
    settings = Settings(_env_file=None)
    assert settings.ocr_language_hints == []


def test_empty_ocr_language_hints_from_environment_means_no_hints(monkeypatch):
    monkeypatch.setenv("OCR_LANGUAGE_HINTS", "")
    assert Settings(_env_file=None).ocr_language_hints == []


def test_dev_env_template_lists_every_credential_and_no_yaml_setting():
    keys = env_keys(ROOT / ".env.example")
    needed = {env_name(f) for f in config_file.SECRET_FIELDS | config_file.DEPLOYMENT_FIELDS}
    assert needed <= keys, sorted(needed - keys)
    yaml_owned = {env_name(f) for f in documented_fields()} - needed
    assert not keys & yaml_owned, sorted(keys & yaml_owned)


def test_home_runtime_passes_every_credential_and_mounts_the_config_file():
    compose = (ROOT / "compose.home.yml").read_text()
    forwarded = set(re.findall(r"^  ([A-Z][A-Z0-9_]*):", compose, re.MULTILINE))
    # Supabase is a hosted alternative to the home runtime's own object store.
    home_secrets = {env_name(f) for f in config_file.SECRET_FIELDS if not f.startswith("supabase")}
    assert home_secrets <= forwarded, sorted(home_secrets - forwarded)
    assert "OMNIMEMORY_CONFIG" in forwarded and "${OMNI_CONFIG_FILE" in compose
    home_keys = env_keys(ROOT / ".env.home.example")
    for interpolated in set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", compose)) & home_secrets:
        assert interpolated in home_keys, interpolated
    assert "OMNI_CONFIG_FILE" in home_keys
