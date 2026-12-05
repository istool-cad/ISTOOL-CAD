[CmdletBinding()]
param(
    [string] $FixtureDirectory = (Join-Path $PSScriptRoot 'fixture'),
    [string] $BazisExecutable
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $FixtureDirectory).Path
$seen = @{}
foreach ($line in Get-Content -LiteralPath (Join-Path $root 'SHA256SUMS')) {
    if ($line -notmatch '^([0-9a-f]{64})  ([A-Za-z0-9_.-]+)$') {
        throw 'Invalid fixture manifest line.'
    }
    $expected, $name = $Matches[1], $Matches[2]
    if ($name -in @('.', '..') -or $seen.ContainsKey($name)) {
        throw 'Unexpected fixture manifest member.'
    }
    $seen[$name] = $true
    $digest = Get-FileHash -LiteralPath (Join-Path $root $name) -Algorithm SHA256
    if ($digest.Hash -ine $expected) {
        throw "SHA-256 mismatch: $name"
    }
}
foreach ($name in @('expected.json','panel_inventory.csv','CAD01_panels_smoke_REVIEW.step',
                     'group_0_outline_mm.dxf','group_38_outline_mm.dxf','group_49_outline_mm.dxf')) {
    if (-not $seen.ContainsKey($name)) { throw "Required member missing: $name" }
}
$active = @()
if ($BazisExecutable) {
    $exe = (Resolve-Path -LiteralPath $BazisExecutable).Path
    $name = [IO.Path]::GetFileNameWithoutExtension($exe)
    $active = @(Get-Process -Name $name -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -and $_.Path -ieq $exe } |
                Select-Object -ExpandProperty Id)
}
[pscustomobject]@{
    fixture_files_verified = $seen.Count
    process_lookup = $(if ($BazisExecutable) { 'explicit_executable_path' } else { 'not_requested' })
    matching_pids = $active
    application_started = $false
    authorization = 'verify in the official application UI'
    import = 'not performed'
} | ConvertTo-Json
