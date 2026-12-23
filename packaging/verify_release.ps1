param(
    [Parameter(Mandatory = $true)][string]$SetupExe,
    [string]$Version = "1.1.0"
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

function Invoke-SelfTest([string]$exePath, [string]$outFile) {
    if (Test-Path $outFile) { Remove-Item $outFile -Force }
    # Native 'windows' platform plugin (what end users run); the Qt 5.15 offscreen plugin can crash on Windows CI runners.
    $env:QT_QPA_PLATFORM = "windows"
    try {
        $p = Start-Process -FilePath $exePath -ArgumentList @("--self-test", "--self-test-out=$outFile") -PassThru -NoNewWindow
        if (-not $p.WaitForExit(90000)) {
            try { $p.Kill() } catch { }
            throw "self-test timed out after 90 s: $exePath"
        }
        $code = $p.ExitCode
    } finally {
        Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
    }
    if ($code -ne 0) {
        try {
            Get-WinEvent -FilterHashtable @{LogName = 'Application'; ProviderName = 'Application Error'} -MaxEvents 3 -ErrorAction Stop | ForEach-Object {
                Write-Host ("EVENTLOG: " + ($_.Message -replace "`r?`n", " | "))
            }
        } catch { }
        $detail = ""
        if (Test-Path $outFile) { $detail = (Get-Content $outFile -Raw -Encoding UTF8) }
        Assert-True $false "self-test exit code $code for $exePath :: $detail"
    }
    Assert-True (Test-Path $outFile) "self-test result file missing: $outFile"
    $result = Get-Content $outFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($result.ok -ne $true) {
        $detail = (Get-Content $outFile -Raw -Encoding UTF8)
        Assert-True $false "self-test not ok: $($result.error) :: $detail"
    }
    return $result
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
$startTag = "\n###CAPTURESTUDIOLITE_BACKUP_START###"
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
