param(
    [string]$Version = "",
    [switch]$SkipRelease
)

$ErrorActionPreference = "Stop"
# packaging/VERSION is the single source of truth for the release version (the workflow file passes the
# legacy -Version "1.1.0" because .github/workflows cannot be edited without the workflows scope).
$versionFile = Join-Path $PSScriptRoot "VERSION"
if (Test-Path $versionFile) {
    $fileVersion = (Get-Content $versionFile -Raw).Trim()
    if ($fileVersion) { $Version = $fileVersion }
}
if (-not $Version) { $Version = "1.1.3" }
Write-Host "Release version: $Version"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:CSL_SYSTEM_CRT_DIR = Join-Path $env:SystemRoot "System32"

# Enable local crash dumps so native crashes can be diagnosed from the CI log.
$script:dumpDir = Join-Path $env:RUNNER_TEMP "csl_dumps"
New-Item -ItemType Directory -Force -Path $script:dumpDir | Out-Null
try {
    $werKey = "HKLM:\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps\CaptureStudioLite.exe"
    New-Item -Path $werKey -Force | Out-Null
    Set-ItemProperty -Path $werKey -Name DumpFolder -Value $script:dumpDir -Type ExpandString
    Set-ItemProperty -Path $werKey -Name DumpType -Value 2 -Type DWord
    Set-ItemProperty -Path $werKey -Name DumpCount -Value 5 -Type DWord
} catch {
    Write-Host "Could not configure LocalDumps: $_"
}

function Show-CrashEventLog {
    Start-Sleep -Milliseconds 3000
    try {
        $events = Get-WinEvent -FilterHashtable @{LogName = 'Application'} -MaxEvents 80 -ErrorAction Stop | Where-Object { $_.Message -match 'CaptureStudioLite' -and $_.Message -notmatch 'v100_' }
        if ($events) {
            $events | Select-Object -First 4 | ForEach-Object { Write-Host ("EVENTLOG[{0}] {1} id={2}: {3}" -f $_.TimeCreated, $_.ProviderName, $_.Id, ($_.Message -replace "`r?`n", " | ")) }
        } else {
            Write-Host "No matching Application event log entries"
        }
    } catch {
        Write-Host "eventlog query failed: $_"
    }
    try {
        $dumps = Get-ChildItem $script:dumpDir -Filter *.dmp -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending
        if ($dumps) {
            $latest = $dumps[0].FullName
            Write-Host ("DUMP: " + $latest)
            python (Join-Path $PSScriptRoot "parse_minidump.py") $latest
        } else {
            Write-Host "No crash dump found in $script:dumpDir"
        }
    } catch {
        Write-Host "dump inspection failed: $_"
    }
}

function Run-Native([string]$Label, [scriptblock]$Block) {
    Write-Host "::group::$Label"
    & $Block
    $code = $LASTEXITCODE
    Write-Host "::endgroup::"
    if ($code -ne 0) { throw "$Label failed with exit code $code" }
}

# 1) Python dependencies
Run-Native "Install dependencies" {
    python -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { return }
    python -m pip install -r requirements.txt
}
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# 2) Build the app as onedir (installer payload: instant start, no _MEI extraction)
python packaging\qt_probe.py
Write-Host "Qt probe (before builds) exit=$LASTEXITCODE"
Run-Native "Build CaptureStudioLite (onedir, optimized)" {
    python -m PyInstaller --noconfirm --clean --distpath dist --workpath build/onedir packaging\CaptureStudioLite.spec
}
python packaging\qt_probe.py
Write-Host "Qt probe (after onedir build) exit=$LASTEXITCODE"

