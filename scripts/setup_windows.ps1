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
$SystemPythonVersion = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($SystemPythonVersion -ne "3.12") {
    throw "Python 3.12 is required, but 'python' resolves to $SystemPythonVersion. Install Python 3.12 and adjust PATH."
}
if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    Write-Warning "MSVC compiler cl.exe is not on PATH. Install Visual Studio Build Tools 2022 with Desktop development with C++, then rerun from Developer PowerShell for VS 2022 if the rANS build fails."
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
    if ($LASTEXITCODE -ne 0) {
        throw "The DCVC-RT rANS extension build failed. Check the Visual Studio C++ Build Tools installation."
    }
}
finally {
    Pop-Location
}

& $Python -c "import MLCodec_extensions_cpp; print('DCVC-RT rANS extension: OK')"
& $Python -c "import torch; print('PyTorch:', torch.__version__, 'CUDA build:', torch.version.cuda); print('CUDA available:', torch.cuda.is_available()); print('GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'not detected')"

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
