"""Offscreen self-test executed by ``CaptureStudioLite.exe --self-test``.

Verifies that the optimised / pruned frozen build keeps every capability the
optimisations touched: lazy imports, storage, Pillow Gaussian blur, shared
editor image buffers, undo stack, paint-effect cache, on-demand recent
thumbnails and the installer's embedded backup restore CLI.
"""

import json
import os
import sys
import time
import traceback
import uuid


def _patch_storage_paths(storage_mod, base_dir: str) -> None:
    storage_mod.DOCS_DIR = os.path.join(base_dir, "Documents", "CaptureStudioLite")
    storage_mod.CAPTURES_DIR = os.path.join(storage_mod.DOCS_DIR, "Captures")
    storage_mod.EXPORTS_DIR = os.path.join(storage_mod.DOCS_DIR, "Exports")
    storage_mod.THUMBS_DIR = os.path.join(storage_mod.DOCS_DIR, "Thumbnails")
    storage_mod.BACKUP_DIR = os.path.join(storage_mod.DOCS_DIR, "Backup")
    storage_mod.APPDATA_DIR = os.path.join(base_dir, "AppData", "Local", "CaptureStudioLite")
    storage_mod.DB_PATH = os.path.join(storage_mod.APPDATA_DIR, "capture_studio_lite.db")
    storage_mod.SETTINGS_PATH = os.path.join(storage_mod.APPDATA_DIR, "settings.json")
    storage_mod.DEFAULT_SETTINGS["auto_save_dir"] = storage_mod.CAPTURES_DIR
    storage_mod.DEFAULT_SETTINGS["auto_save_date_subfolder"] = True


def _rmtree(path: str) -> None:
    for root, dirs, files in os.walk(path, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(root, name))
            except OSError:
                pass
        for name in dirs:
            try:
                os.rmdir(os.path.join(root, name))
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def _emit(text: str) -> None:
    """best-effort stdout write (sys.stdout is None in PyInstaller windowed apps)"""
    stream = getattr(sys, "stdout", None)
    if stream is None:
        return
    try:
        stream.write(text + "\n")
        stream.flush()
    except Exception:
        pass


def _write_result(out_path, payload: dict) -> None:
    if not out_path:
        return
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _pump(app, rounds: int = 40) -> None:
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.003)


def _progress(out_path, step: str) -> None:
    """Persist the current step before continuing so a native crash still leaves a marker."""
    _write_result(out_path, {"ok": False, "progress": step})


