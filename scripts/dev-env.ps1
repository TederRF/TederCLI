# Dot-source this file: . .\antenna-cli\scripts\dev-env.ps1
# Sets up the fixed workspace Python runtime and library paths for development.
# Run from the workspace root (the folder that contains .pyaedt_lib and antenna-cli).
$root = (Get-Location).Path
$cli = Join-Path $root "antenna-cli"
$deps = Join-Path $cli ".deps"
$env:PYTHONPATH = @(
  (Join-Path $root ".pyaedt_lib"),
  (Join-Path $cli "src"),
  $deps,
  (Join-Path $deps "win32"),
  (Join-Path $deps "win32\lib")
) -join ";"
$dll = Join-Path $deps "pywin32_system32"
if (Test-Path $dll) { $env:PATH = "$dll;$env:PATH" }
$global:ANTENNA_PY = "C:\Users\krish\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
function global:antenna { & $global:ANTENNA_PY -m antenna_cli @args }
Write-Host "antenna dev environment ready (python: $global:ANTENNA_PY)"
