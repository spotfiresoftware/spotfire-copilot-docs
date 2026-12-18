<#
.SYNOPSIS
    Spotfire Copilot installer for Windows (PowerShell 5.1+ or PowerShell 7).

.DESCRIPTION
    Thin wrapper: the installer logic lives in copilot_installer\ and is shared
    with install.sh, so both use the same validation and deployment steps.

.EXAMPLE
    .\install.ps1                  # validate copilot.env / platform.env and deploy
.EXAMPLE
    .\install.ps1 -Interactive     # guided questionnaire, then deploy
.EXAMPLE
    .\install.ps1 -ValidateOnly
#>
[CmdletBinding()]
param(
    [switch]$Interactive,
    [string]$EnvFile,
    [string]$PlatformFile,
    [ValidateSet('compose', 'kubernetes', 'ecs', 'aca')]
    [string]$Platform,
    [string]$OutputDir,
    [switch]$ValidateOnly,
    [switch]$RenderOnly,
    [switch]$Yes,
    [ValidateSet('admin', 'oauth', 'secret-key', 'all')]
    [string[]]$RotateCredentials,
    [switch]$SkipDbCheck,
    [switch]$SkipHealthCheck,
    [switch]$AllowUnlistedVersions,
    [switch]$NoColor,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $ScriptDir '.venv'

function Test-Python([string]$Exe, [string[]]$PreArgs) {
    try {
        & $Exe @PreArgs -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

$python = $null
foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
    $exe = $candidate[0]
    $pre = @($candidate | Select-Object -Skip 1)
    if ((Get-Command $exe -ErrorAction SilentlyContinue) -and (Test-Python $exe $pre)) {
        $python = @{ Exe = $exe; Pre = $pre }
        break
    }
}
if (-not $python) {
    Write-Host 'ERROR: Python 3.9 or later is required. Install it from https://www.python.org/downloads/ and re-run.' -ForegroundColor Red
    exit 1
}

$runPy = if ($IsLinux -or $IsMacOS) { Join-Path $VenvDir 'bin/python' } else { Join-Path $VenvDir 'Scripts\python.exe' }
if (-not (Test-Path $runPy)) {
    & $python.Exe @($python.Pre) -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'ERROR: could not create a Python virtual environment.' -ForegroundColor Red
        exit 1
    }
}

& $runPy -c 'import bcrypt' 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing installer dependency (bcrypt) ...'
    # Old bundled pip versions miss current bcrypt wheels and fall back to a Rust source build.
    & $runPy -m pip install --quiet --disable-pip-version-check --upgrade pip 2>$null | Out-Null
    & $runPy -m pip install --quiet --disable-pip-version-check --prefer-binary -r (Join-Path $ScriptDir 'requirements.txt')
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: could not install bcrypt. Install it manually: $runPy -m pip install bcrypt" -ForegroundColor Red
        exit 1
    }
}

$cliArgs = New-Object System.Collections.Generic.List[string]
if ($Interactive)           { $cliArgs.Add('--interactive') }
if ($EnvFile)               { $cliArgs.Add('--env-file'); $cliArgs.Add($EnvFile) }
if ($PlatformFile)          { $cliArgs.Add('--platform-file'); $cliArgs.Add($PlatformFile) }
if ($Platform)              { $cliArgs.Add('--platform'); $cliArgs.Add($Platform) }
if ($OutputDir)             { $cliArgs.Add('--output-dir'); $cliArgs.Add($OutputDir) }
if ($ValidateOnly)          { $cliArgs.Add('--validate-only') }
if ($RenderOnly)            { $cliArgs.Add('--render-only') }
if ($Yes)                   { $cliArgs.Add('--yes') }
if ($RotateCredentials)     { $cliArgs.Add('--rotate-credentials'); $RotateCredentials | ForEach-Object { $cliArgs.Add($_) } }
if ($SkipDbCheck)           { $cliArgs.Add('--skip-db-check') }
if ($SkipHealthCheck)       { $cliArgs.Add('--skip-health-check') }
if ($AllowUnlistedVersions) { $cliArgs.Add('--allow-unlisted-versions') }
if ($NoColor)               { $cliArgs.Add('--no-color') }
if ($ExtraArgs)             { $ExtraArgs | ForEach-Object { $cliArgs.Add($_) } }

$sep = [System.IO.Path]::PathSeparator
$env:PYTHONPATH = if ($env:PYTHONPATH) { "$ScriptDir$sep$($env:PYTHONPATH)" } else { $ScriptDir }
$env:PYTHONIOENCODING = 'utf-8'

& $runPy -m copilot_installer @cliArgs
exit $LASTEXITCODE