def run_self_test(main_mod, out_path=None) -> int:
    checks = []
    base_tmp = os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp"
    tmp = os.path.join(base_tmp, "csl_selftest_" + uuid.uuid4().hex)
    os.makedirs(tmp, exist_ok=True)
    win = None
    try:
        _progress(out_path, "start")
        from PyQt5.QtCore import QRect, QRectF
        from PyQt5.QtGui import QColor, QImage, QPainter
        from PyQt5.QtWidgets import QApplication

        _progress(out_path, "creating_qapplication")
        app = QApplication.instance() or QApplication([])
        _progress(out_path, "qapplication_ready:" + app.platformName())
        checks.append("qt_app:" + app.platformName())

        # 1) Lazy import contract: heavy modules must not load before they are needed.
        early = [m for m in ("result_editor", "manual_dialog", "capture_overlay", "updater", "update_dialog") if m in sys.modules]
        assert not early, f"heavy modules imported too early: {early}"

        import storage as storage_mod

        _patch_storage_paths(storage_mod, tmp)
        main_mod.CAPTURES_DIR = storage_mod.CAPTURES_DIR

        _progress(out_path, "creating_mainwindow")
        win = main_mod.MainWindow()
        _progress(out_path, "mainwindow_ready")
        still_early = [m for m in ("result_editor", "manual_dialog", "capture_overlay", "updater", "update_dialog") if m in sys.modules]
        assert not still_early, f"heavy modules imported during MainWindow init: {still_early}"
        assert "PIL" not in sys.modules, "PIL was imported at startup"
        checks.append("lazy_imports")

        # 1b) Silent tray startup: the launcher is created hidden, the tray icon is visible and
        # start_in_tray() never shows the launcher (Windows startup entry or a direct double-click).
        assert not win.isVisible(), "launcher window must not be visible at startup"
        win.start_in_tray()
        _pump(app, 5)
        assert not win.isVisible(), "start_in_tray() must keep the launcher hidden"
        assert win.tray.isVisible(), "tray icon must be visible after start_in_tray()"
        checks.append("silent_tray_start")

        # 1c) Tray click opens the launcher; closing it hides to the tray with no balloon/toast.
        balloon_calls = []
        _orig_show_message = win.tray.showMessage
        win.tray.showMessage = lambda *a, **k: balloon_calls.append(a)
        try:
            win._show_launcher()
            _pump(app, 5)
            assert win.isVisible(), "tray click must still open the launcher"
            win.close()
            _pump(app, 5)
            assert not win.isVisible(), "closing the launcher must hide it to the tray"
            assert not balloon_calls, "tray balloon notification must not be shown"
        finally:
            win.tray.showMessage = _orig_show_message
        checks.append("silent_close_to_tray")

        # 1d) Cancelling a capture returns to the previous state: hidden in tray stays hidden;
        # a launcher that was open before the capture comes back.
        win.start_in_tray()
        win._hide_windows_for_capture()
        assert not win.isVisible()
        win._on_capture_cancel()
        _pump(app, 5)
        assert not win.isVisible(), "cancelling a capture from tray mode must not pop the launcher"
        win._show_launcher()
        _pump(app, 5)
        win._hide_windows_for_capture()
        win._on_capture_cancel()
        _pump(app, 5)
        assert win.isVisible(), "cancelling a capture must restore the launcher that was open"
        win.hide()
        _pump(app, 5)
        checks.append("capture_cancel_keeps_tray_state")

        # 1e) Single-instance guard (Windows only): a second launch is declined while the first lives.
        if sys.platform == "win32":
            mtx = "Local\\CaptureStudioLite_SelfTest_" + uuid.uuid4().hex
            assert main_mod._acquire_single_instance_mutex(mtx) is True
            assert main_mod._acquire_single_instance_mutex(mtx) is False, "second instance must be declined"
            checks.append("single_instance_mutex")

        # 2) Storage round-trip (SQLite + settings).
        svc = win.storage
        assert svc.settings["auto_save_dir"] == storage_mod.CAPTURES_DIR

        img = QImage(320, 200, QImage.Format_ARGB32)
        img.fill(QColor("#FFFFFF"))
        painter = QPainter(img)
        for y in range(0, 200, 10):
            for x in range(0, 320, 10):
                if ((x // 10) + (y // 10)) % 2:
                    painter.fillRect(x, y, 10, 10, QColor("#1F2937"))
        painter.end()

        path = svc.next_capture_path()
        assert img.save(path, "PNG", 100), "failed to save capture PNG"
        cid = svc.record_capture(path, "test", img.width(), img.height())
        items = svc.list_captures(newest_first=True)
        assert items and items[0]["id"] == cid
        backup = svc.export_backup_dict()
        assert backup["version"] == 2 and isinstance(backup["presets"], list)
        checks.append("storage_roundtrip")

        # 3) Editor (lazy imported on first capture): shared image buffers + shared undo references.
        _progress(out_path, "creating_editor")
        ed = win._ensure_editor()
        assert "result_editor" in sys.modules
        _progress(out_path, "editor_created")
        ed.load_image(img, cid, path)
        _progress(out_path, "editor_image_loaded")
        assert ed.canvas.base_image.width() == 320 and ed.canvas.base_image.height() == 200
        assert ed.canvas.base_image is ed._orig_image, "original/base image do not share one buffer"
        ed.canvas.push_undo()
        assert ed.canvas.undo_stack[-1][0] is ed.canvas.base_image, "undo stack deep-copied the base image"
        checks.append("shared_image_buffers")

        # 4) Pillow GaussianBlur works inside the pruned frozen build (same pixels as direct PIL call).
        import editor_window as ew
        from PIL import Image as PilImage
        from PIL import ImageFilter as PilImageFilter

        pim = PilImage.new("RGBA", (32, 32), (255, 255, 255, 255))
        pb = pim.filter(PilImageFilter.GaussianBlur(radius=2.0))
        assert pb.size == (32, 32)

        blur_rect = QRect(40, 30, 120, 90)
        blurred = ew.apply_blur(img, blur_rect, 12)
        assert blurred.size() == img.size()
        assert blurred.pixel(2, 2) == img.pixel(2, 2), "blur changed pixels outside its rect"

        sub = img.copy(blur_rect).convertToFormat(QImage.Format_RGBA8888)
        ptr = sub.bits()
        if hasattr(ptr, "setsize"):
            ptr.setsize(sub.byteCount())
        pil_src = PilImage.frombuffer("RGBA", (sub.width(), sub.height()), bytes(ptr), "raw", "RGBA", sub.bytesPerLine(), 1)
        pil_out = pil_src.filter(PilImageFilter.GaussianBlur(radius=max(1.0, 12 * 0.35)))
        raw2 = pil_out.tobytes("raw", "RGBA")
        expected = QImage(raw2, pil_out.width, pil_out.height, pil_out.width * 4, QImage.Format_RGBA8888).copy()
        cx, cy = blur_rect.width() // 2, blur_rect.height() // 2
        assert blurred.pixel(blur_rect.x() + cx, blur_rect.y() + cy) == expected.pixel(cx, cy), "blur differs from Pillow output"
        checks.append("pillow_blur_integration")

        # 5) Paint pass: effect cache is built once and reused; checkerboard pattern renders.
        _progress(out_path, "paint_test")
        canvas = ed.canvas
        canvas.items.append(ew.EditorItem(kind="mosaic", rect=QRectF(60, 50, 90, 70), strength=12))
        canvas.release_render_cache()
        canvas._update_widget_size()
        shot1 = canvas.grab()
        sig1 = canvas._effect_cache_sig
        assert canvas._effect_cache is not None and sig1 is not None
        shot2 = canvas.grab()
        assert canvas._effect_cache_sig == sig1 and shot2.size() == shot1.size()
        checks.append("paint_effect_cache")

        # 6) Recent thumbnails: lazy/chunked while visible, freed when hidden, rebuilt on show.
        _progress(out_path, "thumbnail_test")
        _pump(app)
        assert ed.recent_list.count() == 1, f"expected 1 thumbnail, got {ed.recent_list.count()}"
        assert not ed._recent_dirty
        ed.hide()
        _pump(app, 5)
        assert ed.recent_list.count() == 0, "thumbnails were not released when hidden"
        assert ed._recent_dirty is True
        ed.show()
        _pump(app)
        assert ed.recent_list.count() == 1, "thumbnails were not rebuilt when shown"
        checks.append("ondemand_thumbnails")

        # 7) Embedded backup payload (exported setup EXE format) + installer CLI.
        _progress(out_path, "backup_test")
        payload = {
            "version": 2,
            "settings": {
                "auto_save": False,
                "auto_save_dir": os.path.join(tmp, "other_pc_user", "Documents", "CaptureStudioLite", "Captures"),
                "editor_prefs": {"pen_width": 7, "blur_strength": 14},
                "global_hotkeys": {"fixed_capture": "Ctrl+Alt+1", "freeform_capture": "Ctrl+Alt+2", "open_history": "Ctrl+Alt+3"},
            },
            "presets": [{"name": "셀프테스트", "width": 777, "height": 555}],
        }
        fake_setup = os.path.join(tmp, "CaptureStudioLite_Setup_with_backup.exe")
        with open(fake_setup, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
            f.write(main_mod.BACKUP_START_TAG)
            f.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            f.write(main_mod.BACKUP_END_TAG)

        parsed = main_mod.read_embedded_backup_from_exe(fake_setup)
        assert parsed is not None and parsed["settings"]["auto_save"] is False
        assert main_mod.run_installer_cli(["CaptureStudioLite.exe", "--has-backup", fake_setup]) == 0
        assert main_mod.run_installer_cli(["CaptureStudioLite.exe", "--has-backup", path]) == 3
        assert main_mod.run_installer_cli(["CaptureStudioLite.exe", "--import-backup", fake_setup]) == 0

        svc2 = storage_mod.StorageService()
        assert svc2.settings["auto_save"] is False
        assert svc2.settings["editor_prefs"]["pen_width"] == 7
        assert svc2.settings["editor_prefs"]["blur_strength"] == 14
        assert svc2.settings["global_hotkeys"]["fixed_capture"] == "Ctrl+Alt+1"
        assert svc2.settings["auto_save_dir"] == storage_mod.CAPTURES_DIR, "foreign auto_save_dir was not reset"
        assert any(p["width"] == 777 and p["height"] == 555 for p in svc2.list_presets())
        checks.append("embedded_backup_restore")

        # 8) Updater: semver compare, release JSON parsing, asset picking, error mapping.
        _progress(out_path, "updater_test")
        import updater

        assert updater.parse_version("v1.1.4") == (1, 1, 4)
        assert updater.is_newer("v1.1.4", "1.1.3") and not updater.is_newer("1.1.3", "1.1.3")
        assert updater.is_newer("1.1.10", "1.1.9")
        sample_release = {
            "tag_name": "v9.9.9",
            "name": "Capture Studio Lite v9.9.9",
            "body": "- 샘플 릴리스 노트",
            "published_at": "2026-12-30T00:00:00Z",
            "html_url": "https://example.invalid/release",
            "assets": [
                {"name": "CaptureStudioLite_Setup.exe", "browser_download_url": "https://example.invalid/s.exe", "size": 111},
                {"name": "CaptureStudioLite.exe", "browser_download_url": "https://example.invalid/p.exe", "size": 222},
            ],
        }
        rel = updater.parse_release_payload(sample_release)
        assert rel["version"] == "9.9.9" and len(rel["assets"]) == 2
        assert updater.pick_asset(rel["assets"], "setup")["name"] == "CaptureStudioLite_Setup.exe"
        assert updater.pick_asset(rel["assets"], "portable")["url"] == "https://example.invalid/p.exe"
        assert updater.pick_asset(rel["assets"], "source") is None
        sample_check = updater.check_for_update(current=updater.APP_VERSION, mode="portable", http_get=lambda url, timeout: sample_release)
        assert sample_check["has_update"] and sample_check["latest"] == "9.9.9"
        assert sample_check["asset"]["name"] == "CaptureStudioLite.exe"
        assert updater.check_for_update(current="9.9.9", mode="setup", http_get=lambda url, timeout: sample_release)["has_update"] is False
        got_err = None
        try:
            updater.fetch_latest_release(http_get=lambda url, timeout: (_ for _ in ()).throw(updater.UpdateError("offline", "연결 실패")))
        except updater.UpdateError as e:
            got_err = e
        assert got_err is not None and got_err.kind == "offline"
        checks.append("updater_core")

        # 9) Automatic backup: manifest + snapshot + pruning + helper script generation.
        _progress(out_path, "updater_backup_test")
        upd_root = os.path.join(tmp, "updater_root")
        fake_exe = os.path.join(tmp, "CaptureStudioLite.exe")
        with open(fake_exe, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
        b1 = updater.create_backup(updater.APP_VERSION, "portable", fake_exe, root=upd_root)
        man = updater.load_backup_manifest(b1)
        assert man["version"] == updater.APP_VERSION and man["mode"] == "portable"
        assert man["target_path"] == os.path.abspath(fake_exe) and man["exe_name"] == "CaptureStudioLite.exe"
        assert os.path.isfile(os.path.join(b1, "CaptureStudioLite.exe")) and man.get("created_at")
        b_root = updater.backups_dir(upd_root)
        for i, ts in enumerate(["2026-01-01T00:00:01", "2026-01-02T00:00:01", "2026-01-03T00:00:01"]):
            d = os.path.join(b_root, f"v1.1.{i}_old")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "CaptureStudioLite.exe"), "wb") as f:
                f.write(b"MZ" + b"\x00" * 16)
            with open(os.path.join(d, "backup_manifest.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "version": f"1.1.{i}",
                        "mode": "portable",
                        "target_path": os.path.abspath(fake_exe),
                        "exe_name": "CaptureStudioLite.exe",
                        "created_at": ts,
                        "file": "CaptureStudioLite.exe",
                    },
                    f,
                )
        updater.prune_backups(keep=3, root=upd_root)
        remaining = updater.list_backups(root=upd_root)
        assert len(remaining) == 3, f"prune should keep 3 backups, got {len(remaining)}"
        assert remaining[0]["path"] == b1
        assert all(m.get("created_at") != "2026-01-01T00:00:01" for m in remaining)
        scr_portable = updater.build_update_helper_script("portable", 12345, os.path.join(tmp, "new.exe"), fake_exe, os.path.join(tmp, "helper.log"))
        assert "tasklist" in scr_portable and "copy /Y" in scr_portable and "/SILENT" not in scr_portable
        scr_setup = updater.build_update_helper_script("setup", 12345, os.path.join(tmp, "CaptureStudioLite_Setup.exe"), fake_exe, os.path.join(tmp, "helper.log"))
        assert "/SILENT" in scr_setup and "/CLOSEAPPLICATIONS" in scr_setup and "/DIR=" in scr_setup
        assert "copy /Y" in updater.build_rollback_helper_script(man, 12345, os.path.join(tmp, "helper.log"))
        setup_man = dict(man, mode="setup", app_dir="app")
        assert "robocopy" in updater.build_rollback_helper_script(setup_man, 12345, os.path.join(tmp, "helper.log"))
        checks.append("updater_backup_and_scripts")

        # 10) Update panel UI: version chip, default-off startup check, backup list, result rendering.
        _progress(out_path, "update_panel_test")
        from update_dialog import UpdateDialog, UpdatePanel

        panel = UpdatePanel(svc, main_window=win, root=upd_root)
        assert f"v{updater.APP_VERSION}" in panel.current_ver_label.text()
        assert panel.start_chk.isChecked() is False, "startup update check must default to OFF"
        assert panel.rollback_btn.isEnabled() == (panel._mode != "source")
        panel.show_check_result(sample_check)
        assert not panel.update_btn.isHidden()
        assert panel.update_btn.isEnabled() == (panel._mode != "source")
        panel.show_check_result({"current": updater.APP_VERSION, "latest": updater.APP_VERSION, "has_update": False, "release": {}, "mode": panel._mode, "asset": None})
        assert "최신 버전" in panel.status_label.text() and panel.update_btn.isHidden()
        panel.deleteLater()
        upd_dlg = UpdateDialog(svc, main_window=win, root=upd_root)
        assert upd_dlg.windowTitle() and upd_dlg.panel is not None
        upd_dlg.deleteLater()
        _pump(app, 5)
        checks.append("update_panel_ui")

        result = {"ok": True, "checks": checks}
        _emit("SELFTEST_OK " + json.dumps(result, ensure_ascii=False))
        _write_result(out_path, result)
        return 0
    except Exception as e:  # noqa: BLE001
        tb = traceback.format_exc()
        _emit(tb)
        result = {"ok": False, "checks": checks, "error": str(e), "traceback": tb}
        _emit("SELFTEST_FAIL " + json.dumps(result, ensure_ascii=False))
        _write_result(out_path, result)
        return 1
    finally:
        if win is not None:
            try:
                win.hotkey_mgr.unregister_all()
            except Exception:
                pass
            try:
                win._really_quit = True
                if win.editor is not None:
                    win.editor._allow_close = True
                    win.editor.close()
                win.tray.hide()
                win.close()
            except Exception:
                pass
        try:
            app.processEvents()
        except Exception:
            pass
        _rmtree(tmp)
