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
    timezone_name: str | None = "America/Los_Angeles",
    captured_at: datetime | None = None,
    full: bool = False,
    provider: str = "upload",
    media_captured_at: str | None = None,
):
    item = SimpleNamespace(
        id=uuid4(),
        provider=provider,
        item_type="photo",
        original_filename=filename,
        captured_at=captured_at,
        created_at=datetime(2026, 12, 8, 2, 48, 50, tzinfo=timezone.utc),
        event_time_utc=None,
        event_time_source=None,
        event_time_confidence=None,
    )
    artifacts = PipelineArtifacts(_ArtifactStore())
    if media_captured_at:
        artifacts.set("media_metadata", {"captured_at": media_captured_at})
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
        user_settings={"preferences": {"timezone": timezone_name}} if timezone_name else {},
    )
    await EventTimeStep().run(item, artifacts, config)
    return item if full else item.event_time_utc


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


async def test_pixel_name_that_disagrees_with_exif_is_ignored():
    """A renamed or edited file whose name is not a whole offset away falls back to the zone."""
    result = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="PXL_20261207_065012000.jpg",
    )

    assert result == EXPECTED_UTC


async def test_client_offset_is_used_when_the_owner_has_no_timezone():
    result = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        payload={"client_tz_offset_minutes": 480},
        timezone_name=None,
    )

    assert result == EXPECTED_UTC


async def test_file_time_beats_naive_exif_read_as_utc():
    file_time = datetime(2026, 12, 7, 6, 39, 50, tzinfo=timezone.utc)
    item = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        timezone_name=None,
        captured_at=file_time,
        full=True,
    )

    assert (item.event_time_utc, item.event_time_source) == (file_time, "client")


async def test_naive_exif_with_no_zone_is_a_low_confidence_last_resort():
    item = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        timezone_name=None,
        full=True,
    )

    assert item.event_time_utc == datetime(2026, 12, 6, 22, 39, 47, tzinfo=timezone.utc)
    assert (item.event_time_source, item.event_time_confidence) == ("exif", 0.5)


async def test_synced_provider_capture_time_beats_home_timezone():
    """Google Photos reports UTC capture time; a Tokyo photo must not be read as Los Angeles."""
    provider_time = datetime(2026, 12, 7, 6, 39, 47, tzinfo=timezone.utc)
    item = await _run_event_time(
        datetime_original="2026:12:07 15:39:47",
        filename="IMG_0001.jpg",
        provider="google_photos",
        captured_at=provider_time,
        full=True,
    )

    assert (item.event_time_utc, item.event_time_source) == (provider_time, "provider")


# Daylight saving in America/Los_Angeles, 2026: clocks jump from 02:00 to 03:00
# on March 8 and fall back from 02:00 to 01:00 on November 1.


async def test_repeated_fall_back_time_takes_first_occurrence_with_lower_confidence():
    item = await _run_event_time(datetime_original="2026:11:01 01:30:00", filename="photo.jpg", full=True)

    assert item.event_time_utc == datetime(2026, 11, 1, 8, 30, tzinfo=timezone.utc)  # 01:30 PDT
    assert item.event_time_confidence == 0.6


async def test_repeated_fall_back_time_follows_independent_utc_evidence():
    item = await _run_event_time(
        datetime_original="2026:11:01 01:30:00",
        filename="photo.jpg",
        media_captured_at="2026-11-01T09:31:00Z",
        full=True,
    )

    assert item.event_time_utc == datetime(2026, 11, 1, 9, 30, tzinfo=timezone.utc)  # 01:30 PST
    assert item.event_time_confidence == 0.8


async def test_skipped_spring_forward_time_uses_offset_before_the_change():
    """02:30 never happens on March 8; a clock that missed the change shows it at 10:30Z."""
    item = await _run_event_time(datetime_original="2026:03:08 02:30:00", filename="photo.jpg", full=True)

    assert item.event_time_utc == datetime(2026, 3, 8, 10, 30, tzinfo=timezone.utc)
    assert item.event_time_confidence == 0.6


async def test_skipped_spring_forward_time_is_not_settled_by_a_client_file_time():
    """The browser's file time is a client claim, so it cannot raise a DST guess to 0.8."""
    item = await _run_event_time(
        datetime_original="2026:03:08 02:30:00",
        filename="photo.jpg",
        captured_at=datetime(2026, 3, 8, 9, 35, tzinfo=timezone.utc),
        full=True,
    )

    assert item.event_time_utc == datetime(2026, 3, 8, 10, 30, tzinfo=timezone.utc)
    assert item.event_time_confidence == 0.6


async def test_repeated_fall_back_time_corroborated_by_pixel_name_takes_its_offset():
    """The Pixel name records 09:30:00Z, so the 01:30 photo is the second (PST) one."""
    item = await _run_event_time(
        datetime_original="2026:11:01 01:30:00",
        filename="PXL_20261101_093000123.jpg",
        full=True,
    )

    assert item.event_time_utc == datetime(2026, 11, 1, 9, 30, tzinfo=timezone.utc)
    assert item.event_time_confidence == 0.85


async def test_evidence_far_from_both_readings_is_ignored():
    item = await _run_event_time(
        datetime_original="2026:11:01 01:30:00",
        filename="photo.jpg",
        media_captured_at="2026-11-02T09:30:00Z",
        full=True,
    )

    assert item.event_time_utc == datetime(2026, 11, 1, 8, 30, tzinfo=timezone.utc)
    assert item.event_time_confidence == 0.6



async def test_container_utc_time_a_whole_offset_away_beats_home_timezone():
    """A travel photo without a Pixel name: the container's UTC time fixes the offset."""
    item = await _run_event_time(
        datetime_original="2026:12:07 15:39:47",
        filename="IMG_0001.jpg",
        media_captured_at="2026-12-07T06:39:47Z",
        full=True,
    )

    assert item.event_time_utc == EXPECTED_UTC
    assert item.event_time_confidence == 0.85


async def test_nearby_but_inexact_file_time_does_not_set_the_offset():
    item = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        captured_at=datetime(2026, 12, 7, 6, 45, 3, tzinfo=timezone.utc),
        full=True,
    )

    assert item.event_time_utc == EXPECTED_UTC
    assert item.event_time_confidence == 0.8



async def test_aligned_client_file_time_does_not_override_owner_zone():
    """A client time exactly five hours from the wall time (New York) is a claim, not evidence."""
    item = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        captured_at=datetime(2026, 12, 7, 3, 39, 47, tzinfo=timezone.utc),
        full=True,
    )

    assert item.event_time_utc == EXPECTED_UTC
    assert item.event_time_confidence == 0.8


async def test_container_time_without_a_zone_is_not_evidence():
    """A naive container time only becomes UTC by assumption while parsing."""
    item = await _run_event_time(
        datetime_original="2026:12:06 22:39:47",
        filename="photo.jpg",
        media_captured_at="2026-12-07T03:39:47",
        full=True,
    )

    assert item.event_time_utc == EXPECTED_UTC
    assert item.event_time_confidence == 0.8
