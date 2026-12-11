# Windows PowerShell 5.1 test of install.ps1's Install-Python retry (see docs/windows.md). Runs install.ps1 -StopAfter 2 with RELATE_TEST_NO_PYTHON=1 and
# RELATE_TEST_PYTHON_INSTALLER=<stand-in>, in a scratch LOCALAPPDATA and TEMP, three times. The real `$null` exit code of Start-Process cannot be forced here.
$ErrorActionPreference = 'Stop'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$root = Join-Path $env:RUNNER_TEMP 'pyinst'
Remove-Item $root -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $root | Out-Null
$fake = Join-Path $root 'fake-python.exe'
Add-Type -OutputAssembly $fake -OutputType ConsoleApplication -TypeDefinition (Get-Content -Raw (Join-Path $PSScriptRoot 'fake-python.cs'))
if (-not (Test-Path $fake)) { throw 'fake python.exe was not built' }

function Run-Case([string]$Name, [string]$Installer) {
    $d = Join-Path $root $Name
    New-Item -ItemType Directory -Force (Join-Path $d 'local'), (Join-Path $d 'temp') | Out-Null
    $env:LOCALAPPDATA = Join-Path $d 'local'; $env:TEMP = Join-Path $d 'temp'; $env:TMP = $env:TEMP
    $env:RELATE_TEST_NO_PYTHON = '1'; $env:FAKE_PYTHON = $fake
    $env:RELATE_TEST_PYTHON_INSTALLER = Join-Path $PSScriptRoot $Installer
    $out = (& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo 'install.ps1') -StopAfter 2 2>&1 | ForEach-Object { "$_" }) -join "`n"
    $calls = @(Get-Content (Join-Path $d 'local\installer-calls.txt'))
    Write-Host "--- $Name (exit $LASTEXITCODE) ---"; Write-Host $out; Write-Host "calls: $($calls -join ' | ')"
    return [pscustomobject]@{ Exit = $LASTEXITCODE; Out = $out; Calls = $calls; Temp = (Join-Path $d 'temp') }
}
$bad = @()
function Expect([bool]$Cond, [string]$Text) { if (-not $Cond) { $script:bad += $Text; Write-Host "FAILED: $Text" } }

$r = Run-Case 'ok' 'installer-ok.cmd'
Expect ($r.Exit -eq 0) 'ok: install.ps1 exits 0'
Expect ($r.Calls.Count -eq 1 -and $r.Calls[0] -notmatch '/log') 'ok: one run, no /log'
Expect ($r.Out -match 'Python is installed') 'ok: says Python is installed'

$r = Run-Case 'retry' 'installer-fails-then-ok.cmd'
Expect ($r.Exit -eq 0) 'retry: install.ps1 exits 0'
Expect ($r.Calls.Count -eq 2 -and $r.Calls[0] -notmatch '/log' -and $r.Calls[1] -match '/log "') 'retry: second run has /log "<path>"'
Expect ($r.Out -match 'stopped with code 3' -and $r.Out -match 'Python is installed') 'retry: names code 3, then installs'

$r = Run-Case 'fails' 'installer-always-fails.cmd'
$log = Join-Path $r.Temp 'python-install.log'
Expect ($r.Exit -ne 0) 'fails: install.ps1 exits nonzero'
Expect ($r.Calls.Count -eq 2 -and $r.Calls[1] -match '/log') 'fails: tried twice, second with /log'
Expect ($r.Out -match 'code 5, twice' -and $r.Out.Contains($log)) 'fails: message names code 5 and the log path'
Expect (Test-Path $log) 'fails: the log is kept'
if ($bad.Count) { throw "$($bad.Count) check(s) failed: $($bad -join '; ')" }
Write-Host 'Install-Python retry checks passed.'
exit 0   # the last child run (the always-fails case) leaves $LASTEXITCODE at 1, which would otherwise become this step's result
