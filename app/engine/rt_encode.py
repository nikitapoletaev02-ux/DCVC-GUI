from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from app.container.matroska import write_dcvc_mkv
from app.engine.probe import decode_to_yuv420, find_tool, probe_video


ROOT = Path(__file__).resolve().parents[2]
RT_ROOT = ROOT / "DCVC-family" / "DCVC-RT"
MODEL_DIR = ROOT / "models" / "dcvc-rt"


class EncoderError(RuntimeError):
    pass


def _model_paths() -> tuple[Path, Path]:
    image_model = MODEL_DIR / "cvpr2025_image.pth.tar"
    video_model = MODEL_DIR / "cvpr2025_video.pth.tar"
    missing = [p.name for p in (image_model, video_model) if not p.is_file()]
    if missing:
        raise EncoderError(
            "DCVC-RT model weights are missing: " + ", ".join(missing)
            + ". See models/dcvc-rt/README.md."
        )
    return image_model, video_model


def _require_cuda() -> str:
    try:
        import torch
    except ImportError as exc:
        raise EncoderError("PyTorch is not installed. Run scripts/setup_windows.ps1.") from exc
    if not torch.cuda.is_available():
        raise EncoderError(
            "DCVC-RT encoding requires an NVIDIA CUDA GPU. "
            "No CUDA device is available in this Python environment."
        )
    try:
        return torch.cuda.get_device_name(0)
    except Exception as exc:
        raise EncoderError(f"CUDA is present but the GPU could not be initialized: {exc}") from exc


def encode_video(
    source: str | Path,
    qp: int,
    output_path: str | Path,
    progress: Callable[[int, str], None] | None = None,
) -> Path:
    source = Path(source).expanduser().resolve()
    output_path = Path(output_path).expanduser().resolve()
    if not 0 <= qp <= 63:
        raise EncoderError("QP must be between 0 and 63.")
    if not source.is_file():
        raise EncoderError(f"Input file not found: {source}")
    if not (RT_ROOT / "test_video.py").is_file():
        raise EncoderError(f"DCVC-RT source not found: {RT_ROOT}")

    gpu_name = _require_cuda()
    find_tool("ffmpeg")
    image_model, video_model = _model_paths()

    info = probe_video(source)
    if progress:
        progress(
            1,
            f"Input: {info.width}x{info.height}, {info.fps:.3f} FPS, "
            f"{info.frame_count} frames — {gpu_name}",
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        raise EncoderError(f"Output already exists: {output_path}")

    with tempfile.TemporaryDirectory(prefix="dcvc_rt_") as work:
        work_dir = Path(work)
        raw_yuv = work_dir / "input.yuv"
        coded_width, coded_height, frame_count = decode_to_yuv420(source, raw_yuv, info)

        config = {
            "root_path": str(work_dir).replace("\\", "/"),
            "test_classes": {
                "single": {
                    "test": 1,
                    "base_path": ".",
                    "src_type": "yuv420",
                    "sequences": {
                        raw_yuv.name: {
                            "width": coded_width,
                            "height": coded_height,
                            "frames": frame_count,
                            "intra_period": -1,
                        }
                    },
                }
            },
        }
        config_path = work_dir / "single_video.json"
        config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
        stream_dir = work_dir / "stream"
        output_json = work_dir / "result.json"

        command = [
            sys.executable, "-u", "test_video.py",
            "--model_path_i", str(image_model),
            "--model_path_p", str(video_model),
            "--rate_num", "1",
            "--qp_i", str(qp),
            "--qp_p", str(qp),
            "--force_intra", "false",
            "--force_intra_period", "-1",
            "--reset_interval", "64",
            "--test_config", str(config_path),
            "--worker", "1",
            "--cuda", "true",
            "--write_stream", "true",
            "--check_existing", "false",
            "--stream_path", str(stream_dir),
            "--save_decoded_frame", "false",
            "--output_path", str(output_json),
            "--verbose", "2",
            "--force_zero_thres", "0.12",
        ]
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        process = subprocess.Popen(
            command,
            cwd=RT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        last_lines: list[str] = []
        encoded_frames = 0
        assert process.stdout is not None
        for line in process.stdout:
            line = line.rstrip()
            if line:
                last_lines.append(line)
                last_lines = last_lines[-30:]
            if "frame " in line and " encoded" in line:
                encoded_frames += 1
                percent = min(95, 5 + int(90 * encoded_frames / max(frame_count, 1)))
                if progress:
                    progress(percent, line)
            elif progress and line:
                progress(5, line[:240])

        return_code = process.wait()
        if return_code:
            details = "\n".join(last_lines)
            raise EncoderError(
                "DCVC-RT failed. Check the CUDA/PyTorch extension build and model files.\n"
                + details
            )

        bin_path = stream_dir / "single" / f"{raw_yuv.name}_q{qp}.bin"
        if not bin_path.is_file():
            raise EncoderError(f"DCVC-RT completed but did not create its bitstream: {bin_path}")

        if progress:
            progress(97, "Wrapping the DCVC-RT bitstream in Matroska...")
        write_dcvc_mkv(
            bin_path,
            output_path,
            width=info.width,
            height=info.height,
            coded_width=coded_width,
            coded_height=coded_height,
            fps_num=info.fps_num,
            fps_den=info.fps_den,
            qp=qp,
            frame_count=frame_count,
        )
        if progress:
            progress(100, f"Created {output_path.name}")
    return output_path
