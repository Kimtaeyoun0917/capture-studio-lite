param(
    [Parameter(Mandatory = $true)][string]$SetupExe,
    [string]$Version = "1.1.2"
)

$ErrorActionPreference = "Stop"

function Assert-True($condition, [string]$message) {
    if (-not $condition) { throw "VERIFY FAILED: $message" }
}

function Invoke-SilentInstall([string]$exe, [string]$dir) {
    $argList = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/DIR=`"$dir`"")
    $p = Start-Process -FilePath $exe -ArgumentList $argList -PassThru
    if (-not $p.WaitForExit(240000)) {
        try { $p.Kill() } catch { }
        throw "installer timed out after 240 s: $exe"
    }
    return $p.ExitCode
}

function Invoke-SilentUninstall([string]$dir) {
    $uninst = Join-Path $dir "unins000.exe"
    if (Test-Path $uninst) {
        $p = Start-Process -FilePath $uninst -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") -PassThru
        if (-not $p.WaitForExit(120000)) {
            try { $p.Kill() } catch { }
            throw "uninstaller timed out after 120 s: $uninst"
        }
        Assert-True ($p.ExitCode -eq 0) "uninstaller exit code $($p.ExitCode)"
        for ($i = 0; $i -lt 30 -and (Test-Path $dir); $i++) { Start-Sleep -Milliseconds 500 }
    }
}

function Get-RunValue() {
    try {
        return (Get-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "CaptureStudioLite" -ErrorAction Stop).CaptureStudioLite
    } catch {
        return $null
    }
}

function Get-UninstallEntry() {
    $entries = Get-ChildItem "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall" -ErrorAction SilentlyContinue |
        ForEach-Object { Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue } |
        Where-Object { $_.DisplayName -eq "Capture Studio Lite" }
    return $entries
}

function Show-CrashDiagnostics {
    Start-Sleep -Milliseconds 1500
    try {
        $events = Get-WinEvent -FilterHashtable @{LogName = 'Application'} -MaxEvents 80 -ErrorAction Stop | Where-Object { $_.Message -match 'CaptureStudioLite' }
        if ($events) {
            $events | Select-Object -First 3 | ForEach-Object { Write-Host ("EVENTLOG[{0}] {1} id={2}: {3}" -f $_.TimeCreated, $_.ProviderName, $_.Id, ($_.Message -replace "`r?`n", " | ")) }
        }
    } catch { }
    try {
        $dumpDir = Join-Path $env:RUNNER_TEMP "csl_dumps"
        $dumps = Get-ChildItem $dumpDir -Filter *.dmp -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending
        if ($dumps) {
            Write-Host ("DUMP: " + $dumps[0].FullName)
            python (Join-Path $PSScriptRoot "parse_minidump.py") $dumps[0].FullName
        }
    } catch { }
}

function Invoke-SelfTest([string]$exePath, [string]$outFile) {
    $lastError = ""
    # Qt 5.15's QApplication constructor intermittently dies with 0xC0000005 in the headless
    # CI session before any app code executes; retry with fresh processes (alternating the two
    # Qt platform plugins we ship). A real app failure fails on every attempt.
    foreach ($attempt in 1..6) {
        $platform = if ($attempt % 2) { "windows" } else { "minimal" }
        if (Test-Path $outFile) { Remove-Item $outFile -Force }
        $env:QT_QPA_PLATFORM = $platform
        try {
            $p = Start-Process -FilePath $exePath -ArgumentList @("--self-test", "--self-test-out=$outFile") -PassThru -NoNewWindow
            if (-not $p.WaitForExit(45000)) {
                try { $p.Kill() } catch { }
                Show-CrashDiagnostics
                Assert-True $false "self-test timed out after 45 s on $platform (attempt $attempt): $exePath"
            }
            $code = $p.ExitCode
        } finally {
            Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
        }
        $detail = ""
        if (Test-Path $outFile) { $detail = (Get-Content $outFile -Raw -Encoding UTF8) }
        if ($code -ne 0) {
            $lastError = "self-test exit code $code on $platform (attempt $attempt) for $exePath :: $detail"
            Write-Host $lastError
            if (Test-Path ($outFile + ".trace")) { Write-Host ("TRACE: " + (Get-Content ($outFile + ".trace") -Raw -Encoding UTF8)) }
            if ($attempt -le 2) { Show-CrashDiagnostics }
            continue
        }
        if (-not (Test-Path $outFile)) {
            $lastError = "self-test result file missing on ${platform} (attempt $attempt): $outFile"
            continue
        }
        $result = Get-Content $outFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($result.ok -ne $true) {
            $lastError = "self-test not ok on ${platform} (attempt $attempt): $($result.error) :: $detail"
            continue
        }
        Write-Host ("Self-test OK ({0}, platform={1}, attempt={2})" -f (Split-Path -Leaf $exePath), $platform, $attempt)
        return $result
    }
    Assert-True $false $lastError
}

