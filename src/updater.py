"""In-app update + automatic backup & rollback for Capture Studio Lite.

Uses Python standard library only (urllib.request, json, shutil, subprocess,
tempfile, pathlib) so the frozen EXE stays small and PyInstaller needs no extra
third-party dependencies.

Storage layout (never touches user captures or settings):
    %LOCALAPPDATA%\\CaptureStudioLite\\updates\\   downloaded installers / helper scripts
    %LOCALAPPDATA%\\CaptureStudioLite\\backups\\   backup snapshot of a version + manifest
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

APP_VERSION = "1.1.3"
GITHUB_REPO = "Kimtaeyoun0917/capture-studio-lite"
RELEASES_LATEST_URL = "https://api.github.com/repos/Kimtaeyoun0917/capture-studio-lite/releases/latest"
SETUP_ASSET_NAME = "CaptureStudioLite_Setup.exe"
PORTABLE_ASSET_NAME = "CaptureStudioLite.exe"
USER_AGENT = "CaptureStudioLite-Updater"
MAX_BACKUPS = 3
MIN_ASSET_SIZE = 1_000_000  # sanity lower bound for a valid Windows build


class UpdateError(Exception):
    """User-facing update error with a machine-readable kind and Korean message."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ---------------------------------------------------------------------------
# Version helpers
# ---------------------------------------------------------------------------
def normalize_version(version) -> str:
    return str(version or "").strip().lstrip("vV")


def parse_version(version) -> tuple:
    """'v1.1.3' -> (1, 1, 3). Trailing pre-release suffixes are ignored."""
    s = normalize_version(version)
    if not s:
        return ()
    for sep in ("-", "+", " "):
        if sep in s:
            s = s.split(sep, 1)[0]
    out = []
    for part in s.split("."):
        digits = ""
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        if not digits:
            break
        out.append(int(digits))
    return tuple(out)


def is_newer(latest, current) -> bool:
    a = parse_version(latest)
    b = parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


# ---------------------------------------------------------------------------
# GitHub release check
# ---------------------------------------------------------------------------
def parse_release_payload(data) -> dict:
    if not isinstance(data, dict):
        raise UpdateError("parse", "릴리스 정보 형식이 올바르지 않습니다.")
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    version = normalize_version(tag)
    if not version:
        raise UpdateError("parse", "릴리스 버전 정보를 찾을 수 없습니다.")
    assets = []
    for item in data.get("assets") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("browser_download_url") or item.get("url") or "").strip()
        if not name or not url:
            continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        assets.append({"name": name, "url": url, "size": size})
    return {
        "tag": tag,
        "version": version,
        "name": str(data.get("name") or tag),
        "notes": str(data.get("body") or ""),
        "published_at": str(data.get("published_at") or ""),
        "html_url": str(data.get("html_url") or ""),
        "assets": assets,
    }


def _map_url_error(exc) -> UpdateError:
    if isinstance(exc, urllib.error.HTTPError):
        headers = getattr(exc, "headers", None)
        remaining = ""
        try:
            remaining = str(headers.get("X-RateLimit-Remaining", "")) if headers is not None else ""
        except Exception:
            remaining = ""
        if exc.code == 429 or (exc.code == 403 and (remaining == "0" or "rate limit" in str(exc).lower())):
            return UpdateError("rate_limit", "GitHub API 요청 한도를 초과했습니다. 잠시 후 다시 시도해 주세요.")
        if exc.code == 404:
            return UpdateError("http", "릴리스 정보를 찾을 수 없습니다 (HTTP 404).")
        return UpdateError("http", f"GitHub 서버에서 오류가 발생했습니다 (HTTP {exc.code}).")
    if isinstance(exc, urllib.error.URLError):
        return UpdateError("offline", "인터넷에 연결할 수 없습니다. 네트워크 연결을 확인한 뒤 다시 시도해 주세요.")
    if isinstance(exc, (TimeoutError, OSError)):
        return UpdateError("offline", "인터넷 연결이 지연되거나 끊겼습니다. 잠시 후 다시 시도해 주세요.")
    return UpdateError("unknown", f"알 수 없는 오류가 발생했습니다: {exc}")


def http_get_json(url: str, timeout: float = 12.0) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except Exception as exc:  # noqa: BLE001
        raise _map_url_error(exc) from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("parse", "서버 응답을 해석할 수 없습니다.") from exc


def fetch_latest_release(url: str = RELEASES_LATEST_URL, timeout: float = 12.0, http_get=http_get_json) -> dict:
    try:
        payload = http_get(url, timeout)
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_url_error(exc) from exc
    return parse_release_payload(payload)


