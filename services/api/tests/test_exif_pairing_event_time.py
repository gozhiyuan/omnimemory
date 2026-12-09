"""Joint regression: synthetic JPEG through ExifStep then EventTimeStep.

Runs the real steps for an ingest and then a reprocess against one artifact
cache. It needs both the paired-offset ExifStep (v2) and the timezone-aware
EventTimeStep, which ship in separate PRs, so it skips until both are present.
"""

from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from app.pipeline import steps
from app.pipeline.types import PipelineArtifacts, PipelineConfig

pytestmark = pytest.mark.skipif(
    steps.ExifStep.version == "v1" or not hasattr(steps, "_localize_wall_time"),
    reason="needs both the EXIF pairing change and the event-time change",
)

DATETIME, ORIGINAL = 306, 36867
OFFSET_TIME, OFFSET_ORIGINAL = 36880, 36881
EXIF_IFD, GPS_IFD = 0x8769, 0x8825
CAPTURE_UTC = datetime(2026, 12, 7, 6, 39, 47, tzinfo=timezone.utc)
UNKNOWN = (IFDRational(0, 0), IFDRational(0, 0), IFDRational(0, 0))
UNKNOWN_GPS = {1: "N", 2: UNKNOWN, 3: "W", 4: UNKNOWN}


def _jpeg(ifd0: dict, exif_ifd: dict, gps: dict | None) -> bytes:
    exif = Image.Exif()
    for tag, value in ifd0.items():
        exif[tag] = value
    exif[EXIF_IFD] = exif_ifd
    if gps:
        exif[GPS_IFD] = gps
    out = BytesIO()
    Image.new("RGB", (4, 4)).save(out, format="JPEG", exif=exif)
    return out.getvalue()


class _Store:
    """In-memory stand-in for ArtifactStore with the same cache key."""

    def __init__(self):
        self.rows = {}

    async def get(self, artifact_type, producer, producer_version, input_fingerprint):
        return self.rows.get((artifact_type, producer, producer_version, input_fingerprint))

    async def upsert(self, *, artifact_type, producer, producer_version, input_fingerprint, payload):
        key = (artifact_type, producer, producer_version, input_fingerprint)
        return self.rows.setdefault(key, SimpleNamespace(payload=payload)), True


def _item(**fields):
    return SimpleNamespace(**{
        "id": uuid4(), "provider": "upload", "item_type": "photo", "original_filename": "photo.jpg",
        "captured_at": None, "created_at": datetime(2026, 12, 8, 2, 48, 50, tzinfo=timezone.utc),
        "event_time_utc": None, "event_time_source": None, "event_time_confidence": None, **fields,
    })


async def _process(item, blob, store, payload, media_captured_at=None):
    artifacts = PipelineArtifacts(store)
    artifacts.set("blob", blob)
    artifacts.set("content_hash", "synthetic")
    if media_captured_at:
        artifacts.set("media_metadata", {"captured_at": media_captured_at})
    config = PipelineConfig(
        session=None, storage=None, settings=None, payload=payload,
        now=datetime(2026, 12, 8, 2, 55, 15, tzinfo=timezone.utc),
        user_settings={"preferences": {"timezone": "America/Los_Angeles"}},
    )
    await steps.ExifStep().run(item, artifacts, config)
    await steps.EventTimeStep().run(item, artifacts, config)
    return artifacts.get("exif"), (item.event_time_utc, item.event_time_source, item.event_time_confidence)


# An ingest carries the browser's offset (here Tokyo's, so it would be wrong);
# a reprocess sends none.
INGEST = {"client_tz_offset_minutes": -540}
REPROCESS = {"reprocess_duplicates": True}


async def _ingest_then_reprocess(item, blob, store=None, **kwargs):
    store = store or _Store()
    exif, first = await _process(item, blob, store, INGEST, **kwargs)
    _, second = await _process(item, blob, store, REPROCESS, **kwargs)
    return exif, first, second


@pytest.mark.parametrize("gps", [None, UNKNOWN_GPS], ids=["no-gps", "unknown-gps"])
@pytest.mark.parametrize(
    ("ifd0", "exif_ifd", "filename", "confidence"),
    [
        # Tokyo original pair; the generic pair, home zone and Pixel name all disagree.
        pytest.param(
            {DATETIME: "2026:12:08 01:00:00"},
            {ORIGINAL: "2026:12:07 15:39:47", OFFSET_ORIGINAL: "+09:00", OFFSET_TIME: "-08:00"},
            "PXL_20261207_133947213.jpg", 0.9, id="original-pair",
        ),
        # Generic offset beside an original date without one: use the home zone.
        pytest.param(
            {DATETIME: "2026:12:08 01:00:00"},
            {ORIGINAL: "2026:12:06 22:39:47", OFFSET_TIME: "-05:00"},
            "photo.jpg", 0.8, id="mismatched-generic-offset-home-zone",
        ),
        pytest.param(
            {DATETIME: "2026:12:08 01:00:00"},
            {ORIGINAL: "2026:12:07 15:39:47", OFFSET_TIME: "-05:00"},
            "PXL_20261207_063947213.jpg", 0.85, id="mismatched-generic-offset-pixel-name",
        ),
        pytest.param(
            {DATETIME: "2026:12:06 22:39:47"},
            {OFFSET_ORIGINAL: "+05:00"},
            "photo.jpg", 0.8, id="original-offset-beside-generic-date",
        ),
        pytest.param(
            {DATETIME: "2026:12:07 01:39:47"},
            {OFFSET_TIME: "-05:00"},
            "photo.jpg", 0.9, id="generic-pair",
        ),
    ],
)
async def test_capture_time_is_the_same_on_ingest_and_reprocess(ifd0, exif_ifd, filename, confidence, gps):
    item = _item(original_filename=filename)
    exif, first, second = await _ingest_then_reprocess(item, _jpeg(ifd0, exif_ifd, gps))

    assert first == (CAPTURE_UTC, "exif", confidence)
    assert second == first
    if gps:
        assert exif["gps"]["latitude"] is None
        assert exif["gps"]["longitude"] is None


@pytest.mark.parametrize("provider", ["upload", "google_photos"])
async def test_original_pair_beats_provider_and_container_times(provider):
    blob = _jpeg({}, {ORIGINAL: "2026:12:07 15:39:47", OFFSET_ORIGINAL: "+09:00"}, None)
    item = _item(provider=provider, captured_at=datetime(2026, 12, 7, 23, 39, 47, tzinfo=timezone.utc))

    _, first, second = await _ingest_then_reprocess(item, blob, media_captured_at="2026-12-07T13:39:47Z")

    assert first == second == (CAPTURE_UTC, "exif", 0.9)


async def test_reprocess_replaces_a_cached_mispaired_result():
    """An item ingested before the pairing fix holds a v1 EXIF artifact."""
    blob = _jpeg({}, {ORIGINAL: "2026:12:06 22:39:47", OFFSET_TIME: "+09:00"}, None)
    store = _Store()
    await store.upsert(
        artifact_type="exif", producer="exif", producer_version="v1",
        input_fingerprint=steps.hash_parts(["synthetic", "v1"]),
        payload={"datetime_original": "2026:12:06 22:39:47", "timezone_offset_minutes": 540,
                 "event_time_utc": "2026-12-06T13:39:47+00:00", "gps": None},
    )

    _, result = await _process(_item(), blob, store, REPROCESS)

    assert result == (CAPTURE_UTC, "exif", 0.8)
