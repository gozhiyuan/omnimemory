"""EXIF extraction must not fail a photo because of malformed GPS values."""

import asyncio
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from app.pipeline.steps import ExifStep


class _Store:
    async def get(self, *args):
        return None

    async def upsert(self, **kwargs):
        self.saved = kwargs


class _Artifacts:
    def __init__(self, blob: bytes):
        self.values = {"blob": blob, "content_hash": "test"}
        self.store = _Store()

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value


def _jpeg(gps: dict) -> bytes:
    exif = Image.Exif()
    exif[36867] = "2026:12:07 06:39:47"
    exif[36881] = "-08:00"
    exif[0x8825] = gps
    out = BytesIO()
    Image.new("RGB", (4, 4)).save(out, format="JPEG", exif=exif)
    return out.getvalue()


def _run(blob: bytes) -> dict:
    artifacts = _Artifacts(blob)
    asyncio.run(ExifStep().run(SimpleNamespace(item_type="photo"), artifacts, None))
    return artifacts.values["exif"]


def test_zero_denominator_gps_is_treated_as_unknown_location():
    unknown = (IFDRational(0, 0), IFDRational(0, 0), IFDRational(0, 0))
    payload = _run(_jpeg({1: "N", 2: unknown, 3: "W", 4: unknown}))
    assert payload["gps"]["latitude"] is None
    assert payload["gps"]["longitude"] is None
    # The rest of the EXIF data is still used.
    assert payload["event_time_utc"] == "2026-12-07T14:39:47+00:00"


def test_valid_gps_is_converted_to_signed_degrees():
    lat = (IFDRational(37, 1), IFDRational(30, 1), IFDRational(0, 1))
    lng = (IFDRational(122, 1), IFDRational(15, 1), IFDRational(0, 1))
    payload = _run(_jpeg({1: "N", 2: lat, 3: "W", 4: lng}))
    assert payload["gps"]["latitude"] == 37.5
    assert payload["gps"]["longitude"] == -122.25


# Capture time: IFD0 holds DateTime (306); cameras put the rest in the Exif sub-IFD.
DATETIME = 306
OFFSET_TIME = 36880
ORIGINAL = 36867
OFFSET_ORIGINAL = 36881
EXIF_IFD = 0x8769


def _camera_jpeg(ifd0: dict, exif_ifd: dict) -> bytes:
    exif = Image.Exif()
    for tag, value in ifd0.items():
        exif[tag] = value
    exif[EXIF_IFD] = exif_ifd
    out = BytesIO()
    Image.new("RGB", (4, 4)).save(out, format="JPEG", exif=exif)
    return out.getvalue()


@pytest.mark.parametrize(
    ("ifd0", "exif_ifd", "wall", "offset", "utc"),
    [
        pytest.param(
            {DATETIME: "2026:12:08 01:00:00"},
            {ORIGINAL: "2026:12:07 15:39:47", OFFSET_ORIGINAL: "+09:00", OFFSET_TIME: "-08:00"},
            "2026:12:07 15:39:47", 540, "2026-12-07T06:39:47+00:00",
            id="original-pair-beats-generic-pair",
        ),
        pytest.param(
            {DATETIME: "2026:12:08 01:00:00"},
            {ORIGINAL: "2026:12:06 22:39:47", OFFSET_TIME: "+09:00"},
            "2026:12:06 22:39:47", None, None,
            id="generic-offset-does-not-apply-to-original",
        ),
        pytest.param(
            {DATETIME: "2026:12:06 22:39:47"},
            {OFFSET_ORIGINAL: "+09:00"},
            "2026:12:06 22:39:47", None, None,
            id="original-offset-does-not-apply-to-generic",
        ),
        pytest.param(
            {DATETIME: "2026:12:06 22:39:47"},
            {OFFSET_TIME: "-08:00", OFFSET_ORIGINAL: "+09:00"},
            "2026:12:06 22:39:47", -480, "2026-12-07T06:39:47+00:00",
            id="generic-pair-without-original",
        ),
        pytest.param(
            {DATETIME: "2026:12:06 22:39:47"},
            {ORIGINAL: "0000:00:00 00:00:00", OFFSET_ORIGINAL: "+09:00", OFFSET_TIME: "-08:00"},
            "2026:12:06 22:39:47", -480, "2026-12-07T06:39:47+00:00",
            id="unset-original-uses-generic-pair",
        ),
        pytest.param(
            {},
            {ORIGINAL: "2026:12:07 06:39:47", OFFSET_ORIGINAL: "+00:00"},
            "2026:12:07 06:39:47", 0, "2026-12-07T06:39:47+00:00",
            id="zero-offset-is-an-offset",
        ),
        pytest.param(
            {},
            {ORIGINAL: "2026:12:06 22:39:47", OFFSET_ORIGINAL: "+99:00"},
            "2026:12:06 22:39:47", None, None,
            id="impossible-offset-is-ignored",
        ),
    ],
)
def test_offset_only_applies_to_its_own_date(ifd0, exif_ifd, wall, offset, utc):
    payload = _run(_camera_jpeg(ifd0, exif_ifd))
    assert payload["datetime_original"] == wall
    assert payload["timezone_offset_minutes"] == offset
    assert payload["event_time_utc"] == utc
