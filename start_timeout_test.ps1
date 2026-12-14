param(
    [string]$Python = 'E:\Python\python.exe',
    [ValidateRange(1024, 65535)][int]$Port = 18765,
    [switch]$SmokeTest
)

$ErrorActionPreference = 'Stop'
$command = Get-Command $Python -CommandType Application -ErrorAction Stop
$arguments = @('-X', 'utf8', '-u', '-B', (Join-Path $PSScriptRoot 'tools\timeout_test_environment.py'), '--port', "$Port")
if ($SmokeTest) { $arguments += '--smoke-test' }
& $command.Source @arguments
if ($LASTEXITCODE -ne 0) { throw "Test environment exited with code $LASTEXITCODE" }
