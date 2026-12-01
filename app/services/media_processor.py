from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess

ALLOWED_MP3_BITRATES = frozenset({"128k", "192k", "256k", "320k"})
ALLOWED_THUMBNAIL_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})


class MediaProcessingError(RuntimeError):
    """Raised when media inspection or FFmpeg processing fails or violates limits."""


@dataclass(frozen=True)
class MediaMetadata:
    """Parsed stream and container metadata returned by ffprobe."""

    format_name: str | None
    duration_seconds: float | None
    size_bytes: int
    has_video: bool
    has_audio: bool
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None

    @property
    def quality_label(self) -> str | None:
        """Return a human-readable resolution label (e.g., 1080p) when height is known."""
        if self.height is not None and self.height > 0:
            return f"{self.height}p"
        return None


def check_ffmpeg_available() -> dict[str, bool]:
    """Verify whether ffmpeg and ffprobe executables are reachable on PATH."""
    return {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
    }


def _validate_input_file(input_path: Path, max_file_size_mb: int) -> tuple[Path, int]:
    """Resolve and validate a local input file against existence and size limits."""
    resolved = Path(input_path).resolve()
    if not resolved.exists() or not resolved.is_file():
        raise MediaProcessingError("Input media file does not exist.")
    if resolved.name.startswith("-"):
        raise MediaProcessingError("Invalid input filename.")

    size_bytes = resolved.stat().st_size
    if size_bytes <= 0:
        raise MediaProcessingError("Input media file is empty.")

    max_bytes = max(0, max_file_size_mb) * 1024 * 1024
    if size_bytes > max_bytes:
        raise MediaProcessingError(
            f"Input media file exceeds maximum allowed size ({max_file_size_mb} MB)."
        )

    return resolved, size_bytes


def _prepare_output_path(
    output_path: Path,
    resolved_input: Path,
    allowed_extensions: frozenset[str],
) -> Path:
    """Validate an output path's extension, filename, and create its parent folder."""
    resolved_output = Path(output_path).resolve()
    if resolved_output.suffix.lower() not in allowed_extensions:
        raise MediaProcessingError(
            f"Unsupported output format. Allowed: {sorted(allowed_extensions)}."
        )
    if resolved_output == resolved_input:
        raise MediaProcessingError("Output path must differ from input path.")
    if resolved_output.name.startswith("-"):
        raise MediaProcessingError("Invalid output filename.")
    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    return resolved_output


def _run_subprocess(cmd: list[str], timeout_seconds: int) -> subprocess.CompletedProcess[str]:
    """Execute a media binary directly with shell=False and a strict timeout."""
    try:
        return subprocess.run(
            cmd,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=True,
        )
    except FileNotFoundError as exc:
        raise MediaProcessingError(f"Required executable '{cmd[0]}' was not found on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaProcessingError(f"Media command timed out after {timeout_seconds}s.") from exc
    except subprocess.CalledProcessError as exc:
        err_msg = (exc.stderr or "").strip() or "FFmpeg exited with a non-zero status."
        raise MediaProcessingError(f"Media processing failed: {err_msg}") from exc


def _run_ffmpeg_to_output(
    cmd: list[str],
    resolved_output: Path,
    timeout_seconds: int,
    empty_error: str,
) -> Path:
    """Run an FFmpeg command and clean up partial files if execution fails."""
    try:
        _run_subprocess(cmd, timeout_seconds=timeout_seconds)
    except Exception:
        resolved_output.unlink(missing_ok=True)
        raise

    if not resolved_output.exists() or resolved_output.stat().st_size <= 0:
        resolved_output.unlink(missing_ok=True)
        raise MediaProcessingError(empty_error)

    return resolved_output


def _parse_float(value: object) -> float | None:
    """Safely parse numeric strings like duration without crashing on 'N/A'."""
    if value is None:
        return None
    try:
        parsed = float(str(value))
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def probe_media(
    input_path: Path,
    *,
    timeout_seconds: int = 15,
    max_file_size_mb: int = 100,
) -> MediaMetadata:
    """Inspect a local media file safely using ffprobe JSON output."""
    resolved, size_bytes = _validate_input_file(input_path, max_file_size_mb=max_file_size_mb)

    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(resolved),
    ]
    proc = _run_subprocess(cmd, timeout_seconds=timeout_seconds)

    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaProcessingError("ffprobe returned invalid JSON metadata.") from exc

    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    return MediaMetadata(
        format_name=fmt.get("format_name"),
        duration_seconds=_parse_float(fmt.get("duration")),
        size_bytes=size_bytes,
        has_video=video_stream is not None,
        has_audio=audio_stream is not None,
        video_codec=video_stream.get("codec_name") if video_stream else None,
        audio_codec=audio_stream.get("codec_name") if audio_stream else None,
        width=video_stream.get("width") if video_stream else None,
        height=video_stream.get("height") if video_stream else None,
    )


