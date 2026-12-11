# One-line install of the All-Nighter kit on Windows: gets Python 3.12 (if there is none), checks git, gets the repo, runs setup.cmd and installs the release's Windows app. No administrator rights, nothing system-wide. Safe to run twice. Guide: docs/windows.md.
#   irm https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.ps1 | iex
#   .\install.ps1 [-Dry] [-StopAfter N]                                                       (from a clone)
# Run as a file from inside a git checkout of this project (and RELATE_DIR not set), it uses that checkout as it is: no download, no update.
# Environment: RELATE_REPO_URL, RELATE_REF, RELATE_DIR; RELATE_DRY=1 and RELATE_STOP_AFTER=N do what -Dry and -StopAfter do (for the one-line form). RELATE_TEST_NO_PYTHON=1 is for tests only: it acts as if no Python were installed. RELATE_TEST_PYTHON_INSTALLER=<path> is for tests only: step 2 runs that program instead of the downloaded installer.
# It writes only inside RELATE_DIR (default $HOME\All-Nighter), Python's own per-user folder and the temp folder.
param([switch]$Dry, [int]$StopAfter = 0)
& {
# Everything below runs inside & { }, so that run through `iex` it leaves nothing behind in the person's PowerShell session: the settings and variables are the block's own, and the process-wide ones (TLS, DO_NOT_TRACK, PATH) are put back at the end.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$oldTls = $null; $oldDoNotTrack = $env:DO_NOT_TRACK; $oldPath = $env:PATH
try { $oldTls = [Net.ServicePointManager]::SecurityProtocol; [Net.ServicePointManager]::SecurityProtocol = $oldTls -bor [Net.SecurityProtocolType]::Tls12 } catch { }
$env:DO_NOT_TRACK = '1'

$RepoUrl = if ($env:RELATE_REPO_URL) { $env:RELATE_REPO_URL } else { 'https://github.com/youjonathan/relate-hackathon.git' }
$Ref = if ($env:RELATE_REF) { $env:RELATE_REF } else { 'main' }
$Dir = if ($env:RELATE_DIR) { $env:RELATE_DIR } else { Join-Path $HOME 'All-Nighter' }
if ($env:RELATE_DRY -eq '1') { $Dry = $true }
if ($StopAfter -eq 0 -and $env:RELATE_STOP_AFTER) { $StopAfter = [int]$env:RELATE_STOP_AFTER }

# Python 3.12.10: the last 3.12 release with a Windows installer. The SHA256 is of python.org's python-3.12.10-amd64.exe (its MD5, 5eddb0b6f12c852725de071ae681dde4, is the one on python.org's release page).
$PythonVersion = '3.12.10'
$PythonUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe"
$PythonSha256 = '67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb'
$TotalSteps = 6
$State = @{ Step = 0; StepName = ''; Clock = [Diagnostics.Stopwatch]::StartNew(); LocalCheckout = $false; PythonExe = '' }

if (-not $env:RELATE_DIR -and $PSScriptRoot) {
    $here = $PSScriptRoot
    if ((Test-Path (Join-Path $here 'install.ps1')) -and (Test-Path (Join-Path $here 'setup.cmd')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
        $top = (& git -C $here rev-parse --show-toplevel 2>$null)
        if ($top -and ([IO.Path]::GetFullPath(($top -replace '/', '\')).TrimEnd('\') -ieq [IO.Path]::GetFullPath($here).TrimEnd('\'))) {
            $Dir = $here
            $State.LocalCheckout = $true
        }
    }
}

function Say([string]$Text) { Write-Host $Text }
function Die([string]$Text) { throw "Stopped: $Text" }
function Elapsed { [int]$State.Clock.Elapsed.TotalSeconds }
function Start-Step([string]$Text) {
    $State.Step++
    $State.StepName = $Text
    Say ''
    Say "Step $($State.Step) of $TotalSteps ($(Elapsed) s so far): $Text"
}
function Test-Stop {   # -StopAfter N: for tests and for trying the first steps without the rest
    if ($StopAfter -gt 0 -and $State.Step -ge $StopAfter) {
        Say ''
        Say "Stopped after step $($State.Step) as asked (-StopAfter). Total time: $(Elapsed) s."
        return $true
    }
    return $false
}

# Runs a program, keeps its output (stderr dropped), and never lets a note on stderr stop the script.
function Invoke-Quiet([string]$Exe, [string[]]$ArgList) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @ArgList 2>$null
        $code = $LASTEXITCODE
    } catch {
        $out = ''
        $code = 1
    } finally {
        $ErrorActionPreference = $old
    }
    return [pscustomobject]@{ Code = $code; Out = (($out | ForEach-Object { "$_" }) -join "`n").Trim() }
}
# Runs git with its own words shown; true when it succeeded.
function Invoke-Git([string[]]$ArgList) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & git @ArgList 2>&1 | ForEach-Object { Write-Host "$_" }
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $old
    }
}

# --- 1 -----------------------------------------------------------------------
function Test-Windows {
    if ([Environment]::OSVersion.Platform -ne 'Win32NT') { Die 'this installer is for Windows. Open docs/windows.md for what to do instead.' }
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if ([Environment]::OSVersion.Version.Major -lt 10) { Die 'this installer needs Windows 10 or newer.' }
    switch ($arch) {
        'AMD64' { Say "  This is Windows on a 64-bit Intel or AMD processor." }
        'ARM64' { Say "  This is Windows on an ARM processor; it runs the 64-bit Intel build of everything here under Windows' own emulation." }
        default { Die "this computer's processor ($arch) is not one the installer knows. It needs 64-bit Windows 10 or newer." }
    }
}

# --- 2 -----------------------------------------------------------------------
# The python.exe path of a Python 3.11 to 3.13 reached by `Exe PreArgs`, or ''.
function Find-Python([string]$Exe, [string[]]$PreArgs) {
    if (-not (Get-Command $Exe -ErrorAction SilentlyContinue)) { return '' }
    $code = 'import sys; sys.exit(1) if not ((3, 11) <= sys.version_info[:2] <= (3, 13)) else print(sys.executable)'
    $r = Invoke-Quiet $Exe ($PreArgs + @('-c', $code))
    if ($r.Code -eq 0 -and $r.Out -and (Test-Path $r.Out)) { return $r.Out }
    return ''
}
function Find-AnyPython {
    if ($env:RELATE_TEST_NO_PYTHON -eq '1') { return '' }   # test-only: act as if no Python is installed, so the download branch runs
    $found = Find-Python 'py' @('-3.12')
    if (-not $found) { $found = Find-Python 'py' @('-3.13') }
    if (-not $found) { $found = Find-Python 'py' @('-3.11') }
    if (-not $found) {
        $own = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if (Test-Path $own) { $found = Find-Python $own @() }
    }
    if (-not $found) {
        $cmd = Get-Command python -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -and ($cmd.Source -notlike '*\WindowsApps\*')) { $found = Find-Python 'python' @() }
    }
    return $found
}
# Runs python.org's installer and returns its exit code, or $null when Windows gave none. `-Wait -PassThru` can hand back a process whose ExitCode is empty (the handle was not held), so the handle is taken first and the wait is done on it.
function Invoke-PythonInstaller([string]$Exe, [string[]]$ExtraArgs) {
    $argList = @('/quiet', 'InstallAllUsers=0', 'InstallLauncherAllUsers=0', 'AssociateFiles=0', 'Shortcuts=0', 'PrependPath=0', 'Include_launcher=0', 'Include_test=0') + @($ExtraArgs | Where-Object { $_ })
    $p = Start-Process -FilePath $Exe -ArgumentList $argList -PassThru
    $null = $p.Handle
    $p.WaitForExit()
    return $p.ExitCode
}
function Install-Python {
    $found = Find-AnyPython
    if ($found) { Say "  Python is already here ($found)."; $State.PythonExe = $found; return }
    $own = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if ($env:RELATE_TEST_PYTHON_INSTALLER) {   # test-only: run this program instead of the downloaded installer (no download, no checksum)
        $exe = $env:RELATE_TEST_PYTHON_INSTALLER
        Say "  (test: running $exe instead of python.org's installer.)"
    } else {
        Say "  Downloading Python $PythonVersion from python.org (about 27 MB)."
        $exe = Join-Path ([IO.Path]::GetTempPath()) "relate-python-$PythonVersion-amd64.exe"
        Remove-Item $exe -Force -ErrorAction SilentlyContinue
        try { Invoke-WebRequest -UseBasicParsing -Uri $PythonUrl -OutFile $exe } catch { Die "could not download Python from python.org. Check the internet connection, then paste the line again." }
        $got = (Get-FileHash -Algorithm SHA256 -Path $exe).Hash.ToLower()
        if ($got -ne $PythonSha256) {
            Remove-Item $exe -Force -ErrorAction SilentlyContinue
            Die "the downloaded Python does not match its pinned checksum, so it was deleted and not run. Paste the line again; if it repeats, stop and tell whoever sent you this."
        }
        Say "  Checked Python against its pinned checksum. Installing it for this user only (no administrator window; about a minute)."
    }
    $log = Join-Path ([IO.Path]::GetTempPath()) 'python-install.log'
    $code = Invoke-PythonInstaller $exe @()
    # No exit code at all counts as success only when the installer's python.exe is there.
    $ok = ($code -eq 0) -or (($null -eq $code) -and (Test-Path $own))
    if (-not $ok) {
        $what = if ($null -eq $code) { 'no exit code' } else { "code $code" }
        Say "  Python's installer stopped with $what. Trying once more, this time keeping a log in $log."   # stand-in words (picks page)
        $code = Invoke-PythonInstaller $exe @('/log', "`"$log`"")
        $ok = ($code -eq 0) -or (($null -eq $code) -and (Test-Path $own))
    }
    if (-not $env:RELATE_TEST_PYTHON_INSTALLER) { Remove-Item $exe -Force -ErrorAction SilentlyContinue }
    if (-not $ok) {
        $what = if ($null -eq $code) { 'no exit code' } else { "code $code" }
        Die "Python's installer stopped with $what, twice. Its log is $log. Install Python 3.12 yourself from python.org, then paste the line again."   # stand-in words (picks page)
    }
    $found = Find-Python $own @()
    if (-not $found) { Die "Python was installed but cannot be found in $env:LOCALAPPDATA\Programs\Python\Python312." }
    $State.PythonExe = $found
    Say "  Python is installed ($found)."
}

# --- 3 -----------------------------------------------------------------------
function Test-Git {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Die "git is missing. Install Git for Windows from https://git-scm.com/download/win (Claude Code needs it too), then paste the line again."
    }
    Say "  git is already on this computer ($((Get-Command git).Source))."
}

# --- 4 -----------------------------------------------------------------------
function Get-GitText([string[]]$ArgList) { (Invoke-Quiet 'git' $ArgList).Out }
function Normalize-Url([string]$Url) { ($Url -replace '/+$', '') -replace '\.git$', '' }
function Get-Repo {
    if (Test-Path (Join-Path $Dir '.git')) {
        $gd = Get-GitText @('-C', $Dir, 'rev-parse', '--absolute-git-dir')
        $cd = Get-GitText @('-C', $Dir, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        $linked = ($gd -and $cd -and ($gd -ne $cd))
        foreach ($n in '.venv', '.tools') {
            $item = Get-Item (Join-Path $Dir $n) -Force -ErrorAction SilentlyContinue
            if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { $linked = $true }
        }
        if ($linked) { Die "$Dir is a git worktree, or its .venv or .tools is a link to another folder, so it was not set up (it would write into that other folder). Run install.ps1 from a normal clone, or set RELATE_DIR to a new folder." }
    }
    if ($State.LocalCheckout) {
        Say "  Using the project you ran this from ($Dir) as it is: nothing is downloaded or updated (to update it, run git pull in it yourself)."
        if (Get-GitText @('-C', $Dir, 'status', '--porcelain', '--untracked-files=no')) { Say "  It has changes of your own; they are set up as they are." }
        Say "  Project is at $(Get-GitText @('-C', $Dir, 'rev-parse', '--short', 'HEAD'))."
        return
    }
    if (-not (Test-Path $Dir)) {
        Say "  Downloading the project into $Dir"
        if (-not (Invoke-Git @('clone', '--quiet', $RepoUrl, $Dir))) { Die "could not download $RepoUrl. Check the internet connection, then paste the line again." }
    } elseif (Test-Path (Join-Path $Dir '.git')) {
        $origin = Get-GitText @('-C', $Dir, 'remote', 'get-url', 'origin')
        if (-not $origin -or (Normalize-Url $origin) -ne (Normalize-Url $RepoUrl)) { Die "the folder $Dir already exists and is not this project (its origin is '$origin'). Move it away or set RELATE_DIR to another folder." }
        if (Get-GitText @('-C', $Dir, 'status', '--porcelain', '--untracked-files=no')) { Die "the project in $Dir has changes of your own, so it was not updated. Save or undo them (git -C $Dir status shows them), then paste the line again." }
        Say "  The project is already in $Dir; updating it."
        if (-not (Invoke-Git @('-C', $Dir, 'fetch', '--quiet', '--tags', 'origin'))) { Die "could not fetch updates from $RepoUrl. Check the internet connection, then paste the line again." }
    } else {
        Die "the folder $Dir already exists and is not this project. Move it away or set RELATE_DIR to another folder."
    }
    $hasBranch = (Invoke-Quiet 'git' @('-C', $Dir, 'rev-parse', '-q', '--verify', "refs/remotes/origin/$Ref")).Code -eq 0
    if ($hasBranch) {
        if (-not ((Invoke-Quiet 'git' @('-C', $Dir, 'checkout', '--quiet', $Ref)).Code -eq 0)) {
            if (-not (Invoke-Git @('-C', $Dir, 'checkout', '--quiet', '-b', $Ref, "origin/$Ref"))) { Die "could not switch the project to '$Ref'." }
        }
        if (-not (Invoke-Git @('-C', $Dir, 'merge', '--quiet', '--ff-only', "origin/$Ref"))) { Die "$Dir has its own work on '$Ref' that cannot simply be brought up to date. Move the folder away or set RELATE_DIR to another folder." }
    } else {
        if (-not (Invoke-Git @('-C', $Dir, 'checkout', '--quiet', '--detach', $Ref))) { Die "the project has no version called '$Ref'." }
    }
    Say "  Project is at $(Get-GitText @('-C', $Dir, 'rev-parse', '--short', 'HEAD')) ($Ref)."
}

# --- 5 -----------------------------------------------------------------------
function Invoke-Setup {
    if ($State.PythonExe) { $env:PATH = (Split-Path $State.PythonExe) + ';' + $env:PATH }   # setup.cmd finds Python on the PATH when `py` is not there
    Say "  Running setup.cmd in $Dir (the project's packages and the Relate database program)."
    & (Join-Path $Dir 'setup.cmd')
    if ($LASTEXITCODE -ne 0) { Die "setup.cmd failed; the lines above say why. Paste the line again once that is fixed." }
}

# --- 6 -----------------------------------------------------------------------
# The Windows app: the unsigned NSIS installer that .github/workflows/release.yml attaches to a release's page as All-Nighter-Setup.exe
# and All-Nighter-Setup.exe.sha256 (the names desktop/update.js downloads too). It is downloaded for the release this kit is on (the
# release tag at its checkout, else the newest few release tags), checked against its SHA256 and run for this user only (NSIS /S /currentuser:
# no administrator window). A release with no Windows installer (or no release at all) is one line, not a failure.
$AppAsset = 'All-Nighter-Setup.exe'
function Get-TagKey([string]$Tag) { $n = $Tag.Substring(1).Split('.'); return [int]$n[0] * 1000000 + [int]$n[1] * 1000 + [int]$n[2] }   # v1.10.0 is newer than v1.9.0
function Get-ReleaseTags([string]$Dir) {   # release tags (vMAJOR.MINOR.PATCH): the highest one at this checkout, else the newest five
    $re = '^v\d+\.\d+\.\d+$'
    $at = @((Get-GitText @('-C', $Dir, 'tag', '--points-at', 'HEAD')) -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -match $re })
    if ($at.Count -gt 0) { return @($at | Sort-Object -Descending { Get-TagKey $_ } | Select-Object -First 1) }
    $all = @((Get-GitText @('-C', $Dir, 'tag', '--list', 'v*')) -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -match $re })
    return @($all | Sort-Object -Descending { Get-TagKey $_ } | Select-Object -First 5)
}
function Get-AppDownload([string]$Url, [string]$OutFile) {   # true when the file came down
    try { Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $OutFile; return $true } catch { Remove-Item $OutFile -Force -ErrorAction SilentlyContinue; return $false }
}
function Install-App {
    $slug = ((Normalize-Url $RepoUrl) -replace '^https?://github\.com/', '')
    $tags = @(Get-ReleaseTags $Dir)
    if ($tags.Count -eq 0) { Say "  This project has no release yet, so there is no Windows app to install."; return }   # stand-in words (picks page)
    $tmp = Join-Path ([IO.Path]::GetTempPath()) 'relate-app'
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $exe = Join-Path $tmp $AppAsset
    $sumFile = $exe + '.sha256'
    try {
        $got = ''
        foreach ($tag in $tags) {
            $base = "https://github.com/$slug/releases/download/$tag"
            Remove-Item $exe, $sumFile -Force -ErrorAction SilentlyContinue
            Say "  Looking for the Windows app of release $tag."
            if (-not (Get-AppDownload "$base/$AppAsset.sha256" $sumFile)) { continue }
            if (-not (Get-AppDownload "$base/$AppAsset" $exe)) { continue }
            $got = $tag
            break
        }
        if (-not $got) { Say "  No release of this project has a Windows app yet, so none was installed."; return }   # stand-in words (picks page)
        $want = @((Get-Content -Raw $sumFile) -split '\s+' | Where-Object { $_ })[0]
        $have = (Get-FileHash -Algorithm SHA256 -Path $exe).Hash.ToLower()
        if (-not $want -or $want.ToLower() -ne $have) { Die "the downloaded Windows app does not match its checksum, so it was deleted and not run. Paste the line again; if it repeats, stop and tell whoever sent you this." }
        Say "  Checked the Windows app ($got) against its checksum. Installing it for this user only (no administrator window)."
        Say "  The app is not signed by Microsoft. If Windows shows 'Windows protected your PC', click 'More info', then 'Run anyway'."   # stand-in words (picks page)
        $p = Start-Process -FilePath $exe -ArgumentList '/S', '/currentuser' -Wait -PassThru
        if ($p.ExitCode -ne 0) { Die "the Windows app's installer stopped with code $($p.ExitCode). Paste the line again; if it repeats, tell whoever sent you this." }
        Say "  The Windows app ($got) is installed. Open it from the Start menu."   # stand-in words (picks page)
    } finally {
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# --- main --------------------------------------------------------------------
function Main {
    if ($Dry) { Say 'Dry run: every step is listed, nothing is done.' }
    Start-Step 'Checking this is a Windows computer that can run the kit.'
    if (-not $Dry) { Test-Windows } else { Say '  (dry run: not done)' }
    if (Test-Stop) { return }
    Start-Step 'Getting Python 3.12 (one already here is used; otherwise python.org''s installer runs for this user only).'
    if (-not $Dry) { Install-Python } else { Say '  (dry run: not done)' }
    if (Test-Stop) { return }
    Start-Step 'Checking git is installed.'
    if (-not $Dry) { Test-Git } else { Say '  (dry run: not done)' }
    if (Test-Stop) { return }
    Start-Step "Getting the project into $Dir (or updating it; a project you ran this from is used as it is)."
    if (-not $Dry) { Get-Repo } else { Say '  (dry run: not done)' }
    if (Test-Stop) { return }
    Start-Step 'Running setup.cmd (makes the project''s .venv and downloads the relate program).'
    if (-not $Dry) { Invoke-Setup } else { Say '  (dry run: not done)' }
    if (Test-Stop) { return }
    Start-Step 'The Windows app (the release''s installer is downloaded, checked against its SHA256 and run for this user only; a release with none is skipped).'
    if (-not $Dry) { Install-App } else { Say '  (dry run: not done)' }
    if (Test-Stop) { return }
    Say ''
    if ($Dry) { Say '  (dry run: nothing was changed.)' }
    else {
        Say "  The kit is in $Dir, and setup is done."
        Say "  The rest of the Windows version is still being built, so there is nothing more to run yet."   # stand-in words (picks page)
        Say "  Total time: $(Elapsed) s."
    }
}

$failed = $false
try {
    Main
} catch {
    $failed = $true
    Write-Host ''
    Write-Host "$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Something went wrong during step $($State.Step) ($($State.StepName)). Read the lines above, fix what they say, then paste the same line again: it picks up where things are already done." -ForegroundColor Red
} finally {
    # Put back what this script changed in the person's session, also when Ctrl+C stops it.
    try { if ($null -ne $oldTls) { [Net.ServicePointManager]::SecurityProtocol = $oldTls } } catch { }
    if ($null -eq $oldDoNotTrack) { Remove-Item Env:DO_NOT_TRACK -ErrorAction SilentlyContinue } else { $env:DO_NOT_TRACK = $oldDoNotTrack }
    $env:PATH = $oldPath
}
# Run as a file the exit code says how it went; run through `iex` it never closes the person's window.
if ($failed -and $PSCommandPath) { exit 1 }
}
