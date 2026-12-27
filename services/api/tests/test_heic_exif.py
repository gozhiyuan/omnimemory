"""An iPhone HEIC keeps its capture time and location however the worker got there.

Pillow reads HEIF only after pillow-heif registers its opener in the current
process. The EXIF step runs before the preview step, so a worker's first HEIC
lost its capture time and GPS when only the preview step registered the opener.
The check runs in a fresh interpreter because this pytest process may already
have registered it. Synthetic image and metadata only.
"""

import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pillow_heif
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

API_ROOT = Path(__file__).resolve().parents[1]

FRESH_PROCESS = r"""
import asyncio, json, sys
from types import SimpleNamespace
from PIL import Image
from app.pipeline.steps import ExifStep

class Store:
    async def get(self, *args):
        return None
    async def upsert(self, **kwargs):
        pass

class Artifacts:
    def __init__(self, blob):
        self.values = {"blob": blob, "content_hash": "synthetic-heic"}
        self.store = Store()
    def get(self, key):
        return self.values.get(key)
    def set(self, key, value):
        self.values[key] = value

Image.init()
registered_before = "HEIF" in Image.OPEN
artifacts = Artifacts(open(sys.argv[1], "rb").read())
item = SimpleNamespace(item_type="photo", content_type="image/heic", original_filename="IMG_0001.HEIC")
asyncio.run(ExifStep().run(item, artifacts, None))
print(json.dumps({"registered_before": registered_before, "exif": artifacts.values.get("exif")}))
"""


def _synthetic_heic() -> bytes:
    """Encode with pillow-heif directly, so nothing registers Pillow's opener here."""
    exif = Image.Exif()
    exif[0x8769] = {36867: "2026:03:08 23:30:00", 36881: "-07:00"}
    dms = lambda d, m, s: (IFDRational(d, 1), IFDRational(m, 1), IFDRational(s, 1))  # noqa: E731
    exif[0x8825] = {1: "N", 2: dms(37, 30, 0), 3: "W", 4: dms(122, 15, 0)}
    out = BytesIO()
    pillow_heif.from_pillow(Image.new("RGB", (64, 48), (90, 140, 200))).save(out, exif=exif.tobytes())
    return out.getvalue()


def test_first_heic_in_a_fresh_worker_keeps_its_capture_time_and_location(tmp_path):
    photo = tmp_path / "IMG_0001.HEIC"
    photo.write_bytes(_synthetic_heic())
    env = {**os.environ, "OMNIMEMORY_CONFIG": "", "AUTH_ENABLED": "false", "ALLOW_INSECURE_DEV_AUTH": "true"}
    result = subprocess.run(
        [sys.executable, "-c", FRESH_PROCESS, str(photo)],
        cwd=API_ROOT, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    observed = json.loads(result.stdout.strip().splitlines()[-1])

    # Nothing had run that registers the HEIF opener before the EXIF step.
    assert observed["registered_before"] is False
    exif = observed["exif"]
    assert exif is not None, "The EXIF step could not open the HEIC"
    assert exif["event_time_utc"] == "2026-03-09T06:30:00+00:00"
    assert exif["timezone_offset_minutes"] == -420
    assert exif["gps"]["latitude"] == 37.5
    assert exif["gps"]["longitude"] == -122.25
