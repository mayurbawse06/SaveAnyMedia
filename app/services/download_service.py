from pathlib import Path
import re
import shutil
import socket
import tempfile
from typing import Callable

from fastapi import UploadFile
import httpx

from app.core.http_client import SafeHTTPClientError, safe_get_bytes
from app.services.metadata_service import fetch_public_metadata

ALLOWED_MEDIA_UPLOAD_EXTENSIONS = frozenset({
    ".mp4",
    ".webm",
    ".mkv",
    ".mov",
    ".avi",
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
    ".aac",
})

MAX_THUMBNAIL_BYTES = 5 * 1024 * 1024  # 5 MB
UPLOAD_CHUNK_SIZE = 256 * 1024  # 256 KB
SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")


class DownloadServiceError(ValueError):
    """Raised when download or upload preparation fails validation."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def detect_raster_image_type(data: bytes) -> tuple[str, str]:
    """Verify raster image magic bytes (JPEG, PNG, WebP) and return (extension, media_type)."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    raise DownloadServiceError(
        "Thumbnail response is not a supported raster image (JPEG, PNG, or WebP).",
        status_code=502,
    )


def sanitize_filename_stem(filename: str | None, fallback: str = "media") -> str:
    """Create a safe ASCII filename stem without path separators or special characters."""
    if not filename:
        return fallback
    raw_stem = Path(filename).stem
    cleaned = SAFE_STEM_RE.sub("_", raw_stem).strip("_")
    return cleaned[:60] or fallback


def fetch_verified_thumbnail_bytes(
    media_url: str,
    *,
    timeout_seconds: float = 10.0,
    max_url_length: int = 2048,
    resolver: Callable[..., list] = socket.getaddrinfo,
    transport: httpx.BaseTransport | None = None,
) -> tuple[bytes, str, str]:
    """Fetch official oEmbed thumbnail bytes safely and verify raster image magic bytes."""
    meta = fetch_public_metadata(
        media_url,
        timeout_seconds=timeout_seconds,
        max_url_length=max_url_length,
        resolver=resolver,
        transport=transport,
    )
    if not meta.thumbnail_url:
        raise DownloadServiceError(
            "No downloadable public thumbnail is available for this link.",
            status_code=404,
        )

    try:
        image_bytes = safe_get_bytes(
            meta.thumbnail_url,
            timeout_seconds=timeout_seconds,
            max_bytes=MAX_THUMBNAIL_BYTES,
            max_url_length=max(max_url_length * 2, 4096),
            headers={"Accept": "image/jpeg, image/png, image/webp, image/*;q=0.8"},
            resolver=resolver,
            transport=transport,
        )
    except SafeHTTPClientError as exc:
        raise DownloadServiceError(
            f"Could not retrieve thumbnail image: {exc}",
            status_code=502,
        ) from exc

    ext, media_type = detect_raster_image_type(image_bytes)
    download_name = f"saveanymedia-{meta.platform.value}-thumbnail{ext}"
    return image_bytes, media_type, download_name


async def save_upload_to_temp_dir(
    upload: UploadFile,
    *,
    max_file_size_mb: int,
) -> tuple[Path, Path, str]:
    """Stream an uploaded media file to an isolated temp directory with strict size enforcement."""
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in ALLOWED_MEDIA_UPLOAD_EXTENSIONS:
        raise DownloadServiceError(
            f"Unsupported file extension '{ext or 'none'}'. Allowed: {sorted(ALLOWED_MEDIA_UPLOAD_EXTENSIONS)}.",
            status_code=400,
        )

    temp_dir = Path(tempfile.mkdtemp(prefix="sam_media_"))
    input_path = temp_dir / f"input{ext}"
    max_bytes = max_file_size_mb * 1024 * 1024
    total_bytes = 0

    try:
        with input_path.open("wb") as out_file:
            while chunk := await upload.read(UPLOAD_CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise DownloadServiceError(
                        f"Uploaded file exceeds maximum allowed size ({max_file_size_mb} MB).",
                        status_code=413,
                    )
                out_file.write(chunk)

        if total_bytes == 0:
            raise DownloadServiceError("Uploaded file is empty.", status_code=400)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    finally:
        await upload.close()

    return temp_dir, input_path, sanitize_filename_stem(upload.filename)