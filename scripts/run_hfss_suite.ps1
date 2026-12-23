#requires -Version 5.1
<#
.SYNOPSIS
  Run every real-HFSS test file in its own Python process, then report combined coverage.

  AEDT 2024 R1 can run out of memory when one pytest process launches AEDT dozens of
  times. Separate processes let Windows reclaim it between test files.

.EXAMPLE
  .\scripts\run_hfss_suite.ps1 -Python .\.venv-hfss\Scripts\python.exe
  .\scripts\run_hfss_suite.ps1 -Python python -SkipGoldens
  .\scripts\run_hfss_suite.ps1 -Python python -Only test_family_goldens.py -CoverageGate 0
#>
param(
    [string]$Python = "python",
    [string]$Only = "",
    [switch]$SkipGoldens,
    [int]$CoverageGate = 65,
    [string]$LogDir = "hfss-test-logs"
)

$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:ANTENNA_PROFILE = if ($env:ANTENNA_PROFILE) { $env:ANTENNA_PROFILE } else { "ansys" }

& $Python -c "import pytest_cov" 2>$null
$hasCov = ($LASTEXITCODE -eq 0)
if ($hasCov) {
    & $Python -m coverage erase
} else {
    Write-Host "pytest-cov not installed in $Python; running without coverage."
}
$files = Get-ChildItem -Path (Join-Path $PSScriptRoot "..\tests\integration") -Filter "test_*.py" |
    Sort-Object Name
if ($Only) { $files = $files | Where-Object { $_.Name -eq $Only } }
if ($SkipGoldens) { $files = $files | Where-Object { $_.Name -ne "test_family_goldens.py" } }

$failed = 0
foreach ($file in $files) {
    $log = Join-Path $LogDir ($file.BaseName + ".log")
    Write-Host "=== $($file.Name) ==="
    $pytestArgs = @("-m", "pytest", $file.FullName, "--run-hfss", "-q", "--tb=short")
    if ($hasCov) {
        $pytestArgs += @("--cov", "--cov-append", "--cov-fail-under=0")
    }
    & $Python @pytestArgs *>&1 |
        Tee-Object -FilePath $log
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
if ($hasCov) {
    & $Python -m coverage report --fail-under=$CoverageGate
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
Write-Host "HFSS test files failed: $failed"
exit $failed
