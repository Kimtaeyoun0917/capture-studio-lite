"""Unit tests for src/updater.py (stdlib unittest; no network access needed)."""

import email.message
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import updater  # noqa: E402


RELEASE_SAMPLE = {
    "tag_name": "v1.2.0",
    "name": "Capture Studio Lite v1.2.0",
    "body": "## 변경 사항\n- 자동 업데이트 개선",
    "published_at": "2026-12-30T10:00:00Z",
    "html_url": "https://github.com/Kimtaeyoun0917/capture-studio-lite/releases/tag/v1.2.0",
    "assets": [
        {
            "name": "CaptureStudioLite_Setup.exe",
            "browser_download_url": "https://example.invalid/download/CaptureStudioLite_Setup.exe",
            "size": 16000000,
        },
        {
            "name": "CaptureStudioLite.exe",
            "browser_download_url": "https://example.invalid/download/CaptureStudioLite.exe",
            "size": 20000000,
        },
        {
            "name": "checksums.txt",
            "browser_download_url": "https://example.invalid/download/checksums.txt",
            "size": 120,
        },
    ],
}


class FakeResponse:
    def __init__(self, data: bytes, headers=None, chunk_size: int = 8):
        self._data = data
        self._pos = 0
        self._chunk = chunk_size
        self.headers = headers if headers is not None else {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, n=-1):
        if self._pos >= len(self._data):
            return b""
        step = self._chunk if n is None or n < 0 else min(n, self._chunk)
        out = self._data[self._pos : self._pos + step]
        self._pos += len(out)
        return out


def http_error(code: int, remaining: str = "10", url: str = "https://api.github.com/x") -> urllib.error.HTTPError:
    msg = email.message.Message()
    msg.add_header("X-RateLimit-Remaining", remaining)
    return urllib.error.HTTPError(url, code, f"HTTP {code}", msg, None)


