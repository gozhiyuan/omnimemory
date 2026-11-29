"""Load non-secret settings from omnimemory.yaml.

Precedence is: environment variables, then .env, then omnimemory.yaml, then the
built-in defaults. Credentials are refused in the YAML file so that it can be
shared or committed. Sections are joined to setting names with underscores, so
``vlm: {provider: gemini}`` sets ``vlm_provider``. Unknown keys are an error.
"""

from __future__ import annotations

import difflib
import logging
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

logger = logging.getLogger(__name__)

CONFIG_ENV = "OMNIMEMORY_CONFIG"
CANDIDATES = ("omnimemory.yaml", "../omnimemory.yaml", "../../omnimemory.yaml", "../../../omnimemory.yaml")

# Credentials, and URLs that embed them. These belong in .env only.
SECRET_FIELDS = frozenset({
    "postgres_password", "redis_url", "supabase_service_role_key", "s3_access_key_id", "s3_secret_access_key",
    "device_token_secret", "google_photos_client_secret", "ocr_google_api_key", "gemini_api_key",
    "openai_api_key", "maps_google_api_key",
})
# Where this machine's services, disks and identity provider are. Documented in
# the .env templates because they change per machine, but allowed in YAML.
DEPLOYMENT_FIELDS = frozenset({
    "postgres_host", "postgres_port", "postgres_db", "postgres_user", "qdrant_url", "qdrant_collection",
    "supabase_url", "s3_endpoint_url", "s3_public_url", "s3_region", "s3_force_path_style", "storage_provider",
    "bucket_originals", "bucket_previews", "bucket_thumbnails", "web_app_url", "cors_allow_origins",
    "auth_enabled", "allow_insecure_dev_auth", "oidc_legacy_review_complete", "oidc_issuer_url", "oidc_audience",
    "oidc_jwks_url", "oidc_user_id_claim", "oidc_email_claim", "oidc_name_claim", "google_photos_client_id",
    "google_photos_redirect_uri", "openclaw_gateway_url", "openclaw_workspace", "omnimemory_prompts_dir",
})
# Not meant to be configured.
INTERNAL_FIELDS = frozenset({"api_title", "api_version"})


def _names() -> dict[str, str]:
    from .config import Settings

    names = {name: name for name in Settings.model_fields}
    for name, info in Settings.model_fields.items():
        if info.alias:
            names.setdefault(info.alias.lower(), name)
    return names


def field_for(key: str) -> str | None:
    """The setting a YAML key refers to, by field name or lower-case alias."""
    return _names().get(key)


def env_name(field: str) -> str:
    from .config import Settings

    return (Settings.model_fields[field].alias or field).upper()


def flatten(data: Any, prefix: str = "", out: dict[str, Any] | None = None) -> dict[str, Any]:
    if out is None:
        if not isinstance(data, dict):
            raise ValueError("The configuration file must contain a mapping of settings.")
        out = {}
    for key, value in data.items():
        name = f"{prefix}_{key}" if prefix else str(key)
        if isinstance(value, dict):
            flatten(value, name, out)
        elif name in out:
            raise ValueError(f"{name} is set more than once.")
        else:
            out[name] = value
    return out


def coerce(field: str, value: Any) -> Any:
    """Turn natural YAML values into what the setting expects."""
    if field == "ocr_language_hints_raw" and isinstance(value, list):
        return ",".join(str(item) for item in value)
    return value


def config_path() -> Path | None:
    explicit = os.environ.get(CONFIG_ENV)
    if explicit is not None:
        if not explicit.strip():
            return None
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ValueError(f"{CONFIG_ENV} points to {path}, which is not a file.")
        return path
    for candidate in CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            return path
    return None


class _ConfigLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        # Check syntax-level duplicates before PyYAML can silently replace a value.
        explicit_keys = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                signature = (key.tag, key.value)
                if signature in explicit_keys:
                    raise ValueError(f"{key.value} is set more than once.")
                explicit_keys.add(signature)
        return super().construct_mapping(node, deep=deep)


def load(path: Path) -> dict[str, Any]:
    raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_ConfigLoader)
    if raw is None:
        return {}
    names = _names()
    values: dict[str, Any] = {}
    problems = []
    for key, value in flatten(raw).items():
        field = names.get(key)
        if field is None:
            close = difflib.get_close_matches(key, names, n=1)
            problems.append(f"unknown setting {key}" + (f" (did you mean {close[0]}?)" if close else ""))
        elif field in SECRET_FIELDS:
            problems.append(f"{field} is a credential; set {env_name(field)} in .env, not in this file")
        elif field in values:
            problems.append(f"{field} is set more than once")
        else:
            values[field] = coerce(field, value)
    if problems:
        raise ValueError(f"Invalid configuration file {path}: " + "; ".join(problems) + ".")
    environment = {key.upper() for key in os.environ}
    for field in values:
        if env_name(field) in environment:
            logger.warning("%s in %s is overridden by the %s environment variable.", field, path, env_name(field))
    return values


class YamlConfigSource(PydanticBaseSettingsSource):
    def __init__(self, settings_cls: type[BaseSettings]):
        super().__init__(settings_cls)
        path = config_path()
        self._values = load(path) if path else {}

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._values.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._values)
