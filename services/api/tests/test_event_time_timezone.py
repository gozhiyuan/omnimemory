"""Regression tests: EXIF wall-clock times without an offset must not be read as UTC.

Modelled on a Pixel photo with DateTimeOriginal "2026:12:06 22:39:47", no
OffsetTimeOriginal, and an owner whose timezone is America/Los_Angeles. A
reprocess sends no ``client_tz_offset_minutes``, so the step stored the local
wall time as UTC.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.pipeline.steps import EventTimeStep
from app.pipeline.types import PipelineArtifacts, PipelineConfig

EXPECTED_UTC = datetime(2026, 12, 7, 6, 39, 47, tzinfo=timezone.utc)


class _ArtifactStore:
    async def upsert(self, **_kwargs):
        return None, True


async def _run_event_time(
    *,
    datetime_original: str,
    filename: str,
    payload: dict | None = None,
) -> datetime:
    item = SimpleNamespace(
        id=uuid4(),
        provider="upload",
        item_type="photo",
        original_filename=filename,
        captured_at=None,
        created_at=datetime(2026, 12, 8, 2, 48, 50, tzinfo=timezone.utc),
        event_time_utc=None,
        event_time_source=None,
        event_time_confidence=None,
    )
    artifacts = PipelineArtifacts(_ArtifactStore())
    artifacts.set(
        "exif",
        {
            "datetime_original": datetime_original,
            "timezone_offset_minutes": None,
            "event_time_utc": None,
        },
    )
    config = PipelineConfig(
        session=None,
        storage=None,
        settings=None,
        payload=payload or {},
        now=datetime(2026, 12, 8, 2, 55, 15, tzinfo=timezone.utc),
        user_settings={"preferences": {"timezone": "America/Los_Angeles"}},
    )
    await EventTimeStep().run(item, artifacts, config)
    return item.event_time_utc


async def test_naive_exif_with_client_offset_is_converted_to_utc():
    """Control (passes today): the first upload carries the browser's offset."""
    result = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        payload={"client_tz_offset_minutes": 480},
    )

    assert result == EXPECTED_UTC


async def test_naive_exif_without_client_offset_uses_user_timezone():
    """Reprocess and backfill payloads have no client offset."""
    result = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        payload={"reprocess_duplicates": True},
    )

    assert result == EXPECTED_UTC


async def test_naive_exif_uses_user_timezone_offset_in_effect_at_capture():
    """A summer capture is UTC-7, whatever the offset is when it is processed."""
    result = await _run_event_time(
        datetime_original="2026:07:06 22:39:47",
        filename="photo.jpg",
    )

    assert result == datetime(2026, 7, 7, 5, 39, 47, tzinfo=timezone.utc)


async def test_pixel_filename_utc_beats_home_timezone_for_travel_photo():
    """PXL_ names are UTC, so they stay right when the phone is away from home.

    The EXIF wall time here is Tokyo's (UTC+9); the home timezone would be wrong.
    """
    result = await _run_event_time(
        datetime_original="2026:12:07 15:39:47",
        filename="PXL_20261207_063947213.jpg",
    )

    assert result.replace(microsecond=0) == EXPECTED_UTC
