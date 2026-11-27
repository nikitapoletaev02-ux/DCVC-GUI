from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
RT_ROOT = ROOT / "DCVC-family" / "DCVC-RT"
MODEL_DIR = ROOT / "models" / "dcvc-rt"


class DecoderError(RuntimeError):
    pass


class RTDecoder:
    """Loads the official DCVC-RT models and decodes Matroska frame packets."""

    def __init__(self, metadata: dict):
        try:
            import torch
        except ImportError as exc:
            raise DecoderError("PyTorch is not installed in the active environment.") from exc

        if not torch.cuda.is_available():
            raise DecoderError("DCVC-RT playback requires a CUDA-capable NVIDIA GPU.")

        image_model = MODEL_DIR / "cvpr2025_image.pth.tar"
        video_model = MODEL_DIR / "cvpr2025_video.pth.tar"
        for checkpoint in (image_model, video_model):
            if not checkpoint.is_file():
                raise DecoderError(
                    f"Missing model checkpoint: {checkpoint.name}. "
                    "See models/dcvc-rt/README.md."
                )
        if not (RT_ROOT / "src" / "models" / "video_model.py").is_file():
            raise DecoderError(f"DCVC-RT source directory not found: {RT_ROOT}")

        rt_path = str(RT_ROOT)
        if rt_path in sys.path:
            sys.path.remove(rt_path)
        sys.path.insert(0, rt_path)

        try:
            from src.models.image_model import DMCI
            from src.models.video_model import DMC
            from src.utils.common import get_state_dict
            from src.utils.stream_helper import (
                SPSHelper,
                NalType,
                read_header,
                read_ip_remaining,
                read_sps_remaining,
            )
            from src.utils.transforms import ycbcr2rgb
        except Exception as exc:
            raise DecoderError(
                "Could not import the DCVC-RT runtime. Check the Windows build instructions."
            ) from exc

        self.torch = torch
        self.NalType = NalType
        self.SPSHelper = SPSHelper
        self.read_header = read_header
        self.read_ip_remaining = read_ip_remaining
        self.read_sps_remaining = read_sps_remaining
        self.ycbcr2rgb = ycbcr2rgb
        self.metadata = metadata
        self.sps_helper = SPSHelper()

        try:
            torch.set_num_threads(1)
            self.device = torch.device("cuda:0")
            self.i_net = DMCI()
            self.i_net.load_state_dict(get_state_dict(str(image_model)))
            self.i_net.to(self.device).eval()
            self.i_net.update(0.12)
            self.i_net.half()

            self.p_net = DMC()
            self.p_net.load_state_dict(get_state_dict(str(video_model)))
            self.p_net.to(self.device).eval()
            self.p_net.update(0.12)
            self.p_net.half()
            self.p_net.set_curr_poc(0)
        except Exception as exc:
            raise DecoderError(
                "Failed to load DCVC-RT weights or initialize CUDA. "
                "Verify the checkpoints and compiled entropy-coder extension."
            ) from exc

    @staticmethod
    def _load_frame_bytes(packet_payload: bytes) -> io.BytesIO:
        return io.BytesIO(packet_payload)

    def decode(self, packet_payload: bytes) -> np.ndarray:
        torch = self.torch
        stream = self._load_frame_bytes(packet_payload)
        try:
            header = self.read_header(stream)
            while header["nal_type"] == self.NalType.NAL_SPS:
                sps = self.read_sps_remaining(stream, header["sps_id"])
                self.sps_helper.add_sps_by_id(sps)
                header = self.read_header(stream)

            sps = self.sps_helper.get_sps_by_id(header["sps_id"])
            if sps is None:
                raise DecoderError("The frame references an unknown DCVC-RT sequence header.")

            qp, bit_stream = self.read_ip_remaining(stream)
            with torch.inference_mode():
                if header["nal_type"] == self.NalType.NAL_I:
                    decoded = self.i_net.decompress(bit_stream, sps, qp)
                    self.p_net.clear_dpb()
                    self.p_net.add_ref_frame(None, decoded["x_hat"])
                elif header["nal_type"] == self.NalType.NAL_P:
                    if sps.get("use_ada_i", 0):
                        self.p_net.reset_ref_feature()
                    decoded = self.p_net.decompress(bit_stream, sps, qp)
                else:
                    raise DecoderError("Unsupported DCVC-RT frame type.")

                frame = decoded["x_hat"]
                height = int(self.metadata["height"])
                width = int(self.metadata["width"])
                frame = frame[:, :, :height, :width]
                rgb = self.ycbcr2rgb(frame).clamp_(0.0, 1.0)
                rgb = (rgb[0].permute(1, 2, 0) * 255.0).round().byte().cpu().numpy()
                return np.ascontiguousarray(rgb)
        except DecoderError:
            raise
        except Exception as exc:
            raise DecoderError(f"DCVC-RT frame decoding failed: {exc}") from exc
        finally:
            stream.close()