# 3) Build the portable onefile EXE
Write-Host "::group::Build CaptureStudioLite.exe (onefile portable, optimized)"
$env:CSL_ONEFILE = "1"
try {
    python -m PyInstaller --noconfirm --clean --distpath dist_portable --workpath build/onefile packaging\CaptureStudioLite.spec
    $oneCode = $LASTEXITCODE
} finally {
    Remove-Item Env:CSL_ONEFILE -ErrorAction SilentlyContinue
}
Write-Host "::endgroup::"
if ($oneCode -ne 0) { throw "onefile build failed with exit code $oneCode" }

# 4) Build outputs summary
$onedirDir = Join-Path $Root "dist\CaptureStudioLite"
$onedirExe = Join-Path $onedirDir "CaptureStudioLite.exe"
$portableExe = Join-Path $Root "dist_portable\CaptureStudioLite.exe"
if (-not (Test-Path $onedirExe)) { throw "Missing $onedirExe" }
if (-not (Test-Path $portableExe)) { throw "Missing $portableExe" }
$distDirSize = (Get-ChildItem $onedirDir -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("onedir payload: {0:N0} bytes ({1:N2} MB)" -f $distDirSize, ($distDirSize / 1MB))
Write-Host ("portable exe:   {0:N0} bytes ({1:N2} MB)" -f (Get-Item $portableExe).Length, ((Get-Item $portableExe).Length / 1MB))

function Invoke-SelfTestWithTimeout([string]$ExePath, [string]$OutFile, [int]$TimeoutSec = 45) {
    $lastError = ""
    # Qt 5.15's QApplication constructor intermittently dies with 0xC0000005 in the headless
    # CI session (seen on every platform plugin and also with the unmodified v1.0.0 build).
    # Each attempt is a fresh process; the crash happens before any application code runs.
    foreach ($attempt in 1..6) {
        $platform = if ($attempt % 2) { "windows" } else { "minimal" }
        if (Test-Path $OutFile) { Remove-Item $OutFile -Force }
        $env:QT_QPA_PLATFORM = $platform
        try {
            $p = Start-Process -FilePath $ExePath -ArgumentList @("--self-test", "--self-test-out=$OutFile") -PassThru -NoNewWindow
            if (-not $p.WaitForExit($TimeoutSec * 1000)) {
                try { $p.Kill() } catch { }
                Show-CrashEventLog
                throw "self-test timed out after $TimeoutSec s on ${platform} (attempt $attempt): $ExePath"
            }
            $code = $p.ExitCode
        } finally {
            Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
        }
        $detail = ""
        if (Test-Path $OutFile) { $detail = (Get-Content $OutFile -Raw -Encoding UTF8) }
        if ($code -ne 0) {
            $lastError = "self-test exit code ${code} on ${platform} (attempt $attempt): $ExePath :: $detail"
            Write-Host $lastError
            if (Test-Path ($OutFile + ".trace")) { Write-Host ("TRACE: " + (Get-Content ($OutFile + ".trace") -Raw -Encoding UTF8)) }
            if ($attempt -le 2) { Show-CrashEventLog }
            continue
        }
        if (-not (Test-Path $OutFile)) {
            $lastError = "self-test result file missing on ${platform} (attempt $attempt): $OutFile"
            continue
        }
        $r = Get-Content $OutFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($r.ok -ne $true) {
            $lastError = "self-test failed on ${platform} (attempt $attempt): $($r.error) :: $detail"
            continue
        }
        Write-Host ("Self-test OK ({0}, platform={1}, attempt={2}): {3}" -f (Split-Path -Leaf $ExePath), $platform, $attempt, ($r.checks -join ", "))
        return
    }
    throw $lastError
}

function Get-CaptureStudioVisibleWindows {
    # Lists visible top-level windows owned by any running CaptureStudioLite process.
    # v1.1.2 starts silently in the tray, so the plain-startup smoke test expects this list to be empty.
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
    # Waits until every CaptureStudioLite process is gone so the single-instance mutex is released
    # before the next probe starts.
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Name "CaptureStudioLite" -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 150
    }
}

