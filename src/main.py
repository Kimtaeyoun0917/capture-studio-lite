import ctypes
import json
import os
import sys
import time
import traceback
from typing import TYPE_CHECKING, Optional

try:
    import winreg
except ImportError:  # Windows가 아닌 테스트 환경
    winreg = None

BACKUP_START_TAG = b"\n###CAPTURESTUDIOLITE_BACKUP_START###"
BACKUP_END_TAG = b"###CAPTURESTUDIOLITE_BACKUP_END###"
SETUP_TEMPLATE_NAME = "SetupTemplate.exe"
SETUP_EXE_NAME = "CaptureStudioLite_Setup.exe"
BACKUP_SCAN_LIMIT = 1024 * 1024


def read_embedded_backup_from_exe(exe_path: str) -> Optional[dict]:
    """Read the optional settings backup payload (JSON) appended to a Setup EXE.
    Shared format between 'export portable setup EXE' and the installer's --import-backup CLI."""
    try:
        with open(exe_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            read_len = min(size, BACKUP_SCAN_LIMIT)
            f.seek(size - read_len)
            tail = f.read(read_len)
        s = tail.rfind(BACKUP_START_TAG)
        e = tail.rfind(BACKUP_END_TAG)
        if s != -1 and e != -1 and e > s:
            raw_json = tail[s + len(BACKUP_START_TAG) : e].decode("utf-8")
            data = json.loads(raw_json)
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return None


def apply_backup_payload(data: dict, storage_service=None) -> None:
    """Restore settings, hotkeys and presets from a backup payload."""
    from storage import CAPTURES_DIR, StorageService

    settings_data = data.get("settings")
    if isinstance(settings_data, dict):
        save_dir = settings_data.get("auto_save_dir", "")
        parent = os.path.dirname(save_dir) if save_dir else ""
        # If the saved folder belongs to another PC/user, fall back to this user's Documents folder (same as old installer wizard).
        if save_dir and parent and not os.path.exists(parent):
            settings_data["auto_save_dir"] = CAPTURES_DIR

    svc = storage_service if storage_service is not None else StorageService()
    svc.import_backup_dict(data)


def run_installer_cli(argv) -> int:
    """Fast CLI called by the Inno Setup installer ([Code]) before PyQt5 is loaded.
    --has-backup <setup.exe>    : 0 if a payload exists, 3 otherwise
    --import-backup <setup.exe> : restore the payload; 0 restored, 3 none, 4 error
    """
    if len(argv) < 3:
        return 4
    mode, target = argv[1], argv[2]
    data = read_embedded_backup_from_exe(target)
    if mode == "--has-backup":
        return 0 if data is not None else 3
    if mode == "--import-backup":
        if data is None:
            return 3
        try:
            apply_backup_payload(data)
            return 0
        except Exception:
            return 4
    return 4


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] in ("--has-backup", "--import-backup"):
    sys.exit(run_installer_cli(sys.argv))


def get_app_exe_path() -> str:
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(__file__)


def is_windows_startup_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "CaptureStudioLite")
            return bool(val)
    except Exception:
        return False


def set_windows_startup(enabled: bool, exe_path: Optional[str] = None) -> None:
    if winreg is None:
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                target = exe_path or get_app_exe_path()
                winreg.SetValueEx(k, "CaptureStudioLite", 0, winreg.REG_SZ, f'"{target}"')
            else:
                try:
                    winreg.DeleteValue(k, "CaptureStudioLite")
                except FileNotFoundError:
                    pass
    except Exception:
        pass

from PyQt5.QtCore import Qt, QSize, QTimer, pyqtSignal
from PyQt5.QtGui import QGuiApplication, QImage, QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSystemTrayIcon,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from hotkeys import GlobalHotkeyManager
from icons import get_icon
from storage import CAPTURES_DIR, StorageService

# Heavy modules (editor window, manual dialog, capture overlay) are lazy-imported on first use to speed up startup.
if TYPE_CHECKING:
    from result_editor import CaptureResultWindow


