"""Usage logging helpers for AI requests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Optional
from uuid import UUID

from loguru import logger

from ..db.models import AiUsageEvent
from ..db.session import get_sessionmaker


# Standard-tier list prices in USD per 1M tokens, checked 2026-11-29 against
# https://ai.google.dev/gemini-api/docs/pricing and
# https://platform.openai.com/docs/pricing. "audio_input" applies to audio
# prompt tokens where the provider prices them separately; "image_output"
# applies to generated-image tokens; output prices include thinking tokens. Long-prompt tiers (>200k tokens on Pro) are not
# modeled. Models missing here are reported as unpriced, never guessed.
#
# A model whose price changes on a known date has a list of periods; each
# applies before its "until" date (UTC), and the last one has none.
_GEMINI_3_8_FLASH = [
    {"until": "2027-01-01", "input": 0.75, "output": 3.75},
    {"input": 1.50, "output": 7.50},
]
PRICING_TABLE_USD_PER_1M: dict[str, Any] = {
    "gemini-2.5-flash-lite": {"input": 0.10, "audio_input": 0.30, "output": 0.40},
    "gemini-3.8-flash": _GEMINI_3_8_FLASH,
    # Deprecated: from 2026-12-01 Google serves and bills gemini-2.5-flash as
    # gemini-3.5-flash-lite and gemini-2.5-pro as gemini-3.8-flash.
    "gemini-2.5-flash": [
        {"until": "2026-12-01", "input": 0.30, "audio_input": 1.00, "output": 2.50},
        {"input": 0.30, "output": 2.50},
    ],
    "gemini-2.5-pro": [
        {"until": "2026-12-01", "input": 1.25, "output": 10.00},
        *_GEMINI_3_8_FLASH,
    ],
    "gemini-3-flash-preview": {"input": 0.50, "audio_input": 1.00, "output": 3.00},
    "gemini-3.1-flash-lite": {"input": 0.25, "audio_input": 0.50, "output": 1.50},
    "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
    # Image models: a 1K image is 1120 tokens on 3.1 Flash Lite Image ($0.0336)
    # and 1290 on 2.5 Flash Image ($0.039). 2.5 Flash Image shuts down 2027-03-15.
    "gemini-3.1-flash-lite-image": {"input": 0.25, "output": 1.50, "image_output": 30.00},
    "gemini-2.5-flash-image": {"input": 0.30, "output": 2.50, "image_output": 30.00},
    "gemini-embedding-001": {"input": 0.15, "output": 0.00},
    "text-embedding-3-small": {"input": 0.02, "output": 0.00},
    "text-embedding-3-large": {"input": 0.13, "output": 0.00},
}


def _normalize_model(model: str | None) -> str:
    return (model or "").strip()


def price_for(model: str, at: datetime | None = None) -> Optional[dict[str, float]]:
    """The model's per-1M-token prices in effect at ``at`` (default: now)."""
    entry = PRICING_TABLE_USD_PER_1M.get(_normalize_model(model))
    if not entry or isinstance(entry, dict):
        return entry or None
    day = (at or datetime.now(UTC)).astimezone(UTC).date().isoformat()
    for period in entry:
        if "until" not in period or day < period["until"]:
            return period
    return None


def estimate_cost_usd(
    model: str, prompt_tokens: int, output_tokens: int, *, audio_prompt_tokens: int = 0,
    image_output_tokens: int = 0, at: datetime | None = None,
) -> Optional[float]:
    pricing = price_for(model, at)
    if not pricing:
        return None
    audio = min(max(audio_prompt_tokens, 0), prompt_tokens)
    audio_rate = pricing.get("audio_input", pricing["input"])
    input_cost = ((prompt_tokens - audio) * pricing["input"] + audio * audio_rate) / 1_000_000
    image = min(max(image_output_tokens, 0), output_tokens)
    image_rate = pricing.get("image_output", pricing["output"])
    output_cost = ((output_tokens - image) * pricing["output"] + image * image_rate) / 1_000_000
    return round(input_cost + output_cost, 8)


def _extract_usage_value(usage: Any, *keys: str) -> Optional[int]:
    for key in keys:
        value = None
        if isinstance(usage, dict):
            value = usage.get(key)
        else:
            value = getattr(usage, key, None)
        if isinstance(value, (int, float)):
            return int(value)
    return None


