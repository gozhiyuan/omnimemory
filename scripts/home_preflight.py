#!/usr/bin/env python3
"""Validate a home profile and the selected media directory without starting it."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
from urllib.parse import urlsplit
from uuid import UUID


MARKER_NAME = ".omnimemory-media-id"
PLACEHOLDERS = ("replace-", "your-", "yourssd", "example.com", "<", ">")
ROOT = Path(__file__).resolve().parents[1]
# Read by this preflight itself rather than by compose.home.yml.
PREFLIGHT_KEYS = frozenset({"OMNI_MEDIA_ID", "OMNI_MEDIA_MOUNTPOINT", "OMNI_MIN_FREE_BYTES"})


class PreflightError(ValueError):
    """Configuration or disk validation failed before startup."""


def read_env(path: Path) -> dict[str, str]:
    """Read literal dotenv values, without shell execution or variable expansion."""
    if not path.is_file():
        raise PreflightError("The home environment file does not exist.")
    result: dict[str, str] = {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise PreflightError(f"Invalid home environment entry on line {number}.")
        if key in result:
            raise PreflightError(f"Duplicate home environment key: {key}.")
        if value and value[0] not in ("'", '"') and "#" in value:
            raise PreflightError(f"Quote values containing # and put comments on separate lines for {key}.")
        try:
            values = shlex.split(value, comments=True, posix=True)
        except ValueError:
            raise PreflightError(f"Invalid quoting on home environment line {number}.") from None
        if len(values) > 1:
            raise PreflightError(f"Quote values containing spaces on home environment line {number}.")
        literal = values[0] if values else ""
        # Compose performs its own interpolation; keep the two interpreters aligned.
        if "$" in literal or "`" in literal:
            raise PreflightError(f"Use literal values without interpolation for {key}.")
        result[key] = literal
    for key in result:
        if key in os.environ:
            result[key] = os.environ[key]
    return result


def required(config: dict[str, str], key: str) -> str:
    value = config.get(key, "").strip()
    if not value or any(word in value.lower() for word in PLACEHOLDERS):
        raise PreflightError(f"Set a non-placeholder value for {key}.")
    return value


def https_url(config: dict[str, str], key: str, *, origin_only: bool = False) -> str:
    value = required(config, key)
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or (origin_only and parsed.path not in ("", "/"))
        or parsed.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        raise PreflightError(f"{key} must be an HTTPS {'origin' if origin_only else 'URL'} reachable by the intended client.")
    if origin_only and value.endswith("/"):
        raise PreflightError(f"Remove the trailing slash from {key}.")
    return value


def validate_config(config: dict[str, str]) -> None:
    https_url(config, "OMNI_PUBLIC_BASE_URL", origin_only=True)
    for key in ("OIDC_ISSUER_URL", "OIDC_JWKS_URL", "OIDC_AUTH_URL", "OIDC_TOKEN_URL"):
        https_url(config, key)
    for key in ("OIDC_AUDIENCE", "OIDC_CLIENT_ID"):
        required(config, key)
    for key in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "S3_SECRET_ACCESS_KEY", "DEVICE_TOKEN_SECRET"):
        value = required(config, key)
        if len(value) < 24:
            raise PreflightError(f"Use at least 24 random characters for {key}.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", config["REDIS_PASSWORD"]):
        raise PreflightError("Use a URL-safe random REDIS_PASSWORD (letters, digits, underscore or hyphen).")
    required(config, "S3_ACCESS_KEY_ID")
    bucket = config.get("BUCKET_ORIGINALS", "originals")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise PreflightError("BUCKET_ORIGINALS must be a 3–63 character lowercase bucket name without dots.")
    try:
        port = int(config.get("OMNI_HTTP_PORT", "8080"))
        if not 1024 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise PreflightError("OMNI_HTTP_PORT must be an unprivileged TCP port (1024–65535).") from None


def compose_keys() -> set[str]:
    """Variables compose.home.yml interpolates; anything else in .env.home is ignored."""
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", (ROOT / "compose.home.yml").read_text()))


def validate_config_file(config: dict[str, str]) -> Path:
    ignored = sorted(set(config) - compose_keys() - PREFLIGHT_KEYS)
    if ignored:
        raise PreflightError(
            f"The home runtime does not read {', '.join(ignored)} from the environment file; "
            "move application settings to omnimemory.yaml (see omnimemory.example.yaml)."
        )
    path = Path(required(config, "OMNI_CONFIG_FILE")).expanduser()
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    if not path.is_file():
        raise PreflightError(
            f"OMNI_CONFIG_FILE {path} does not exist; copy omnimemory.example.yaml to it and edit as needed."
        )
    return path


def validate_media(config: dict[str, str], *, initialize: bool = False) -> Path:
    raw_directory = required(config, "OMNI_MEDIA_DIRECTORY")
    directory = Path(raw_directory)
    if not directory.is_absolute() or not directory.is_dir() or directory.is_symlink():
        raise PreflightError("OMNI_MEDIA_DIRECTORY must be an existing absolute directory, not a symlink.")
    directory = directory.resolve(strict=True)
    raw_mount = config.get("OMNI_MEDIA_MOUNTPOINT", "").strip()
    if raw_mount:
        mount = Path(raw_mount)
        if not mount.is_absolute() or not mount.is_mount() or mount.is_symlink():
            raise PreflightError("The configured external media mountpoint is not mounted.")
        mount = mount.resolve(strict=True)
        if not directory.is_relative_to(mount):
            raise PreflightError("The media directory is outside the configured mountpoint.")
        if directory.stat().st_dev != mount.stat().st_dev:
            raise PreflightError("The media directory is on a different filesystem from the configured mountpoint.")
    expected_id = required(config, "OMNI_MEDIA_ID")
    try:
        UUID(expected_id)
    except ValueError:
        raise PreflightError("OMNI_MEDIA_ID must be a UUID identifying this media directory.") from None
    marker = directory / MARKER_NAME
    if marker.is_symlink():
        raise PreflightError("The media identity marker must not be a symlink.")
    if initialize:
        try:
            descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as output:
                json.dump({"schema_version": 1, "media_id": expected_id}, output)
                output.write("\n")
        except FileExistsError:
            pass
    if not marker.is_file():
        raise PreflightError("The media identity marker is missing; initialize the selected directory explicitly.")
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError):
        raise PreflightError("The media identity marker cannot be read.") from None
    if data != {"schema_version": 1, "media_id": expected_id}:
        raise PreflightError("Media identity mismatch; refusing to write to a different disk or directory.")
    try:
        minimum = int(config.get("OMNI_MIN_FREE_BYTES", str(1024 ** 3)))
        if minimum < 1:
            raise ValueError
    except ValueError:
        raise PreflightError("OMNI_MIN_FREE_BYTES must be a positive integer.") from None
    if shutil.disk_usage(directory).free < minimum:
        raise PreflightError("The selected media filesystem does not have the configured free-space reserve.")
    # A real write detects read-only filesystems and permission failures.
    try:
        with tempfile.NamedTemporaryFile(mode="w", prefix=".omnimemory-write-probe-", dir=directory) as output:
            output.write("preflight\n")
    except OSError:
        raise PreflightError("The selected media directory is not writable.") from None
    return directory


def check(env_file: Path, *, initialize: bool = False) -> dict[str, str]:
    config = read_env(env_file)
    validate_config(config)
    validate_config_file(config)
    validate_media(config, initialize=initialize)
    return config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env.home"))
    parser.add_argument("--initialize-media", action="store_true", help="Create only the identity marker in an existing selected directory.")
    args = parser.parse_args()
    try:
        check(args.env_file, initialize=args.initialize_media)
    except (PreflightError, OSError) as exc:
        print(f"Home preflight failed: {exc}", file=sys.stderr)
        return 1
    print("Home configuration and media identity checks passed. No services were started.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
