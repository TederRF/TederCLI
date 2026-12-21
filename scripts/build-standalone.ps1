# Build a Windows standalone `antenna.exe` (no Python needed for design, fake engine,
# reports, cached results, and the MCP server).
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\build-standalone.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build-standalone.ps1 -Python .\.venv\Scripts\python.exe -OneFile
#
# HFSS solves still use the Python named by ANTENNA_PYTHON (it must have PyAEDT). Ansys
# Electronics Desktop and PyAEDT are licensed separately and are not bundled.
param(
    [string]$Python = "python",
    [switch]$OneFile,
    [string]$OutDir = "dist-standalone"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & $Python -m pip install --quiet pyinstaller
    $mode = if ($OneFile) { "--onefile" } else { "--onedir" }
    & $Python -m PyInstaller --noconfirm --clean $mode --name antenna `
        --collect-data antenna_cli `
        --exclude-module ansys --exclude-module matplotlib `
        --hidden-import antenna_cli.gui.app --hidden-import antenna_cli.gui.model `
        --distpath $OutDir --workpath "$OutDir\build" --specpath "$OutDir" `
        scripts\antenna_entry.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with $LASTEXITCODE" }
    & $Python -m PyInstaller --noconfirm --clean $mode --name antenna-gui `
        --collect-data antenna_cli `
        --exclude-module ansys --exclude-module matplotlib `
        --hidden-import antenna_cli.gui.app --hidden-import antenna_cli.gui.model `
        --distpath $OutDir --workpath "$OutDir\build-gui" --specpath "$OutDir" `
        scripts\antenna_gui_entry.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller GUI failed with $LASTEXITCODE" }
    $exe = if ($OneFile) { "$OutDir\antenna.exe" } else { "$OutDir\antenna\antenna.exe" }
    & $exe --version
    & $exe doctor --json | Out-Null
    Write-Host "Built $exe and the antenna-gui launcher"
} finally {
    Pop-Location
}
