# Run a Python module or script with the dev environment, without dot-sourcing.
# Usage (from the workspace root):  powershell -File antenna-cli\scripts\run.ps1 -m pytest antenna-cli\tests -q
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$cli = Join-Path $root "antenna-cli"
$deps = Join-Path $cli ".deps"
$env:PYTHONPATH = @((Join-Path $root ".pyaedt_lib"), (Join-Path $cli "src"), $deps, (Join-Path $deps "win32"), (Join-Path $deps "win32\lib")) -join ";"
$dll = Join-Path $deps "pywin32_system32"
if (Test-Path $dll) { $env:PATH = "$dll;$env:PATH" }
$py = "C:\Users\krish\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $py @args
exit $LASTEXITCODE
