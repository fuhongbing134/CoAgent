param([Parameter(Mandatory=$true)][string]$ProjectRoot,[uint32]$ExcludeProcessId)
$ErrorActionPreference='Stop'
$writers=@(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
    if ($_.ProcessId -eq $ExcludeProcessId) { return $false }
    if ($_.Name -notmatch '^(python|pythonw|py)([0-9.]+)?\.exe$') { return $false }
    if (-not $_.CommandLine) { return $true }
    $scriptMatch=$_.CommandLine -match '(?i)(web_chat|agent_bridge|start_a4_main|bootstrap_main)\.py|sync_cli\.py[\x22]?\s+start\b'
    $module=$_.CommandLine -match '(?i)(?:\s)-m\s+(?:web_chat|agent_bridge)(?:\s|$)'
    if ($module) { return $true }
    if (-not $scriptMatch) { return $false }
    # Full paths from other isolated directories do not identify main writers.
    $mainMatch=$_.CommandLine.IndexOf($ProjectRoot,[StringComparison]::OrdinalIgnoreCase) -ge 0
    $relative=$_.CommandLine -match '(?i)(?:\s|\x22)(?:\.\\|\./)?(?:web_chat|agent_bridge)\.py(?:\s|\x22|$)'
    return $mainMatch -or $relative
})
if ($writers.Count) {
    foreach ($writer in $writers) { Write-Host "MAIN_OR_UNASSIGNED_WRITER_PID=$($writer.ProcessId) NAME=$($writer.Name)" }
    throw 'Stop the named main writer or identify the relative/unknown writer normally. Do not kill unrelated isolated services.'
}
Write-Host 'R3_MAIN_WRITERS_STOPPED=1'