function Invoke-PlainStartupProbe([string]$ExePath, [string]$Label, [hashtable]$EnvVars = @{}, [int]$WaitSeconds = 8) {
    $trace = Join-Path $env:RUNNER_TEMP ("csl_plain_" + $Label + ".txt")
    if (Test-Path $trace) { Remove-Item $trace -Force }
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $ExePath
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = Split-Path -Parent $ExePath
    $psi.EnvironmentVariables["CSL_STARTUP_TRACE"] = $trace
    foreach ($k in $EnvVars.Keys) { $psi.EnvironmentVariables[$k] = $EnvVars[$k] }
    $p = [System.Diagnostics.Process]::Start($psi)
    $exited = $p.WaitForExit($WaitSeconds * 1000)
    $code = $null
    $visibleWindows = @()
    if ($exited) {
        $code = $p.ExitCode
    } else {
        # Silent tray startup: while the app is resident, no launcher window may be visible.
        $visibleWindows = @(Get-CaptureStudioVisibleWindows)
        if ($visibleWindows.Count -gt 0) {
            try { $p.Kill($true) } catch { try { $p.Kill() } catch { } }
            try { $p.WaitForExit(5000) | Out-Null } catch { }
            Wait-CaptureStudioExit
            throw "plain startup for $Label showed a visible window (expected silent tray start): $($visibleWindows -join ', ')"
        }
        try { $p.Kill($true) } catch { try { $p.Kill() } catch { } }
        try { $p.WaitForExit(5000) | Out-Null } catch { }
        Wait-CaptureStudioExit
    }
    Start-Sleep -Milliseconds 600
    $tr = @()
    if (Test-Path $trace) { $tr = @(Get-Content $trace -Encoding UTF8) }
    Write-Host ("PLAIN[{0}] exited={1} visible_windows={2} trace: {3}" -f $Label, $exited, $visibleWindows.Count, ($tr -join " > "))
    if ($exited) {
        try {
            $ev = Get-WinEvent -FilterHashtable @{LogName = 'Application'; Id = 1000} -MaxEvents 8 -ErrorAction Stop | Where-Object { $_.Message -match 'CaptureStudioLite\.exe' } | Select-Object -First 1
            if ($ev) { Write-Host ("  EVENT: " + ($ev.Message -replace "`r?`n", " | ")) }
        } catch { }
        $startupLog = Join-Path $env:LOCALAPPDATA "CaptureStudioLite\startup.log"
        if (Test-Path $startupLog) { Write-Host ("  startup.log: " + ((Get-Content $startupLog -Raw -Encoding UTF8) -replace "`r?`n", " | ")) }
        throw "plain startup failed for $Label (exit code $code): $ExePath"
    }
    if ($tr -contains "window_shown") {
        throw "plain startup for $Label showed the launcher window (window_shown): $($tr -join ' > ')"
    }
    if (-not ($tr | Where-Object { $_ -like "tray_started*" })) {
        throw "plain startup for $Label never reached tray_started: $($tr -join ' > ')"
    }
    if (-not ($tr | Where-Object { $_ -like "tray_started*window_visible=0*" })) {
        throw "plain startup for $Label reported a visible launcher window: $($tr -join ' > ')"
    }
    if (-not ($tr | Where-Object { $_ -like "qapp_created:windows*" })) {
        throw "plain startup for $Label did not use the windows Qt platform: $($tr -join ' > ')"
    }
}

Write-Host "::group::Self-test built binaries"
Invoke-SelfTestWithTimeout $onedirExe (Join-Path $env:RUNNER_TEMP "csl_selftest_build_onedir.json")
Invoke-SelfTestWithTimeout $portableExe (Join-Path $env:RUNNER_TEMP "csl_selftest_build_portable.json")
Write-Host "::endgroup::"

