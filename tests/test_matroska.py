import tempfile
import unittest
from pathlib import Path

from app.container.matroska import read_dcvc_mkv, write_dcvc_mkv


def adaptive_uint(value: int) -> bytes:
    if value < (1 << 7):
        return bytes([value])
    if value < (1 << 14):
        return bytes([((value >> 8) & 0x3F) | 0x80, value & 0xFF])
    return bytes([
        ((value >> 24) & 0x3F) | 0xC0,
        (value >> 16) & 0xFF,
        (value >> 8) & 0xFF,
        value & 0xFF,
    ])


def sample_rt_stream() -> bytes:
    # SPS: NAL header, height, width, entropy-coder flag and adaptive-I flag.
    sps = b"\x00" + adaptive_uint(4) + adaptive_uint(4) + b"\x04"
    # RT I/P NAL: NAL header, QP, stream length, entropy-coded bytes.
    i_payload = b"first-frame"
    i_frame = b"\x10" + bytes([12]) + adaptive_uint(len(i_payload)) + i_payload
    p_payload = b"next-frame"
    p_frame = b"\x20" + bytes([18]) + adaptive_uint(len(p_payload)) + p_payload
    return sps + i_frame + p_frame


class MatroskaRoundTripTests(unittest.TestCase):
    def test_rt_stream_round_trips_as_frame_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bitstream = root / "sample.bin"
            output = root / "sample.mkv"
            source_bytes = sample_rt_stream()
            bitstream.write_bytes(source_bytes)

            write_dcvc_mkv(
                bitstream,
                output,
                width=4,
                height=4,
                coded_width=4,
                coded_height=4,
                fps_num=25,
                fps_den=1,
                qp=12,
                frame_count=2,
            )
            result = read_dcvc_mkv(output)

            self.assertEqual(result.metadata["format"], "DCVC-RT")
            self.assertEqual(result.metadata["width"], 4)
            self.assertEqual(result.metadata["qp"], 12)
            self.assertEqual(len(result.packets), 2)
            self.assertTrue(result.packets[0].keyframe)
            self.assertFalse(result.packets[1].keyframe)
            self.assertEqual(result.packets[0].pts_ms, 0)
            self.assertEqual(result.packets[1].pts_ms, 40)
            self.assertEqual(
                result.packets[0].payload + result.packets[1].payload,
                source_bytes,
            )

    def test_wrong_frame_count_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bitstream = root / "sample.bin"
            bitstream.write_bytes(sample_rt_stream())
            with self.assertRaisesRegex(ValueError, "packet count mismatch"):
                write_dcvc_mkv(
                    bitstream,
                    root / "bad.mkv",
                    width=4,
                    height=4,
                    coded_width=4,
                    coded_height=4,
                    fps_num=25,
                    fps_den=1,
                    qp=12,
                    frame_count=3,
                )


if __name__ == "__main__":
    unittest.main()
