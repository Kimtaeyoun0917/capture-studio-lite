param(
    [string]$Version = "1.1.0",
    [switch]$SkipRelease
)

$ErrorActionPreference = "Stop"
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

function Test-V100Control {
    Write-Host "::group::v1.0.0 startup control probe (unmodified previous release)"
    $url = "https://github.com/Kimtaeyoun0917/capture-studio-lite/releases/download/v1.0.0/CaptureStudioLite.exe"
    $v100 = Join-Path $env:RUNNER_TEMP "v100_CaptureStudioLite.exe"
    try {
        Invoke-WebRequest -Uri $url -OutFile $v100 -UseBasicParsing
        $results = @()
        foreach ($i in 1..4) {
            $plat = if ($i % 2) { "windows" } else { "minimal" }
            $env:QT_QPA_PLATFORM = $plat
            try {
                $p = Start-Process -FilePath $v100 -PassThru -WindowStyle Hidden
                $exited = $p.WaitForExit(5000)
                if ($exited) {
                    $results += ("{0}=exit:{1}" -f $plat, $p.ExitCode)
                } else {
                    $results += ("{0}=alive" -f $plat)
                    try { $p.Kill() } catch { }
                }
            } finally {
                Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
            }
        }
        Write-Host ("v1.0.0 startup results: " + ($results -join ", "))
    } catch {
        Write-Host "v1.0.0 control probe failed: $_"
    }
    Write-Host "::endgroup::"
}

Write-Host "::group::Self-test built binaries"
Test-V100Control
Invoke-SelfTestWithTimeout $onedirExe (Join-Path $env:RUNNER_TEMP "csl_selftest_build_onedir.json")
Invoke-SelfTestWithTimeout $portableExe (Join-Path $env:RUNNER_TEMP "csl_selftest_build_portable.json")
Write-Host "::endgroup::"

function Invoke-PlainStartupProbe([string]$ExePath, [string]$Label, [hashtable]$EnvVars = @{}, [string[]]$ArgList = @()) {
    $trace = Join-Path $env:RUNNER_TEMP ("csl_trace_" + $Label + ".txt")
    if (Test-Path $trace) { Remove-Item $trace -Force }
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $ExePath
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = Split-Path -Parent $ExePath
    $psi.EnvironmentVariables["CSL_STARTUP_TRACE"] = $trace
    foreach ($k in $EnvVars.Keys) { $psi.EnvironmentVariables[$k] = $EnvVars[$k] }
    if ($ArgList.Count -gt 0) { $psi.Arguments = ($ArgList -join ' ') }
    $p = [System.Diagnostics.Process]::Start($psi)
    $exited = $p.WaitForExit(8000)
    if ($exited) {
        $result = "exit:$($p.ExitCode)"
    } else {
        $result = "alive"
        try { $p.Kill($true) } catch { try { $p.Kill() } catch { } }
    }
    Start-Sleep -Milliseconds 600
    $tr = if (Test-Path $trace) { ((Get-Content $trace -Raw) -replace "`r?`n", " > ") } else { "<no trace>" }
    Write-Host ("PLAIN[{0}] {1} trace: {2}" -f $Label, $result, $tr)
    try {
        $ev = Get-WinEvent -FilterHashtable @{LogName = 'Application'; Id = 1000} -MaxEvents 6 -ErrorAction Stop | Where-Object { $_.Message -match 'CaptureStudioLite\.exe' -and $_.Message -match '0xc0000005|0xc0000409|0xc00000fd|0xc0000135|0xc0000139' } | Select-Object -First 1
        if ($ev) { Write-Host ("  EVENT: " + ($ev.Message -replace "`r?`n", " | ")) }
    } catch { }
    return $result
}

Write-Host "::group::DIAG plain startup probes"
Invoke-PlainStartupProbe $onedirExe "plain"
Invoke-PlainStartupProbe $onedirExe "plain_qpa_windows" @{ QT_QPA_PLATFORM = "windows" }
Invoke-PlainStartupProbe $onedirExe "plain_qpa_minimal" @{ QT_QPA_PLATFORM = "minimal" }
Invoke-PlainStartupProbe $onedirExe "skip_dpi" @{ CSL_SKIP_DPI = "1" }
Invoke-PlainStartupProbe $onedirExe "skip_hidpi_attr" @{ CSL_SKIP_HIDPI_ATTR = "1" }
Invoke-PlainStartupProbe $onedirExe "empty_argv" @{ CSL_EMPTY_ARGV = "1" }
Invoke-PlainStartupProbe $onedirExe "skip_dpi_and_attr" @{ CSL_SKIP_DPI = "1"; CSL_SKIP_HIDPI_ATTR = "1" }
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
Capture Studio Lite v$Version — 기능은 그대로, 더 가볍고 빠르게 (Windows 10/11용 화면 캡처·이미지 편집 프로그램)

## 다운로드
- **CaptureStudioLite_Setup.exe** ($setupMB MB) — 권장: 설치 프로그램. 설치 경로 선택, 바탕화면·시작 메뉴 바로가기, Windows 시작 시 자동 실행 옵션, 설정 앱 제거 등록을 지원합니다.
- **CaptureStudioLite.exe** ($portableMB MB) — 설치 없이 단독 실행하는 포터블 버전
별도의 Python 설치는 필요 없습니다.

## v$Version 최적화 내역 (기능은 v1.0.0과 100% 동일)
- **설치 파일 대폭 경량화**: PyQt5가 중복 포함되던 파이썬 설치 마법사를 Inno Setup 네이티브 인스톨러로 교체하고, 본체를 --onedir로 설치 — 매 실행마다 _MEI 압축 해제를 기다리던 지연이 사라져 즉시 시작됩니다. 설치 파일은 LZMA2 압축.
- **미사용 모듈·DLL 제거**: PyQt5는 QtCore·QtGui·QtWidgets만 사용. Qt5Quick/Qml/Network/Svg/DBus, opengl32sw(약 21MB)·d3dcompiler_47·ANGLE, 불필요 Qt 플러그인·번역(약 5MB), 미사용 표준 라이브러리(ssl·email·xml 등), Pillow 미사용 확장(_avif 약 8MB 등)을 제외.
- **빠른 실행·낮은 메모리**: 편집창·매뉴얼·캡처 오버레이 지연 임포트, 최근 캡처 썸네일은 창이 보일 때만 썸네일 크기로 직접 디코딩해 청크 단위로 로딩, 편집 이미지·실행취소 버퍼 공유, 모자이크·블러 렌더 캐시와 체크무늬 타일 브러시, 창을 숨기면 썸네일·캐시 메모리 해제.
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
