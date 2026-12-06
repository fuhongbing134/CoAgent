param(
    [Parameter(Mandatory=$true)][string]$TargetRoot,
    [string]$PackageRoot = '',
    [string]$PyExe = 'python.exe',
    [ValidateRange(8800,8999)][int]$Port = 8898,
    [string]$CodexCli = '',
    [string]$GrokCli = ''
)
. (Join-Path $PSScriptRoot 'common.ps1')
$extra = @('--port', [string]$Port)
if ($CodexCli) { $extra += @('--codex-cli', $CodexCli) }
if ($GrokCli) { $extra += @('--grok-cli', $GrokCli) }
Invoke-R67 'start' $PackageRoot $TargetRoot $PyExe $extra
