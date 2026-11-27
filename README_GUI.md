# DCVC-GUI — Windows MVP

A Windows desktop front end for the official DCVC-RT implementation. The first milestone targets one workflow:

1. Drop a video into the queue.
2. Select QP 0–63.
3. Decode the source using FFmpeg to YUV420.
4. Encode it using the official DCVC-RT model and pretrained checkpoints.
5. Store the elementary stream in a Matroska file with the private video CodecID `V_DCV/RT`.
6. Play the file in the bundled DCVC Player using the matching DCVC-RT decoder.

This is an active development branch. The application code and container format are experimental and have not yet been validated on a physical Windows/GTX 1070 machine.

## Requirements

- Windows 10/11 x64
- Python 3.12 x64
- NVIDIA GPU with a CUDA driver compatible with the installed PyTorch CUDA 12.6 package
- FFmpeg and FFprobe on PATH
- DCVC-RT model checkpoints (see `models/dcvc-rt/README.md`)
- Microsoft C++ Build Tools (Visual Studio Build Tools 2022) for compiling the rANS extension

The initial hardware target is Core i5-13400, GeForce GTX 1070 and 32 GB RAM.

## Setup

Open PowerShell in the repository root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup_windows.ps1
```

Download the official DCVC-RT checkpoints and put them in `models\dcvc-rt\`:

- `cvpr2025_image.pth.tar`
- `cvpr2025_video.pth.tar`

Install an FFmpeg Windows build and add its `bin` directory to PATH. Then launch:

```powershell
.\scripts\run_windows.ps1
```

Or run `..venv\Scripts\python.exe -m app`.

## Current implementation notes

- Source video decode is handled by FFmpeg/FFprobe.
- The input is converted to 8-bit SDR YUV420. Odd source dimensions are padded to even coded dimensions; the player crops back to the visible dimensions.
- The current MVP uses the average frame rate reported by FFprobe. Variable-frame-rate timing is not preserved yet.
- Audio is intentionally omitted from this first MVP.
- Output naming is non-destructive: `<source>_DCVC-RT_QPxx.mkv`, then `_001`, `_002`, and so on when names collide.
- MKV contains a single custom DCVC-RT video track. Ordinary media players do not know this private CodecID; use the bundled player.
- The custom Matroska writer/reader currently implements the subset required for sequential playback. Seeking, cue indexes and broad third-party compatibility are future work.
- Pretrained weights are not stored in Git.

## Important GTX 1070 note

DCVC-RT is the intended first codec for the Pascal/GTX 1070 target. The official RT source provides a PyTorch fallback for a number of custom CUDA inference operations, but the entropy coder extension is still required by the official implementation. Windows extension compilation and actual performance on GTX 1070 must be verified on the target machine; do not assume the benchmark FPS from the paper applies to a GTX 1070.

The optional `-BuildCudaKernels` setup switch is experimental and is not required for the first compatibility test.

## Repository layout

- `DCVC-family/DCVC-RT/` — upstream Microsoft RT implementation (kept separate from app code)
- `app/engine/` — media probing, FFmpeg preparation and RT runner
- `app/container/` — minimal Matroska muxer/parser for `V_DCV/RT`
- `app/player/` — RT decoder and playback window
- `app/gui.py` — PySide6 encoder interface
- `models/dcvc-rt/` — local pretrained weights (not committed)

## Upstream

The codec implementation and pretrained model references originate from Microsoft DCVC:

https://github.com/microsoft/DCVC

DCVC-RT is available under the upstream license and includes third-party components with their own notices. Preserve the upstream LICENSE and NOTICE files when redistributing this repository.
