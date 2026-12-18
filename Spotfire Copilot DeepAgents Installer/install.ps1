<#
.SYNOPSIS
    Spotfire Copilot DeepAgents installer for Windows (PowerShell 5.1+ or PowerShell 7).

.DESCRIPTION
    Thin wrapper: the installer logic lives in deepagents_installer\ and is shared
    with install.sh, so both use the same validation and deployment steps.

.EXAMPLE
    .\install.ps1                  # validate deepagents.env / platform.env and deploy
.EXAMPLE
    .\install.ps1 -Interactive     # guided questionnaire, then deploy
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
    [switch]$RotateToken,
    [switch]$AllowUnlistedVersions,
    [switch]$NoColor,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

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

$cliArgs = New-Object System.Collections.Generic.List[string]
if ($Interactive)           { $cliArgs.Add('--interactive') }
if ($EnvFile)               { $cliArgs.Add('--env-file'); $cliArgs.Add($EnvFile) }
if ($PlatformFile)          { $cliArgs.Add('--platform-file'); $cliArgs.Add($PlatformFile) }
if ($Platform)              { $cliArgs.Add('--platform'); $cliArgs.Add($Platform) }
if ($OutputDir)             { $cliArgs.Add('--output-dir'); $cliArgs.Add($OutputDir) }
if ($ValidateOnly)          { $cliArgs.Add('--validate-only') }
if ($RenderOnly)            { $cliArgs.Add('--render-only') }
if ($Yes)                   { $cliArgs.Add('--yes') }
if ($RotateToken)           { $cliArgs.Add('--rotate-token') }
if ($AllowUnlistedVersions) { $cliArgs.Add('--allow-unlisted-versions') }
if ($NoColor)               { $cliArgs.Add('--no-color') }
if ($ExtraArgs)             { $ExtraArgs | ForEach-Object { $cliArgs.Add($_) } }

$sep = [System.IO.Path]::PathSeparator
$env:PYTHONPATH = if ($env:PYTHONPATH) { "$ScriptDir$sep$($env:PYTHONPATH)" } else { $ScriptDir }
$env:PYTHONIOENCODING = 'utf-8'

& $python.Exe @($python.Pre) -m deepagents_installer @cliArgs
exit $LASTEXITCODE