function Get-CaptureStudioVisibleWindows {
    # Visible top-level windows owned by any running CaptureStudioLite process (expected: none at startup).
    if (-not ("CslWindowProbe" -as [type])) {
        Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class CslWindowProbe {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int max);
    public static List<string> VisibleWindows(int[] pids) {
        var wanted = new HashSet<uint>();
        foreach (var p in pids) wanted.Add((uint)p);
        var found = new List<string>();
        EnumWindows((h, l) => {
            uint pid; GetWindowThreadProcessId(h, out pid);
            if (wanted.Contains(pid) && IsWindowVisible(h)) {
                var sb = new StringBuilder(256);
                GetWindowText(h, sb, sb.Capacity);
                found.Add(pid + ":" + sb.ToString());
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@
    }
    $pids = @(Get-Process -Name "CaptureStudioLite" -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
    if ($pids.Count -eq 0) { return @() }
    return @([CslWindowProbe]::VisibleWindows([int[]]$pids))
}

function Wait-CaptureStudioExit([int]$TimeoutMs = 5000) {
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Name "CaptureStudioLite" -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 150
    }
}

function Invoke-PlainStartup([string]$exePath, [string]$label) {
    # Simulates a user double-clicking the installed EXE: no arguments, native windows Qt platform,
    # silent tray start (no visible launcher window, no window_shown trace) and the event loop stays alive.
    $trace = Join-Path $env:RUNNER_TEMP ("csl_plain_verify_" + $label + ".txt")
    if (Test-Path $trace) { Remove-Item $trace -Force }
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $exePath
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = Split-Path -Parent $exePath
    $psi.EnvironmentVariables["CSL_STARTUP_TRACE"] = $trace
    $p = [System.Diagnostics.Process]::Start($psi)
    $exited = $p.WaitForExit(12000)
    if ($exited) {
        Write-Host ("PLAIN[{0}] exited early: {1}" -f $label, $p.ExitCode)
        Show-CrashDiagnostics
        $startupLog = Join-Path $env:LOCALAPPDATA "CaptureStudioLite\startup.log"
        if (Test-Path $startupLog) { Write-Host ("startup.log: " + ((Get-Content $startupLog -Raw -Encoding UTF8) -replace "`r?`n", " | ")) }
        Assert-True $false ("plain startup exited early for $label (exit code {0})" -f $p.ExitCode)
    }
    $visibleWindows = @(Get-CaptureStudioVisibleWindows)
    try { $p.Kill($true) } catch { try { $p.Kill() } catch { } }
    try { $p.WaitForExit(5000) | Out-Null } catch { }
    Wait-CaptureStudioExit
    Start-Sleep -Milliseconds 500
    $tr = @()
    if (Test-Path $trace) { $tr = @(Get-Content $trace -Encoding UTF8) }
    Write-Host ("PLAIN[{0}] alive visible_windows={1} trace: {2}" -f $label, $visibleWindows.Count, ($tr -join " > "))
    Assert-True ($visibleWindows.Count -eq 0) ("plain startup for $label showed a visible window (expected silent tray start): " + ($visibleWindows -join ", "))
    Assert-True (-not ($tr -contains "window_shown")) "plain startup for $label showed the launcher window (window_shown)"
    Assert-True ([bool]($tr | Where-Object { $_ -like "tray_started*" })) "plain startup for $label never reached tray_started"
    Assert-True ([bool]($tr | Where-Object { $_ -like "tray_started*window_visible=0*" })) "plain startup for $label reported a visible launcher window"
    Assert-True ([bool]($tr | Where-Object { $_ -like "qapp_created:windows*" })) "plain startup for $label did not use the windows Qt platform"
}

$setupFull = (Resolve-Path $SetupExe).Path
$setupLen = (Get-Item $setupFull).Length
Write-Host "Verifying installer: $setupFull ($setupLen bytes)"

# ---------- Test A: clean silent install -> shortcuts / startup / uninstall entry / self-test / uninstall ----------
$dirA = Join-Path $env:RUNNER_TEMP "csl_verify_clean"
if (Test-Path $dirA) { Remove-Item -Recurse -Force $dirA }
Remove-Item "$env:LOCALAPPDATA\CaptureStudioLite" -Recurse -Force -ErrorAction SilentlyContinue

$code = Invoke-SilentInstall $setupFull $dirA
Assert-True ($code -eq 0) "clean install exit code $code"
Assert-True (Test-Path (Join-Path $dirA "CaptureStudioLite.exe")) "CaptureStudioLite.exe missing"
Assert-True (Test-Path (Join-Path $dirA "_internal")) "_internal folder missing (should be a --onedir install)"
Assert-True (Test-Path (Join-Path $dirA "capture_studio.ico")) "capture_studio.ico missing"
$tpl = Join-Path $dirA "SetupTemplate.exe"
Assert-True (Test-Path $tpl) "SetupTemplate.exe (export template) missing"
Assert-True ((Get-FileHash $tpl).Hash -eq (Get-FileHash $setupFull).Hash) "SetupTemplate.exe differs from Setup exe"

$runVal = Get-RunValue
Assert-True ($runVal -eq "`"$(Join-Path $dirA 'CaptureStudioLite.exe')`"") "HKCU Run value unexpected: '$runVal'"

$desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Capture Studio Lite.lnk"
Assert-True (Test-Path $desktopLnk) "desktop shortcut missing: $desktopLnk"
$startMenuLnk = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Capture Studio Lite\Capture Studio Lite.lnk"
Assert-True (Test-Path $startMenuLnk) "Start Menu shortcut missing: $startMenuLnk"

$uninstallEntries = Get-UninstallEntry
Assert-True ($uninstallEntries) "uninstall entry (Settings > Apps) missing"
Assert-True (($uninstallEntries | Where-Object { $_.DisplayVersion -eq $Version })) "DisplayVersion is not $Version"

$resultA = Invoke-SelfTest (Join-Path $dirA "CaptureStudioLite.exe") (Join-Path $env:RUNNER_TEMP "csl_selftest_installed_clean.json")
Write-Host ("Self-test checks: " + ($resultA.checks -join ", "))
Invoke-PlainStartup (Join-Path $dirA "CaptureStudioLite.exe") "installed_clean"
Write-Host "Test A plain startup (installed EXE, double-click path): PASS"

Invoke-SilentUninstall $dirA
Assert-True (-not (Test-Path $dirA)) "install dir still exists after uninstall: $dirA"
Assert-True (-not (Test-Path $desktopLnk)) "desktop shortcut still exists after uninstall"
Assert-True (-not (Test-Path $startMenuLnk)) "Start Menu shortcut still exists after uninstall"
Assert-True ($null -eq (Get-RunValue)) "HKCU Run value still exists after uninstall"
Assert-True (-not (Get-UninstallEntry)) "uninstall registry entry still exists after uninstall"
Write-Host "Test A (clean install / shortcuts / startup / uninstall entry / self-test / uninstall): PASS"

# ---------- Test B: embedded backup payload appended to the Setup EXE ----------
$backupSetup = Join-Path $env:RUNNER_TEMP "CaptureStudioLite_Setup_verify_backup.exe"
$payload = @{
    version = 2
    settings = @{
        auto_save = $false
        auto_save_dir = "C:\Users\nonexistent_other_pc\Documents\CaptureStudioLite\Captures"
        editor_prefs = @{ pen_width = 7; blur_strength = 14 }
        global_hotkeys = @{ fixed_capture = "Ctrl+Alt+1"; freeform_capture = "Ctrl+Alt+2"; open_history = "Ctrl+Alt+3" }
    }
    presets = @( @{ name = "VerifyPreset"; width = 777; height = 555 } )
}
$json = $payload | ConvertTo-Json -Depth 6 -Compress
$startTag = "`n###CAPTURESTUDIOLITE_BACKUP_START###"
$endTag = "###CAPTURESTUDIOLITE_BACKUP_END###"
$allBytes = [System.IO.File]::ReadAllBytes($setupFull)
$fs = [System.IO.File]::Open($backupSetup, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write)
try {
    $fs.Write($allBytes, 0, $allBytes.Length)
    $tagBytes = [System.Text.Encoding]::ASCII.GetBytes($startTag)
    $fs.Write($tagBytes, 0, $tagBytes.Length)
    $jsonBytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $fs.Write($jsonBytes, 0, $jsonBytes.Length)
    $endBytes = [System.Text.Encoding]::ASCII.GetBytes($endTag)
    $fs.Write($endBytes, 0, $endBytes.Length)
} finally {
    $fs.Close()
}

$dirB = Join-Path $env:RUNNER_TEMP "csl_verify_backup"
if (Test-Path $dirB) { Remove-Item -Recurse -Force $dirB }
Remove-Item "$env:LOCALAPPDATA\CaptureStudioLite" -Recurse -Force -ErrorAction SilentlyContinue

$code = Invoke-SilentInstall $backupSetup $dirB
Assert-True ($code -eq 0) "backup-payload install exit code $code (appending backup bytes must not break the Inno installer)"

$settingsPath = Join-Path $env:LOCALAPPDATA "CaptureStudioLite\settings.json"
Assert-True (Test-Path $settingsPath) "settings.json was not restored: $settingsPath"
$settings = Get-Content $settingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
Assert-True ($settings.auto_save -eq $false) "restored auto_save expected false, got $($settings.auto_save)"
Assert-True ($settings.editor_prefs.pen_width -eq 7) "restored editor_prefs.pen_width expected 7, got $($settings.editor_prefs.pen_width)"
Assert-True ($settings.editor_prefs.blur_strength -eq 14) "restored editor_prefs.blur_strength expected 14"
Assert-True ($settings.global_hotkeys.fixed_capture -eq "Ctrl+Alt+1") "restored global hotkey expected Ctrl+Alt+1, got $($settings.global_hotkeys.fixed_capture)"
$expectedDir = Join-Path $env:USERPROFILE "Documents\CaptureStudioLite\Captures"
Assert-True ($settings.auto_save_dir -eq $expectedDir) "foreign auto_save_dir was not reset to $expectedDir (got $($settings.auto_save_dir))"

$dbPath = Join-Path $env:LOCALAPPDATA "CaptureStudioLite\capture_studio_lite.db"
$presetCount = & python -c "import sqlite3, sys; con = sqlite3.connect(sys.argv[1]); print(con.execute('select count(*) from Presets where width=777 and height=555').fetchone()[0])" $dbPath
Assert-True ([int]$presetCount -eq 1) "backup preset (777x555) not restored into SQLite DB (count=$presetCount)"

$resultB = Invoke-SelfTest (Join-Path $dirB "CaptureStudioLite.exe") (Join-Path $env:RUNNER_TEMP "csl_selftest_installed_backup.json")
Write-Host ("Self-test checks (after backup restore): " + ($resultB.checks -join ", "))

Invoke-SilentUninstall $dirB
Remove-Item "$env:LOCALAPPDATA\CaptureStudioLite" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $backupSetup -Force -ErrorAction SilentlyContinue
Write-Host "Test B (embedded backup restore via appended payload): PASS"

# ---------- Test C: portable onefile EXE ----------
$portable = Join-Path (Split-Path -Parent $PSScriptRoot) "release\CaptureStudioLite.exe"
if (Test-Path $portable) {
    $resultC = Invoke-SelfTest $portable (Join-Path $env:RUNNER_TEMP "csl_selftest_portable.json")
    Write-Host ("Self-test checks (portable onefile): " + ($resultC.checks -join ", "))
    Write-Host "Test C (portable onefile self-test): PASS"
}

Write-Host "ALL INSTALLER VERIFICATIONS PASSED"
exit 0
