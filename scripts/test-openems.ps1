#requires -Version 5.1
param(
    [string]$Python = "python",
    [string]$Output = "openems-benchmark",
    [switch]$SetupOnly,
    [switch]$Study
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if (Test-Path -LiteralPath $outputPath) { throw "Choose a new output directory: $outputPath" }
$runtime = Join-Path ([IO.Path]::GetTempPath()) "tedercli-openems-037"
New-Item -ItemType Directory -Force $runtime | Out-Null
$archive = Join-Path $runtime "openems.zip"
$digest = "e4f14fd6e9be7d0c1fd9c244768c21c1c2b62b8aa81f08253ebf6e06040cda5a"
if (!(Test-Path $archive) -or (Get-FileHash $archive).Hash -ne $digest) {
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/thliebig/openEMS-Project/releases/download/v0.37.0/openEMS_x64_v0.37.0_msvc.zip" -OutFile $archive
}
if ((Get-FileHash $archive).Hash -ne $digest) { throw "openEMS archive checksum mismatch" }
& $Python -m zipfile -e $archive $runtime
if ($LASTEXITCODE) { throw "Could not extract the openEMS archive." }
$solver = Join-Path $runtime "openEMS"
$env:OPENEMS_INSTALL_PATH = $solver
$env:CSXCAD_INSTALL_PATH = $solver
$env:PATH = "$solver;$env:PATH"
$envPath = Join-Path $runtime "benchmark-venv"
& $Python -c "import sys; sys.exit(sys.version_info[:2] != (3, 13))"
if ($LASTEXITCODE) { throw "Use CPython 3.13 x64 to install the pinned openEMS wheels." }
& $Python -m venv $envPath
if ($LASTEXITCODE) { throw "Could not create the benchmark environment." }
$benchmarkPython = Join-Path $envPath "Scripts/python.exe"
$wheels = Get-ChildItem (Join-Path $solver "python") -Filter "*cp313*win_amd64.whl" |
    Select-Object -ExpandProperty FullName
& $benchmarkPython -m pip install @wheels
if ($LASTEXITCODE) { throw "Could not install the openEMS wheels." }
if ($SetupOnly -and $Study) { throw "Choose either SetupOnly or Study." }
$recipe = Join-Path $PSScriptRoot $(if ($Study) { "openems_study.py" } else { "openems_patch.py" })
$design = Join-Path $repo "docs/benchmarks/data/patch/design.json"
$recipeArgs = @($design, $outputPath)
if ($SetupOnly) { $recipeArgs += "--setup-only" }
& $benchmarkPython $recipe @recipeArgs
if ($LASTEXITCODE) { throw "openEMS benchmark failed." }
