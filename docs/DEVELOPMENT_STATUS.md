# Development status — Windows MVP

## Implemented in feature/windows-rt-mvp

- PySide6 desktop shell with drag-and-drop, file picker, file queue and QP 0–63.
- FFprobe-based source inspection and FFmpeg conversion to 8-bit YUV420.
- Non-destructive automatic output naming.
- DCVC-RT runner that calls the upstream RT test/bitstream implementation with one I/P QP point.
- Minimal Matroska writer and reader using a private `V_DCV/RT` video CodecID.
- RT packet framing: each Matroska SimpleBlock contains an SPS (when present) plus one I/P picture payload.
- Initial DCVC-RT decoder/player with play, pause and stop.
- Windows setup/run scripts and checkpoint placement instructions.
- Regression tests for RT packet framing, Matroska read/write and unique output naming.

## Not yet verified

The source has not yet been executed on a physical Windows 10/11 machine with a GTX 1070. In particular, the following remain hardware integration checks:

1. Build the RT rANS C++ extension with Visual Studio Build Tools.
2. Confirm PyTorch 2.6.0 + CUDA 12.6 sees the GTX 1070 and can execute a CUDA operation.
3. Run a short encode using the official DCVC-RT checkpoints.
4. Play the produced MKV through the custom decoder and verify frame count, image reconstruction and timing.

## MVP limitations

- No audio track yet.
- CFR timing uses FFprobe's average frame rate; VFR timestamps are not preserved.
- Input is converted to 8-bit YUV420 SDR. HDR/10-bit is deferred.
- The Matroska reader currently reads the video track into memory and scans sequentially. Seeking indexes/cues are deferred.
- No compatibility with ordinary third-party players is expected: they do not include the private DCVC-RT decoder.

## Run on Windows

See [README_GUI.md](../README_GUI.md) and [models/dcvc-rt/README.md](../models/dcvc-rt/README.md).
