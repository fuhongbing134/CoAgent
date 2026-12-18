param(
    [string]$Python = 'python.exe',
    [ValidateRange(1024, 65535)][int]$Port = 18765,
    [switch]$SmokeTest
)

$ErrorActionPreference = 'Stop'
$hint = 'Specify -Python with the full path to a verified base Python executable.'
if ([string]::IsNullOrWhiteSpace($Python)) { throw "Missing Python. $hint" }
# Use one application only. Never try the next PATH candidate if this one fails.
$path = $Python
if ($Python -notmatch '[\\/:]') {
    $command = Get-Command -Name ([WildcardPattern]::Escape($Python)) -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $command) { throw "Python not found. $hint" }
    $path = $command.Source
}
$program = Get-Item -LiteralPath $path -ErrorAction SilentlyContinue
if ($program -isnot [System.IO.FileInfo] -or $program.Extension -ne '.exe' -or
    $program.FullName -match '\\Microsoft\\WindowsApps\\') {
    throw "Python unavailable or a Store alias. $hint"
}
# Reject obvious selection errors before invoking anything. The adapter verifies the interpreter itself.
$info = $program.VersionInfo
if ($program.Name -eq 'pythonw.exe' -or $info.OriginalFilename -eq 'pythonw.exe') {
    throw "The test requires the console version of Python. $hint"
}
$identity = "$($info.ProductName) $($info.FileDescription) $($info.OriginalFilename)".Trim()
if (-not $identity) { $identity = $program.Name }
if ($identity -notmatch 'python|pypy') { throw "The selected program is not identifiable as Python. $hint" }
$arguments = @('-X', 'utf8', '-u', '-B', (Join-Path $PSScriptRoot 'tools\timeout_test_environment.py'),
               '--expected-python', $program.FullName, '--port', "$Port")
if ($SmokeTest) { $arguments += '--smoke-test' }
try { & $program.FullName @arguments }
catch { throw "Could not run Python. $hint $($_.Exception.Message)" }
if ($LASTEXITCODE -ne 0) { throw "Test environment exited with code $LASTEXITCODE. See the preceding error." }
