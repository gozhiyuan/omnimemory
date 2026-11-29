"""What the pipeline can analyze, checked at ingest (AI-01, ING-03).

Formats come from what the pipeline decodes: Pillow with HEIF support for
photos, ffmpeg for video and audio (audio is re-encoded into segments before
any model sees it), and PDF or plain text for documents. A mismatch or an
unsupported format is rejected with an explanation instead of failing later
or being sent to a provider that cannot read it. A missing content type is
allowed and resolved by metadata sniffing in the pipeline.
"""

from __future__ import annotations

from fastapi import HTTPException

SUPPORTED: dict[str, set[str]] = {
    "photo": {"image/jpeg", "image/png", "image/heic", "image/heif", "image/webp", "image/gif",
              "image/tiff", "image/bmp", "image/avif"},
    "video": {"video/quicktime", "video/mp4", "video/x-m4v", "video/mpeg", "video/webm", "video/3gpp",
              "video/x-msvideo"},
    "audio": {"audio/mp4", "audio/x-m4a", "audio/m4a", "audio/aac", "audio/mpeg", "audio/mp3", "audio/wav",
              "audio/x-wav", "audio/ogg", "audio/flac", "audio/webm", "audio/3gpp", "audio/amr"},
    "document": {"application/pdf", "text/plain", "text/markdown"},
}


def validate_media_input(item_type: str, content_type: str | None) -> None:
    if not content_type:
        return
    base = content_type.split(";", 1)[0].strip().lower()
    supported = SUPPORTED.get(item_type, set())
    if base not in supported:
        raise HTTPException(
            status_code=415,
            detail=f"{base} is not a supported {item_type} format; supported: {', '.join(sorted(supported))}",
        )
