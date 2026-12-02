
from pathlib import Path
import shutil
import socket
from typing import Callable, Literal, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
import httpx
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_rate_limit
from app.core.security import URLSecurityError
from app.services.direct_media_service import (
    DirectMediaError,
    inspect_direct_media_url,
    prepare_direct_media_download,
)
from app.services.download_service import (
    DownloadServiceError,
    fetch_verified_thumbnail_bytes,
    save_upload_to_temp_dir,
)
from app.services.media_processor import (
    MediaProcessingError,
    convert_to_mp4,
    extract_audio_mp3,
    extract_thumbnail,
)
from app.services.metadata_service import PublicMediaMetadata, fetch_public_metadata
from app.services.url_service import (
    InvalidMediaURLError,
    Platform,
    inspect_media_url,
)

router = APIRouter(prefix="/media", tags=["Media"])


OUTPUT_NAME_BY_MEDIA_TYPE = {
    "video": "video",
    "audio": "audio_mp3",
    "image": "image",
    "thumbnail": "thumbnail",
}


def get_dns_resolver() -> Callable[..., list]:
    """Return the DNS resolver used for SSRF checks (overridable in tests)."""
    return socket.getaddrinfo


def get_http_transport() -> httpx.BaseTransport | None:
    """Return an optional HTTP transport override (used by tests to mock upstream APIs)."""
    return None


def _get_available_outputs(request: Request, platform: Platform) -> list[str]:
    """Return only media outputs currently marked available by the platform adapter."""
    registry = request.app.state.platform_registry
    adapter = registry.get(platform)
    info = adapter.get_platform_info()

    return [
        OUTPUT_NAME_BY_MEDIA_TYPE[capability.media_type.value]
        for capability in info.capabilities
        if capability.available
        and capability.media_type.value in OUTPUT_NAME_BY_MEDIA_TYPE
    ]


class MediaInspectRequest(BaseModel):
    """Input payload containing a user-submitted media URL."""

    url: str = Field(..., min_length=1, max_length=4096)


class MediaInspectResponse(BaseModel):
    """Validated media URL classification before extraction."""

    platform: Platform
    normalized_url: str
    hostname: str
    authorized_only: bool = True
    supported_outputs: list[str]
    message: str


class MediaMetadataResponse(BaseModel):
    """Sanitized public preview metadata for a validated media URL."""

    platform: Platform
    normalized_url: str
    metadata_available: bool
    source: str
    title: str | None = None
    author_name: str | None = None
    author_url: str | None = None
    thumbnail_url: str | None = None
    thumbnail_width: int | None = None
    thumbnail_height: int | None = None
    authorized_only: bool = True
    supported_outputs: list[str]
    note: str | None = None


class DirectMediaInspectRequest(BaseModel):
    """Input payload for probing an authorized direct public media URL."""

    url: str = Field(..., min_length=1, max_length=4096)
    authorized: bool = False


class DirectMediaDownloadRequest(BaseModel):
    """Input payload for converting and downloading an authorized direct media URL."""

    url: str = Field(..., min_length=1, max_length=4096)
    authorized: bool = False
    output_format: Literal["mp4", "mp3", "thumbnail"] = "mp4"
    quality: Literal["original", "1080p", "720p", "480p", "360p"] = "720p"
    bitrate: Literal["128k", "192k", "256k", "320k"] = "192k"
    timestamp_seconds: float = Field(default=1.0, ge=0.0, le=7200.0)


class DirectMediaInspectResponse(BaseModel):
    """Probed media stream details and valid conversion/download options."""

    normalized_url: str
    filename_hint: str
    format_name: str | None = None
    duration_seconds: float | None = None
    size_bytes: int
    has_video: bool
    has_audio: bool
    width: int | None = None
    height: int | None = None
    quality_label: str | None = None
    available_mp4_qualities: list[str]
    available_mp3_bitrates: list[str]
    thumbnail_supported: bool
    authorized_only: bool = True


def _raise_bad_request(exc: Exception, status_code: int = status.HTTP_400_BAD_REQUEST) -> NoReturn:
    """Convert validation/security domain exceptions into HTTP error responses."""
    raise HTTPException(
        status_code=status_code,
        detail=str(exc),
    ) from exc


