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
if (-not $Version) { $Version = "1.1.1" }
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
    if ($exited) {
        $code = $p.ExitCode
    } else {
        try { $p.Kill($true) } catch { try { $p.Kill() } catch { } }
    }
    Start-Sleep -Milliseconds 600
    $tr = @()
    if (Test-Path $trace) { $tr = @(Get-Content $trace -Encoding UTF8) }
    Write-Host ("PLAIN[{0}] exited={1} trace: {2}" -f $Label, $exited, ($tr -join " > "))
    if ($exited) {
        try {
            $ev = Get-WinEvent -FilterHashtable @{LogName = 'Application'; Id = 1000} -MaxEvents 8 -ErrorAction Stop | Where-Object { $_.Message -match 'CaptureStudioLite\.exe' } | Select-Object -First 1
            if ($ev) { Write-Host ("  EVENT: " + ($ev.Message -replace "`r?`n", " | ")) }
        } catch { }
        $startupLog = Join-Path $env:LOCALAPPDATA "CaptureStudioLite\startup.log"
        if (Test-Path $startupLog) { Write-Host ("  startup.log: " + ((Get-Content $startupLog -Raw -Encoding UTF8) -replace "`r?`n", " | ")) }
        throw "plain startup failed for $Label (exit code $code): $ExePath"
    }
    if (-not ($tr -contains "window_shown")) {
        throw "plain startup for $Label never reached window_shown: $($tr -join ' > ')"
    }
    if (-not ($tr | Where-Object { $_ -like "qapp_created:windows*" })) {
        throw "plain startup for $Label did not use the windows Qt platform: $($tr -join ' > ')"
    }
}

Write-Host "::group::Self-test built binaries"
Invoke-SelfTestWithTimeout $onedirExe (Join-Path $env:RUNNER_TEMP "csl_selftest_build_onedir.json")
Invoke-SelfTestWithTimeout $portableExe (Join-Path $env:RUNNER_TEMP "csl_selftest_build_portable.json")
Write-Host "::endgroup::"

# Real double-click path (no arguments): QApplication on the native windows platform, launcher window shown,
# event loop running. This is NOT covered by --self-test and is the path that failed for users.
Write-Host "::group::Plain startup smoke test (double-click path: window shown + event loop alive)"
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
Capture Studio Lite v$Version — Windows 11 실행 안정성 수정 (Windows 10/11용 화면 캡처·이미지 편집 프로그램)

## 다운로드
- **CaptureStudioLite_Setup.exe** ($setupMB MB) — 권장: 설치 프로그램. 설치 경로 선택, 바탕화면·시작 메뉴 바로가기, Windows 시작 시 자동 실행 옵션, 설정 앱 제거 등록을 지원합니다.
- **CaptureStudioLite.exe** ($portableMB MB) — 설치 없이 단독 실행하는 포터블 버전
별도의 Python 설치는 필요 없습니다.

## v$Version 수정 내역 (Windows 11 '실행해도 아무 반응 없음' 대응)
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
