import json
import os
import shutil
import sqlite3
import subprocess
import sys
from typing import Optional

try:
    import winreg
except ImportError:
    winreg = None

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

BACKUP_START_TAG = b"\n###CAPTURESTUDIOLITE_BACKUP_START###"
BACKUP_END_TAG = b"###CAPTURESTUDIOLITE_BACKUP_END###"
APP_NAME = "Capture Studio Lite"
APP_VERSION = "1.0.0"


def resource_path(rel_name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_name)


def read_embedded_backup() -> Optional[dict]:
    """Read optional backed-up settings payload appended to the end of this Setup EXE."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        with open(sys.executable, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            # Scan last 256KB for embedded JSON backup payload
            read_len = min(size, 262144)
            f.seek(size - read_len)
            tail = f.read(read_len)
        s = tail.rfind(BACKUP_START_TAG)
        e = tail.rfind(BACKUP_END_TAG)
        if s != -1 and e != -1 and e > s:
            raw_json = tail[s + len(BACKUP_START_TAG) : e].decode("utf-8")
            return json.loads(raw_json)
    except Exception:
        pass
    return None


def restore_backup_data(data: dict) -> None:
    appdata = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "CaptureStudioLite")
    os.makedirs(appdata, exist_ok=True)
    settings_path = os.path.join(appdata, "settings.json")
    db_path = os.path.join(appdata, "capture_studio_lite.db")

    settings = data.get("settings")
    if isinstance(settings, dict):
        # Reset auto_save_dir if it points to another user's profile that doesn't exist
        save_dir = settings.get("auto_save_dir", "")
        if save_dir and not os.path.exists(os.path.dirname(save_dir)):
            settings["auto_save_dir"] = os.path.join(os.path.expanduser("~"), "Documents", "CaptureStudioLite", "Captures")
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)

    presets = data.get("presets")
    if isinstance(presets, list) and presets:
        with sqlite3.connect(db_path) as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS Presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL
                )
                """
            )
            con.execute("DELETE FROM Presets")
            for p in presets:
                w = int(p.get("width", 800))
                h = int(p.get("height", 600))
                name = p.get("name") or f"{w} × {h}"
                con.execute("INSERT INTO Presets (name, width, height) VALUES (?, ?, ?)", (name, w, h))


def create_shortcut(lnk_path: str, target_exe: str, icon_path: str, work_dir: str) -> None:
    os.makedirs(os.path.dirname(lnk_path), exist_ok=True)
    ps = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$s = $ws.CreateShortcut("{lnk_path}"); '
        f'$s.TargetPath = "{target_exe}"; '
        f'$s.WorkingDirectory = "{work_dir}"; '
        f'$s.IconLocation = "{icon_path}"; '
        f'$s.Save()'
    )
    subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], check=False, creationflags=0x08000000)