async def _run_temp_conversion(
    upload: UploadFile,
    *,
    settings: Settings,
    output_filename: str,
    media_type: str,
    download_suffix: str,
    processor: Callable[[Path, Path], Path],
) -> FileResponse:
    """Save upload to a temp directory, execute FFmpeg conversion, and clean up after response."""
    try:
        temp_dir, input_path, safe_stem = await save_upload_to_temp_dir(
            upload,
            max_file_size_mb=settings.MAX_MEDIA_FILE_SIZE_MB,
        )
    except DownloadServiceError as exc:
        _raise_bad_request(exc, status_code=exc.status_code)

    output_path = temp_dir / output_filename
    try:
        await run_in_threadpool(processor, input_path, output_path)
    except MediaProcessingError as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        _raise_bad_request(exc)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    return FileResponse(
        path=output_path,
        media_type=media_type,
        filename=f"{safe_stem}{download_suffix}",
        background=BackgroundTask(shutil.rmtree, temp_dir, True),
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/platforms")
def list_supported_platforms() -> dict[str, list[str]]:
    """Return the list of supported public media platforms."""
    return {"platforms": [platform.value for platform in Platform]}


@router.get("/platforms/capabilities")
def list_platform_capabilities(request: Request) -> dict:
    """Return registered platform metadata and permitted media capabilities."""
    registry = request.app.state.platform_registry

    platforms = []

    for platform in registry.list_registered():
        info = registry.get(platform).get_platform_info()

        platforms.append(
            {
                "platform": info.platform.value,
                "display_name": info.display_name,
                "metadata_supported": info.metadata_supported,
                "authentication_required": info.authentication_required,
                "capabilities": [
                    {
                        "media_type": capability.media_type.value,
                        "access_level": capability.access_level.value,
                        "available": capability.available,
                        "note": capability.note,
                    }
                    for capability in info.capabilities
                ],
                "note": info.note,
            }
        )

    return {"platforms": platforms}


@router.post(
    "/inspect",
    response_model=MediaInspectResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def inspect_url_endpoint(
    payload: MediaInspectRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
) -> MediaInspectResponse:
    """Validate URL security and return platform-specific available outputs."""
    try:
        inspected = inspect_media_url(
            payload.url,
            max_length=settings.MAX_URL_LENGTH,
            check_dns=True,
            resolver=resolver,
        )
    except (URLSecurityError, InvalidMediaURLError) as exc:
        _raise_bad_request(exc)

    supported_outputs = _get_available_outputs(request, inspected.platform)

    return MediaInspectResponse(
        platform=inspected.platform,
        normalized_url=inspected.normalized_url,
        hostname=inspected.hostname,
        authorized_only=True,
        supported_outputs=supported_outputs,
        message="URL passed security and platform checks. Only currently available platform outputs are listed.",
    )


@router.post(
    "/metadata",
    response_model=MediaMetadataResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def fetch_metadata_endpoint(
    payload: MediaInspectRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
    transport: httpx.BaseTransport | None = Depends(get_http_transport),
) -> MediaMetadataResponse:
    """Validate a URL and retrieve sanitized official preview metadata when exposed."""
    try:
        meta: PublicMediaMetadata = fetch_public_metadata(
            payload.url,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
            max_url_length=settings.MAX_URL_LENGTH,
            resolver=resolver,
            transport=transport,
        )
    except (URLSecurityError, InvalidMediaURLError) as exc:
        _raise_bad_request(exc)

    supported_outputs = _get_available_outputs(request, meta.platform)

    return MediaMetadataResponse(
        platform=meta.platform,
        normalized_url=meta.normalized_url,
        metadata_available=meta.metadata_available,
        source=meta.source,
        title=meta.title,
        author_name=meta.author_name,
        author_url=meta.author_url,
        thumbnail_url=meta.thumbnail_url,
        thumbnail_width=meta.thumbnail_width,
        thumbnail_height=meta.thumbnail_height,
        authorized_only=True,
        supported_outputs=supported_outputs,
        note=meta.note,
    )


@router.post(
    "/thumbnail-download",
    dependencies=[Depends(enforce_rate_limit)],
)
def download_thumbnail_endpoint(
    payload: MediaInspectRequest,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
    transport: httpx.BaseTransport | None = Depends(get_http_transport),
) -> Response:
    """Download a verified official oEmbed thumbnail safely as an image attachment."""
    try:
        image_bytes, media_type, filename = fetch_verified_thumbnail_bytes(
            payload.url,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
            max_url_length=settings.MAX_URL_LENGTH,
            resolver=resolver,
            transport=transport,
        )
    except (URLSecurityError, InvalidMediaURLError) as exc:
        _raise_bad_request(exc)
    except DownloadServiceError as exc:
        _raise_bad_request(exc, status_code=exc.status_code)

    return Response(
        content=image_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/convert/mp3",
    dependencies=[Depends(enforce_rate_limit)],
)
async def convert_to_mp3_endpoint(
    file: UploadFile = File(...),
    bitrate: Literal["128k", "192k", "256k", "320k"] = Form(default="192k"),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Extract an MP3 audio track from an authorized uploaded media file."""
    return await _run_temp_conversion(
        file,
        settings=settings,
        output_filename="output.mp3",
        media_type="audio/mpeg",
        download_suffix=".mp3",
        processor=lambda src, dst: extract_audio_mp3(
            src,
            dst,
            bitrate=bitrate,
            timeout_seconds=settings.FFMPEG_TIMEOUT_SECONDS,
            max_duration_seconds=settings.MAX_MEDIA_DURATION_SECONDS,
            max_file_size_mb=settings.MAX_MEDIA_FILE_SIZE_MB,
        ),
    )


@router.post("/convert/thumbnail", dependencies=[Depends(enforce_rate_limit)])
async def convert_to_thumbnail_endpoint(
    file: UploadFile = File(...),
    timestamp_seconds: float = Form(default=1.0, ge=0.0, le=7200.0),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Extract a JPEG thumbnail frame from an authorized uploaded video file."""
    return await _run_temp_conversion(
        file,
        settings=settings,
        output_filename="thumbnail.jpg",
        media_type="image/jpeg",
        download_suffix="-thumbnail.jpg",
        processor=lambda src, dst: extract_thumbnail(
            src,
            dst,
            timestamp_seconds=timestamp_seconds,
            timeout_seconds=settings.FFMPEG_TIMEOUT_SECONDS,
            max_file_size_mb=settings.MAX_MEDIA_FILE_SIZE_MB,
        ),
    )


@router.post(
    "/convert/mp4",
    dependencies=[Depends(enforce_rate_limit)],
)
async def convert_to_mp4_endpoint(
    file: UploadFile = File(...),
    quality: Literal["original", "1080p", "720p", "480p", "360p"] = Form(default="720p"),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Convert an authorized uploaded video into a web-ready MP4 at the chosen quality."""
    return await _run_temp_conversion(
        file,
        settings=settings,
        output_filename="output.mp4",
        media_type="video/mp4",
        download_suffix=f"-{quality}.mp4",
        processor=lambda src, dst: convert_to_mp4(
            src,
            dst,
            quality=quality,
            timeout_seconds=settings.FFMPEG_TIMEOUT_SECONDS,
            max_duration_seconds=settings.MAX_MEDIA_DURATION_SECONDS,
            max_file_size_mb=settings.MAX_MEDIA_FILE_SIZE_MB,
        ),
    )


@router.post(
    "/direct/inspect",
    response_model=DirectMediaInspectResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def inspect_direct_media_endpoint(
    payload: DirectMediaInspectRequest,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
    transport: httpx.BaseTransport | None = Depends(get_http_transport),
) -> DirectMediaInspectResponse:
    """Inspect an authorized direct media URL and return supported download qualities."""
    try:
        result = inspect_direct_media_url(
            payload.url,
            authorized=payload.authorized,
            timeout_seconds=max(float(settings.REQUEST_TIMEOUT_SECONDS), 30.0),
            ffprobe_timeout_seconds=settings.FFPROBE_TIMEOUT_SECONDS,
            max_file_size_mb=settings.MAX_MEDIA_FILE_SIZE_MB,
            max_duration_seconds=settings.MAX_MEDIA_DURATION_SECONDS,
            max_url_length=settings.MAX_URL_LENGTH,
            resolver=resolver,
            transport=transport,
        )
    except URLSecurityError as exc:
        _raise_bad_request(exc)
    except DirectMediaError as exc:
        _raise_bad_request(exc, status_code=exc.status_code)

    meta = result.metadata
    return DirectMediaInspectResponse(
        normalized_url=result.normalized_url,
        filename_hint=result.filename_hint,
        format_name=meta.format_name,
        duration_seconds=meta.duration_seconds,
        size_bytes=meta.size_bytes,
        has_video=meta.has_video,
        has_audio=meta.has_audio,
        width=meta.width,
        height=meta.height,
        quality_label=meta.quality_label,
        available_mp4_qualities=list(result.available_mp4_qualities),
        available_mp3_bitrates=list(result.available_mp3_bitrates),
        thumbnail_supported=result.thumbnail_supported,
        authorized_only=True,
    )


@router.post(
    "/direct/download",
    dependencies=[Depends(enforce_rate_limit)],
)
def download_direct_media_endpoint(
    payload: DirectMediaDownloadRequest,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
    transport: httpx.BaseTransport | None = Depends(get_http_transport),
) -> FileResponse:
    """Fetch, process with FFmpeg, and stream an authorized direct media file download."""
    try:
        temp_dir, output_path, download_name, media_type = prepare_direct_media_download(
            payload.url,
            authorized=payload.authorized,
            output_format=payload.output_format,
            quality=payload.quality,
            bitrate=payload.bitrate,
            timestamp_seconds=payload.timestamp_seconds,
            timeout_seconds=max(float(settings.REQUEST_TIMEOUT_SECONDS), 30.0),
            ffmpeg_timeout_seconds=settings.FFMPEG_TIMEOUT_SECONDS,
            ffprobe_timeout_seconds=settings.FFPROBE_TIMEOUT_SECONDS,
            max_file_size_mb=settings.MAX_MEDIA_FILE_SIZE_MB,
            max_duration_seconds=settings.MAX_MEDIA_DURATION_SECONDS,
            max_url_length=settings.MAX_URL_LENGTH,
            resolver=resolver,
            transport=transport,
        )
    except URLSecurityError as exc:
        _raise_bad_request(exc)
    except DirectMediaError as exc:
        _raise_bad_request(exc, status_code=exc.status_code)

    return FileResponse(
        path=output_path,
        media_type=media_type,
        filename=download_name,
        background=BackgroundTask(shutil.rmtree, temp_dir, True),
        headers={"X-Content-Type-Options": "nosniff"},
    )