def pick_asset(assets, mode: str):
    wanted = SETUP_ASSET_NAME if mode == "setup" else PORTABLE_ASSET_NAME if mode == "portable" else None
    if not wanted:
        return None
    want_low = wanted.lower()
    for a in assets or []:
        if str(a.get("name", "")).strip().lower() == want_low:
            return a
    return None


def check_for_update(current: str = APP_VERSION, mode=None, url: str = RELEASES_LATEST_URL, timeout: float = 12.0, http_get=http_get_json) -> dict:
    """Check the latest GitHub release and compare it with the running version."""
    if mode is None:
        mode = detect_install_mode()
    info = fetch_latest_release(url=url, timeout=timeout, http_get=http_get)
    has_update = is_newer(info["version"], current)
    asset = pick_asset(info["assets"], mode) if mode in ("setup", "portable") else None
    return {
        "current": normalize_version(current),
        "latest": info["version"],
        "has_update": has_update,
        "release": info,
        "mode": mode,
        "asset": asset,
    }


# ---------------------------------------------------------------------------
# Install mode / paths
# ---------------------------------------------------------------------------
def detect_install_mode(frozen=None, executable=None, meipass=None) -> str:
    """Return 'setup' (installed --onedir), 'portable' (--onefile) or 'source' (dev)."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return "source"
    exe = executable or sys.executable
    exe_dir = os.path.dirname(os.path.abspath(exe))
    if meipass is None:
        meipass = getattr(sys, "_MEIPASS", "") or ""
    if meipass:
        mp = os.path.normcase(os.path.abspath(meipass))
        ed = os.path.normcase(exe_dir)
        if mp == ed or mp.startswith(ed + os.sep):
            return "setup"
        temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
        if mp.startswith(temp + os.sep) or mp == temp or os.path.basename(mp).lower().startswith("_mei"):
            return "portable"
    if os.path.isdir(os.path.join(exe_dir, "_internal")):
        return "setup"
    return "portable"


def app_data_root() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "CaptureStudioLite")


def updates_dir(root=None) -> str:
    return os.path.join(root or app_data_root(), "updates")


def backups_dir(root=None) -> str:
    return os.path.join(root or app_data_root(), "backups")


def current_target_exe() -> str:
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return os.path.abspath(sys.argv[0] if sys.argv else __file__)


# ---------------------------------------------------------------------------
# Download + verification
# ---------------------------------------------------------------------------
def download_asset(url: str, dest_path: str, progress_cb=None, timeout: float = 30.0) -> str:
    """Stream a release asset to dest_path. progress_cb(downloaded, total) is called per chunk."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    part = dest_path + ".part"
    try:
        if os.path.exists(part):
            os.remove(part)
    except OSError:
        pass
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            downloaded = 0
            with open(part, "wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        try:
                            progress_cb(downloaded, total)
                        except Exception:
                            pass
        os.replace(part, dest_path)
        return dest_path
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001
        try:
            if os.path.exists(part):
                os.remove(part)
        except OSError:
            pass
        raise _map_url_error(exc) from exc


def verify_pe_file(path: str, min_size: int = MIN_ASSET_SIZE) -> int:
    """Verify a downloaded Windows executable: non-empty, MZ/PE header and plausible size."""
    if not path or not os.path.isfile(path):
        raise UpdateError("invalid_file", "내려받은 파일을 찾을 수 없습니다.")
    size = os.path.getsize(path)
    if size < min_size:
        raise UpdateError("invalid_file", f"내려받은 파일이 너무 작거나 비어 있습니다 ({size:,} B).")
    try:
        with open(path, "rb") as f:
            head = f.read(2)
    except OSError as exc:
        raise UpdateError("invalid_file", f"내려받은 파일을 읽을 수 없습니다: {exc}") from exc
    if head != b"MZ":
        raise UpdateError("invalid_file", "내려받은 파일이 올바른 Windows 실행 파일(.exe)이 아닙니다.")
    return size


# ---------------------------------------------------------------------------
# Backup + prune
# ---------------------------------------------------------------------------
def _read_manifest(backup_path: str):
    try:
        with open(os.path.join(backup_path, "backup_manifest.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("mode") and data.get("target_path"):
            return data
    except Exception:
        pass
    return None


def _safe_version(version: str) -> str:
    s = normalize_version(version) or "unknown"
    return "".join(ch for ch in s if ch.isalnum() or ch in "._-") or "unknown"


def create_backup(version: str, mode: str, target_path: str, root=None, keep: int = MAX_BACKUPS) -> str:
    """Snapshot the currently installed version before applying an update."""
    if mode not in ("setup", "portable"):
        raise UpdateError("unsupported_mode", "이 실행 방식에서는 자동 백업을 지원하지 않습니다.")
    target_path = os.path.abspath(target_path)
    if not os.path.isfile(target_path):
        raise UpdateError("backup_failed", f"백업할 실행 파일을 찾을 수 없습니다: {target_path}")
    b_root = backups_dir(root)
    os.makedirs(b_root, exist_ok=True)
    now = datetime.datetime.now()
    ts = now.strftime("%Y%m%d_%H%M%S")
    folder = f"v{_safe_version(version)}_{ts}"
    b_dir = os.path.join(b_root, folder)
    n = 1
    while os.path.exists(b_dir):
        n += 1
        b_dir = os.path.join(b_root, f"{folder}_{n}")
    manifest = {
        "version": normalize_version(version),
        "mode": mode,
        "target_path": target_path,
        "exe_name": os.path.basename(target_path),
        "created_at": now.isoformat(timespec="seconds"),
    }
    try:
        os.makedirs(b_dir, exist_ok=False)
        if mode == "setup":
            app_dir = os.path.dirname(target_path)
            shutil.copytree(app_dir, os.path.join(b_dir, "app"))
            manifest["app_dir"] = "app"
        else:
            shutil.copy2(target_path, os.path.join(b_dir, manifest["exe_name"]))
            manifest["file"] = manifest["exe_name"]
        with open(os.path.join(b_dir, "backup_manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(b_dir, ignore_errors=True)
        raise UpdateError("backup_failed", f"이전 버전 백업에 실패했습니다: {exc}") from exc
    prune_backups(keep=keep, root=root)
    return b_dir


def list_backups(root=None) -> list:
    """Return backup manifests (newest first) with an added 'path' key."""
    b_root = backups_dir(root)
    out = []
    if not os.path.isdir(b_root):
        return out
    for name in os.listdir(b_root):
        full = os.path.join(b_root, name)
        if not os.path.isdir(full):
            continue
        manifest = _read_manifest(full)
        if not manifest:
            continue
        entry = dict(manifest)
        entry["path"] = full
        out.append(entry)
    out.sort(key=lambda m: (str(m.get("created_at") or ""), os.path.basename(m["path"])), reverse=True)
    return out


def prune_backups(keep: int = MAX_BACKUPS, root=None) -> list:
    """Keep only the newest `keep` backups and remove older ones."""
    backups = list_backups(root)
    removed = []
    for old in backups[max(0, keep):]:
        try:
            shutil.rmtree(old["path"], ignore_errors=True)
            removed.append(old["path"])
        except Exception:
            pass
    return removed


def load_backup_manifest(backup_path: str) -> dict:
    manifest = _read_manifest(backup_path)
    if not manifest:
        raise UpdateError("backup_missing", "백업 정보를 읽을 수 없습니다. 백업이 손상되었을 수 있습니다.")
    manifest = dict(manifest)
    manifest["path"] = os.path.abspath(backup_path)
    return manifest


# ---------------------------------------------------------------------------
# Detached .cmd helper scripts (wait for PID exit -> swap -> relaunch)
# ---------------------------------------------------------------------------
def _wait_for_exit_lines(pid: int, timeout_ticks: int = 120) -> list:
    # Each loop iteration waits ~1.2 s (ping -n 2). Stops as soon as the PID is gone.
    return [
        "set /a WAIT_TRIES=0",
        ":waitloop",
        f'tasklist /FI "PID eq {int(pid)}" /NH 2>nul | find "{int(pid)}" >nul',
        "if errorlevel 1 goto exited",
        "set /a WAIT_TRIES+=1",
        f"if %WAIT_TRIES% GEQ {int(timeout_ticks)} goto exited",
        "ping -n 2 127.0.0.1 >nul",
        "goto waitloop",
        ":exited",
        "ping -n 2 127.0.0.1 >nul",
    ]


def _script_header(log_path: str) -> list:
    return [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal EnableExtensions",
        f'set "CSL_LOG={log_path}"',
        'echo [%DATE% %TIME%] helper start >> "%CSL_LOG%"',
    ]


def _script_footer() -> list:
    return [
        'echo [%DATE% %TIME%] helper done >> "%CSL_LOG%"',
        '(goto) 2>nul & del "%~f0"',
    ]


def build_update_helper_script(mode: str, pid: int, new_asset_path: str, target_exe: str, log_path: str) -> str:
    """Batch script that waits for the app PID to exit, installs the update and relaunches it."""
    new_asset_path = os.path.abspath(new_asset_path)
    target_exe = os.path.abspath(target_exe)
    install_dir = os.path.dirname(target_exe)
    lines = _script_header(log_path)
    lines += _wait_for_exit_lines(pid)
    if mode == "setup":
        lines += [
            'echo [%DATE% %TIME%] running setup silently >> "%CSL_LOG%"',
            f'start "" /WAIT "{new_asset_path}" /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS /DIR="{install_dir}"',
            'echo [%DATE% %TIME%] setup exit %ERRORLEVEL% >> "%CSL_LOG%"',
            "ping -n 3 127.0.0.1 >nul",
            f'start "" "{target_exe}"',
        ]
    elif mode == "portable":
        lines += [
            "set /a COPY_TRIES=0",
            ":copyloop",
            f'copy /Y "{new_asset_path}" "{target_exe}" >nul 2>&1',
            "if not errorlevel 1 goto copied",
            "set /a COPY_TRIES+=1",
            "if %COPY_TRIES% GEQ 15 goto copyfailed",
            "ping -n 2 127.0.0.1 >nul",
            "goto copyloop",
            ":copied",
            'echo [%DATE% %TIME%] exe replaced >> "%CSL_LOG%"',
            f'start "" "{target_exe}"',
            "goto finish",
            ":copyfailed",
            'echo [%DATE% %TIME%] exe replace FAILED >> "%CSL_LOG%"',
            ":finish",
        ]
    else:
        raise UpdateError("unsupported_mode", "이 실행 방식에서는 자동 업데이트를 지원하지 않습니다.")
    lines += _script_footer()
    return "\r\n".join(lines) + "\r\n"


def build_rollback_helper_script(manifest: dict, pid: int, log_path: str) -> str:
    """Batch script that waits for the app PID to exit, restores the backup and relaunches it."""
    mode = manifest.get("mode")
    target_exe = os.path.abspath(manifest.get("target_path", ""))
    b_path = os.path.abspath(manifest.get("path", ""))
    install_dir = os.path.dirname(target_exe)
    lines = _script_header(log_path)
    lines += _wait_for_exit_lines(pid)
    if mode == "setup":
        app_dir = os.path.join(b_path, manifest.get("app_dir") or "app")
        lines += [
            'echo [%DATE% %TIME%] restoring install dir backup >> "%CSL_LOG%"',
            f'robocopy "{app_dir}" "{install_dir}" /MIR /IS /IT /NFL /NDL /NJH /NJS /NP /R:3 /W:1 >> "%CSL_LOG%" 2>&1',
            'echo [%DATE% %TIME%] robocopy exit %ERRORLEVEL% >> "%CSL_LOG%"',
            "ping -n 2 127.0.0.1 >nul",
            f'start "" "{target_exe}"',
        ]
    elif mode == "portable":
        backup_exe = os.path.join(b_path, manifest.get("file") or manifest.get("exe_name") or os.path.basename(target_exe))
        lines += [
            "set /a COPY_TRIES=0",
            ":copyloop",
            f'copy /Y "{backup_exe}" "{target_exe}" >nul 2>&1',
            "if not errorlevel 1 goto copied",
            "set /a COPY_TRIES+=1",
            "if %COPY_TRIES% GEQ 15 goto copyfailed",
            "ping -n 2 127.0.0.1 >nul",
            "goto copyloop",
            ":copied",
            'echo [%DATE% %TIME%] backup exe restored >> "%CSL_LOG%"',
            f'start "" "{target_exe}"',
            "goto finish",
            ":copyfailed",
            'echo [%DATE% %TIME%] backup exe restore FAILED >> "%CSL_LOG%"',
            ":finish",
        ]
    else:
        raise UpdateError("unsupported_mode", "이 백업 유형은 롤백을 지원하지 않습니다.")
    lines += _script_footer()
    return "\r\n".join(lines) + "\r\n"


def _write_helper(script_path: str, text: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(script_path)), exist_ok=True)
    with open(script_path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return script_path


def launch_helper(helper_path: str) -> None:
    """Start the detached cmd helper that survives our process exit."""
    if sys.platform != "win32":
        raise UpdateError("unsupported_os", "자동 파일 교체는 Windows에서만 동작합니다.")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", helper_path],
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("launch_failed", f"업데이트 도우미를 시작하지 못했습니다: {exc}") from exc


# ---------------------------------------------------------------------------
# High-level prepare flows (called from UI worker thread)
# ---------------------------------------------------------------------------
def prepare_update_install(check_result: dict, target_exe: str, pid: int, root=None, progress_cb=None) -> dict:
    """Download + verify the new release, back up the current version, write the helper script.

    Returns a dict with helper_path etc. The caller must launch the helper and then quit the app.
    """
    mode = check_result.get("mode") or detect_install_mode()
    if mode not in ("setup", "portable"):
        raise UpdateError("source_mode", "개발(소스) 실행 중에는 자동 파일 교체 업데이트를 실행하지 않습니다. 설치된 Setup 버전 또는 포터블 EXE에서 사용해 주세요.")
    asset = check_result.get("asset")
    if not asset or not asset.get("url"):
        raise UpdateError("no_asset", "이 릴리스에 현재 설치 방식에 맞는 업데이트 파일이 없습니다.")
    latest = normalize_version(check_result.get("latest"))
    current = normalize_version(check_result.get("current") or APP_VERSION)
    if not latest or not is_newer(latest, current):
        raise UpdateError("not_newer", "이미 최신 버전입니다.")
    if not target_exe or not os.path.isfile(target_exe):
        raise UpdateError("target_missing", f"현재 실행 파일을 찾을 수 없습니다: {target_exe}")

    u_dir = updates_dir(root)
    os.makedirs(u_dir, exist_ok=True)
    asset_name = os.path.basename(str(asset.get("name") or (SETUP_ASSET_NAME if mode == "setup" else PORTABLE_ASSET_NAME)))
    dest = os.path.join(u_dir, f"v{latest}", asset_name)
    reuse = False
    if os.path.isfile(dest):
        try:
            verify_pe_file(dest)
            reuse = True
        except UpdateError:
            reuse = False
    if not reuse:
        download_asset(asset["url"], dest, progress_cb=progress_cb)
        try:
            verify_pe_file(dest)
        except UpdateError:
            try:
                os.remove(dest)
            except OSError:
                pass
            raise

    backup_dir = create_backup(current, mode, target_exe, root=root)
    log_path = os.path.join(u_dir, "update_helper.log")
    helper_path = os.path.join(u_dir, f"update_to_v{_safe_version(latest)}.cmd")
    script = build_update_helper_script(mode, pid, dest, target_exe, log_path)
    _write_helper(helper_path, script)
    return {
        "helper_path": helper_path,
        "backup_dir": backup_dir,
        "asset_path": dest,
        "asset_name": asset_name,
        "target_exe": target_exe,
        "mode": mode,
        "version": latest,
        "from_version": current,
    }


def prepare_rollback(backup, pid: int, root=None) -> dict:
    """Write the helper script that restores a backup snapshot and relaunches the app."""
    manifest = load_backup_manifest(backup) if isinstance(backup, str) else load_backup_manifest(backup["path"])
    mode = manifest.get("mode")
    if mode not in ("setup", "portable"):
        raise UpdateError("unsupported_mode", "이 백업은 롤백을 지원하지 않습니다.")
    target_exe = manifest.get("target_path", "")
    if not target_exe or not os.path.isfile(target_exe):
        raise UpdateError("target_missing", f"되돌릴 실행 파일을 찾을 수 없습니다: {target_exe}")
    if mode == "setup":
        app_dir = os.path.join(manifest["path"], manifest.get("app_dir") or "app")
        if not os.path.isdir(app_dir):
            raise UpdateError("backup_missing", "백업된 설치 파일 폴더가 없습니다.")
    else:
        backup_exe = os.path.join(manifest["path"], manifest.get("file") or manifest.get("exe_name") or os.path.basename(target_exe))
        if not os.path.isfile(backup_exe):
            raise UpdateError("backup_missing", "백업된 실행 파일이 없습니다.")
    b_root = backups_dir(root)
    os.makedirs(b_root, exist_ok=True)
    os.makedirs(updates_dir(root), exist_ok=True)
    log_path = os.path.join(updates_dir(root), "update_helper.log")
    helper_path = os.path.join(b_root, f"rollback_to_v{_safe_version(manifest.get('version'))}.cmd")
    script = build_rollback_helper_script(manifest, pid, log_path)
    _write_helper(helper_path, script)
    return {
        "helper_path": helper_path,
        "backup_dir": manifest["path"],
        "target_exe": target_exe,
        "mode": mode,
        "version": normalize_version(manifest.get("version")),
    }
