# Builds dist\FrameBoost.exe (one file, asks for admin rights when it starts).
# Run from this folder in PowerShell:   .\build.ps1
$ErrorActionPreference = "Stop"
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
& .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements-dev.txt
& .venv\Scripts\python.exe -m pytest tests -q
& .venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --uac-admin `
    --name FrameBoost --collect-data customtkinter FrameBoost.py
Write-Host "`nBuilt: $(Resolve-Path dist\FrameBoost.exe)"
