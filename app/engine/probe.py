from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


class MediaToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps_num: int
    fps_den: int
    frame_count: int
    codec_name: str = "unknown"

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den


def find_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise MediaToolError(
            f"{name} was not found. Install FFmpeg and add its bin folder to PATH."
        )
    return path


def _run_json(command: list[str]) -> dict:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode:
        raise MediaToolError(completed.stderr.strip() or "FFprobe failed.")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise MediaToolError("FFprobe returned invalid JSON.") from exc


def probe_video(path: str | Path) -> VideoInfo:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise MediaToolError(f"Input file does not exist: {path}")

    ffprobe = find_tool("ffprobe")
    data = _run_json([
        ffprobe,
        "-v", "error",
        "-count_frames",
        "-select_streams", "v:0",
        "-show_entries",
        "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,nb_read_frames,codec_name",
        "-of", "json",
        str(path),
    ])
    streams = data.get("streams") or []
    if not streams:
        raise MediaToolError("The input file contains no video stream.")

    stream = streams[0]
    width, height = int(stream["width"]), int(stream["height"])
    rate_text = stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1"
    try:
        rate = Fraction(rate_text)
    except (ValueError, ZeroDivisionError):
        rate = Fraction(30, 1)
    if rate <= 0:
        rate = Fraction(30, 1)

    frames_text = stream.get("nb_read_frames") or stream.get("nb_frames")
    if not frames_text or frames_text == "N/A":
        raise MediaToolError(
            "FFprobe could not determine the frame count. This input is not yet supported."
        )
    frame_count = int(frames_text)
    if width <= 0 or height <= 0 or frame_count <= 0:
        raise MediaToolError("The video stream has invalid dimensions or frame count.")

    return VideoInfo(
        width=width,
        height=height,
        fps_num=rate.numerator,
        fps_den=rate.denominator,
        frame_count=frame_count,
        codec_name=stream.get("codec_name", "unknown"),
    )


def decode_to_yuv420(source: str | Path, target: str | Path, info: VideoInfo) -> tuple[int, int, int]:
    """Decode a video stream to the raw YUV420 format used by DCVC-RT."""
    ffmpeg = find_tool("ffmpeg")
    target = Path(target)
    coded_width = info.width + (info.width % 2)
    coded_height = info.height + (info.height % 2)
    vf = f"pad={coded_width}:{coded_height}:0:0"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(Path(source).resolve()),
        "-map", "0:v:0", "-an", "-sn", "-dn",
        "-vf", vf,
        "-pix_fmt", "yuv420p",
        "-fps_mode", "passthrough",
        "-f", "rawvideo",
        str(target),
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode:
        raise MediaToolError(completed.stderr.strip() or "FFmpeg could not decode the input.")

    frame_bytes = coded_width * coded_height * 3 // 2
    size = target.stat().st_size
    if frame_bytes <= 0 or size % frame_bytes:
        raise MediaToolError("FFmpeg produced an incomplete YUV420 frame.")
    frame_count = size // frame_bytes
    if frame_count != info.frame_count:
        # Count the frames actually produced: some containers report an estimated count.
        if frame_count <= 0:
            raise MediaToolError("No video frames were decoded.")
    return coded_width, coded_height, int(frame_count)