class VersionTests(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(updater.parse_version("v1.1.3"), (1, 1, 3))
        self.assertEqual(updater.parse_version("1.2"), (1, 2))
        self.assertEqual(updater.parse_version("1.1.3-beta.1"), (1, 1, 3))
        self.assertEqual(updater.parse_version(""), ())
        self.assertEqual(updater.normalize_version("v1.1.3"), "1.1.3")

    def test_is_newer(self):
        self.assertTrue(updater.is_newer("v1.1.4", "1.1.3"))
        self.assertTrue(updater.is_newer("1.1.10", "1.1.9"))
        self.assertTrue(updater.is_newer("1.2.0", "1.1.99"))
        self.assertTrue(updater.is_newer("2.0", "1.9.9"))
        self.assertFalse(updater.is_newer("1.1.3", "1.1.3"))
        self.assertFalse(updater.is_newer("v1.1.3", "1.1.4"))
        self.assertFalse(updater.is_newer("", "1.1.3"))
        self.assertFalse(updater.is_newer("1.1.3", ""))

    def test_app_version_matches_packaging_version_file(self):
        with open(os.path.join(REPO_ROOT, "packaging", "VERSION"), "r", encoding="utf-8") as f:
            file_version = f.read().strip()
        self.assertEqual(updater.APP_VERSION, file_version)
        self.assertEqual(updater.APP_VERSION, "1.1.3")


class ReleaseParsingTests(unittest.TestCase):
    def test_parse_release_payload(self):
        rel = updater.parse_release_payload(RELEASE_SAMPLE)
        self.assertEqual(rel["tag"], "v1.2.0")
        self.assertEqual(rel["version"], "1.2.0")
        self.assertIn("자동 업데이트", rel["notes"])
        self.assertEqual(len(rel["assets"]), 3)
        self.assertEqual(rel["assets"][0]["name"], "CaptureStudioLite_Setup.exe")
        self.assertEqual(rel["assets"][0]["url"], "https://example.invalid/download/CaptureStudioLite_Setup.exe")
        self.assertEqual(rel["assets"][0]["size"], 16000000)

    def test_parse_release_payload_errors(self):
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.parse_release_payload([])
        self.assertEqual(ctx.exception.kind, "parse")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.parse_release_payload({"assets": []})
        self.assertEqual(ctx.exception.kind, "parse")
        # assets without name/url are skipped, missing body/size tolerated
        rel = updater.parse_release_payload({"tag_name": "v1.0.0", "assets": [{"name": "x"}, "junk", {"name": "a.exe", "browser_download_url": "https://e/a", "size": "bad"}]})
        self.assertEqual(len(rel["assets"]), 1)
        self.assertEqual(rel["assets"][0]["size"], 0)

    def test_pick_asset(self):
        assets = updater.parse_release_payload(RELEASE_SAMPLE)["assets"]
        self.assertEqual(updater.pick_asset(assets, "setup")["name"], "CaptureStudioLite_Setup.exe")
        self.assertEqual(updater.pick_asset(assets, "portable")["name"], "CaptureStudioLite.exe")
        self.assertIsNone(updater.pick_asset(assets, "source"))
        self.assertIsNone(updater.pick_asset(assets, "unknown"))
        self.assertIsNone(updater.pick_asset([], "setup"))
        self.assertIsNone(updater.pick_asset([{"name": "other.exe", "url": "https://e/o"}], "portable"))

    def test_check_for_update_has_update(self):
        calls = []

        def fake_get(url, timeout):
            calls.append((url, timeout))
            return RELEASE_SAMPLE

        res = updater.check_for_update(current="1.1.3", mode="portable", http_get=fake_get)
        self.assertTrue(res["has_update"])
        self.assertEqual(res["current"], "1.1.3")
        self.assertEqual(res["latest"], "1.2.0")
        self.assertEqual(res["asset"]["name"], "CaptureStudioLite.exe")
        self.assertEqual(calls[0][0], updater.RELEASES_LATEST_URL)

        res_setup = updater.check_for_update(current="1.1.3", mode="setup", http_get=fake_get)
        self.assertEqual(res_setup["asset"]["name"], "CaptureStudioLite_Setup.exe")

        res_src = updater.check_for_update(current="1.1.3", mode="source", http_get=fake_get)
        self.assertTrue(res_src["has_update"])
        self.assertIsNone(res_src["asset"])

    def test_check_for_update_up_to_date(self):
        res = updater.check_for_update(current="1.2.0", mode="portable", http_get=lambda url, timeout: RELEASE_SAMPLE)
        self.assertFalse(res["has_update"])
        res2 = updater.check_for_update(current="1.3.0", mode="portable", http_get=lambda url, timeout: RELEASE_SAMPLE)
        self.assertFalse(res2["has_update"])


class HttpErrorMappingTests(unittest.TestCase):
    def test_map_http_error_rate_limit(self):
        e = updater._map_url_error(http_error(403, remaining="0"))
        self.assertEqual(e.kind, "rate_limit")
        self.assertIn("한도", e.message)
        e = updater._map_url_error(http_error(429))
        self.assertEqual(e.kind, "rate_limit")

    def test_map_http_error_404_and_other(self):
        e = updater._map_url_error(http_error(404))
        self.assertEqual(e.kind, "http")
        self.assertIn("404", e.message)
        e = updater._map_url_error(http_error(500))
        self.assertEqual(e.kind, "http")
        self.assertIn("500", e.message)

    def test_map_offline_errors(self):
        e = updater._map_url_error(urllib.error.URLError("getaddrinfo failed"))
        self.assertEqual(e.kind, "offline")
        e = updater._map_url_error(TimeoutError("timed out"))
        self.assertEqual(e.kind, "offline")
        e = updater._map_url_error(OSError("network unreachable"))
        self.assertEqual(e.kind, "offline")
        e = updater._map_url_error(ValueError("boom"))
        self.assertEqual(e.kind, "unknown")

    def test_http_get_json_success_and_errors(self):
        body = json.dumps(RELEASE_SAMPLE).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(body, chunk_size=len(body))):
            data = updater.http_get_json(updater.RELEASES_LATEST_URL, timeout=5)
        self.assertEqual(data["tag_name"], "v1.2.0")

        with mock.patch("urllib.request.urlopen", side_effect=http_error(403, remaining="0")):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.http_get_json(updater.RELEASES_LATEST_URL)
        self.assertEqual(ctx.exception.kind, "rate_limit")

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.fetch_latest_release()
        self.assertEqual(ctx.exception.kind, "offline")

        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"not-json", chunk_size=8)):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.http_get_json(updater.RELEASES_LATEST_URL)
        self.assertEqual(ctx.exception.kind, "parse")


class DownloadAndVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="csl_upd_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_download_asset_streams_and_reports_progress(self):
        data = b"MZ" + bytes(range(256)) * 100
        progress = []
        dest = os.path.join(self.tmp, "sub", "CaptureStudioLite.exe")
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(data, chunk_size=1000)):
            out = updater.download_asset("https://example.invalid/file.exe", dest, progress_cb=lambda d, t: progress.append((d, t)))
        self.assertEqual(out, dest)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertFalse(os.path.exists(dest + ".part"))
        self.assertEqual(progress[-1], (len(data), len(data)))
        self.assertGreater(len(progress), 1)

    def test_download_asset_cleans_partial_file_on_error(self):
        def boom(*a, **k):
            raise urllib.error.URLError("offline")

        dest = os.path.join(self.tmp, "CaptureStudioLite.exe")
        with mock.patch("urllib.request.urlopen", side_effect=boom):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.download_asset("https://example.invalid/file.exe", dest)
        self.assertEqual(ctx.exception.kind, "offline")
        self.assertFalse(os.path.exists(dest))
        self.assertFalse(os.path.exists(dest + ".part"))

    def test_verify_pe_file(self):
        good = os.path.join(self.tmp, "good.exe")
        with open(good, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
        self.assertEqual(updater.verify_pe_file(good, min_size=100), 4098)

        small = os.path.join(self.tmp, "small.exe")
        with open(small, "wb") as f:
            f.write(b"MZ" + b"\x00" * 10)
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.verify_pe_file(small, min_size=100)
        self.assertEqual(ctx.exception.kind, "invalid_file")

        not_pe = os.path.join(self.tmp, "bad.txt")
        with open(not_pe, "wb") as f:
            f.write(b"<html>" + b"x" * 4096)
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.verify_pe_file(not_pe, min_size=100)
        self.assertEqual(ctx.exception.kind, "invalid_file")

        with self.assertRaises(updater.UpdateError) as ctx:
            updater.verify_pe_file(os.path.join(self.tmp, "missing.exe"), min_size=1)
        self.assertEqual(ctx.exception.kind, "invalid_file")


class InstallModeTests(unittest.TestCase):
    def test_source_mode(self):
        self.assertEqual(updater.detect_install_mode(frozen=False), "source")

    def test_setup_mode_onedir(self):
        exe = os.path.join(tempfile.gettempdir(), "install", "CaptureStudioLite.exe")
        meipass = os.path.join(tempfile.gettempdir(), "install", "_internal")
        self.assertEqual(updater.detect_install_mode(frozen=True, executable=exe, meipass=meipass), "setup")
        # PyInstaller 6 onedir where _MEIPASS is the exe directory itself
        self.assertEqual(updater.detect_install_mode(frozen=True, executable=exe, meipass=os.path.dirname(exe)), "setup")

    def test_portable_mode_onefile(self):
        exe = os.path.join(tempfile.gettempdir(), "install", "CaptureStudioLite.exe")
        meipass = os.path.join(tempfile.gettempdir(), "_MEI123456789")
        self.assertEqual(updater.detect_install_mode(frozen=True, executable=exe, meipass=meipass), "portable")


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="csl_backup_test_")
        self.root = os.path.join(self.tmp, "appdata")
        self.exe = os.path.join(self.tmp, "CaptureStudioLite.exe")
        with open(self.exe, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_create_backup_portable(self):
        bdir = updater.create_backup("1.1.3", "portable", self.exe, root=self.root)
        self.assertTrue(os.path.isdir(bdir))
        self.assertTrue(os.path.basename(bdir).startswith("v1.1.3_"))
        manifest_path = os.path.join(bdir, "backup_manifest.json")
        self.assertTrue(os.path.isfile(manifest_path))
        with open(manifest_path, "r", encoding="utf-8") as f:
            man = json.load(f)
        self.assertEqual(man["version"], "1.1.3")
        self.assertEqual(man["mode"], "portable")
        self.assertEqual(man["target_path"], os.path.abspath(self.exe))
        self.assertEqual(man["exe_name"], "CaptureStudioLite.exe")
        self.assertTrue(man["created_at"])
        self.assertEqual(man["file"], "CaptureStudioLite.exe")
        self.assertTrue(os.path.isfile(os.path.join(bdir, "CaptureStudioLite.exe")))
        listed = updater.list_backups(root=self.root)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["path"], bdir)

    def test_create_backup_setup_copies_install_dir(self):
        install_dir = os.path.join(self.tmp, "installed")
        os.makedirs(os.path.join(install_dir, "_internal"))
        exe = os.path.join(install_dir, "CaptureStudioLite.exe")
        with open(exe, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
        with open(os.path.join(install_dir, "_internal", "python311.dll"), "wb") as f:
            f.write(b"DLLDATA")
        bdir = updater.create_backup("1.1.3", "setup", exe, root=self.root)
        man = updater.load_backup_manifest(bdir)
        self.assertEqual(man["mode"], "setup")
        self.assertEqual(man["app_dir"], "app")
        self.assertTrue(os.path.isfile(os.path.join(bdir, "app", "CaptureStudioLite.exe")))
        self.assertTrue(os.path.isfile(os.path.join(bdir, "app", "_internal", "python311.dll")))

    def test_create_backup_rejects_unsupported_and_missing(self):
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.create_backup("1.1.3", "source", self.exe, root=self.root)
        self.assertEqual(ctx.exception.kind, "unsupported_mode")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.create_backup("1.1.3", "portable", os.path.join(self.tmp, "nope.exe"), root=self.root)
        self.assertEqual(ctx.exception.kind, "backup_failed")

    def test_prune_keeps_latest_three(self):
        b_root = updater.backups_dir(self.root)
        os.makedirs(b_root, exist_ok=True)
        for i in range(5):
            d = os.path.join(b_root, f"v1.0.{i}_old")
            os.makedirs(d)
            with open(os.path.join(d, "backup_manifest.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "version": f"1.0.{i}",
                        "mode": "portable",
                        "target_path": os.path.abspath(self.exe),
                        "exe_name": "CaptureStudioLite.exe",
                        "created_at": f"2026-01-0{i + 1}T00:00:00",
                        "file": "CaptureStudioLite.exe",
                    },
                    f,
                )
        removed = updater.prune_backups(keep=3, root=self.root)
        self.assertEqual(len(removed), 2)
        left = updater.list_backups(root=self.root)
        self.assertEqual(len(left), 3)
        self.assertEqual([m["version"] for m in left], ["1.0.4", "1.0.3", "1.0.2"])

    def test_list_backups_ignores_corrupt_dirs(self):
        b_root = updater.backups_dir(self.root)
        bad = os.path.join(b_root, "junk")
        os.makedirs(bad)
        with open(os.path.join(bad, "backup_manifest.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(updater.list_backups(root=self.root), [])
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.load_backup_manifest(bad)
        self.assertEqual(ctx.exception.kind, "backup_missing")


class HelperScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="csl_helper_test_")
        self.exe = os.path.join(self.tmp, "CaptureStudioLite.exe")
        self.log = os.path.join(self.tmp, "helper.log")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_update_helper_setup(self):
        setup = os.path.join(self.tmp, "CaptureStudioLite_Setup.exe")
        script = updater.build_update_helper_script("setup", 4321, setup, self.exe, self.log)
        self.assertIn('tasklist /FI "PID eq 4321"', script)
        self.assertIn(":waitloop", script)
        self.assertIn(f'start "" /WAIT "{setup}" /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS', script)
        self.assertIn(f'/DIR="{self.tmp}"', script)
        self.assertIn(f'start "" "{self.exe}"', script)
        self.assertIn("chcp 65001", script)
        self.assertIn('del "%~f0"', script)
        self.assertIn("\r\n", script)

    def test_update_helper_portable(self):
        new_exe = os.path.join(self.tmp, "updates", "v1.2.0", "CaptureStudioLite.exe")
        script = updater.build_update_helper_script("portable", 99, new_exe, self.exe, self.log)
        self.assertIn(f'copy /Y "{new_exe}" "{self.exe}"', script)
        self.assertIn("if not errorlevel 1 goto copied", script)
        self.assertIn(f'start "" "{self.exe}"', script)
        self.assertNotIn("/SILENT", script)
        self.assertNotIn("copy /Y" + " \"\"" , script)

    def test_update_helper_unsupported_mode(self):
        with self.assertRaises(updater.UpdateError):
            updater.build_update_helper_script("source", 1, self.exe, self.exe, self.log)

    def test_rollback_helper_portable(self):
        manifest = {
            "version": "1.1.2",
            "mode": "portable",
            "target_path": self.exe,
            "exe_name": "CaptureStudioLite.exe",
            "created_at": "2026-12-30T10:00:00",
            "file": "CaptureStudioLite.exe",
            "path": os.path.join(self.tmp, "backups", "v1.1.2_20261230_100000"),
        }
        script = updater.build_rollback_helper_script(manifest, 77, self.log)
        backup_exe = os.path.join(manifest["path"], "CaptureStudioLite.exe")
        self.assertIn(f'copy /Y "{backup_exe}" "{self.exe}"', script)
        self.assertIn(f'start "" "{self.exe}"', script)
        self.assertIn('tasklist /FI "PID eq 77"', script)

    def test_rollback_helper_setup(self):
        manifest = {
            "version": "1.1.2",
            "mode": "setup",
            "target_path": self.exe,
            "exe_name": "CaptureStudioLite.exe",
            "created_at": "2026-12-30T10:00:00",
            "app_dir": "app",
            "path": os.path.join(self.tmp, "backups", "v1.1.2_20261230_100000"),
        }
        script = updater.build_rollback_helper_script(manifest, 77, self.log)
        app_dir = os.path.join(manifest["path"], "app")
        self.assertIn(f'robocopy "{app_dir}" "{self.tmp}" /MIR /IS /IT', script)
        self.assertIn(f'start "" "{self.exe}"', script)

    def test_rollback_helper_unsupported_mode(self):
        with self.assertRaises(updater.UpdateError):
            updater.build_rollback_helper_script({"mode": "source", "target_path": self.exe, "path": self.tmp}, 1, self.log)


class PrepareFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="csl_flow_test_")
        self.root = os.path.join(self.tmp, "appdata")
        self.exe = os.path.join(self.tmp, "CaptureStudioLite.exe")
        with open(self.exe, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
        self.check = {
            "current": "1.1.3",
            "latest": "1.2.0",
            "has_update": True,
            "mode": "portable",
            "asset": {"name": "CaptureStudioLite.exe", "url": "https://example.invalid/CaptureStudioLite.exe", "size": 5000},
            "release": {"version": "1.2.0", "notes": "notes", "tag": "v1.2.0"},
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_download(self, url, dest_path, progress_cb=None, timeout=30.0):
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(b"MZ" + b"\x00" * (updater.MIN_ASSET_SIZE + 1024))
        if progress_cb:
            progress_cb(100, 200)
            progress_cb(200, 200)
        return dest_path

    def test_prepare_update_install_portable(self):
        with mock.patch.object(updater, "download_asset", side_effect=self._fake_download) as dl:
            out = updater.prepare_update_install(self.check, target_exe=self.exe, pid=1234, root=self.root)
        self.assertEqual(dl.call_count, 1)
        self.assertEqual(out["mode"], "portable")
        self.assertEqual(out["version"], "1.2.0")
        self.assertEqual(out["from_version"], "1.1.3")
        self.assertTrue(os.path.isfile(out["asset_path"]))
        self.assertTrue(os.path.isdir(out["backup_dir"]))
        self.assertTrue(os.path.isfile(os.path.join(out["backup_dir"], "backup_manifest.json")))
        self.assertTrue(os.path.isfile(out["helper_path"]))
        with open(out["helper_path"], "r", encoding="utf-8") as f:
            script = f.read()
        self.assertIn('copy /Y "', script)
        self.assertIn("PID eq 1234", script)
        self.assertIn(f'"{self.exe}"', script)

    def test_prepare_update_install_reuses_verified_download(self):
        # First call downloads; second call should reuse the verified file.
        with mock.patch.object(updater, "download_asset", side_effect=self._fake_download) as dl:
            updater.prepare_update_install(self.check, target_exe=self.exe, pid=1, root=self.root)
            updater.prepare_update_install(self.check, target_exe=self.exe, pid=2, root=self.root)
        self.assertEqual(dl.call_count, 1)

    def test_prepare_update_install_rejects_bad_download(self):
        def bad_download(url, dest_path, progress_cb=None, timeout=30.0):
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(dest_path, "wb") as f:
                f.write(b"<html>not an exe</html>" + b"x" * (updater.MIN_ASSET_SIZE + 1024))
            return dest_path

        with mock.patch.object(updater, "download_asset", side_effect=bad_download):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.prepare_update_install(self.check, target_exe=self.exe, pid=1, root=self.root)
        self.assertEqual(ctx.exception.kind, "invalid_file")
        # no backup should be created when verification fails
        self.assertEqual(updater.list_backups(root=self.root), [])

    def test_prepare_update_install_source_mode_and_errors(self):
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.prepare_update_install(dict(self.check, mode="source"), target_exe=self.exe, pid=1, root=self.root)
        self.assertEqual(ctx.exception.kind, "source_mode")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.prepare_update_install(dict(self.check, asset=None), target_exe=self.exe, pid=1, root=self.root)
        self.assertEqual(ctx.exception.kind, "no_asset")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.prepare_update_install(dict(self.check, latest="1.1.3"), target_exe=self.exe, pid=1, root=self.root)
        self.assertEqual(ctx.exception.kind, "not_newer")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.prepare_update_install(self.check, target_exe=os.path.join(self.tmp, "gone.exe"), pid=1, root=self.root)
        self.assertEqual(ctx.exception.kind, "target_missing")

    def test_prepare_update_install_setup(self):
        install_dir = os.path.join(self.tmp, "installed")
        os.makedirs(os.path.join(install_dir, "_internal"))
        exe = os.path.join(install_dir, "CaptureStudioLite.exe")
        with open(exe, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
        with open(os.path.join(install_dir, "_internal", "lib.dll"), "wb") as f:
            f.write(b"data")
        check = dict(
            self.check,
            mode="setup",
            asset={"name": "CaptureStudioLite_Setup.exe", "url": "https://example.invalid/CaptureStudioLite_Setup.exe", "size": 5000},
        )
        with mock.patch.object(updater, "download_asset", side_effect=self._fake_download):
            out = updater.prepare_update_install(check, target_exe=exe, pid=555, root=self.root)
        self.assertEqual(out["mode"], "setup")
        self.assertTrue(os.path.isfile(os.path.join(out["backup_dir"], "app", "CaptureStudioLite.exe")))
        with open(out["helper_path"], "r", encoding="utf-8") as f:
            script = f.read()
        self.assertIn("/SILENT", script)
        self.assertIn(f'/DIR="{install_dir}"', script)

    def test_prepare_rollback_portable(self):
        bdir = updater.create_backup("1.1.2", "portable", self.exe, root=self.root)
        manifests = updater.list_backups(root=self.root)
        out = updater.prepare_rollback(manifests[0], pid=4321, root=self.root)
        self.assertEqual(out["version"], "1.1.2")
        self.assertTrue(os.path.isfile(out["helper_path"]))
        with open(out["helper_path"], "r", encoding="utf-8") as f:
            script = f.read()
        self.assertIn(f'copy /Y "{os.path.join(bdir, "CaptureStudioLite.exe")}" "{self.exe}"', script)
        self.assertIn("PID eq 4321", script)

    def test_prepare_rollback_missing_target(self):
        bdir = updater.create_backup("1.1.2", "portable", self.exe, root=self.root)
        os.remove(self.exe)
        manifests = updater.list_backups(root=self.root)
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.prepare_rollback(manifests[0], pid=1, root=self.root)
        self.assertEqual(ctx.exception.kind, "target_missing")
        self.assertTrue(os.path.isdir(bdir))


if __name__ == "__main__":
    unittest.main(verbosity=2)
