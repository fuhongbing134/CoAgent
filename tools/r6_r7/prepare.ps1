param(
    [Parameter(Mandatory=$true)][string]$TargetRoot,
    [string]$PackageRoot = '',
    [string]$PyExe = 'python.exe',
    [ValidateRange(8800,8999)][int]$Port = 8898
)
. (Join-Path $PSScriptRoot 'common.ps1')
Invoke-R67 'prepare' $PackageRoot $TargetRoot $PyExe @('--port', [string]$Port)