def extract_usage_metadata(response: Any) -> Optional[dict[str, int]]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return None
    prompt_tokens = _extract_usage_value(
        usage,
        "prompt_token_count",
        "prompt_tokens",
        "input_token_count",
        "token_count",
    )
    output_tokens = _extract_usage_value(
        usage,
        "candidates_token_count",
        "output_token_count",
        "generated_token_count",
        "completion_token_count",
    )
    # Thinking tokens are billed at the output rate but reported separately.
    thoughts = _extract_usage_value(usage, "thoughts_token_count")
    if thoughts:
        output_tokens = (output_tokens or 0) + thoughts
    total_tokens = _extract_usage_value(
        usage,
        "total_token_count",
        "total_tokens",
    )
    if total_tokens is None:
        if prompt_tokens is None and output_tokens is None:
            return None
        total_tokens = int((prompt_tokens or 0) + (output_tokens or 0))
    return {
        "prompt_tokens": int(prompt_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "total_tokens": int(total_tokens),
        "audio_prompt_tokens": _modality_tokens(usage, "prompt_tokens_details", "AUDIO"),
        "image_output_tokens": _modality_tokens(usage, "candidates_tokens_details", "IMAGE"),
    }


def _modality_name(modality: Any) -> str:
    name = getattr(modality, "name", modality)
    return str(name or "").upper()


def _modality_tokens(usage: Any, field: str, wanted: str) -> int:
    details = usage.get(field) if isinstance(usage, dict) else getattr(usage, field, None)
    total = 0
    for entry in details or []:
        modality = entry.get("modality") if isinstance(entry, dict) else getattr(entry, "modality", None)
        count = entry.get("token_count") if isinstance(entry, dict) else getattr(entry, "token_count", None)
        if _modality_name(modality) == wanted and isinstance(count, (int, float)):
            total += int(count)
    return total


async def _write_usage_event(event: AiUsageEvent) -> None:
    sessionmaker = get_sessionmaker()
    try:
        async with sessionmaker() as session:
            session.add(event)
            await session.commit()
    except Exception as exc:  # pragma: no cover - logging should never block primary path
        logger.warning("Failed to log AI usage event: {}", exc)


def log_ai_usage_event(
    *,
    user_id: UUID | str | None,
    item_id: UUID | str | None,
    provider: str,
    model: str,
    step_name: str,
    prompt_tokens: int,
    output_tokens: int,
    total_tokens: int,
    cost_usd: Optional[float],
) -> None:
    if not user_id:
        return
    try:
        resolved_user = UUID(str(user_id))
    except Exception:
        return
    resolved_item = None
    if item_id:
        try:
            resolved_item = UUID(str(item_id))
        except Exception:
            resolved_item = None

    event = AiUsageEvent(
        user_id=resolved_user,
        item_id=resolved_item,
        provider=provider,
        model=model,
        step_name=step_name,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=cost_usd,
    )

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(_write_usage_event(event))
    else:
        loop.create_task(_write_usage_event(event))


def log_usage_from_response(
    response: Any,
    *,
    user_id: UUID | str | None,
    item_id: UUID | str | None,
    provider: str,
    model: str,
    step_name: str,
) -> None:
    usage = extract_usage_metadata(response)
    if not usage:
        return
    prompt_tokens = usage["prompt_tokens"]
    output_tokens = usage["output_tokens"]
    total_tokens = usage["total_tokens"]
    cost_usd = estimate_cost_usd(model, prompt_tokens, output_tokens,
                                 audio_prompt_tokens=usage.get("audio_prompt_tokens", 0),
                                 image_output_tokens=usage.get("image_output_tokens", 0))
    log_ai_usage_event(
        user_id=user_id,
        item_id=item_id,
        provider=provider,
        model=model,
        step_name=step_name,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=cost_usd,
    )


def log_usage_counts(
    *,
    user_id: UUID | str | None,
    item_id: UUID | str | None,
    provider: str,
    model: str,
    step_name: str,
    prompt_tokens: int,
    output_tokens: int = 0,
) -> None:
    """Record usage a provider reported as plain counts (e.g. OpenAI's ``usage``)."""
    log_ai_usage_event(
        user_id=user_id,
        item_id=item_id,
        provider=provider,
        model=model,
        step_name=step_name,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        total_tokens=prompt_tokens + output_tokens,
        cost_usd=estimate_cost_usd(model, prompt_tokens, output_tokens),
    )
