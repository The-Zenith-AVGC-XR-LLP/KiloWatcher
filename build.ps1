# Builds dist\Kilowatcher.exe (one file, no console).
# Usage:  powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) {
    uv venv --python 3.12 .venv
}
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\python.exe tools\make_logo.py
.venv\Scripts\python.exe -m pytest -q tests
# Official builds bundle the developer's Google OAuth client (Desktop app type) so users
# only click "Sign in with Google". See docs\GOOGLE_SIGNIN_SETUP.md.
$extra = @()
foreach ($f in @("update_pubkey.txt", "release.json")) {   # signed auto-update
    if (Test-Path "kilowatcher\$f") { $extra += @("--add-data", "kilowatcher\$f;kilowatcher") }
}
if (Test-Path kilowatcher\oauth_client.json) {
    $extra += @("--add-data", "kilowatcher\oauth_client.json;kilowatcher")
    Write-Host "Bundling Google sign-in client"
} else {
    Write-Host "No kilowatcher\oauth_client.json: Google sign-in will be hidden in this build"
}
.venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --name Kilowatcher `
    --icon kilowatcher\static\logo.ico --version-file version_info.txt `
    --add-data "kilowatcher\static;kilowatcher\static" @extra `
    --collect-submodules webview --hidden-import clr --hidden-import cryptography --hidden-import win32timezone `
    run_kilowatcher.py
Write-Host "Built dist\Kilowatcher.exe"