def extract_audio_mp3(
    input_path: Path,
    output_path: Path,
    *,
    bitrate: str = "192k",
    timeout_seconds: int = 60,
    max_duration_seconds: int = 1800,
    max_file_size_mb: int = 100,
) -> Path:
    """Extract the audio track of a local media file into MP3 using FFmpeg."""
    if bitrate not in ALLOWED_MP3_BITRATES:
        raise MediaProcessingError(
            f"Unsupported MP3 bitrate '{bitrate}'. Allowed: {sorted(ALLOWED_MP3_BITRATES)}."
        )

    resolved_input, _ = _validate_input_file(input_path, max_file_size_mb=max_file_size_mb)
    resolved_output = _prepare_output_path(output_path, resolved_input, frozenset({".mp3"}))

    meta = probe_media(resolved_input, max_file_size_mb=max_file_size_mb)
    if not meta.has_audio:
        raise MediaProcessingError("Input file does not contain an audio stream.")
    if meta.duration_seconds is not None and meta.duration_seconds > max_duration_seconds:
        raise MediaProcessingError(
            f"Media exceeds maximum allowed duration ({max_duration_seconds}s)."
        )

    cmd = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(resolved_input),
        "-vn",
        "-c:a",
        "libmp3lame",
        "-b:a",
        bitrate,
        str(resolved_output),
    ]
    return _run_ffmpeg_to_output(
        cmd,
        resolved_output,
        timeout_seconds=timeout_seconds,
        empty_error="FFmpeg produced an empty MP3 output file.",
    )


def extract_thumbnail(
    input_path: Path,
    output_path: Path,
    *,
    timestamp_seconds: float = 1.0,
    timeout_seconds: int = 30,
    max_file_size_mb: int = 100,
) -> Path:
    """Capture a single thumbnail frame from a local video file."""
    if timestamp_seconds < 0:
        raise MediaProcessingError("Thumbnail timestamp cannot be negative.")

    resolved_input, _ = _validate_input_file(input_path, max_file_size_mb=max_file_size_mb)
    resolved_output = _prepare_output_path(output_path, resolved_input, ALLOWED_THUMBNAIL_EXTENSIONS)

    meta = probe_media(resolved_input, max_file_size_mb=max_file_size_mb)
    if not meta.has_video:
        raise MediaProcessingError("Input file does not contain a video stream.")

    safe_ts = timestamp_seconds
    if meta.duration_seconds is not None and meta.duration_seconds > 0 and safe_ts >= meta.duration_seconds:
        safe_ts = max(0.0, meta.duration_seconds / 2)

    cmd = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{safe_ts:.3f}",
        "-i",
        str(resolved_input),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(resolved_output),
    ]
    return _run_ffmpeg_to_output(
        cmd,
        resolved_output,
        timeout_seconds=timeout_seconds,
        empty_error="FFmpeg produced an empty thumbnail image.",
    )