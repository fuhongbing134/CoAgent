Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-R67Package([string]$Value) {
    if ($Value) { return [IO.Path]::GetFullPath($Value) }
    $candidate = $PSScriptRoot
    for ($i = 0; $i -lt 4; $i++) {
        if ((Test-Path -LiteralPath (Join-Path $candidate 'manifest.json') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $candidate 'source') -PathType Container)) {
            return $candidate
        }
        $candidate = [IO.Path]::GetDirectoryName($candidate)
        if (-not $candidate) { break }
    }
    throw 'Cannot locate the reviewed package. Specify -PackageRoot containing source/ and manifest.json.'
}

function Get-R67Python([string]$Value) {
    $command = Get-Command $Value -ErrorAction Stop
    if ($command.CommandType -ne 'Application') { throw 'PyExe must resolve to an executable, not an alias/function.' }
    return $command.Source
}

function Invoke-R67([string]$Operation, [string]$PackageRoot, [string]$TargetRoot,
                    [string]$PyExe, [string[]]$ExtraArguments = @()) {
    $package = Get-R67Package $PackageRoot
    $python = Get-R67Python $PyExe
    $helper = Join-Path $PSScriptRoot 'r67_tools.py'
    & $python -X utf8 -I -B $helper $Operation --package $package --target $TargetRoot @ExtraArguments
    if ($LASTEXITCODE -ne 0) {
        throw ('R67 operation failed (exit ' + $LASTEXITCODE + '). Preserve the target and output; do not overwrite, migrate, or force-clean it.')
    }
}
