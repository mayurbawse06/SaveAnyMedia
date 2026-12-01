from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import shutil
import socket
import tempfile
from typing import Callable, Literal
from urllib.parse import urlsplit

import httpx

from app.core.http_client import SafeHTTPClientError, safe_download_to_file
from app.core.security import validate_url_structure
from app.services.download_service import (
    ALLOWED_MEDIA_UPLOAD_EXTENSIONS,
    sanitize_filename_stem,
)
from app.services.media_processor import (
    ALLOWED_MP3_BITRATES,
    MP4_QUALITY_HEIGHTS,
    MediaMetadata,
    MediaProcessingError,
    convert_to_mp4,
    extract_audio_mp3,
    extract_thumbnail,
    probe_media,
)

MIME_TO_EXTENSION: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "audio/aac": ".aac",
}


class DirectMediaError(ValueError):
    """Raised when an authorized direct media request fails validation or processing."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class DirectMediaInspectResult:
    """Probed media details and valid output options for a direct public media URL."""

    normalized_url: str
    filename_hint: str
    metadata: MediaMetadata
    available_mp4_qualities: tuple[str, ...]
    available_mp3_bitrates: tuple[str, ...]
    thumbnail_supported: bool


def get_available_mp4_qualities(meta: MediaMetadata) -> tuple[str, ...]:
    """Return non-upscaling MP4 quality options matching the source video resolution."""
    if not meta.has_video:
        return ()

    qualities = ["original"]
    if meta.width and meta.height:
        short_side = min(meta.width, meta.height)
        for label in ("1080p", "720p", "480p", "360p"):
            target = MP4_QUALITY_HEIGHTS[label]
            if target is not None and short_side >= target:
                qualities.append(label)
    return tuple(qualities)


def _prepare_direct_url(
    url: str,
    *,
    authorized: bool,
    max_url_length: int,
) -> tuple[str, str, str, frozenset[str]]:
    """Verify rights confirmation, URL structure, and allowed direct-media path extension."""
    if not authorized:
        raise DirectMediaError(
            "Please confirm you own or are authorized to process this media URL.",
            status_code=400,
        )

    validated = validate_url_structure(url, max_length=max_url_length)
    path_name = PurePosixPath(urlsplit(validated.normalized_url).path).name
    ext = PurePosixPath(path_name).suffix.lower()

    if ext and ext not in ALLOWED_MEDIA_UPLOAD_EXTENSIONS:
        raise DirectMediaError(
            f"URL path extension '{ext}' is not a supported media format.",
            status_code=400,
        )

    allowed_mimes = set(MIME_TO_EXTENSION)
    if ext in ALLOWED_MEDIA_UPLOAD_EXTENSIONS:
        allowed_mimes.add("application/octet-stream")

    stem = sanitize_filename_stem(path_name, fallback="direct_media")
    temp_ext = ext or ".media"
    return validated.normalized_url, stem, temp_ext, frozenset(allowed_mimes)


def _map_http_error(exc: SafeHTTPClientError) -> DirectMediaError:
    """Translate HTTP download errors to appropriate client/gateway status codes."""
    msg = str(exc)
    lowered = msg.lower()
    if "maximum allowed size" in lowered:
        return DirectMediaError(msg, status_code=413)
    if "non-public ip" in lowered or "unsafe redirect" in lowered or "resolve hostname" in lowered:
        return DirectMediaError(msg, status_code=400)
    return DirectMediaError(msg, status_code=502)


def _download_and_probe_to_dir(
    normalized_url: str,
    temp_dir: Path,
    *,
    temp_ext: str,
    allowed_mimes: frozenset[str],
    timeout_seconds: float,
    ffprobe_timeout_seconds: int,
    max_file_size_mb: int,
    max_duration_seconds: int,
    max_url_length: int,
    resolver: Callable[..., list],
    transport: httpx.BaseTransport | None,
) -> tuple[Path, MediaMetadata]:
    """Download an authorized direct URL into temp_dir and probe streams/limits."""
    source_path = temp_dir / f"source{temp_ext}"
    try:
        safe_download_to_file(
            normalized_url,
            source_path,
            timeout_seconds=timeout_seconds,
            max_bytes=max_file_size_mb * 1024 * 1024,
            max_url_length=max_url_length,
            allowed_content_types=allowed_mimes,
            headers={"Accept": "video/*, audio/*, application/octet-stream;q=0.5"},
            resolver=resolver,
            transport=transport,
        )
    except SafeHTTPClientError as exc:
        raise _map_http_error(exc) from exc

    try:
        meta = probe_media(
            source_path,
            timeout_seconds=ffprobe_timeout_seconds,
            max_file_size_mb=max_file_size_mb,
        )
    except MediaProcessingError as exc:
        raise DirectMediaError(str(exc), status_code=400) from exc

    if not meta.has_video and not meta.has_audio:
        raise DirectMediaError("Downloaded file does not contain a valid video or audio stream.", 400)
    if meta.duration_seconds is not None and meta.duration_seconds > max_duration_seconds:
        raise DirectMediaError(
            f"Media exceeds maximum allowed duration ({max_duration_seconds}s).",
            status_code=400,
        )

    return source_path, meta


def inspect_direct_media_url(
    url: str,
    *,
    authorized: bool,
    timeout_seconds: float = 30.0,
    ffprobe_timeout_seconds: int = 15,
    max_file_size_mb: int = 100,
    max_duration_seconds: int = 1800,
    max_url_length: int = 2048,
    resolver: Callable[..., list] = socket.getaddrinfo,
    transport: httpx.BaseTransport | None = None,
) -> DirectMediaInspectResult:
    """Safely download, probe, and compute valid output options for an authorized direct URL."""
    normalized_url, stem, temp_ext, allowed_mimes = _prepare_direct_url(
        url,
        authorized=authorized,
        max_url_length=max_url_length,
    )

    with tempfile.TemporaryDirectory(prefix="sam_direct_") as tmp_dir:
        _, meta = _download_and_probe_to_dir(
            normalized_url,
            Path(tmp_dir),
            temp_ext=temp_ext,
            allowed_mimes=allowed_mimes,
            timeout_seconds=timeout_seconds,
            ffprobe_timeout_seconds=ffprobe_timeout_seconds,
            max_file_size_mb=max_file_size_mb,
            max_duration_seconds=max_duration_seconds,
            max_url_length=max_url_length,
            resolver=resolver,
            transport=transport,
        )

    return DirectMediaInspectResult(
        normalized_url=normalized_url,
        filename_hint=stem,
        metadata=meta,
        available_mp4_qualities=get_available_mp4_qualities(meta),
        available_mp3_bitrates=tuple(sorted(ALLOWED_MP3_BITRATES)) if meta.has_audio else (),
        thumbnail_supported=meta.has_video,
    )


def prepare_direct_media_download(
    url: str,
    *,
    authorized: bool,
    output_format: Literal["mp4", "mp3", "thumbnail"],
    quality: str = "720p",
    bitrate: str = "192k",
    timestamp_seconds: float = 1.0,
    timeout_seconds: float = 30.0,
    ffmpeg_timeout_seconds: int = 60,
    ffprobe_timeout_seconds: int = 15,
    max_file_size_mb: int = 100,
    max_duration_seconds: int = 1800,
    max_url_length: int = 2048,
    resolver: Callable[..., list] = socket.getaddrinfo,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Path, Path, str, str]:
    """Download and convert an authorized direct media URL into temp_dir for streaming response."""
    normalized_url, stem, temp_ext, allowed_mimes = _prepare_direct_url(
        url,
        authorized=authorized,
        max_url_length=max_url_length,
    )

    temp_dir = Path(tempfile.mkdtemp(prefix="sam_direct_dl_"))
    try:
        source_path, _ = _download_and_probe_to_dir(
            normalized_url,
            temp_dir,
            temp_ext=temp_ext,
            allowed_mimes=allowed_mimes,
            timeout_seconds=timeout_seconds,
            ffprobe_timeout_seconds=ffprobe_timeout_seconds,
            max_file_size_mb=max_file_size_mb,
            max_duration_seconds=max_duration_seconds,
            max_url_length=max_url_length,
            resolver=resolver,
            transport=transport,
        )

        try:
            if output_format == "mp4":
                output_path = temp_dir / "output.mp4"
                convert_to_mp4(
                    source_path,
                    output_path,
                    quality=quality,
                    timeout_seconds=ffmpeg_timeout_seconds,
                    max_duration_seconds=max_duration_seconds,
                    max_file_size_mb=max_file_size_mb,
                )
                return temp_dir, output_path, f"{stem}-{quality}.mp4", "video/mp4"

            if output_format == "mp3":
                output_path = temp_dir / "output.mp3"
                extract_audio_mp3(
                    source_path,
                    output_path,
                    bitrate=bitrate,
                    timeout_seconds=ffmpeg_timeout_seconds,
                    max_duration_seconds=max_duration_seconds,
                    max_file_size_mb=max_file_size_mb,
                )
                return temp_dir, output_path, f"{stem}.mp3", "audio/mpeg"

            output_path = temp_dir / "thumbnail.jpg"
            extract_thumbnail(
                source_path,
                output_path,
                timestamp_seconds=timestamp_seconds,
                timeout_seconds=ffmpeg_timeout_seconds,
                max_file_size_mb=max_file_size_mb,
            )
            return temp_dir, output_path, f"{stem}-thumbnail.jpg", "image/jpeg"
        except MediaProcessingError as exc:
            raise DirectMediaError(str(exc), status_code=400) from exc
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise