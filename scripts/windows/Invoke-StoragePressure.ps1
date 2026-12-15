# Read-only native entrypoint; no implicit scan root or execution.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Root,
    [ValidateRange(1,100)][int]$Limit = 10,
    [Parameter(Mandatory)][switch]$ReadOnly
)
$ErrorActionPreference = 'Stop'
if (-not $ReadOnly) { throw 'Explicit read-only scope required' }
if (-not [System.IO.Path]::IsPathFullyQualified($Root)) { throw 'Absolute root required' }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$old = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $repo 'src'
    python -m filesteward.storage_pressure --root $Root --limit $Limit --read-only
    if ($LASTEXITCODE -ne 0) { throw "FileSteward observation failed: $LASTEXITCODE" }
} finally {
    $env:PYTHONPATH = $old
}
