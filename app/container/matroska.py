from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


# Matroska / EBML element IDs used by the minimal, single-video-track muxer.
EBML = 0x1A45DFA3
SEGMENT = 0x18538067
INFO = 0x1549A966
TRACKS = 0x1654AE6B
TRACK_ENTRY = 0xAE
CLUSTER = 0x1F43B675
TIMECODE = 0xE7
SIMPLE_BLOCK = 0xA3
CODEC_PRIVATE = 0x63A2
CODEC_ID = 0x86
TRACK_NUMBER = 0xD7
TRACK_TYPE = 0x83
VIDEO = 0xE0
PIXEL_WIDTH = 0xB0
PIXEL_HEIGHT = 0xBA


@dataclass(frozen=True)
class EncodedPacket:
    payload: bytes
    keyframe: bool
    pts_ms: int


@dataclass(frozen=True)
class MatroskaVideo:
    metadata: dict
    packets: tuple[EncodedPacket, ...]


def _id_bytes(element_id: int) -> bytes:
    length = max(1, (element_id.bit_length() + 7) // 8)
    return element_id.to_bytes(length, "big")


def _size_vint(value: int) -> bytes:
    if value < 0:
        raise ValueError("EBML element sizes cannot be negative.")
    for length in range(1, 9):
        limit = (1 << (7 * length)) - 1
        if value < limit:
            encoded = value | (1 << (7 * length))
            return encoded.to_bytes(length, "big")
    raise ValueError("EBML element is too large.")


def _vint_value(value: int) -> bytes:
    if value < 0:
        raise ValueError("VINT value cannot be negative.")
    for length in range(1, 9):
        limit = (1 << (7 * length)) - 1
        if value < limit:
            return (value | (1 << (7 * length))).to_bytes(length, "big")
    raise ValueError("VINT value is too large.")


def _element(element_id: int, payload: bytes) -> bytes:
    return _id_bytes(element_id) + _size_vint(len(payload)) + payload


def _uint(element_id: int, value: int) -> bytes:
    length = max(1, (value.bit_length() + 7) // 8)
    return _element(element_id, value.to_bytes(length, "big"))


def _text(element_id: int, value: str) -> bytes:
    return _element(element_id, value.encode("utf-8"))


def _float64(element_id: int, value: float) -> bytes:
    return _element(element_id, struct.pack(">d", value))


def _read_vint(data: bytes, offset: int, *, keep_marker: bool = False) -> tuple[int, int]:
    if offset >= len(data):
        raise ValueError("Unexpected end of EBML data.")
    first = data[offset]
    mask = 0x80
    length = 1
    while length <= 8 and not (first & mask):
        mask >>= 1
        length += 1
    if length > 8 or offset + length > len(data):
        raise ValueError("Invalid EBML variable-length integer.")
    value = int.from_bytes(data[offset:offset + length], "big")
    if not keep_marker:
        value &= (1 << (7 * length)) - 1
    return value, length


def _read_element_id(data: bytes, offset: int) -> tuple[int, int]:
    return _read_vint(data, offset, keep_marker=True)


def _iter_elements(data: bytes, start: int = 0, end: int | None = None) -> Iterator[tuple[int, bytes]]:
    end = len(data) if end is None else min(end, len(data))
    offset = start
    while offset < end:
        element_id, id_len = _read_element_id(data, offset)
        size, size_len = _read_vint(data, offset + id_len)
        payload_start = offset + id_len + size_len
        payload_end = payload_start + size
        if payload_end > end:
            raise ValueError("Matroska element extends beyond its parent.")
        yield element_id, data[payload_start:payload_end]
        offset = payload_end


def _read_uint(payload: bytes) -> int:
    return int.from_bytes(payload, "big")


def _read_text(payload: bytes) -> str:
    return payload.decode("utf-8", errors="replace")


def _split_rt_bitstream(path: str | Path, fps_num: int, fps_den: int) -> list[EncodedPacket]:
    """Split the official RT elementary stream into Matroska frame blocks.

    SPS records are prepended to the next I/P frame so concatenating SimpleBlock
    payloads restores the exact original DCVC-RT elementary stream.
    """
    data = Path(path).read_bytes()
    offset = 0
    pending = bytearray()
    packets: list[EncodedPacket] = []
    frame_index = 0

    def read_uint_adaptive(pos: int) -> tuple[int, int]:
        if pos >= len(data):
            raise ValueError("Truncated DCVC-RT stream.")
        a3 = data[pos]
        pos += 1
        if (a3 >> 7) == 0:
            return a3, pos
        if pos >= len(data):
            raise ValueError("Truncated DCVC-RT length field.")
        a2 = data[pos]
        pos += 1
        if (a3 >> 6) == 0x02:
            return ((a3 & 0x3F) << 8) + a2, pos
        if pos + 2 > len(data):
            raise ValueError("Truncated DCVC-RT length field.")
        a1, a0 = data[pos], data[pos + 1]
        pos += 2
        return ((a3 & 0x3F) << 24) + (a2 << 16) + (a1 << 8) + a0, pos

    while offset < len(data):
        record_start = offset
        flag = data[offset]
        offset += 1
        nal_type = flag >> 4

        if nal_type == 0:  # SPS: id, height, width
            _, offset = read_uint_adaptive(offset)
            _, offset = read_uint_adaptive(offset)
            pending.extend(data[record_start:offset])
            continue

        if nal_type not in (1, 2):
            raise ValueError(f"Unknown DCVC-RT NAL type: {nal_type}")
        if offset + 1 > len(data):
            raise ValueError("Truncated DCVC-RT frame header.")
        offset += 1  # QP
        offset += 1  # entropy-coder flag + adaptive-I flag
        stream_length, offset = read_uint_adaptive(offset)
        stream_end = offset + stream_length
        if stream_end > len(data):
            raise ValueError("Truncated DCVC-RT frame payload.")
        offset = stream_end

        payload = bytes(pending) + data[record_start:offset]
        pending.clear()
        pts = round(frame_index * 1000 * fps_den / fps_num)
        packets.append(EncodedPacket(payload, nal_type == 1, pts))
        frame_index += 1

    if pending:
        raise ValueError("DCVC-RT stream ended with an SPS that has no following frame.")
    if not packets:
        raise ValueError("DCVC-RT produced an empty bitstream.")
    return packets


def write_dcvc_mkv(
    bitstream_path: str | Path,
    output_path: str | Path,
    *,
    width: int,
    height: int,
    coded_width: int,
    coded_height: int,
    fps_num: int,
    fps_den: int,
    qp: int,
    frame_count: int,
) -> Path:
    packets = _split_rt_bitstream(bitstream_path, fps_num, fps_den)
    if len(packets) != frame_count:
        raise ValueError(
            f"DCVC-RT packet count mismatch: expected {frame_count}, got {len(packets)}."
        )

    codec_private = {
        "format": "DCVC-RT",
        "container_version": 1,
        "model": "DCVC-RT-CVPR2025",
        "width": width,
        "height": height,
        "coded_width": coded_width,
        "coded_height": coded_height,
        "fps_num": fps_num,
        "fps_den": fps_den,
        "qp": qp,
        "pixel_format": "yuv420p",
    }
    ebml_header = _element(EBML, b"".join([
        _uint(0x4286, 1), _uint(0x42F7, 1), _uint(0x42F2, 4),
        _uint(0x42F3, 8), _text(0x4282, "matroska"),
        _uint(0x4287, 4), _uint(0x4285, 2),
    ]))
    duration_ms = frame_count * 1000.0 * fps_den / fps_num
    info = _element(INFO, b"".join([
        _uint(0x2AD7B1, 1_000_000),
        _text(0x4D80, "DCVC-GUI"),
        _text(0x5741, "DCVC-GUI 0.1"),
        _float64(0x4489, duration_ms),
    ]))
    video = _element(VIDEO, _uint(PIXEL_WIDTH, width) + _uint(PIXEL_HEIGHT, height))
    default_duration = round(1_000_000_000 * fps_den / fps_num)
    track_entry = _element(TRACK_ENTRY, b"".join([
        _uint(TRACK_NUMBER, 1),
        _uint(0x73C5, 1),
        _uint(TRACK_TYPE, 1),
        _uint(0x23E383, default_duration),
        _text(CODEC_ID, "V_DCV/RT"),
        _element(CODEC_PRIVATE, json.dumps(codec_private, separators=(",", ":")).encode("utf-8")),
        _text(0x536E, "DCVC-RT video"),
        video,
    ]))
    tracks = _element(TRACKS, track_entry)

    clusters: list[bytes] = []
    current_cluster_base: int | None = None
    current_cluster_blocks: list[bytes] = []

    def flush_cluster() -> None:
        nonlocal current_cluster_base, current_cluster_blocks
        if current_cluster_base is None:
            return
        payload = _uint(TIMECODE, current_cluster_base) + b"".join(current_cluster_blocks)
        clusters.append(_element(CLUSTER, payload))
        current_cluster_base = None
        current_cluster_blocks = []

    for packet in packets:
        if current_cluster_base is None or packet.pts_ms - current_cluster_base > 30000:
            flush_cluster()
            current_cluster_base = packet.pts_ms
        relative = packet.pts_ms - current_cluster_base
        if not -32768 <= relative <= 32767:
            raise ValueError("Frame timestamp is outside Matroska SimpleBlock limits.")
        block_header = b"\x81" + struct.pack(">hB", relative, 0x80 if packet.keyframe else 0)
        current_cluster_blocks.append(_element(SIMPLE_BLOCK, block_header + packet.payload))
    flush_cluster()

    segment_payload = info + tracks + b"".join(clusters)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_target = target.with_suffix(target.suffix + ".tmp")
    temp_target.write_bytes(ebml_header + _id_bytes(SEGMENT) + _size_vint(len(segment_payload)) + segment_payload)
    temp_target.replace(target)
    return target


def read_dcvc_mkv(path: str | Path) -> MatroskaVideo:
    data = Path(path).read_bytes()
    segment_payload = None
    for element_id, payload in _iter_elements(data):
        if element_id == SEGMENT:
            segment_payload = payload
            break
    if segment_payload is None:
        raise ValueError("The file does not contain a Matroska Segment.")

    metadata = None
    track_number = 1
    clusters: list[EncodedPacket] = []
    for element_id, payload in _iter_elements(segment_payload):
        if element_id == TRACKS:
            for tid, track_payload in _iter_elements(payload):
                if tid != TRACK_ENTRY:
                    continue
                values = {eid: value for eid, value in _iter_elements(track_payload)}
                codec_id = _read_text(values.get(CODEC_ID, b""))
                if codec_id != "V_DCV/RT":
                    continue
                track_number = _read_uint(values.get(TRACK_NUMBER, b"\x01"))
                private = json.loads(values[CODEC_PRIVATE].decode("utf-8"))
                metadata = private
        elif element_id == CLUSTER:
            cluster_time = 0
            block_payloads = []
            for cid, cdata in _iter_elements(payload):
                if cid == TIMECODE:
                    cluster_time = _read_uint(cdata)
                elif cid == SIMPLE_BLOCK:
                    block_payloads.append(cdata)
            for block in block_payloads:
                number, number_len = _read_vint(block, 0)
                if number != track_number:
                    continue
                if len(block) < number_len + 3:
                    raise ValueError("Invalid Matroska SimpleBlock.")
                relative = struct.unpack(">h", block[number_len:number_len + 2])[0]
                flags = block[number_len + 2]
                clusters.append(EncodedPacket(
                    payload=block[number_len + 3:],
                    keyframe=bool(flags & 0x80),
                    pts_ms=cluster_time + relative,
                ))

    if metadata is None:
        raise ValueError("This MKV does not contain a DCVC-RT video track.")
    if not clusters:
        raise ValueError("The DCVC-RT track contains no frames.")
    clusters.sort(key=lambda packet: packet.pts_ms)
    return MatroskaVideo(metadata=metadata, packets=tuple(clusters))
