"""Render offscreen screenshots of the Update dialog / Settings '업데이트' tab.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/capture_update_ui.py
Outputs PNGs into ../tests_out/ (work/capture-studio-lite/tests_out/).
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
SRC_DIR = os.path.join(REPO_ROOT, "src")
OUT_DIR = os.path.join(REPO_ROOT, "tests_out")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QTabWidget  # noqa: E402

import selftest  # noqa: E402
import storage as storage_mod  # noqa: E402
import updater  # noqa: E402
from update_dialog import UpdateDialog  # noqa: E402


SAMPLE_NOTES = """## v1.1.4 변경 사항
- 프로그램 내 업데이트 확인·다운로드 속도 개선
- 백업 목록에서 원하는 시점의 이전 버전을 골라 롤백
- 캡처 편집창 단축키 안내 표시 개선
- 버그 수정: 다중 모니터에서 영역 선택 테두리가 어긋나던 문제"""


def pump(app, rounds=30):
    for _ in range(rounds):
        app.processEvents()


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="csl_ui_shot_")
    app = QApplication.instance() or QApplication(sys.argv)
    try:
        selftest._patch_storage_paths(storage_mod, tmp)
        svc = storage_mod.StorageService()

        # temp updater root with one fake backup so the rollback section is populated
        root = os.path.join(tmp, "updater_root")
        fake_install = os.path.join(tmp, "installed")
        os.makedirs(fake_install)
        fake_exe = os.path.join(fake_install, "CaptureStudioLite.exe")
        with open(fake_exe, "wb") as f:
            f.write(b"MZ" + b"\x00" * 4096)
        updater.create_backup("1.1.3", "portable", fake_exe, root=root)

        # 1) Initial dialog state (before checking)
        dlg = UpdateDialog(svc, main_window=None, root=root, mode="portable", version="1.1.3")
        dlg.show()
        pump(app, 40)
        p1 = os.path.join(OUT_DIR, "update_dialog_initial.png")
        dlg.grab().save(p1, "PNG")
        print("saved", p1)

        # 2) After check: newer version available with release notes + download button
        check = {
            "current": "1.1.3",
            "latest": "1.1.4",
            "has_update": True,
            "mode": "portable",
            "asset": {
                "name": "CaptureStudioLite.exe",
                "url": "https://example.invalid/CaptureStudioLite.exe",
                "size": 21395000,
            },
            "release": {
                "tag": "v1.1.4",
                "version": "1.1.4",
                "name": "Capture Studio Lite v1.1.4",
                "notes": SAMPLE_NOTES,
                "published_at": "2026-12-30T10:00:00Z",
                "html_url": "https://github.com/Kimtaeyoun0917/capture-studio-lite/releases/tag/v1.1.4",
                "assets": [],
            },
        }
        dlg.panel.show_check_result(check)
        pump(app, 30)
        p2 = os.path.join(OUT_DIR, "update_dialog_available.png")
        dlg.grab().save(p2, "PNG")
        print("saved", p2)

        # 3) Progress state mid-download
        dlg.panel._set_busy(True)
        dlg.panel._on_progress(9_800_000, 21_395_000)
        pump(app, 20)
        p3 = os.path.join(OUT_DIR, "update_dialog_downloading.png")
        dlg.grab().save(p3, "PNG")
        print("saved", p3)
        dlg.close()

        # 4) Settings dialog "업데이트" tab (source-mode rendering shows the dev notice; installed
        #    builds show the same panel with the mode chip replaced by 설치 버전(Setup)/포터블(Portable))
        import main as main_mod

        sdlg = main_mod.SettingsDialog(svc, None, lambda: None, main_window=None)
        tabs = sdlg.findChild(QTabWidget)
        if tabs is not None:
            for i in range(tabs.count()):
                if tabs.tabText(i) == "업데이트":
                    tabs.setCurrentIndex(i)
                    break
        sdlg.resize(760, 680)
        sdlg.show()
        pump(app, 40)
        p4 = os.path.join(OUT_DIR, "settings_update_tab.png")
        sdlg.grab().save(p4, "PNG")
        print("saved", p4)
        sdlg.close()
        return 0
    finally:
        try:
            app.processEvents()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