class SettingsDialog(QDialog):
    def __init__(self, storage: StorageService, hotkey_mgr: GlobalHotkeyManager, on_applied, parent=None, on_save_editor_prefs=None, main_window=None):
        super().__init__(parent)
        self.storage = storage
        self.hotkey_mgr = hotkey_mgr
        self.on_applied = on_applied
        self.on_save_editor_prefs = on_save_editor_prefs
        self.main_window = main_window
        self.setWindowTitle("Capture Studio Lite - 환경설정 및 단축키")
        self.resize(760, 640)
        self.setStyleSheet(
            """
            QDialog { background-color: #F8FAFC; color: #1F2937; }
            QTabWidget::pane {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 8px;
            }
            QTabBar::tab {
                background-color: #F1F5F9;
                color: #475569;
                border: 1px solid #CBD5E1;
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 7px 9px;
                margin-right: 2px;
                font-family: '맑은 고딕';
                font-size: 12px;
            }
            QTabBar::tab:selected {
                background-color: #FFFFFF;
                color: #0F172A;
                font-weight: bold;
            }
            QScrollArea { background-color: #FFFFFF; border: none; }
            QWidget#tabPage { background-color: #FFFFFF; }
            QLabel, QCheckBox { color: #1F2937; font-family: '맑은 고딕'; font-size: 12px; background: transparent; }
            QLineEdit, QSpinBox, QKeySequenceEdit {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 5px 8px;
                font-family: '맑은 고딕';
                font-size: 12px;
            }
            QLineEdit:focus, QSpinBox:focus, QKeySequenceEdit:focus {
                border: 1.5px solid #2563EB;
            }
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: 1px solid #1D4ED8;
                border-radius: 5px;
                padding: 6px 14px;
                font-family: '맑은 고딕';
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            """
        )

        lay = QVBoxLayout(self)
        tabs = QTabWidget()

        # Tab 1: Auto-save & Global Hotkeys
        t1 = QWidget()
        t1.setObjectName("tabPage")
        f1 = QFormLayout(t1)
        f1.setSpacing(10)

        self.auto_save_chk = QCheckBox("캡처 완료 즉시 자동 저장 (고해상도 무손실 PNG)")
        self.auto_save_chk.setChecked(self.storage.settings.get("auto_save", True))
        f1.addRow(self.auto_save_chk)

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(self.storage.settings.get("auto_save_dir", CAPTURES_DIR))
        browse_btn = QPushButton("폴더 선택...")
        browse_btn.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(browse_btn)
        f1.addRow("자동 저장 폴더:", dir_row)

        self.date_sub_chk = QCheckBox("날짜별 하위 폴더 자동 생성 (YYYY-MM-DD)")
        self.date_sub_chk.setChecked(self.storage.settings.get("auto_save_date_subfolder", True))
        f1.addRow(self.date_sub_chk)

        self.auto_copy_chk = QCheckBox("캡처 완료 시 자동 클립보드 복사")
        self.auto_copy_chk.setChecked(self.storage.settings.get("auto_copy_clipboard", True))
        f1.addRow(self.auto_copy_chk)

        self.startup_chk = QCheckBox("Windows 시작 시 자동 실행 (트레이 상주)")
        self.startup_chk.setChecked(is_windows_startup_enabled())
        f1.addRow(self.startup_chk)

        self.max_hist_spin = QSpinBox()
        self.max_hist_spin.setRange(10, 999)
        self.max_hist_spin.setValue(min(999, int(self.storage.settings.get("max_history", 999))))
        f1.addRow("최근 캡처 최대 보관 수 (화면 100장 표시):", self.max_hist_spin)

        ep = self.storage.settings.get("editor_prefs", {})
        self.ui_scale_spin = QSpinBox()
        self.ui_scale_spin.setRange(70, 140)
        self.ui_scale_spin.setSingleStep(5)
        self.ui_scale_spin.setSuffix("%")
        self.ui_scale_spin.setValue(max(70, min(140, int(ep.get("ui_scale", 100)))))
        f1.addRow("메뉴 아이콘·글자 크기 (70%~140%):", self.ui_scale_spin)

        self.auto_resp_chk = QCheckBox("창 크기에 따라 메뉴 아이콘·글자 크기 자동 반응형 조절")
        self.auto_resp_chk.setChecked(bool(ep.get("auto_responsive_toolbar", True)))
        f1.addRow(self.auto_resp_chk)

        gh = self.storage.settings.get("global_hotkeys", {})
        self.gh_fixed = self._make_seq_edit(gh.get("fixed_capture", "Ctrl+Shift+1"))
        self.gh_free = self._make_seq_edit(gh.get("freeform_capture", "Ctrl+Shift+2"))
        self.gh_hist = self._make_seq_edit(gh.get("open_history", "Ctrl+Shift+3"))
        f1.addRow("전역 단축키 - 직접지정 캡처:", self.gh_fixed)
        f1.addRow("전역 단축키 - 자유형 캡처:", self.gh_free)
        f1.addRow("전역 단축키 - 캡처목록 열기:", self.gh_hist)
        tabs.addTab(t1, "자동저장 / 전역 단축키")

        # Tab 2: Editor Tool Hotkeys
        t2_scroll = QScrollArea()
        t2_scroll.setWidgetResizable(True)
        t2 = QWidget()
        t2.setObjectName("tabPage")
        f2 = QFormLayout(t2)
        f2.setSpacing(8)
        hint2 = QLabel("※ 입력 칸을 클릭한 뒤 원하는 키를 누르세요. 중복 시 기존 단축키와 자동 교체(스위칭)되고, 메뉴가 번호→알파벳 순으로 정렬됩니다.")
        hint2.setWordWrap(True)
        hint2.setStyleSheet("color: #2563EB; font-size: 11px;")
        f2.addRow(hint2)

        th = self.storage.settings.get("tool_hotkeys", {})
        self.tool_inputs = {}
        for tid, label in [
            ("select", "선택 / 이동"),
            ("pen", "펜"),
            ("highlighter", "형광펜"),
            ("rect", "네모 (사각형)"),
            ("circle", "원형"),
            ("arrow", "화살표"),
            ("text", "텍스트 쓰기"),
            ("mosaic", "모자이크"),
            ("blur", "블러"),
            ("crop", "자르기"),
            ("eraser", "지우개"),
        ]:
            ed = self._make_seq_edit(th.get(tid, ""))
            f2.addRow(f"{label}:", ed)
            self.tool_inputs[tid] = ed
        t2_scroll.setWidget(t2)
        tabs.addTab(t2_scroll, "편집 도구 단축키")

        # Tab 3: Editor Action Hotkeys
        t3 = QWidget()
        t3.setObjectName("tabPage")
        f3 = QFormLayout(t3)
        f3.setSpacing(10)
        hint3 = QLabel("※ 저장·실행취소·복사·붙여넣기 등 모든 편집 동작 단축키를 직접 지정할 수 있습니다.")
        hint3.setStyleSheet("color: #2563EB; font-size: 11px;")
        f3.addRow(hint3)

        ah = self.storage.settings.get("action_hotkeys", {})
        self.action_inputs = {}
        for aid, label in [
            ("save", "저장"),
            ("undo", "실행 취소"),
            ("redo", "다시 실행"),
            ("copy", "복사"),
            ("paste", "붙여넣기 (이미지/객체)"),
            ("delete", "선택 객체 삭제"),
            ("fit", "화면 꽉차게 맞춤"),
        ]:
            ed = self._make_seq_edit(ah.get(aid, ""))
            f3.addRow(f"{label}:", ed)
            self.action_inputs[aid] = ed
        tabs.addTab(t3, "편집 동작 단축키")

        # Tab 4: Backup & Restore + Save All + Reset + Portable Setup EXE builder
        t4 = QWidget()
        t4.setObjectName("tabPage")
        v4 = QVBoxLayout(t4)
        v4.setSpacing(12)
        v4.setContentsMargins(16, 16, 16, 16)

        info4 = QLabel(
            "현재 설정된 모든 단축키, 편집 설정(굵기·투명도·색상·도형채우기·텍스트 스타일), 자동 저장 옵션,\n"
            "지정 크기 프리셋을 저장·백업·복원·초기화할 수 있습니다.\n"
            "특히 '내 설정 포함 설치 EXE 만들기'를 사용하면, 다른 PC에서 실행하는 것만으로\n"
            "프로그램 설치와 동시에 내 단축키·편집 설정이 그대로 자동 복원됩니다."
        )
        info4.setWordWrap(True)
        info4.setStyleSheet("color: #334155; font-size: 12px; line-height: 1.5;")
        v4.addWidget(info4)

        btn_save_all_now = QPushButton("💾 현재 모든 설정(단축키·굵기·투명도·색상) 저장하기")
        btn_save_all_now.setMinimumHeight(40)
        btn_save_all_now.setStyleSheet("background-color: #059669; border-color: #047857; font-size: 13px; font-weight: bold;")
        btn_save_all_now.clicked.connect(self._save_all_settings_now)
        v4.addWidget(btn_save_all_now)

        b_row = QHBoxLayout()
        btn_backup_json = QPushButton("설정 백업 (JSON 저장)")
        btn_backup_json.clicked.connect(self._backup_json)
        btn_restore_json = QPushButton("설정 복원 (JSON 불러오기)")
        btn_restore_json.setStyleSheet("background-color: #0F766E; border-color: #0D9488;")
        btn_restore_json.clicked.connect(self._restore_json)
        b_row.addWidget(btn_backup_json)
        b_row.addWidget(btn_restore_json)
        v4.addLayout(b_row)

        btn_export_exe = QPushButton("📦 내 설정 포함 설치 파일(.exe) 만들기 (다른 PC 설치용)")
        btn_export_exe.setMinimumHeight(46)
        btn_export_exe.setStyleSheet("background-color: #6D28D9; border-color: #5B21B6; font-size: 13px; font-weight: bold;")
        btn_export_exe.clicked.connect(self._export_portable_setup_exe)
        v4.addWidget(btn_export_exe)

        r_row = QHBoxLayout()
        btn_reset_hk_tab = QPushButton("🔄 단축키만 기본값으로 초기화")
        btn_reset_hk_tab.setStyleSheet("background-color: #D97706; border-color: #B45309;")
        btn_reset_hk_tab.clicked.connect(self._reset_hotkeys)
        btn_reset_all_tab = QPushButton("⚠ 모든 설정(굵기·색상·단축키) 초기화")
        btn_reset_all_tab.setStyleSheet("background-color: #DC2626; border-color: #B91C1C;")
        btn_reset_all_tab.clicked.connect(self._reset_all_settings)
        r_row.addWidget(btn_reset_hk_tab)
        r_row.addWidget(btn_reset_all_tab)
        v4.addLayout(r_row)

        v4.addStretch()
        tabs.addTab(t4, "저장 / 백업 / 초기화")

        # Tab 5: Update + automatic backup & rollback (lazy import keeps startup light)
        try:
            from update_dialog import UpdatePanel

            self.update_panel = UpdatePanel(self.storage, main_window=main_window)
            tabs.addTab(self.update_panel, "업데이트")
        except Exception:
            self.update_panel = None

        lay.addWidget(tabs)

        btns = QHBoxLayout()
        reset_hk_btn = QPushButton("🔄 단축키 초기화")
        reset_hk_btn.setStyleSheet("background-color: #D97706; border-color: #B45309;")
        reset_hk_btn.clicked.connect(self._reset_hotkeys)
        reset_all_btn = QPushButton("전체 설정 초기화")
        reset_all_btn.setStyleSheet("background-color: #DC2626; border-color: #B91C1C;")
        reset_all_btn.clicked.connect(self._reset_all_settings)
        btns.addWidget(reset_hk_btn)
        btns.addWidget(reset_all_btn)
        btns.addStretch()
        save_btn = QPushButton("저장 및 적용")
        save_btn.clicked.connect(self._save)
        cancel_btn = QPushButton("취소")
        cancel_btn.setStyleSheet("background-color: #64748B; border-color: #475569;")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(save_btn)
        btns.addWidget(cancel_btn)
        lay.addLayout(btns)
        self._wire_auto_swap_hotkeys()

    def _wire_auto_swap_hotkeys(self):
        self._hk_scopes = {
            "global": {
                "fixed_capture": self.gh_fixed,
                "freeform_capture": self.gh_free,
                "open_history": self.gh_hist,
            },
            "editor": {
                **{f"tool:{k}": ed for k, ed in self.tool_inputs.items()},
                **{f"action:{k}": ed for k, ed in self.action_inputs.items()},
            },
        }
        self._prev_seq = {}
        for scope, mp in self._hk_scopes.items():
            for k, ed in mp.items():
                self._prev_seq[(scope, k)] = self._seq_text(ed)
                ed.keySequenceChanged.connect(lambda _seq, sc=scope, key=k, w=ed: self._on_seq_changed(sc, key, w))

    def _on_seq_changed(self, scope: str, key: str, ed: QKeySequenceEdit):
        new_val = self._seq_text(ed)
        old_val = self._prev_seq.get((scope, key), "")
        if new_val and new_val.upper() != old_val.upper():
            norm_new = QKeySequence(new_val).toString(QKeySequence.PortableText).upper()
            for other_k, other_ed in self._hk_scopes.get(scope, {}).items():
                if other_k == key:
                    continue
                other_val = self._seq_text(other_ed)
                if other_val and QKeySequence(other_val).toString(QKeySequence.PortableText).upper() == norm_new:
                    other_ed.blockSignals(True)
                    other_ed.setKeySequence(QKeySequence(old_val) if old_val else QKeySequence())
                    other_ed.blockSignals(False)
                    self._prev_seq[(scope, other_k)] = old_val
                    break
        self._prev_seq[(scope, key)] = new_val

    def _make_seq_edit(self, seq_str: str) -> QKeySequenceEdit:
        ed = QKeySequenceEdit()
        if seq_str:
            ed.setKeySequence(QKeySequence(seq_str))
        return ed

    def _seq_text(self, ed: QKeySequenceEdit) -> str:
        s = ed.keySequence().toString(QKeySequence.PortableText)
        return s.split(",")[0].strip() if s else ""

    def _browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "자동 저장 폴더 선택", self.dir_edit.text() or CAPTURES_DIR)
        if folder:
            self.dir_edit.setText(folder)

    def _reload_fields_from_storage(self):
        s = self.storage.settings
        self.auto_save_chk.setChecked(s.get("auto_save", True))
        self.dir_edit.setText(s.get("auto_save_dir", CAPTURES_DIR))
        self.date_sub_chk.setChecked(s.get("auto_save_date_subfolder", True))
        self.auto_copy_chk.setChecked(s.get("auto_copy_clipboard", True))
        self.max_hist_spin.setValue(min(999, int(s.get("max_history", 999))))
        ep = s.get("editor_prefs", {})
        self.ui_scale_spin.setValue(max(70, min(140, int(ep.get("ui_scale", 100)))))
        self.auto_resp_chk.setChecked(bool(ep.get("auto_responsive_toolbar", True)))

        gh = s.get("global_hotkeys", {})
        for ed, val in (
            (self.gh_fixed, gh.get("fixed_capture", "Ctrl+Shift+1")),
            (self.gh_free, gh.get("freeform_capture", "Ctrl+Shift+2")),
            (self.gh_hist, gh.get("open_history", "Ctrl+Shift+3")),
        ):
            ed.blockSignals(True)
            ed.setKeySequence(QKeySequence(val))
            ed.blockSignals(False)

        th = s.get("tool_hotkeys", {})
        for tid, ed in self.tool_inputs.items():
            ed.blockSignals(True)
            ed.setKeySequence(QKeySequence(th.get(tid, "")))
            ed.blockSignals(False)

        ah = s.get("action_hotkeys", {})
        for aid, ed in self.action_inputs.items():
            ed.blockSignals(True)
            ed.setKeySequence(QKeySequence(ah.get(aid, "")))
            ed.blockSignals(False)

        if hasattr(self, "_hk_scopes"):
            for scope, mp in self._hk_scopes.items():
                for k, ed in mp.items():
                    self._prev_seq[(scope, k)] = self._seq_text(ed)

    def _reset_hotkeys(self):
        if QMessageBox.question(self, "단축키 초기화", "모든 전역 단축키와 편집 단축키를 기본값으로 되돌리시겠습니까?") != QMessageBox.Yes:
            return
        self.storage.reset_hotkeys_to_default()
        self._reload_fields_from_storage()
        self.on_applied()
        QMessageBox.information(self, "초기화 완료", "모든 단축키가 기본값으로 초기화되었습니다.")

    def _reset_all_settings(self):
        if QMessageBox.question(
            self,
            "전체 설정 초기화",
            "단축키, 자동저장, 선 굵기, 투명도, 색상, 텍스트 스타일 등 모든 설정을 초기값으로 되돌리시겠습니까?",
        ) != QMessageBox.Yes:
            return
        self.storage.reset_all_settings_to_default()
        self._reload_fields_from_storage()
        self.on_applied()
        QMessageBox.information(self, "초기화 완료", "모든 설정이 기본값으로 초기화되었습니다.")

    def _save_all_settings_now(self):
        if self.on_save_editor_prefs:
            self.on_save_editor_prefs()
        if not self._commit_fields_to_storage():
            return
        self.on_applied()
        QMessageBox.information(
            self,
            "설정 저장 완료",
            "단축키, 메뉴 크기, 선 굵기, 투명도, 색상, 도형 채우기, 텍스트 스타일 등 모든 현재 설정이 저장되었습니다.",
        )

    def _backup_json(self):
        if self.on_save_editor_prefs:
            self.on_save_editor_prefs()
        if not self._commit_fields_to_storage():
            return
        path, _ = QFileDialog.getSaveFileName(self, "설정 백업 저장", "CaptureStudioLite_설정백업.json", "JSON (*.json)")
        if not path:
            return
        data = self.storage.export_backup_dict()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        QMessageBox.information(self, "백업 완료", f"모든 설정(단축키·굵기·투명도·색상)이 백업되었습니다:\n{path}")

    def _restore_json(self):
        path, _ = QFileDialog.getOpenFileName(self, "백업 설정 파일 선택", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.storage.import_backup_dict(data)
            self._reload_fields_from_storage()
            self.on_applied()
            QMessageBox.information(self, "복원 완료", "백업된 모든 설정과 단축키를 복원했습니다.")
            self.accept()
        except Exception as e:
            QMessageBox.warning(self, "복원 실패", f"백업 파일을 읽는 중 오류가 발생했습니다:\n{e}")

    def _find_setup_template(self) -> Optional[str]:
        exe_dir = os.path.dirname(get_app_exe_path())
        for cand in (
            os.path.join(exe_dir, "SetupTemplate.exe"),
            os.path.join(exe_dir, "CaptureStudioLite_Setup.exe"),
        ):
            if os.path.isfile(cand):
                return cand
        path, _ = QFileDialog.getOpenFileName(
            self,
            "원본 설치 파일(CaptureStudioLite_Setup.exe) 선택",
            exe_dir,
            "Executable (*.exe)",
        )
        return path if path and os.path.isfile(path) else None

    def _export_portable_setup_exe(self):
        if self.on_save_editor_prefs:
            self.on_save_editor_prefs()
        if not self._commit_fields_to_storage():
            return
        tpl = self._find_setup_template()
        if not tpl:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "내 설정 포함 설치 EXE 저장",
            "CaptureStudioLite_내설정_Setup.exe",
            "Windows 설치 파일 (*.exe)",
        )
        if not out_path:
            return
        try:
            with open(tpl, "rb") as f:
                raw = f.read()
            # Strip any previous embedded backup payload if present
            idx = raw.rfind(BACKUP_START_TAG)
            if idx != -1:
                raw = raw[:idx]
            payload = json.dumps(self.storage.export_backup_dict(), ensure_ascii=False).encode("utf-8")
            with open(out_path, "wb") as f:
                f.write(raw)
                f.write(BACKUP_START_TAG)
                f.write(payload)
                f.write(BACKUP_END_TAG)
            QMessageBox.information(
                self,
                "설치 EXE 생성 완료",
                f"내 설정(단축키·굵기·투명도·색상)이 포함된 설치 파일이 생성되었습니다:\n{out_path}\n\n"
                "다른 PC에서 이 파일을 실행하면 설치와 동시에 모든 설정이 자동 복원됩니다.",
            )
        except Exception as e:
            QMessageBox.warning(self, "생성 실패", f"설치 EXE 생성 중 오류가 발생했습니다:\n{e}")

    def _commit_fields_to_storage(self) -> bool:
        new_tools = {tid: self._seq_text(ed) for tid, ed in self.tool_inputs.items()}
        new_actions = {aid: self._seq_text(ed) for aid, ed in self.action_inputs.items()}

        save_dir = self.dir_edit.text().strip() or CAPTURES_DIR
        self.storage.settings["auto_save"] = self.auto_save_chk.isChecked()
        self.storage.settings["auto_save_dir"] = save_dir
        self.storage.settings["auto_save_date_subfolder"] = self.date_sub_chk.isChecked()
        self.storage.settings["auto_copy_clipboard"] = self.auto_copy_chk.isChecked()
        self.storage.settings["max_history"] = self.max_hist_spin.value()
        ep = self.storage.settings.setdefault("editor_prefs", {})
        ep["ui_scale"] = self.ui_scale_spin.value()
        ep["auto_responsive_toolbar"] = self.auto_resp_chk.isChecked()
        self.storage.settings["global_hotkeys"] = {
            "fixed_capture": self._seq_text(self.gh_fixed) or "Ctrl+Shift+1",
            "freeform_capture": self._seq_text(self.gh_free) or "Ctrl+Shift+2",
            "open_history": self._seq_text(self.gh_hist) or "Ctrl+Shift+3",
        }
        self.storage.settings["tool_hotkeys"] = new_tools
        self.storage.settings["action_hotkeys"] = new_actions
        self.storage.save_settings()
        set_windows_startup(self.startup_chk.isChecked())
        return True

    def _save(self):
        if self.on_save_editor_prefs:
            self.on_save_editor_prefs()
        if not self._commit_fields_to_storage():
            return
        self.on_applied()
        self.accept()


