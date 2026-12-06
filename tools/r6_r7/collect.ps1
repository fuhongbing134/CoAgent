param(
    [Parameter(Mandatory=$true)][string]$TargetRoot,
    [string]$PackageRoot = '',
    [string]$PyExe = 'python.exe',
    [string]$JobId = '',
    [switch]$IncludeApi
)
. (Join-Path $PSScriptRoot 'common.ps1')
$extra = @()
if ($JobId) { $extra += @('--job', $JobId) }
if ($IncludeApi) { $extra += '--include-api' }
Invoke-R67 'collect' $PackageRoot $TargetRoot $PyExe $extra
