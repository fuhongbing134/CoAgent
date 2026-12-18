param(
    [string]$Python = 'python',
    [string]$Database = (Join-Path $PSScriptRoot 'agent_bridge.db'),
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [string]$CodexGitRoot
)

$ErrorActionPreference = 'Stop'
# Daily startup only: a typo must not create an empty replacement database.
if (-not (Test-Path -LiteralPath $Database -PathType Leaf)) {
    throw 'Existing database not found. Check the original service database path.'
}
$env:AGENT_BRIDGE_DB = (Resolve-Path -LiteralPath $Database).Path
if ([string]::IsNullOrWhiteSpace($env:AGENT_EXECUTION_RECOVERY)) {
    $env:AGENT_EXECUTION_RECOVERY = '1'
}
if ($env:AGENT_EXECUTION_RECOVERY -notin @('0', '1')) {
    throw 'AGENT_EXECUTION_RECOVERY must be 0 or 1.'
}
if ([string]::IsNullOrWhiteSpace($env:AGENT_A4_DEADLINE)) {
    $env:AGENT_A4_DEADLINE = '1'
}
if ([string]::IsNullOrWhiteSpace($env:AGENT_A4_WAIT_SECONDS)) {
    $env:AGENT_A4_WAIT_SECONDS = '180'
}
Write-Host "AGENT_EXECUTION_RECOVERY=$env:AGENT_EXECUTION_RECOVERY"
$codexOptions = @()
if ($PSBoundParameters.ContainsKey('CodexGitRoot')) {
    # Windows PowerShell 5.1 re-quotes native arguments. Reject embedded quotes
    # and avoid a trailing backslash escaping the closing quote of a spaced path.
    if ($CodexGitRoot.Contains('"')) {
        $CodexGitRoot = ''
    }
    $codexOptions = @("--codex-git-root=" + ($CodexGitRoot -replace '\\+$', '/'))
}
& $Python -u -B (Join-Path $PSScriptRoot 'web_chat.py') --port $Port @codexOptions
exit $LASTEXITCODE
