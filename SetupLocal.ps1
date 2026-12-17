param([switch]$NonInteractive, [switch]$PortableCodex, [switch]$Lite)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (![Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Windows x64 required' }
$tools = Join-Path $PSScriptRoot 'private\tools'
New-Item -ItemType Directory -Force -Path $tools | Out-Null
$env:PATH = "$tools;$env:PATH"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
$env:UV_CACHE_DIR = Join-Path $tools 'uv-cache'
$env:UV_NO_CONFIG = '1'
$env:UV_PYTHON_BIN_DIR = $tools
$env:PYTHONUTF8 = '1'
function Get-CoachArchiveSha256([string]$Path) {
    # Windows PowerShell launched by another host may not discover Get-FileHash.
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($Path)
        try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
}
function Get-SetupTool($url,$hash,$member,$name) {
    $zip = Join-Path $tools "$name.zip"
    $dest = Join-Path $tools $name
    if (!(Test-Path -LiteralPath $zip) -or (Get-CoachArchiveSha256 $zip) -ne $hash) {
        curl.exe -fsSL --retry 3 $url -o $zip
        if ($LASTEXITCODE -or (Get-CoachArchiveSha256 $zip) -ne $hash) {throw "Failed to verify $name"}
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $item = $archive.Entries | Where-Object { $_.Name -eq $member } | Select-Object -First 1
        [IO.Compression.ZipFileExtensions]::ExtractToFile($item,$dest,$true)
    } finally { $archive.Dispose() }
}
Write-Host '[1/5] Preparing isolated Windows tools'
Get-SetupTool 'https://github.com/astral-sh/uv/releases/download/0.13.16/uv-x86_64-pc-windows-msvc.zip' '340717c4fb84fe07e4ffe8fa44c2108626992f7a0c8607dfe780ff7cb915c351' 'uv.exe' 'uv.exe'
if ($PortableCodex -or !(Get-Command codex.exe -ErrorAction SilentlyContinue)) {
    Get-SetupTool 'https://github.com/openai/codex/releases/download/rust-v0.178.0/codex-x86_64-pc-windows-msvc.exe.zip' '643ded08193b3212796d5674532ddc4d0b0ea070c7a1148f694ab60acb3ff675' 'codex-x86_64-pc-windows-msvc.exe' 'codex.exe'
}
Write-Host '[2/5] Python 3.12 and local dependencies'
function Install-CoachEnvironment($dir,$requirements) {
    $python = "$dir\Scripts\python.exe"
    if (!(Test-Path $python)) {
        & "$tools\uv.exe" venv --python 3.12 --managed-python --seed $dir
        if ($LASTEXITCODE) {throw "Python setup failed for $dir"}
    }
    & $python -c "import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32"
    if ($LASTEXITCODE) {throw "Expected working 64-bit Python 3.12 in $dir"}
    & "$tools\uv.exe" pip install --python $python --only-binary :all: -r $requirements
    if ($LASTEXITCODE) { throw "Dependency setup failed for $dir" }
}
Install-CoachEnvironment '.venv' 'requirements-coach.txt'
Copy-Item requirements-coach.txt .venv/coach-requirements.ready -Force
Install-CoachEnvironment '.venv-fast' 'requirements-local.txt'
Write-Host 'Checking monitors, default devices and synthetic HUD scaling'
& .venv\Scripts\python.exe setup_devices.py
if ($LASTEXITCODE) {Write-Warning 'Device inventory unavailable. See docs/AGENT-SETUP.md.'}
& .venv\Scripts\python.exe -m unittest test_fast_display.Display.test_normalize_coordinates test_fast_display.Display.test_black_bars_and_wrong_layout test_fast_display.Display.test_monitor_recommendations
if ($LASTEXITCODE) {throw 'HUD scaling self-test failed'}
Write-Host 'Fetching public hero templates'
& .venv\Scripts\python.exe setup_portraits.py
if ($LASTEXITCODE) {throw 'Portrait verification failed'}
if ($Lite) {
    Write-Host '[3/5] Lite setup skips local TTS engines and weights'
    Write-Host '[4/5] Checking local Whisper and subscription speech imports'
    & .venv-fast\Scripts\python.exe setup_check.py --lite
} else {
    Write-Host '[3/5] Verifying and downloading speech engines and model weights'
    & .venv\Scripts\python.exe setup_assets.py
    if ($LASTEXITCODE) {throw 'Speech asset setup failed'}
    Write-Host '[4/5] Checking speech recognition, approved voices and playback cache'
    & .venv-fast\Scripts\python.exe setup_check.py
}
if ($LASTEXITCODE) {throw 'Voice validation failed'}
Write-Host '[5/5] Checking the game catalog and ChatGPT login'
& .\Coach.cmd sync
if ($LASTEXITCODE) {Write-Warning 'Catalog unavailable. Install Deadlock and retry Coach.cmd sync.'}
function Test-CoachLogin {
    & .venv\Scripts\python.exe -c "import shutil, subprocess, sys; p=subprocess.run([shutil.which('codex.exe'),'login','status'],capture_output=True,text=True); sys.exit(int(p.returncode != 0 or 'logged in using chatgpt' not in (p.stdout+p.stderr).lower()))"
    return ($LASTEXITCODE -eq 0)
}
if (!(Test-CoachLogin)) {
    if ($NonInteractive) {throw 'ChatGPT login required'}
    & codex.exe login
    if ($LASTEXITCODE -or !(Test-CoachLogin)) {throw 'ChatGPT sign-in required'}
}
& .venv\Scripts\python.exe -c "import fast_portraits,fast_icons,fast_watch,windows_capture; assert fast_portraits.templates() and fast_icons.bank()[0]"
if ($LASTEXITCODE) {throw 'Vision asset check failed'}
& .venv\Scripts\python.exe -c "import subprocess,sys; p=subprocess.run([sys.executable,'fast_text.py','gpt-6-luna','talk','adaptive'],input='',text=True,stdout=subprocess.PIPE,timeout=60);sys.exit(int(p.returncode != 0 or 'ready' not in p.stdout.splitlines()))"
if ($LASTEXITCODE) {throw 'Codex assistant startup failed. Check ChatGPT access.'}
Write-Host 'Selected audio dependencies, vision and Codex startup checks passed.'
