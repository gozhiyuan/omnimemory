"""EXIF extraction must not fail a photo because of malformed GPS values."""

import asyncio
from io import BytesIO
from types import SimpleNamespace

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
