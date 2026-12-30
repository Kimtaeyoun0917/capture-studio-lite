"""Update + automatic backup & rollback UI for Capture Studio Lite.

``UpdatePanel`` is embedded as the "업데이트" tab of the Settings dialog and is
also wrapped by ``UpdateDialog`` opened from the tray / launcher menu
("업데이트 확인..."). All network and file work runs in background threads and
delegates to the stdlib-only ``updater`` module.
"""

import html as html_lib
import os
import threading

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

PANEL_QSS = """
QWidget#updatePanel { background-color: #FFFFFF; }
QLabel { color: #1F2937; font-family: '맑은 고딕'; font-size: 12px; background: transparent; }
QLabel#updTitle { color: #0F172A; font-size: 16px; font-weight: bold; }
QLabel#updVersionChip {
    background-color: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE;
    border-radius: 10px; padding: 3px 10px; font-weight: bold;
}
QLabel#updModeChip {
    background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
    border-radius: 10px; padding: 3px 10px;
}
QFrame#updCard {
    background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 8px;
}
QLabel#updCardTitle { color: #0F172A; font-size: 13px; font-weight: bold; }
QLabel#updHint { color: #64748B; font-size: 11px; }
QLabel#updSourceNotice {
    background-color: #FFFBEB; color: #92400E; border: 1px solid #FCD34D;
    border-left: 4px solid #D97706; border-radius: 6px; padding: 8px 10px; font-size: 12px;
}
QTextBrowser#updNotes {
    background-color: #FFFFFF; color: #334155; border: 1px solid #E2E8F0;
    border-radius: 6px; padding: 6px; font-family: '맑은 고딕'; font-size: 12px;
}
QComboBox {
    background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1;
    border-radius: 4px; padding: 5px 8px; font-family: '맑은 고딕'; font-size: 12px;
}
QProgressBar {
    background-color: #E2E8F0; border: none; border-radius: 5px;
    height: 14px; text-align: center; color: #0F172A; font-size: 11px;
}
QProgressBar::chunk { background-color: #2563EB; border-radius: 5px; }
QPushButton {
    background-color: #2563EB; color: #FFFFFF; border: 1px solid #1D4ED8;
    border-radius: 5px; padding: 6px 14px; font-family: '맑은 고딕';
    font-weight: bold; font-size: 12px;
}
QPushButton:hover { background-color: #1D4ED8; }
QPushButton:disabled { background-color: #CBD5E1; border-color: #CBD5E1; color: #F8FAFC; }
QPushButton#updSecondary { background-color: #0F766E; border-color: #0D9488; }
QPushButton#updSecondary:hover { background-color: #115E59; }
QPushButton#updRollback { background-color: #D97706; border-color: #B45309; }
QPushButton#updRollback:hover { background-color: #B45309; }
QPushButton#updRollback:disabled { background-color: #CBD5E1; border-color: #CBD5E1; color: #F8FAFC; }
"""


def _fmt_time(iso_text: str) -> str:
    s = str(iso_text or "").replace("T", " ")
    return s[:16] if len(s) >= 16 else s


def _mode_text(mode: str) -> str:
    return {"setup": "설치 버전(Setup)", "portable": "포터블(Portable)"}.get(mode, "개발(소스) 모드")


