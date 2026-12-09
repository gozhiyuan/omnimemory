"""Which generation options a Gemini model still accepts.

Google deprecated ``temperature``, ``top_p`` and ``top_k`` starting with
Gemini 3.6 Flash and 3.5 Flash-Lite: the API ignores them now and will return
HTTP 400 for them in later models ("Remove these parameters from all
requests", Gemini 3.6 API changes). Older models still honour temperature.
"""

from __future__ import annotations

import re
from typing import Any

# The first model family that dropped sampling parameters (3.5 Flash-Lite).
_NO_SAMPLING_FROM = (3, 5)
_VERSION = re.compile(r"gemini-(\d+)(?:\.(\d+))?")


def _version(model: str) -> tuple[int, int] | None:
    match = _VERSION.search((model or "").lower())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2) or 0)


def accepts_sampling(model: str) -> bool:
    version = _version(model)
    return version is None or version < _NO_SAMPLING_FROM


def sampling_options(model: str, temperature: float | None) -> dict[str, Any]:
    """Keyword arguments for ``GenerateContentConfig``: temperature only where it still applies."""
    if temperature is None or not accepts_sampling(model):
        return {}
    return {"temperature": temperature}
