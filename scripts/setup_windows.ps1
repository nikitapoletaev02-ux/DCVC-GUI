param(
    [switch]$BuildCudaKernels
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root

Write-Host "== DCVC-GUI Windows environment ==" -ForegroundColor Cyan

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.12 was not found. Install Python 3.12 x64 and enable Add to PATH."
}

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}
$Python = Join-Path $Root ".venv\Scripts\python.exe"

& $Python -m pip install --upgrade pip setuptools wheel
& $Python -m pip install torch==2.6.0 torchvision==0.21.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu126
& $Python -m pip install -r requirements-windows.txt

$RtRoot = Join-Path $Root "DCVC-family\DCVC-RT"
Write-Host "Building the RT rANS entropy-coder extension..." -ForegroundColor Cyan
Push-Location (Join-Path $RtRoot "src\cpp")
try {
    & $Python -m pip install .
}
finally {
    Pop-Location
}

if ($BuildCudaKernels) {
    Write-Warning "The optional RT CUDA extension has not yet been validated on Windows/Pascal. Build is experimental."
    Push-Location (Join-Path $RtRoot "src\layers\extensions\inference")
    try {
        & $Python -m pip install .
    }
    finally {
        Pop-Location
    }
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or
    -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    Write-Warning "FFmpeg/FFprobe were not found on PATH. Install an FFmpeg Windows build and add its bin directory to PATH."
}

Write-Host ""
Write-Host "Environment setup complete. Download model checkpoints into models\dcvc-rt\." -ForegroundColor Green
Write-Host "Start the application with: .\.venv\Scripts\python.exe -m app"
