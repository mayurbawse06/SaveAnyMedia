from pathlib import Path
import subprocess

import pytest

from app.services.media_processor import (
    MediaProcessingError,
    check_ffmpeg_available,
    convert_to_mp4,
    extract_audio_mp3,
    extract_thumbnail,
    probe_media,
)


@pytest.fixture
def sample_video(tmp_path: Path) -> Path:
    """Generate a tiny 2-second synthetic MP4 (video + audio) using FFmpeg."""
    output = tmp_path / "sample.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=2:size=320x240:rate=15",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(output),
    ]
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return output


@pytest.fixture
def silent_video(tmp_path: Path) -> Path:
    """Generate a 1-second synthetic MP4 with video only (no audio)."""
    output = tmp_path / "silent.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=1:size=320x240:rate=15",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output),
    ]
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return output


def test_ffmpeg_and_ffprobe_binaries_are_available():
    assert check_ffmpeg_available() == {"ffmpeg": True, "ffprobe": True}


def test_probe_media_reads_metadata(sample_video: Path):
    meta = probe_media(sample_video)
    assert meta.has_video is True
    assert meta.has_audio is True
    assert meta.width == 320
    assert meta.height == 240
    assert meta.quality_label == "240p"
    assert meta.duration_seconds is not None
    assert 1.5 <= meta.duration_seconds <= 2.5
    assert meta.size_bytes > 0


def test_extract_audio_mp3_creates_valid_mp3(sample_video: Path, tmp_path: Path):
    mp3_path = tmp_path / "audio.mp3"
    result = extract_audio_mp3(sample_video, mp3_path, bitrate="192k")

    assert result == mp3_path.resolve()
    assert result.exists()
    assert result.stat().st_size > 0

    audio_meta = probe_media(result)
    assert audio_meta.has_audio is True
    assert audio_meta.has_video is False
    assert audio_meta.audio_codec == "mp3"


def test_extract_thumbnail_creates_valid_image(sample_video: Path, tmp_path: Path):
    thumb_path = tmp_path / "thumb.jpg"
    result = extract_thumbnail(sample_video, thumb_path, timestamp_seconds=0.5)

    assert result == thumb_path.resolve()
    assert result.exists()
    assert result.stat().st_size > 0


def test_extract_thumbnail_clamps_timestamp_past_duration(sample_video: Path, tmp_path: Path):
    thumb_path = tmp_path / "thumb_clamped.jpg"
    result = extract_thumbnail(sample_video, thumb_path, timestamp_seconds=99.0)
    assert result.exists()
    assert result.stat().st_size > 0


def test_extract_audio_mp3_rejects_silent_video(silent_video: Path, tmp_path: Path):
    with pytest.raises(MediaProcessingError, match="audio stream"):
        extract_audio_mp3(silent_video, tmp_path / "out.mp3")


def test_extract_audio_mp3_rejects_excessive_duration(sample_video: Path, tmp_path: Path):
    with pytest.raises(MediaProcessingError, match="maximum allowed duration"):
        extract_audio_mp3(sample_video, tmp_path / "out.mp3", max_duration_seconds=1)


def test_extract_audio_mp3_rejects_invalid_bitrate(sample_video: Path, tmp_path: Path):
    with pytest.raises(MediaProcessingError, match="Unsupported MP3 bitrate"):
        extract_audio_mp3(sample_video, tmp_path / "out.mp3", bitrate="999k")


def test_probe_media_rejects_missing_file(tmp_path: Path):
    with pytest.raises(MediaProcessingError, match="does not exist"):
        probe_media(tmp_path / "missing.mp4")


def test_probe_media_rejects_oversized_file(sample_video: Path):
    with pytest.raises(MediaProcessingError, match="maximum allowed size"):
        probe_media(sample_video, max_file_size_mb=0)
        
def test_convert_to_mp4_scales_down_and_avoids_upscaling(sample_video: Path, tmp_path: Path):
    # Generating a 1280x720 source video to verify downscaling to 480p
    hd_video = tmp_path / "hd.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=1:size=1280x720:rate=15",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(hd_video),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )

    out_480 = convert_to_mp4(hd_video, tmp_path / "out_480.mp4", quality="480p")
    meta_480 = probe_media(out_480)
    assert meta_480.height == 480
    assert meta_480.width == 852
    assert meta_480.video_codec == "h264"
    assert meta_480.has_audio is True

    # 240p sample_video requested at 720p must stay 320x240 (never upscale)
    out_no_upscale = convert_to_mp4(sample_video, tmp_path / "out_240.mp4", quality="720p")
    meta_240 = probe_media(out_no_upscale)
    assert meta_240.width == 320
    assert meta_240.height == 240


def test_convert_to_mp4_handles_silent_video(silent_video: Path, tmp_path: Path):
    out = convert_to_mp4(silent_video, tmp_path / "silent_out.mp4", quality="original")
    meta = probe_media(out)
    assert meta.has_video is True
    assert meta.has_audio is False


def test_convert_to_mp4_rejects_audio_only_file(sample_video: Path, tmp_path: Path):
    mp3 = extract_audio_mp3(sample_video, tmp_path / "audio.mp3")
    with pytest.raises(MediaProcessingError, match="video stream"):
        convert_to_mp4(mp3, tmp_path / "invalid.mp4")


def test_convert_to_mp4_rejects_invalid_quality(sample_video: Path, tmp_path: Path):
    with pytest.raises(MediaProcessingError, match="Unsupported MP4 quality"):
        convert_to_mp4(sample_video, tmp_path / "bad.mp4", quality="8k")