# Real double-click path (no arguments): QApplication on the native windows platform, silent tray start
# (no visible launcher window, tray_started trace) and event loop alive. This is NOT covered by --self-test.
Write-Host "::group::Plain startup smoke test (double-click path: silent tray start, no visible window, event loop alive)"
Invoke-PlainStartupProbe $onedirExe "onedir"
Invoke-PlainStartupProbe $portableExe "portable" -WaitSeconds 15
Invoke-PlainStartupProbe $onedirExe "polluted_qt_env" @{ QT_QPA_PLATFORM = "offscreen"; QT_QPA_PLATFORMTHEME = "qt5ct"; QT_STYLE_OVERRIDE = "Fusion"; QT_QPA_PLATFORM_PLUGIN_PATH = "C:\nonexistent\plugins"; QT_SCALE_FACTOR = "2" }
Write-Host "::endgroup::"

# 5) Locate Inno Setup (preinstalled on windows-latest; choco fallback)
$iscc = $null
$candidates = @()
if (${env:ProgramFiles(x86)}) {
    $candidates += (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe")
    $candidates += (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 7\ISCC.exe")
}
if ($env:ProgramFiles) {
    $candidates += (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
    $candidates += (Join-Path $env:ProgramFiles "Inno Setup 7\ISCC.exe")
}
foreach ($c in $candidates) {
    if (Test-Path $c) { $iscc = $c; break }
}
if (-not $iscc) {
    Write-Host "Inno Setup not found; installing via choco..."
    choco install innosetup -y --no-progress
    foreach ($c in $candidates) {
        if (Test-Path $c) { $iscc = $c; break }
    }
}
if (-not $iscc) { throw "ISCC.exe not found" }
Write-Host "Using ISCC: $iscc"

# 6) Compile the Inno Setup installer
$releaseDir = Join-Path $Root "release"
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
$setupExe = Join-Path $releaseDir "CaptureStudioLite_Setup.exe"
if (Test-Path $setupExe) { Remove-Item $setupExe -Force }
Run-Native "Compile Inno Setup installer" {
    & $iscc "/DMyAppVersion=$Version" (Join-Path $Root "installer\CaptureStudioLite.iss")
}
if (-not (Test-Path $setupExe)) { throw "Missing $setupExe" }

# 7) Stage the portable EXE next to the installer for the release
$portableOut = Join-Path $releaseDir "CaptureStudioLite.exe"
Copy-Item $portableExe $portableOut -Force

# 8) End-to-end verification (silent install, shortcuts/registry, self-tests, backup restore, uninstall)
Write-Host "::group::Verify installer (silent install, self-tests, backup restore, uninstall)"
& (Join-Path $PSScriptRoot "verify_release.ps1") -SetupExe $setupExe -Version $Version
if ($LASTEXITCODE -ne 0) { throw "verify_release.ps1 failed with exit code $LASTEXITCODE" }
Write-Host "::endgroup::"

# 9) Release file sizes
$setupSize = (Get-Item $setupExe).Length
$portableSize = (Get-Item $portableOut).Length
Write-Host "== Release files =="
Get-ChildItem $releaseDir -File | ForEach-Object {
    Write-Host ("{0}`t{1:N0} bytes ({2:N2} MB)" -f $_.Name, $_.Length, ($_.Length / 1MB))
}

if ($SkipRelease) {
    Write-Host "SkipRelease specified; done."
    exit 0
}

# 10) GitHub Release
$tag = "v$Version"
$repo = $env:GITHUB_REPOSITORY
if (-not $repo) { throw "GITHUB_REPOSITORY is not set" }
$notesFile = Join-Path $env:RUNNER_TEMP "csl_release_notes.md"
$setupMB = "{0:N1}" -f ($setupSize / 1MB)
$portableMB = "{0:N1}" -f ($portableSize / 1MB)
$notes = @"
Capture Studio Lite v$Version — 자동 업데이트·자동 백업·롤백 추가 (Windows 10/11용 화면 캡처·이미지 편집 프로그램)

## 다운로드
- **CaptureStudioLite_Setup.exe** ($setupMB MB) — 권장: 설치 프로그램. 설치 경로 선택, 바탕화면·시작 메뉴 바로가기, Windows 시작 시 자동 실행 옵션, 설정 앱 제거 등록을 지원하며, 프로그램 안에서 바로 새 버전으로 업데이트할 수 있습니다.
- **CaptureStudioLite.exe** ($portableMB MB) — 설치 없이 단독 실행하는 포터블 버전
별도의 Python 설치는 필요 없습니다.

## v$Version 수정 내역 (프로그램 안에서 업데이트 · 자동 백업 · 이전 버전 롤백)
- **프로그램 내 업데이트**: 설정 창의 '업데이트' 탭 또는 트레이 메뉴(실행창 메뉴) → '업데이트 확인...'에서 GitHub Releases의 최신 버전을 확인하고, '다운로드 및 업데이트' 버튼으로 내려받아 바로 설치할 수 있습니다. 현재 버전(v$Version)과 릴리스 노트, 다운로드 진행률을 표시하고 오프라인·요청 한도 초과·파일 검증 실패 등은 한국어 안내로 처리합니다.
- **업데이트 전 자동 백업**: 업데이트를 적용하기 전에 현재 실행 중인 버전을 %LOCALAPPDATA%\CaptureStudioLite\backups\v<버전>_<시각>\에 backup_manifest.json과 함께 자동으로 백업합니다(최근 3개 보관). 사용자 캡처·설정 파일은 건드리지 않습니다.
- **이전 버전으로 롤백**: 같은 창의 '이전 버전으로 롤백' 버튼으로 백업된 이전 버전을 골라 되돌릴 수 있습니다(설치형 Setup은 설치 폴더 복원, 포터블은 EXE 교체 후 자동 재시작).
- **설치형·포터블 모두 지원**: Setup 설치는 CaptureStudioLite_Setup.exe를 조용히(/SILENT) 실행해 같은 폴더에 덮어 설치한 뒤 자동 재실행하고, 포터블은 실행 중인 EXE를 교체한 뒤 자동 재실행합니다. 교체·복원은 별도의 .cmd 도우미가 프로그램 종료를 기다렸다가 수행합니다.
- **시작 시 업데이트 확인(선택, 기본 꺼짐)**: 체크하면 트레이로 조용히 시작된 뒤 백그라운드로 새 버전을 확인해 새 버전이 있을 때만 트레이 알림으로 알려 줍니다. 기본값은 꺼짐이라 평소 시작은 지금처럼 조용하고 즉시 뜹니다.
- **유지**: v1.1.2의 무음 트레이 시작·중복 실행 방지·전역 단축키·캡처/편집 기능은 그대로입니다.

## v1.1.2 수정 내역 (실행하면 창·알림 없이 바로 트레이로 조용히 시작)
- **조용한 트레이 시작**: Windows 시작 시 자동 실행이든 바로가기·EXE 직접 실행이든 실행창을 띄우지 않고 시스템 트레이 아이콘만 조용히 나타납니다. 시작할 때 풍선/토스트 알림도 띄우지 않습니다.
- **트레이에서 그대로 사용**: 트레이 아이콘 좌클릭/더블클릭 → 실행창, 우클릭 → 직접지정·자유형·전체화면 캡처·설정·매뉴얼 메뉴. 전역 단축키(Ctrl+Shift+1/2/3)와 캡처·편집 기능은 그대로입니다.
- **닫을 때도 조용히**: 실행창의 X를 눌러도 알림 없이 트레이로 숨습니다(완전 종료는 트레이 우클릭 → 완전 종료).
- **캡처 취소 동작 정리**: 트레이 상태에서 캡처를 취소(Esc)하면 실행창을 다시 띄우지 않고 트레이에 머뭅니다. 실행창을 열어 둔 상태에서 취소한 경우에만 실행창이 돌아옵니다.
- **중복 실행 방지**: 이미 트레이에서 실행 중일 때 다시 실행하면 트레이 아이콘을 두 개 만들지 않고 조용히 종료합니다.
- **유지**: %LOCALAPPDATA%\CaptureStudioLite\startup.log 시작 진단 기록과 시작 실패 오류 안내, Qt 환경변수 격리, 저장 경로 폴백은 v1.1.1 그대로 유지합니다. CI 일반 실행 스모크 테스트는 이제 창이 보이지 않는 무음 트레이 시작을 검증합니다.

## v1.1.1 수정 내역 (Windows 11 '실행해도 아무 반응 없음' 대응)
- **시작 로그·오류 안내**: 시작 단계마다 %LOCALAPPDATA%\CaptureStudioLite\startup.log에 기록하고, 시작 중 오류가 나면 조용히 종료하지 않고 원인과 로그 경로를 오류 창으로 보여 줍니다(네이티브 크래시도 faulthandler로 기록).
- **Qt 환경변수 격리**: 다른 프로그램이 남긴 QT_QPA_PLATFORM·QT_QPA_PLATFORMTHEME·QT_PLUGIN_PATH·QT_STYLE_OVERRIDE·배율 변수 등이 창 없이 종료·숨김을 일으키지 않도록 앱이 무시하고 번들된 Qt 플러그인(windows)을 강제로 사용합니다.
- **DPI 초기화 정리**: 직접 호출하던 DPI API를 제거하고 Qt 5.15의 기본 per-monitor DPI 처리를 사용해 Qt 초기화 충돌 여지를 없앴습니다.
- **저장 경로 폴백**: 문서(Documents) 폴더 쓰기가 막힌 PC(보안 폴더 보호·리디렉션 오류)에서도 %LOCALAPPDATA%\CaptureStudioLite\Captures로 자동 전환해 시작·저장이 되게 했습니다.
- **CI 일반 실행 스모크 테스트 추가**: --self-test뿐 아니라 더블클릭과 같은 인자 없는 실행으로 창 표시·이벤트 루프 생존을 built onedir·portable·설치본·오염된 Qt 환경변수 조건에서 모두 검증합니다.

## v1.1.0 최적화 내역 (기능은 v1.0.0과 100% 동일, 그대로 유지)
- **설치 파일 경량화·즉시 시작**: Inno Setup 네이티브 인스톨러 + --onedir 설치(매 실행 _MEI 압축 해제 없음), 설치 파일 LZMA2 압축.
- **미사용 모듈·DLL 제거**: QtCore·QtGui·QtWidgets만 사용, 미사용 Qt 모듈·opengl32sw(약 21MB)·불필요 Qt 플러그인/번역·미사용 표준 라이브러리·Pillow 미사용 확장 제외, PyQt5 번들의 구버전 VC 런타임(14.26)을 제거하고 최신 VC 런타임 한 벌로 통일.
- **빠른 실행·낮은 메모리**: 편집창·매뉴얼·캡처 오버레이 지연 임포트, 썸네일 온디맨드 디코딩·창 숨김 시 해제, 이미지·실행취소 버퍼 공유, 모자이크·블러 렌더 캐시.
"@
Set-Content -Path $notesFile -Value $notes -Encoding UTF8

gh release view $tag --repo $repo *> $null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Release $tag exists; uploading assets with --clobber"
    gh release upload $tag $setupExe $portableOut --repo $repo --clobber
    if ($LASTEXITCODE -ne 0) { throw "gh release upload failed" }
} else {
    gh release create $tag $setupExe $portableOut --repo $repo --target $env:GITHUB_SHA --title "Capture Studio Lite v$Version" --notes-file $notesFile
    if ($LASTEXITCODE -ne 0) { throw "gh release create failed" }
}
gh release view $tag --repo $repo
