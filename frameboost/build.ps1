# Builds dist\FrameBoost.exe (one file, asks for admin rights when it starts).
# Run from this folder in PowerShell:   .\build.ps1
$ErrorActionPreference = "Stop"
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
& .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements-dev.txt
& .venv\Scripts\python.exe -m pytest tests -q
& .venv\Scripts\python.exe make_version_info.py
& .venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --uac-admin --noupx --version-file version_info.txt `
    --name FrameBoost --collect-data customtkinter --collect-data certifi FrameBoost.py
Write-Host "`nBuilt: $(Resolve-Path dist\FrameBoost.exe)"