class MainWindow(QMainWindow):
    """
    Compact ALCapture-style Launcher Bar (Image 1) + Single-Instance Result/Editor Window (Image 2).
    """

    update_available_sig = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.storage = StorageService()
        self.overlay = None
        self.editor: Optional["CaptureResultWindow"] = None
        self._really_quit = False
        self._launcher_was_visible = False
        self.update_available_sig.connect(self._notify_update_available)

        self.setWindowTitle("Capture Studio Lite 실행창")
        self.setWindowIcon(get_icon("rect_capture", "#2563EB", 28))
        self.setStyleSheet("QMainWindow { background-color: #FFFFFF; }")

        self._build_launcher_ui()
        self._setup_tray()
        self.hotkey_mgr = GlobalHotkeyManager(int(self.winId()))
        QApplication.instance().installNativeEventFilter(self.hotkey_mgr.filter)
        self._register_hotkeys()
        self.setFixedSize(self.sizeHint())

    def _make_launcher_btn(self, icon_name: str, label: str, shortcut: str = "", cb=None, primary: bool = False) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        btn.setIcon(get_icon(icon_name, "#1D4ED8" if primary else "#1E293B", 26))
        btn.setIconSize(QSize(26, 26))
        btn.setMinimumWidth(92)
        btn.setFixedHeight(78)
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setText(f"{label}\n{shortcut}" if shortcut else label)
        if primary:
            btn.setStyleSheet(
                """
                QToolButton {
                    background-color: #EFF6FF; color: #1D4ED8;
                    border: 1.5px solid #93C5FD; border-radius: 10px;
                    padding: 6px 8px; font-family: '맑은 고딕'; font-size: 11px; font-weight: bold;
                }
                QToolButton:hover { background-color: #DBEAFE; border-color: #2563EB; }
                QToolButton::menu-indicator { image: none; width: 0px; }
                """
            )
        else:
            btn.setStyleSheet(
                """
                QToolButton {
                    background-color: #FFFFFF; color: #1E293B;
                    border: 1px solid transparent; border-radius: 10px;
                    padding: 6px 8px; font-family: '맑은 고딕'; font-size: 11px;
                }
                QToolButton:hover { background-color: #F1F5F9; border-color: #E2E8F0; color: #0F172A; }
                QToolButton::menu-indicator { image: none; width: 0px; }
                """
            )
        if cb:
            btn.clicked.connect(cb)
        return btn

    def _build_launcher_ui(self):
        central = QWidget()
        central.setStyleSheet("background-color: #FFFFFF;")
        lay = QHBoxLayout(central)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        self.rect_btn = self._make_launcher_btn("rect_capture", "직접지정", "", self.start_instant_rect_capture, primary=True)
        lay.addWidget(self.rect_btn)

        self.free_btn = self._make_launcher_btn("freeform", "자유형", "", self.start_freeform_capture)
        lay.addWidget(self.free_btn)

        lay.addWidget(self._make_launcher_btn("fullscreen", "전체화면", "원클릭", self.start_fullscreen_capture))
        lay.addWidget(self._make_launcher_btn("fixed_size", "크기지정", "프리셋", self.start_fixed_size_capture))

        div = QFrame()
        div.setFrameShape(QFrame.VLine)
        div.setStyleSheet("color: #CBD5E1;")
        div.setFixedHeight(50)
        lay.addWidget(div)

        self.hist_btn = self._make_launcher_btn("history", "캡처목록", "", self.open_result_window)
        lay.addWidget(self.hist_btn)

        menu_btn = self._make_launcher_btn("menu", "메뉴 ▾", "설정")
        menu_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu { background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px; font-family: '맑은 고딕'; font-size: 12px; }
            QMenu::item { padding: 7px 16px; border-radius: 4px; }
            QMenu::item:selected { background-color: #EFF6FF; color: #1D4ED8; }
            """
        )
        menu.addAction("📖 초보자 매뉴얼 (사용법)", self.open_manual)
        menu.addSeparator()
        menu.addAction("단축키 / 환경설정", self.open_settings)
        menu.addAction("🔄 업데이트 확인...", self.open_update_dialog)
        menu.addAction("자동 저장 폴더 변경...", self._choose_autosave_folder)
        menu.addAction("자동 저장 폴더 열기", self._open_autosave_folder)
        menu.addSeparator()
        menu.addAction("트레이로 숨기기", self.hide)
        menu.addAction("완전 종료", self.quit_app)
        menu_btn.setMenu(menu)
        lay.addWidget(menu_btn)

        self.setCentralWidget(central)

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(get_icon("rect_capture", "#2563EB", 28), self)
        self.tray.setToolTip("Capture Studio Lite (트레이 실행 중 - 단축키로 언제든 캡처)")
        tmenu = QMenu()
        tmenu.addAction("직접지정 캡처", self.start_instant_rect_capture)
        tmenu.addAction("자유형 캡처", self.start_freeform_capture)
        tmenu.addAction("전체화면 캡처", self.start_fullscreen_capture)
        tmenu.addSeparator()
        tmenu.addAction("실행창 열기", self._show_launcher)
        tmenu.addAction("캡처목록 / 편집창 열기", self.open_result_window)
        tmenu.addAction("단축키 / 환경설정", self.open_settings)
        tmenu.addAction("🔄 업데이트 확인...", self.open_update_dialog)
        tmenu.addAction("📖 초보자 매뉴얼", self.open_manual)
        tmenu.addSeparator()
        tmenu.addAction("완전 종료", self.quit_app)
        self.tray.setContextMenu(tmenu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def start_in_tray(self) -> None:
        """Silent startup: keep only the tray icon (no launcher window, no balloon/toast notification).

        Used for every normal launch, whether Windows starts the app or the user runs it directly.
        A background update check is scheduled only when the user enabled '시작 시 업데이트 확인' (default OFF).
        """
        self._launcher_was_visible = False
        if not self.tray.isVisible():
            self.tray.show()
        self.hide()
        self._maybe_schedule_startup_update_check()

    def _maybe_schedule_startup_update_check(self) -> None:
        """Only when the user opted in (default OFF): silently check for a newer release after startup."""
        if not bool(self.storage.settings.get("check_updates_on_startup", False)):
            return
        QTimer.singleShot(3000, self._run_startup_update_check)

    def _run_startup_update_check(self) -> None:
        import threading

        def work():
            try:
                import updater

                res = updater.check_for_update()
                if res.get("has_update"):
                    self.update_available_sig.emit(res)
            except Exception as exc:  # noqa: BLE001
                try:
                    _startup_trace("startup update check skipped: %r" % (exc,))
                except Exception:
                    pass

        threading.Thread(target=work, daemon=True).start()

    def _notify_update_available(self, res: dict) -> None:
        # Only reached when the user enabled '시작 시 업데이트 확인' (default OFF).
        try:
            self.tray.showMessage(
                "Capture Studio Lite 업데이트",
                f"새 버전 v{res.get('latest')}이(가) 있습니다. 트레이 메뉴 → 업데이트 확인...에서 설치할 수 있습니다.",
                QSystemTrayIcon.Information,
                8000,
            )
        except Exception:
            pass

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._show_launcher()

    def _show_launcher(self):
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def quit_app(self):
        self._really_quit = True
        self.hotkey_mgr.unregister_all()
        if hasattr(self, "tray"):
            self.tray.hide()
        if self.editor is not None:
            self.editor.save_editor_prefs(show_toast=False)
            self.editor._allow_close = True
            self.editor.close()
        QApplication.instance().quit()

    def shutdown_for_update(self):
        """Exit cleanly right after the detached update/rollback helper was launched.

        Releases hotkeys, saves editor prefs, hides the tray icon and closes the single-instance
        mutex handle so the helper can swap files and relaunch immediately.
        """
        self._really_quit = True
        try:
            self.hotkey_mgr.unregister_all()
        except Exception:
            pass
        if hasattr(self, "tray"):
            try:
                self.tray.hide()
            except Exception:
                pass
        if self.editor is not None:
            try:
                self.editor.save_editor_prefs(show_toast=False)
            except Exception:
                pass
            try:
                self.editor._allow_close = True
                self.editor.close()
            except Exception:
                pass
        _release_single_instance_mutex()
        QApplication.instance().quit()

    def _register_hotkeys(self, show_warning: bool = False):
        gh = self.storage.settings.get("global_hotkeys", {})
        hk_rect = gh.get("fixed_capture", "Ctrl+Shift+1")
        hk_free = gh.get("freeform_capture", "Ctrl+Shift+2")
        hk_hist = gh.get("open_history", "Ctrl+Shift+3")
        mapping = {
            "fixed_capture": (hk_rect, self.start_instant_rect_capture),
            "freeform_capture": (hk_free, self.start_freeform_capture),
            "open_history": (hk_hist, self.open_result_window),
        }
        errors = self.hotkey_mgr.register_all(mapping)
        self.rect_btn.setText(f"직접지정\n{hk_rect}")
        self.free_btn.setText(f"자유형\n{hk_free}")
        self.hist_btn.setText(f"캡처목록\n{hk_hist}")
        if self.editor is not None:
            self.editor.refresh_shortcut_labels()
        if errors and show_warning:
            msg = "\n".join(f"- {k}: {v}" for k, v in errors.items())
            QMessageBox.warning(self, "전역 단축키 등록 오류", f"일부 단축키를 등록할 수 없습니다:\n{msg}")

    def _hide_windows_for_capture(self):
        self._launcher_was_visible = self.isVisible()
        self.hide()
        if self.editor is not None and self.editor.isVisible():
            self.editor.hide()

    def start_instant_rect_capture(self):
        """직접지정: 드래그 후 좌클릭 떼면 즉시 편집창으로!"""
        self._hide_windows_for_capture()
        QTimer.singleShot(180, lambda: self._launch_rect_overlay(instant=True))

    def start_fixed_size_capture(self):
        """크기지정: 프리셋/픽셀 입력 후 위치 조정하여 캡처."""
        self._hide_windows_for_capture()
        QTimer.singleShot(180, lambda: self._launch_rect_overlay(instant=False))

    def _launch_rect_overlay(self, instant: bool):
        from capture_overlay import FixedCaptureOverlay

        self.overlay = FixedCaptureOverlay(self.storage, self._on_captured, self._on_capture_cancel, instant_mode=instant)
        self.overlay.show()
        self.overlay.activateWindow()

    def start_freeform_capture(self):
        self._hide_windows_for_capture()
        QTimer.singleShot(180, self._launch_freeform_overlay)

    def _launch_freeform_overlay(self):
        from capture_overlay import FreeformCaptureOverlay

        self.overlay = FreeformCaptureOverlay(self._on_captured, self._on_capture_cancel)
        self.overlay.show()
        self.overlay.activateWindow()

    def start_fullscreen_capture(self):
        self._hide_windows_for_capture()
        QTimer.singleShot(200, self._do_fullscreen_capture)

    def _do_fullscreen_capture(self):
        from capture_overlay import grab_virtual_desktop_native

        native_img, _, _ = grab_virtual_desktop_native()
        self._on_captured(native_img, "full")

    def _on_capture_cancel(self):
        self.overlay = None
        # Only bring the launcher back if it was open before the capture started; a tray-resident
        # launch stays in the tray silently when a capture is cancelled.
        if getattr(self, "_launcher_was_visible", False):
            self._launcher_was_visible = False
            self.showNormal()
            self.activateWindow()
            self.raise_()

    def _ensure_editor(self) -> "CaptureResultWindow":
        if self.editor is None:
            from result_editor import CaptureResultWindow

            self.editor = CaptureResultWindow(
                self.storage,
                on_new_capture_rect=self.start_instant_rect_capture,
                on_new_capture_free=self.start_freeform_capture,
                on_new_capture_full=self.start_fullscreen_capture,
                on_new_capture_fixed=self.start_fixed_size_capture,
                on_open_settings=self.open_settings,
            )
        return self.editor

    def _on_captured(self, img: QImage, cap_type: str):
        self.overlay = None
        path = None
        cid = None
        if self.storage.settings.get("auto_save", True):
            path = self.storage.next_capture_path()
            img.save(path, "PNG", 100)
            cid = self.storage.record_capture(path, cap_type, img.width(), img.height())
        if self.storage.settings.get("auto_copy_clipboard", True):
            QGuiApplication.clipboard().setImage(img)

        # Single editor window: replace previous image with new capture!
        ed = self._ensure_editor()
        ed.load_image(img, cid, path)

    def open_result_window(self):
        ed = self._ensure_editor()
        items = self.storage.list_captures(newest_first=True)
        if items and ed.capture_id is None:
            c = items[0]
            img = QImage(c["file_path"])
            if not img.isNull():
                ed.load_image(img, c["id"], c["file_path"])
                return
        ed.refresh_recent_list()
        ed.showNormal()
        ed.activateWindow()
        ed.raise_()

    def _choose_autosave_folder(self):
        cur = self.storage.settings.get("auto_save_dir", CAPTURES_DIR)
        folder = QFileDialog.getExistingDirectory(self, "캡처 자동 저장 폴더 선택", cur)
        if folder:
            self.storage.settings["auto_save_dir"] = folder
            self.storage.save_settings()
            QMessageBox.information(self, "저장 폴더 변경", f"자동 저장 폴더가 변경되었습니다:\n{folder}")

    def _open_autosave_folder(self):
        folder = self.storage.settings.get("auto_save_dir", CAPTURES_DIR)
        os.makedirs(folder, exist_ok=True)
        os.startfile(folder)

    def _on_settings_applied(self):
        self._register_hotkeys()
        if self.editor is not None:
            self.editor.load_editor_prefs()
            self.editor.refresh_shortcut_labels()

    def open_manual(self):
        from manual_dialog import ManualDialog

        dlg = ManualDialog(self, storage=self.storage)
        dlg.exec_()

    def open_settings(self):
        if self.editor is not None:
            self.editor.save_editor_prefs(show_toast=False)
        save_cb = (lambda: self.editor.save_editor_prefs(show_toast=False)) if self.editor is not None else None
        dlg = SettingsDialog(
            self.storage,
            self.hotkey_mgr,
            self._on_settings_applied,
            parent=self,
            on_save_editor_prefs=save_cb,
            main_window=self,
        )
        dlg.exec_()

    def open_update_dialog(self):
        from update_dialog import UpdateDialog

        if self.editor is not None:
            self.editor.save_editor_prefs(show_toast=False)
        dlg = UpdateDialog(self.storage, main_window=self, parent=self)
        dlg.exec_()

    def closeEvent(self, event):
        if not self._really_quit and hasattr(self, "tray") and self.tray.isVisible():
            # Closing hides silently to the tray; no tray balloon/toast notification.
            event.ignore()
            self.hide()
            return
        self.hotkey_mgr.unregister_all()
        if hasattr(self, "tray"):
            self.tray.hide()
        if self.editor is not None:
            self.editor._allow_close = True
            self.editor.close()
        super().closeEvent(event)


# Environment variables that another Qt-based program on the user's PC may have set globally.
# Inherited values can point Qt at a foreign plugin/theme, select a headless platform (no window
# ever appears), or crash qwindows.dll during startup (e.g. QT_QPA_PLATFORMTHEME=qt5ct), so the
# app ignores them and always uses its own bundled Qt plugins on Windows.
_QT_ENV_VARS_TO_CLEAR = (
    "QT_QPA_PLATFORM",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QT_QPA_PLATFORMTHEME",
    "QT_QPA_GENERIC_PLUGINS",
    "QT_QPA_FONTDIR",
    "QT_STYLE_OVERRIDE",
    "QT_SCALE_FACTOR",
    "QT_SCREEN_SCALE_FACTORS",
    "QT_AUTO_SCREEN_SCALE_FACTOR",
    "QT_ENABLE_HIGHDPI_SCALING",
    "QT_DEVICE_PIXEL_RATIO",
    "QT_OPENGL",
    "QT_ANGLE_PLATFORM",
)

_STARTUP_LOG_PATH: Optional[str] = None
_STARTUP_LOG_FH = None


def _startup_log_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "CaptureStudioLite")
    try:
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, "startup.log")
    except Exception:
        temp_dir = os.environ.get("TEMP") or os.environ.get("TMP") or folder
        return os.path.join(temp_dir, "CaptureStudioLite_startup.log")


def _open_startup_log() -> None:
    """Create a fresh startup.log for this launch and route native crash dumps (faulthandler) into it."""
    global _STARTUP_LOG_PATH, _STARTUP_LOG_FH
    _STARTUP_LOG_PATH = _startup_log_path()
    try:
        _STARTUP_LOG_FH = open(_STARTUP_LOG_PATH, "w", encoding="utf-8", buffering=1)
    except Exception:
        _STARTUP_LOG_FH = None
    try:
        import faulthandler

        if _STARTUP_LOG_FH is not None:
            faulthandler.enable(file=_STARTUP_LOG_FH, all_threads=True)
    except Exception:
        pass


def _startup_trace(step: str) -> None:
    """Startup progress marker. Always written to startup.log; also appended to CSL_STARTUP_TRACE=<file> when set."""
    line = f"[startup] {step}"
    fh = _STARTUP_LOG_FH
    if fh is not None:
        try:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
            fh.flush()
        except Exception:
            pass
    path = os.environ.get("CSL_STARTUP_TRACE")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(step + "\n")
        except Exception:
            pass


def _sanitize_qt_environment() -> None:
    for name in _QT_ENV_VARS_TO_CLEAR:
        value = os.environ.pop(name, None)
        if value is not None:
            _startup_trace(f"cleared inherited env {name}={value!r}")
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        plugin_dir = os.path.join(meipass, "PyQt5", "Qt5", "plugins")
        if os.path.isdir(plugin_dir):
            os.environ["QT_PLUGIN_PATH"] = plugin_dir
    elif "PyQt5" not in os.environ.get("QT_PLUGIN_PATH", ""):
        os.environ.pop("QT_PLUGIN_PATH", None)
    if sys.platform == "win32":
        os.environ["QT_QPA_PLATFORM"] = "windows"


def _show_fatal_message(text: str) -> None:
    """Show a native error dialog even when Qt itself could not be initialized (windowed build has no console)."""
    try:
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(0, text, "Capture Studio Lite", 0x10)
    except Exception:
        pass


SINGLE_INSTANCE_MUTEX_NAME = "Local\\CaptureStudioLite_SingleInstance"
_SINGLE_INSTANCE_MUTEX_HANDLES = {}


def _acquire_single_instance_mutex(name: Optional[str] = None) -> bool:
    """Return False when another Capture Studio Lite instance is already resident.

    A second launch (e.g. double-clicking the shortcut while the app sits in the tray) would add a
    duplicate tray icon and fail to register the global hotkeys, so it exits silently instead.
    The handle stays open for the lifetime of the process and is released by Windows on exit.
    """
    if sys.platform != "win32":
        return True
    mutex_name = name or SINGLE_INSTANCE_MUTEX_NAME
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        if not handle:
            _startup_trace("single_instance mutex failed err=%d" % ctypes.get_last_error())
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _SINGLE_INSTANCE_MUTEX_HANDLES[mutex_name] = handle
        return True
    except Exception as exc:  # noqa: BLE001
        _startup_trace("single_instance check error: %r" % (exc,))
        return True


def _release_single_instance_mutex() -> None:
    """Close our named mutex handle early (e.g. right before an update helper relaunches us)."""
    if sys.platform != "win32":
        _SINGLE_INSTANCE_MUTEX_HANDLES.clear()
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        for name, handle in list(_SINGLE_INSTANCE_MUTEX_HANDLES.items()):
            try:
                kernel32.CloseHandle(handle)
            except Exception:
                pass
            _SINGLE_INSTANCE_MUTEX_HANDLES.pop(name, None)
    except Exception:
        _SINGLE_INSTANCE_MUTEX_HANDLES.clear()


def _run_app() -> int:
    _startup_trace(
        "startup begin exe=%s frozen=%s meipass=%s cwd=%s platform=%s"
        % (getattr(sys, "executable", ""), getattr(sys, "frozen", False), getattr(sys, "_MEIPASS", ""), os.getcwd(), sys.platform)
    )
    _startup_trace("qt env=" + repr({k: v for k, v in os.environ.items() if k.startswith("QT_")}))
    if not _acquire_single_instance_mutex():
        _startup_trace("already_running_exit")
        return 0
    _sanitize_qt_environment()
    _startup_trace("env_sanitized")
    # Qt 5.15's Windows platform plugin sets per-monitor DPI awareness itself (Qt default); no manual DPI API
    # call here so our setting cannot conflict with Qt's own process-DPI setup.
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    _startup_trace("attrs_done")
    app = QApplication(sys.argv)
    _startup_trace("qapp_created:" + app.platformName())
    app.setQuitOnLastWindowClosed(False)
    win = MainWindow()
    _startup_trace("mainwindow_created")
    # Silent tray startup for every launch (Windows startup entry or a direct double-click):
    # no launcher window, no tray balloon/toast. Tray click / hotkeys open the UI on demand.
    win.start_in_tray()
    _startup_trace("tray_started window_visible=%d" % (1 if win.isVisible() else 0))
    rc = app.exec_()
    _startup_trace("exec_returned:%d" % rc)
    return rc


def main():
    if "--self-test" in sys.argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        out_path = None
        for arg in sys.argv[1:]:
            if arg.startswith("--self-test-out="):
                out_path = arg.split("=", 1)[1].strip("\"")
        if out_path:
            try:
                with open(out_path, "w", encoding="utf-8") as f:
                    json.dump({"ok": False, "progress": "main_entered"}, f)
                import faulthandler

                _trace_fh = open(out_path + ".trace", "w", encoding="utf-8")
                faulthandler.enable(file=_trace_fh, all_threads=True)
            except Exception:
                pass
        from selftest import run_self_test

        sys.exit(run_self_test(sys.modules[__name__], out_path))
    _open_startup_log()
    _startup_trace("main_enter")
    try:
        rc = _run_app()
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001
        tb = traceback.format_exc()
        _startup_trace("FATAL startup error: %r" % (exc,))
        _startup_trace(tb)
        _show_fatal_message(
            "Capture Studio Lite를 시작하지 못했습니다.\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            f"자세한 기록: {_STARTUP_LOG_PATH or ''}"
        )
        sys.exit(1)
    sys.exit(rc)


if __name__ == "__main__":
    main()
