[CmdletBinding()]
param([ValidateSet('Check','Preflight','Apply','Verify','Start','Integrate','Rollback','Status')][string]$Mode='Check',
      [string]$RunDirectory,[string]$TargetRoot=(Join-Path $env:USERPROFILE 'Documents\Codex\agent-lab\step1'),
      [Parameter(Mandatory=$true)][string]$PyExe,[string]$WaitSeconds,[string]$CodexCli,[string]$GrokCli)
$ErrorActionPreference='Stop'
$Utf8=New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding=$Utf8
$OutputEncoding=$Utf8
if ($PSVersionTable.PSVersion -notlike '5.1.*') { throw 'Use Windows PowerShell 5.1.' }
if (-not (Test-Path -LiteralPath $PyExe -PathType Leaf)) { throw 'Verified Python executable is missing.' }
$Arguments=@('-I','-B','-X','utf8','-u',(Join-Path $PSScriptRoot 'tooling\sync_cli.py'),$Mode.ToLowerInvariant(),'--target',$TargetRoot)
if ($RunDirectory) { $Arguments+=@('--run',$RunDirectory) }
if ($PSBoundParameters.ContainsKey('WaitSeconds')) { $Arguments+=@('--wait',$WaitSeconds) }
if ($CodexCli) { $Arguments+=@('--codex-cli',$CodexCli) }
if ($GrokCli) { $Arguments+=@('--grok-cli',$GrokCli) }
& $PyExe @Arguments
if ($Mode -eq 'Start' -and $LASTEXITCODE -eq 130) {
    $global:LASTEXITCODE=0
    Write-Host 'R3_MAIN_START_INTERRUPTED=1; service context ended; inspect any unfinished business records normally.'
    return
}
if ($LASTEXITCODE -ne 0) { throw "R3 action failed: $Mode. Preserve output and run directory; do not bypass guards." }