class UpdatePanel(QWidget):
    _sig_check_done = pyqtSignal(object)
    _sig_progress = pyqtSignal(object, object)
    _sig_apply_ready = pyqtSignal(object)
    _sig_apply_failed = pyqtSignal(str, str)

    def __init__(self, storage, main_window=None, parent=None, root=None, mode=None, version=None):
        super().__init__(parent)
        import updater

        self.storage = storage
        self._main_window = main_window
        self._root = root
        self._version = version or updater.APP_VERSION
        self._mode = mode if mode is not None else updater.detect_install_mode()
        self._busy = False
        self._last_result = None
        self._backups = []

        self.setObjectName("updatePanel")
        self.setStyleSheet(PANEL_QSS)
        self._build_ui()
        self._sig_check_done.connect(self._on_check_done)
        self._sig_progress.connect(self._on_progress)
        self._sig_apply_ready.connect(self._on_apply_ready)
        self._sig_apply_failed.connect(self._on_apply_failed)
        self.refresh_backups()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(14, 14, 14, 14)
        root_lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("🔄 Capture Studio Lite 업데이트")
        title.setObjectName("updTitle")
        head.addWidget(title)
        head.addStretch()
        self.current_ver_label = QLabel(f"현재 버전 v{self._version}")
        self.current_ver_label.setObjectName("updVersionChip")
        head.addWidget(self.current_ver_label)
        self.mode_label = QLabel(_mode_text(self._mode))
        self.mode_label.setObjectName("updModeChip")
        head.addWidget(self.mode_label)
        root_lay.addLayout(head)

        intro = QLabel(
            "새 버전이 나오면 여기서 바로 내려받아 설치할 수 있습니다. 업데이트하기 전에 현재 버전은 "
            "자동으로 백업되며, 언제든 이전 버전으로 되돌릴 수 있습니다. 백업과 업데이트 파일은 "
            "%LOCALAPPDATA%\\CaptureStudioLite 폴더에만 저장되고 사용자의 캡처·설정은 건드리지 않습니다."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #475569;")
        root_lay.addWidget(intro)

        if self._mode == "source":
            self.source_notice = QLabel(
                "⚠ 현재는 개발(소스) 실행 상태입니다. 버전 확인은 가능하지만 실제 파일 교체 업데이트·롤백은 "
                "설치된 Setup 버전 또는 포터블 EXE에서만 동작합니다."
            )
            self.source_notice.setObjectName("updSourceNotice")
            self.source_notice.setWordWrap(True)
            root_lay.addWidget(self.source_notice)
        else:
            self.source_notice = None

        # --- Card 1: check & update ---
        card1 = QFrame()
        card1.setObjectName("updCard")
        c1 = QVBoxLayout(card1)
        c1.setContentsMargins(12, 12, 12, 12)
        c1.setSpacing(8)

        c1_title = QLabel("1. 새 버전 확인 및 설치")
        c1_title.setObjectName("updCardTitle")
        c1.addWidget(c1_title)

        chk_row = QHBoxLayout()
        self.status_label = QLabel("아직 확인하지 않았습니다. '업데이트 확인'을 눌러 GitHub의 최신 릴리스를 확인하세요.")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #334155; font-size: 12.5px;")
        self.check_btn = QPushButton("업데이트 확인")
        self.check_btn.setMinimumWidth(120)
        self.check_btn.clicked.connect(self._on_check_clicked)
        chk_row.addWidget(self.status_label, 1)
        chk_row.addWidget(self.check_btn)
        c1.addLayout(chk_row)

        self.notes_view = QTextBrowser()
        self.notes_view.setObjectName("updNotes")
        self.notes_view.setFixedHeight(112)
        self.notes_view.setOpenExternalLinks(False)
        self.notes_view.setVisible(False)
        c1.addWidget(self.notes_view)

        self.update_btn = QPushButton("⬇ 다운로드 및 업데이트")
        self.update_btn.setObjectName("updSecondary")
        self.update_btn.setMinimumHeight(38)
        self.update_btn.setStyleSheet("font-size: 13px;")
        self.update_btn.clicked.connect(self._on_update_clicked)
        self.update_btn.setVisible(False)
        c1.addWidget(self.update_btn)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        c1.addWidget(self.progress)

        self.detail_label = QLabel("")
        self.detail_label.setObjectName("updHint")
        self.detail_label.setWordWrap(True)
        self.detail_label.setVisible(False)
        c1.addWidget(self.detail_label)

        root_lay.addWidget(card1)

        # --- Card 2: startup option ---
        card2 = QFrame()
        card2.setObjectName("updCard")
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(12, 10, 12, 10)
        c2.setSpacing(4)
        c2_title = QLabel("시작 옵션")
        c2_title.setObjectName("updCardTitle")
        c2.addWidget(c2_title)
        self.start_chk = QCheckBox("시작 시 업데이트 확인 (트레이로 조용히 시작된 뒤 새 버전이 있으면 알려 줌)")
        self.start_chk.setChecked(bool(self.storage.settings.get("check_updates_on_startup", False)))
        self.start_chk.toggled.connect(self._on_start_chk_toggled)
        c2.addWidget(self.start_chk)
        start_hint = QLabel("기본값은 꺼짐입니다 — 켜지 않으면 시작할 때 네트워크 요청이나 알림이 전혀 없습니다.")
        start_hint.setObjectName("updHint")
        start_hint.setWordWrap(True)
        c2.addWidget(start_hint)
        root_lay.addWidget(card2)

        # --- Card 3: rollback ---
        card3 = QFrame()
        card3.setObjectName("updCard")
        c3 = QVBoxLayout(card3)
        c3.setContentsMargins(12, 12, 12, 12)
        c3.setSpacing(8)
        c3_title = QLabel("2. 이전 버전으로 롤백")
        c3_title.setObjectName("updCardTitle")
        c3.addWidget(c3_title)

        self.backup_info_label = QLabel("")
        self.backup_info_label.setWordWrap(True)
        self.backup_info_label.setStyleSheet("color: #334155; font-size: 12.5px;")
        c3.addWidget(self.backup_info_label)

        self.backup_combo = QComboBox()
        self.backup_combo.setVisible(False)
        self.backup_combo.currentIndexChanged.connect(self._on_backup_selected)
        c3.addWidget(self.backup_combo)

        rb_row = QHBoxLayout()
        self.rollback_btn = QPushButton("↩ 이전 버전으로 롤백")
        self.rollback_btn.setObjectName("updRollback")
        self.rollback_btn.setMinimumHeight(36)
        self.rollback_btn.clicked.connect(self._on_rollback_clicked)
        rb_row.addWidget(self.rollback_btn)
        rb_row.addStretch()
        c3.addLayout(rb_row)

        self.rollback_hint = QLabel("")
        self.rollback_hint.setObjectName("updHint")
        self.rollback_hint.setWordWrap(True)
        c3.addWidget(self.rollback_hint)
        root_lay.addWidget(card3)

        root_lay.addStretch()

    # ------------------------------------------------------------ backups
    def refresh_backups(self):
        import updater

        try:
            backups = updater.list_backups(root=self._root)
        except Exception:
            backups = []
        self._backups = backups
        self.backup_combo.blockSignals(True)
        self.backup_combo.clear()
        for b in backups:
            label = f"v{b.get('version', '?')} · {_fmt_time(b.get('created_at', ''))} · {_mode_text(b.get('mode', ''))}"
            self.backup_combo.addItem(label)
        self.backup_combo.blockSignals(False)
        self.backup_combo.setVisible(len(backups) > 1)

        if backups:
            b = backups[0]
            self.backup_info_label.setText(
                f"저장된 백업이 있습니다: 최신 v{b.get('version', '?')} ({_fmt_time(b.get('created_at', ''))}) · "
                f"{_mode_text(b.get('mode', ''))} — 최근 {updater.MAX_BACKUPS}개까지 보관합니다."
            )
            can_rollback = self._mode != "source" and not self._busy
            self.rollback_btn.setEnabled(can_rollback)
            if self._mode == "source":
                self.rollback_hint.setText("개발(소스) 실행 중에는 파일 교체 롤백이 비활성화됩니다.")
            else:
                self.rollback_hint.setText("선택한 백업 버전으로 파일을 되돌리고 프로그램을 다시 시작합니다. 사용자 캡처·설정은 그대로 유지됩니다.")
        else:
            self.backup_info_label.setText(
                "저장된 백업이 없습니다. 업데이트를 실행하면 현재 버전이 자동으로 백업되어 이곳에서 되돌릴 수 있습니다."
            )
            self.rollback_btn.setEnabled(False)
            self.rollback_hint.setText("업데이트를 한 번 실행하면 현재 버전이 자동으로 백업됩니다. (백업 최근 3개 보관)")

    def _selected_backup(self):
        idx = self.backup_combo.currentIndex() if len(self._backups) > 1 else 0
        if 0 <= idx < len(self._backups):
            return self._backups[idx]
        return None

    def _on_backup_selected(self, _idx):
        pass

    # ------------------------------------------------------------- options
    def _on_start_chk_toggled(self, checked: bool):
        self.storage.settings["check_updates_on_startup"] = bool(checked)
        try:
            self.storage.save_settings()
        except Exception:
            pass

    # ------------------------------------------------------------ checking
    def _on_check_clicked(self):
        if self._busy:
            return
        self._busy = True
        self.check_btn.setEnabled(False)
        self.status_label.setStyleSheet("color: #2563EB; font-size: 12.5px; font-weight: bold;")
        self.status_label.setText("GitHub에서 최신 버전을 확인하는 중...")
        self.notes_view.setVisible(False)
        self.update_btn.setVisible(False)
        self.detail_label.setVisible(False)
        self.progress.setVisible(False)
        threading.Thread(target=self._check_worker, daemon=True).start()

    def _check_worker(self):
        import updater

        try:
            res = updater.check_for_update(current=self._version, mode=self._mode)
            self._sig_check_done.emit({"ok": True, "result": res})
        except updater.UpdateError as e:
            self._sig_check_done.emit({"ok": False, "kind": e.kind, "message": e.message})
        except Exception as e:  # noqa: BLE001
            self._sig_check_done.emit({"ok": False, "kind": "unknown", "message": f"업데이트 확인 중 오류가 발생했습니다: {e}"})

    def _on_check_done(self, payload):
        self._busy = False
        self.check_btn.setEnabled(True)
        if not payload.get("ok"):
            self.status_label.setStyleSheet("color: #DC2626; font-size: 12.5px; font-weight: bold;")
            self.status_label.setText(f"확인 실패: {payload.get('message', '알 수 없는 오류')}")
            return
        self.show_check_result(payload["result"])

    def show_check_result(self, res: dict):
        """Render the result of an update check (also used by tests/screenshots)."""
        self._last_result = res
        cur = res.get("current") or self._version
        latest = res.get("latest") or cur
        if res.get("has_update"):
            self.status_label.setStyleSheet("color: #1D4ED8; font-size: 12.5px; font-weight: bold;")
            self.status_label.setText(f"새 버전 v{latest} 사용 가능 — 현재 v{cur}")
            notes = str((res.get("release") or {}).get("notes") or "").strip()
            if len(notes) > 4000:
                notes = notes[:4000] + "\n..."
            body = html_lib.escape(notes).replace("\n", "<br>") if notes else "릴리스 노트가 없습니다."
            self.notes_view.setHtml(
                "<div style=\"font-family:'맑은 고딕'; font-size:12px; color:#334155; line-height:1.55;\">"
                f"<b>v{html_lib.escape(str(latest))} 릴리스 노트</b><br>{body}</div>"
            )
            self.notes_view.setVisible(True)
            asset = res.get("asset")
            self.update_btn.setVisible(True)
            if self._mode == "source":
                self.update_btn.setEnabled(False)
                self.detail_label.setText("개발(소스) 실행 중에는 자동 파일 교체 업데이트가 비활성화됩니다.")
            elif not asset:
                self.update_btn.setEnabled(False)
                self.detail_label.setText("이 릴리스에 현재 설치 방식에 맞는 다운로드 파일이 없습니다.")
            else:
                self.update_btn.setEnabled(True)
                size = asset.get("size") or 0
                size_txt = f" ({size / 1048576:.1f} MB)" if size else ""
                self.detail_label.setText(f"내려받을 파일: {asset.get('name')}{size_txt} — 업데이트 전 현재 v{cur}은 자동 백업됩니다.")
            self.detail_label.setVisible(True)
        else:
            self.status_label.setStyleSheet("color: #059669; font-size: 12.5px; font-weight: bold;")
            self.status_label.setText(f"✓ 최신 버전입니다 (v{cur})")
            self.notes_view.setVisible(False)
            self.update_btn.setVisible(False)
            self.detail_label.setVisible(False)

    # -------------------------------------------------------------- update
    def _set_busy(self, busy: bool):
        self._busy = busy
        self.check_btn.setEnabled(not busy)
        if busy:
            self.update_btn.setEnabled(False)
            self.rollback_btn.setEnabled(False)
        else:
            if self._last_result and self._last_result.get("has_update") and self._mode != "source" and self._last_result.get("asset"):
                self.update_btn.setEnabled(True)
            self.refresh_backups()

    def _on_update_clicked(self):
        if self._busy or not self._last_result or not self._last_result.get("has_update"):
            return
        import updater

        res = self._last_result
        if self._mode == "source":
            QMessageBox.information(
                self,
                "개발(소스) 모드",
                "개발(소스) 실행 중에는 자동 파일 교체 업데이트를 실행하지 않습니다.\n"
                "설치된 CaptureStudioLite(Setup) 또는 포터블 EXE에서 사용해 주세요.",
            )
            return
        ans = QMessageBox.question(
            self.window(),
            "업데이트 설치",
            f"v{res.get('latest')} 업데이트를 설치할까요?\n\n"
            f"• 현재 v{res.get('current')} 버전은 자동으로 백업됩니다.\n"
            "• 프로그램이 종료된 뒤 새 버전 설치가 진행되고, 완료되면 새 버전이 자동으로 다시 시작됩니다.\n"
            "• 사용자 캡처와 설정은 그대로 유지됩니다.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if ans != QMessageBox.Yes:
            return
        self._set_busy(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.detail_label.setVisible(True)
        self.detail_label.setText("업데이트 파일을 준비하는 중...")
        self.status_label.setText(f"v{res.get('latest')} 업데이트 준비 중...")
        threading.Thread(target=self._update_worker, args=(res,), daemon=True).start()

    def _update_worker(self, res):
        import updater

        try:
            payload = updater.prepare_update_install(
                res,
                target_exe=updater.current_target_exe(),
                pid=os.getpid(),
                root=self._root,
                progress_cb=lambda d, t: self._sig_progress.emit(d, t),
            )
            self._sig_apply_ready.emit(dict(payload, action="update"))
        except updater.UpdateError as e:
            self._sig_apply_failed.emit(e.kind, e.message)
        except Exception as e:  # noqa: BLE001
            self._sig_apply_failed.emit("unknown", f"업데이트 준비 중 오류가 발생했습니다: {e}")

    def _on_progress(self, downloaded, total):
        self.progress.setVisible(True)
        try:
            downloaded = int(downloaded)
            total = int(total or 0)
        except (TypeError, ValueError):
            return
        if total > 0:
            pct = max(0, min(100, int(downloaded * 100 / total)))
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)
            self.detail_label.setText(
                f"다운로드 중... {downloaded / 1048576:.1f} MB / {total / 1048576:.1f} MB ({pct}%)"
            )
        else:
            self.progress.setRange(0, 0)
            self.detail_label.setText(f"다운로드 중... {downloaded / 1048576:.1f} MB")

    def _on_apply_ready(self, payload):
        import updater

        self.progress.setVisible(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.detail_label.setVisible(True)
        if payload.get("action") == "rollback":
            self.detail_label.setText("롤백 준비 완료 — 프로그램을 종료하고 이전 버전으로 되돌립니다...")
        else:
            self.detail_label.setText("업데이트 준비 완료 — 프로그램을 종료하고 설치를 시작합니다...")
        try:
            updater.launch_helper(payload["helper_path"])
        except updater.UpdateError as e:
            self._on_apply_failed(e.kind, e.message)
            return
        self._exit_app()

    def _exit_app(self):
        mw = self._main_window
        if mw is not None and hasattr(mw, "shutdown_for_update"):
            mw.shutdown_for_update()
        else:
            from PyQt5.QtWidgets import QApplication

            QApplication.instance().quit()

    def _on_apply_failed(self, kind, message):
        self._set_busy(False)
        self.progress.setVisible(False)
        self.detail_label.setVisible(False)
        if self._last_result:
            self.show_check_result(self._last_result)
        QMessageBox.warning(self.window(), "업데이트 실패", message or "업데이트 중 오류가 발생했습니다.")

    # ------------------------------------------------------------ rollback
    def _on_rollback_clicked(self):
        if self._busy:
            return
        manifest = self._selected_backup()
        if not manifest:
            return
        if self._mode == "source":
            QMessageBox.information(
                self,
                "개발(소스) 모드",
                "개발(소스) 실행 중에는 파일 교체 롤백을 실행하지 않습니다.",
            )
            return
        ans = QMessageBox.question(
            self.window(),
            "이전 버전으로 롤백",
            f"v{manifest.get('version')} 백업({_fmt_time(manifest.get('created_at', ''))})으로 되돌릴까요?\n\n"
            "• 현재 프로그램이 종료된 뒤 이전 버전 파일로 되돌리고 다시 시작합니다.\n"
            "• 사용자 캡처와 설정은 변경하지 않습니다.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self._set_busy(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.detail_label.setVisible(True)
        self.detail_label.setText("롤백 준비 중...")
        self.status_label.setText(f"v{manifest.get('version')} 롤백 준비 중...")
        threading.Thread(target=self._rollback_worker, args=(manifest,), daemon=True).start()

    def _rollback_worker(self, manifest):
        import updater

        try:
            payload = updater.prepare_rollback(manifest, pid=os.getpid(), root=self._root)
            self._sig_apply_ready.emit(dict(payload, action="rollback"))
        except updater.UpdateError as e:
            self._sig_apply_failed.emit(e.kind, e.message)
        except Exception as e:  # noqa: BLE001
            self._sig_apply_failed.emit("unknown", f"롤백 준비 중 오류가 발생했습니다: {e}")


class UpdateDialog(QDialog):
    """Standalone update dialog opened from the tray / launcher menu."""

    def __init__(self, storage, main_window=None, parent=None, root=None, mode=None, version=None):
        super().__init__(parent)
        self.setWindowTitle("Capture Studio Lite - 업데이트 및 롤백")
        self.resize(680, 640)
        self.setStyleSheet(
            """
            QDialog { background-color: #F8FAFC; color: #1F2937; }
            QPushButton#updClose { background-color: #64748B; border-color: #475569; }
            QPushButton#updClose:hover { background-color: #475569; }
            """
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        self.panel = UpdatePanel(storage, main_window=main_window, parent=self, root=root, mode=mode, version=version)
        lay.addWidget(self.panel, 1)
        row = QHBoxLayout()
        row.addStretch()
        close_btn = QPushButton("닫기")
        close_btn.setObjectName("updClose")
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        lay.addLayout(row)