class SetupWizard(QWidget):
    def __init__(self):
        super().__init__()
        self.embedded_backup = read_embedded_backup()
        self.setWindowTitle(f"{APP_NAME} 설치 마법사")
        ico = resource_path("capture_studio.ico")
        if os.path.exists(ico):
            self.setWindowIcon(QIcon(ico))
        self.setFixedSize(560, 440)
        self.setStyleSheet(
            """
            QWidget { background-color: #FFFFFF; color: #1E293B; font-family: '맑은 고딕'; }
            QLineEdit { background: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 5px; padding: 6px 8px; font-size: 12px; }
            QCheckBox { color: #1E293B; font-size: 12px; spacing: 6px; }
            QPushButton { background-color: #2563EB; color: #FFFFFF; border: none; border-radius: 6px; padding: 8px 18px; font-weight: bold; font-size: 13px; }
            QPushButton:hover { background-color: #1D4ED8; }
            QProgressBar { border: 1px solid #CBD5E1; border-radius: 5px; text-align: center; height: 22px; background: #F1F5F9; }
            QProgressBar::chunk { background-color: #2563EB; border-radius: 4px; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Banner
        banner = QFrame()
        banner.setStyleSheet("background-color: #1E3A8A;")
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(24, 20, 24, 20)
        t = QLabel(f"{APP_NAME} 설치 프로그램")
        t.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: bold; background: transparent;")
        s = QLabel("고해상도 화면 캡처 · 이미지 편집 · 수동 모자이크/블러 · 자동 저장 (라이트 버전)")
        s.setStyleSheet("color: #BFDBFE; font-size: 12px; background: transparent;")
        b_lay.addWidget(t)
        b_lay.addWidget(s)
        root.addWidget(banner)

        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(10)

        if self.embedded_backup is not None:
            badge = QLabel("✓ 백업된 내 설정(단축키 · 환경설정 · 프리셋)이 포함되어 있습니다. 설치 시 자동 복원됩니다.")
            badge.setWordWrap(True)
            badge.setStyleSheet(
                "background-color: #ECFDF5; color: #065F46; border: 1px solid #6EE7B7; "
                "border-radius: 6px; padding: 8px 10px; font-size: 12px; font-weight: bold;"
            )
            v.addWidget(badge)

        v.addWidget(QLabel("설치 위치:"))
        dir_row = QHBoxLayout()
        default_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs", "CaptureStudioLite")
        self.dir_edit = QLineEdit(default_dir)
        browse_btn = QPushButton("변경...")
        browse_btn.setStyleSheet("background-color: #475569; padding: 6px 12px; font-size: 12px;")
        browse_btn.clicked.connect(self._browse)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(browse_btn)
        v.addLayout(dir_row)

        self.chk_desktop = QCheckBox("바탕화면 바로가기 만들기")
        self.chk_desktop.setChecked(True)
        v.addWidget(self.chk_desktop)

        self.chk_startmenu = QCheckBox("시작 메뉴(Windows 검색)에 등록")
        self.chk_startmenu.setChecked(True)
        v.addWidget(self.chk_startmenu)

        self.chk_startup = QCheckBox("Windows 시작 시 자동 실행 (트레이 상주)")
        self.chk_startup.setChecked(True)
        v.addWidget(self.chk_startup)

        self.chk_launch = QCheckBox("설치 완료 후 Capture Studio Lite 바로 실행")
        self.chk_launch.setChecked(True)
        v.addWidget(self.chk_launch)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        v.addWidget(self.progress)

        self.status_lbl = QLabel("설치 준비 완료")
        self.status_lbl.setStyleSheet("color: #475569; font-size: 11px;")
        v.addWidget(self.status_lbl)

        v.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        self.install_btn = QPushButton("설치 시작")
        self.install_btn.clicked.connect(self._do_install)
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.setStyleSheet("background-color: #64748B;")
        self.cancel_btn.clicked.connect(self.close)
        btns.addWidget(self.install_btn)
        btns.addWidget(self.cancel_btn)
        v.addLayout(btns)

        root.addWidget(body, 1)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "설치 폴더 선택", self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)

    def _step(self, pct: int, msg: str):
        self.progress.setValue(pct)
        self.status_lbl.setText(msg)
        QApplication.processEvents()

    def _do_install(self):
        install_dir = self.dir_edit.text().strip()
        if not install_dir:
            return
        self.install_btn.setEnabled(False)
        try:
            self._step(10, "기존 실행 프로세스 정리 중...")
            subprocess.run(["taskkill", "/F", "/IM", "CaptureStudioLite.exe"], capture_output=True, creationflags=0x08000000)

            self._step(25, "설치 파일 복사 중...")
            os.makedirs(install_dir, exist_ok=True)
            src_exe = resource_path("CaptureStudioLite.exe")
            dst_exe = os.path.join(install_dir, "CaptureStudioLite.exe")
            shutil.copy2(src_exe, dst_exe)

            src_ico = resource_path("capture_studio.ico")
            dst_ico = os.path.join(install_dir, "capture_studio.ico")
            if os.path.exists(src_ico):
                shutil.copy2(src_ico, dst_ico)

            # Save clean SetupTemplate.exe so Capture Studio Lite can export portable backup installers later
            if getattr(sys, "frozen", False):
                self._step(45, "설정 백업용 설치 템플릿 저장 중...")
                tpl_dst = os.path.join(install_dir, "SetupTemplate.exe")
                with open(sys.executable, "rb") as f:
                    raw = f.read()
                idx = raw.rfind(BACKUP_START_TAG)
                if idx != -1:
                    raw = raw[:idx]
                with open(tpl_dst, "wb") as f:
                    f.write(raw)

            # Restore embedded backup settings if present
            if self.embedded_backup is not None:
                self._step(60, "백업된 설정 및 단축키 자동 복원 중...")
                restore_backup_data(self.embedded_backup)

            # Shortcuts
            desktop_lnk = os.path.join(os.path.expanduser("~"), "Desktop", f"{APP_NAME}.lnk")
            startmenu_dir = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", APP_NAME)
            startmenu_lnk = os.path.join(startmenu_dir, f"{APP_NAME}.lnk")

            if self.chk_desktop.isChecked():
                self._step(72, "바탕화면 바로가기 생성 중...")
                create_shortcut(desktop_lnk, dst_exe, dst_ico, install_dir)

            if self.chk_startmenu.isChecked():
                self._step(80, "시작 메뉴 등록 중...")
                create_shortcut(startmenu_lnk, dst_exe, dst_ico, install_dir)

            # Windows startup option
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as rk:
                if self.chk_startup.isChecked():
                    winreg.SetValueEx(rk, "CaptureStudioLite", 0, winreg.REG_SZ, f'"{dst_exe}"')
                else:
                    try:
                        winreg.DeleteValue(rk, "CaptureStudioLite")
                    except FileNotFoundError:
                        pass

            # Create uninstaller script & register in Windows Apps & Features (HKCU Uninstall)
            self._step(90, "Windows 앱 목록 및 제거 프로그램 등록 중...")
            uninst_bat = os.path.join(install_dir, "Uninstall_CaptureStudioLite.bat")
            bat_content = (
                "@echo off\r\n"
                "chcp 65001 >nul\r\n"
                "taskkill /F /IM CaptureStudioLite.exe >nul 2>&1\r\n"
                f'del /F /Q "{desktop_lnk}" >nul 2>&1\r\n'
                f'rmdir /S /Q "{startmenu_dir}" >nul 2>&1\r\n'
                'reg delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" /v CaptureStudioLite /f >nul 2>&1\r\n'
                'reg delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\CaptureStudioLite" /f >nul 2>&1\r\n'
                f'start "" /b cmd /c "timeout /t 1 /nobreak >nul & rmdir /S /Q \\"{install_dir}\\""\r\n'
            )
            with open(uninst_bat, "w", encoding="utf-8") as f:
                f.write(bat_content)

            uninst_key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\CaptureStudioLite"
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, uninst_key) as uk:
                winreg.SetValueEx(uk, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
                winreg.SetValueEx(uk, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
                winreg.SetValueEx(uk, "Publisher", 0, winreg.REG_SZ, "Capture Studio Lite")
                winreg.SetValueEx(uk, "InstallLocation", 0, winreg.REG_SZ, install_dir)
                winreg.SetValueEx(uk, "DisplayIcon", 0, winreg.REG_SZ, dst_ico)
                winreg.SetValueEx(uk, "UninstallString", 0, winreg.REG_SZ, f'cmd /c "{uninst_bat}"')
                winreg.SetValueEx(uk, "NoModify", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(uk, "NoRepair", 0, winreg.REG_DWORD, 1)

            self._step(100, "설치가 완료되었습니다!")
            QMessageBox.information(
                self,
                "설치 완료",
                f"{APP_NAME} 설치가 완료되었습니다!\n설치 경로: {install_dir}"
                + ("\n\n백업된 설정과 단축키도 함께 복원되었습니다." if self.embedded_backup else ""),
            )

            if self.chk_launch.isChecked():
                subprocess.Popen([dst_exe], cwd=install_dir)
            self.close()
        except Exception as e:
            self.install_btn.setEnabled(True)
            QMessageBox.critical(self, "설치 오류", f"설치 중 오류가 발생했습니다:\n{e}")


def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    w = SetupWizard()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
