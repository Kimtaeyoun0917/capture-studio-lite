import os
from typing import Callable, Optional

from PyQt5.QtCore import Qt, QSize, QTimer
from PyQt5.QtGui import QColor, QGuiApplication, QIcon, QImage, QImageReader, QKeySequence, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from editor_window import (
    EditorCanvas,
    ZoomScrollArea,
    contrast_text_color,
    pick_color_with_palette,
    render_composite,
)
from icons import get_icon
from manual_dialog import ManualDialog
from storage import CAPTURES_DIR, EXPORTS_DIR, StorageService


class CaptureResultWindow(QMainWindow):
    """
    Single-instance, crisp modern light-themed Result & Editor Window
    with 2x vector icons, visible shortcut badges, zero clipped text, and clean UX.
    """

    def __init__(
        self,
        storage: StorageService,
        on_new_capture_rect: Callable[[], None],
        on_new_capture_free: Callable[[], None],
        on_new_capture_full: Callable[[], None],
        on_new_capture_fixed: Callable[[], None],
        on_open_settings: Callable[[], None],
    ):
        super().__init__()
        self.storage = storage
        self.on_new_capture_rect = on_new_capture_rect
        self.on_new_capture_free = on_new_capture_free
        self.on_new_capture_full = on_new_capture_full
        self.on_new_capture_fixed = on_new_capture_fixed
        self.on_open_settings = on_open_settings

        self.capture_id: Optional[str] = None
        self.file_path: Optional[str] = None
        self._orig_image: Optional[QImage] = None
        self._allow_close = False
        self._ui_scale_pct = 100
        self._auto_responsive_toolbar = True
        self._last_eff_scale = None
        self._toolbar_btn_specs = []

        self._auto_save_timer = QTimer(self)
        self._auto_save_timer.setSingleShot(True)
        self._auto_save_timer.timeout.connect(lambda: self.save_editor_prefs(show_toast=False))

        # Recent-capture thumbnails are built on demand (only while the window is visible on the 'recent' tab),
        # in small chunks, decoding directly at thumbnail size instead of loading full-resolution screenshots.
        self._recent_pending = []
        self._recent_load_idx = 0
        self._recent_gen = 0
        self._recent_dirty = True
        self._recent_timer = QTimer(self)
        self._recent_timer.setSingleShot(True)
        self._recent_timer.timeout.connect(self._load_recent_chunk)

        self.setWindowTitle("Capture Studio Lite - 결과창")
        self.setWindowIcon(get_icon("rect_capture", "#2563EB", 28))
        self.setMinimumSize(760, 480)
        self.resize(1380, 840)
        self.setAcceptDrops(True)
        self.setStyleSheet(
            """
            QMainWindow { background-color: #E2E8F0; color: #0F172A; }
            QLabel, QCheckBox { color: #1E293B; font-family: '맑은 고딕'; font-size: 12px; }
            QSpinBox, QComboBox {
                background-color: #FFFFFF; color: #0F172A;
                border: 1px solid #CBD5E1; border-radius: 5px;
                padding: 3px 6px; font-family: '맑은 고딕'; font-size: 12px;
            }
            QPushButton {
                background-color: #FFFFFF; color: #1E293B;
                border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 5px 10px; font-family: '맑은 고딕'; font-size: 12px;
            }
            QPushButton:hover { background-color: #F1F5F9; border-color: #94A3B8; }
            QPushButton:checked { background-color: #EFF6FF; border-color: #2563EB; color: #1D4ED8; font-weight: bold; }
            QMenu {
                background-color: #FFFFFF; color: #0F172A;
                border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px;
                font-family: '맑은 고딕'; font-size: 12px;
            }
            QMenu::item { padding: 7px 16px; border-radius: 4px; }
            QMenu::item:selected { background-color: #EFF6FF; color: #1D4ED8; }
            """
        )

        blank = QImage(800, 500, QImage.Format_ARGB32)
        blank.fill(QColor("#FFFFFF"))
        self._orig_image = blank.copy()
        self.canvas = EditorCanvas(
            blank,
            self._on_canvas_changed,
            self._zoom_by_factor,
            on_status_message=self._show_toast,
            on_width_wheel=self._adjust_width_by_delta,
            on_crop_finished=self.apply_crop_and_record,
            on_prefs_changed=self._schedule_auto_save,
        )
        self._build_ui()
        self.load_editor_prefs()
        self.refresh_shortcut_labels()
        self.refresh_recent_list()
        self._apply_toolbar_scale(force=True)

    def _make_tool_btn(
        self,
        icon_name: str,
        label: str,
        shortcut: str = "",
        cb=None,
        checkable: bool = False,
        accent: bool = False,
        min_w: int = 62,
    ) -> QToolButton:
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        btn.setIcon(get_icon(icon_name, "#6D28D9" if accent else "#1E293B", 24))
        btn.setIconSize(QSize(24, 24))
        btn.setCheckable(checkable)
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setMinimumWidth(min_w)
        btn.setFixedHeight(66)
        btn.setText(f"{label}\n{shortcut}" if shortcut else label)
        if accent:
            btn.setStyleSheet(
                """
                QToolButton {
                    background-color: #F5F3FF; color: #5B21B6;
                    border: 1px solid #DDD6FE; border-radius: 8px;
                    padding: 4px 8px; font-family: '맑은 고딕'; font-size: 11px; font-weight: bold;
                }
                QToolButton:hover { background-color: #EDE9FE; border-color: #A78BFA; }
                QToolButton:checked { background-color: #EDE9FE; border: 1.5px solid #7C3AED; color: #4C1D95; font-weight: bold; }
                QToolButton::menu-indicator { image: none; width: 0px; }
                """
            )
        else:
            btn.setStyleSheet(
                """
                QToolButton {
                    background-color: transparent; color: #1E293B;
                    border: 1px solid transparent; border-radius: 8px;
                    padding: 4px 6px; font-family: '맑은 고딕'; font-size: 11px;
                }
                QToolButton:hover { background-color: #F1F5F9; border-color: #E2E8F0; color: #0F172A; }
                QToolButton:checked { background-color: #EFF6FF; border: 1.5px solid #2563EB; color: #1D4ED8; font-weight: bold; }
                QToolButton::menu-indicator { image: none; width: 0px; }
                """
            )
        if cb:
            btn.clicked.connect(cb)
        self._toolbar_btn_specs.append((btn, icon_name, accent, min_w))
        return btn

    def _vline(self, h: int = 40) -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet("color: #CBD5E1;")
        line.setFixedHeight(h)
        return line

    def _build_ui(self):
        central = QWidget()
        root_v = QVBoxLayout(central)
        root_v.setContentsMargins(0, 0, 0, 0)
        root_v.setSpacing(0)

        # 1. Top Modern Crisp Toolbar (Vector icons + Label + Shortcut)
        self.top_bar = QFrame()
        self.top_bar.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #CBD5E1;")
        self._top_lay = QHBoxLayout(self.top_bar)
        top_lay = self._top_lay
        top_lay.setContentsMargins(8, 5, 8, 5)
        top_lay.setSpacing(3)

        self.new_cap_btn = self._make_tool_btn("new_capture", "새캡처 ▾", "", min_w=72)
        self.new_cap_btn.setPopupMode(QToolButton.InstantPopup)
        new_cap_menu = QMenu(self)
        new_cap_menu.addAction("직접지정 (드래그 즉시 캡처)", self.on_new_capture_rect)
        new_cap_menu.addAction("자유형 캡처 (투명 PNG)", self.on_new_capture_free)
        new_cap_menu.addAction("전체화면 캡처", self.on_new_capture_full)
        new_cap_menu.addAction("크기지정 캡처 (프리셋/px)", self.on_new_capture_fixed)
        self.new_cap_btn.setMenu(new_cap_menu)
        top_lay.addWidget(self.new_cap_btn)

        self.action_buttons = {}
        for aid, ico, lbl, cb in [
            ("save", "save", "저장", self.save_file),
            ("copy", "copy", "복사", self.copy_to_clipboard),
            ("undo", "undo", "이전", self.canvas.undo),
            ("redo", "redo", "다시", self.canvas.redo),
        ]:
            b = self._make_tool_btn(ico, lbl, "", cb, min_w=58)
            self._bind_hotkey_menu(b, "action_hotkeys", aid, lbl)
            top_lay.addWidget(b)
            self.action_buttons[aid] = (b, lbl)

        top_lay.addWidget(self._make_tool_btn("reset", "초기화", "", self.reset_edits, min_w=56))
        top_lay.addWidget(self._vline())

        # Sortable tools container: auto-sorts by assigned shortcut (Numbers 0-9 -> Alphabet A-Z -> Other -> Unset)
        self._tools_lay = QHBoxLayout()
        self._tools_lay.setContentsMargins(0, 0, 0, 0)
        self._tools_lay.setSpacing(3)
        top_lay.addLayout(self._tools_lay)
        self._sortable_tools = []

        self.tool_buttons = {}
        self.tool_meta = {}

        tool_defs = [
            ("rect", "rect", "사각형", 50, "사각형 (Shift: 정사각형)"),
            ("circle", "circle", "원형", 48, "원형 (Shift: 정원)"),
            ("arrow", "arrow", "화살표", 50, "화살표 (Shift: 직선)"),
            ("pen", "pen", "펜", 46, "펜 (Shift: 직선)"),
            ("highlighter", "highlighter", "형광펜", 54, "형광펜 (Shift: 직선)"),
            ("text", "text", "텍스트", 50, "텍스트 입력"),
            ("eraser", "eraser", "지우개", 50, "객체 지우개"),
            ("mosaic", "mosaic", "모자이크", 56, "모자이크 (사각형/원형 · Shift: 정사각형/정원)"),
            ("blur", "blur", "블러", 46, "블러 (사각형/원형 · Shift: 정사각형/정원)"),
            ("crop", "crop", "자르기", 50, "자르기 (드래그 후 떼면 즉시 자르기 · Shift: 1:1 정사각형)"),
            ("select", "select", "선택", 46, "선택 / 이동 / 크기 조절"),
        ]
        for idx, (tid, ico, lbl, mw, tip) in enumerate(tool_defs, start=1):
            b = self._make_tool_btn(ico, lbl, "", lambda _, k=tid: self.select_tool(k), checkable=True, min_w=mw)
            b.setToolTip(tip)
            self._bind_hotkey_menu(b, "tool_hotkeys", tid, lbl)
            self._tools_lay.addWidget(b)
            self.tool_buttons[tid] = b
            self.tool_meta[tid] = lbl
            self._sortable_tools.append((tid, b, idx))

        top_lay.addWidget(self._vline())
        self.paste_btn = self._make_tool_btn("paste_img", "사진붙이기", "", self.paste_image_menu, min_w=72)
        self._bind_hotkey_menu(self.paste_btn, "action_hotkeys", "paste", "사진붙이기")
        top_lay.addWidget(self.paste_btn)
        top_lay.addWidget(self._make_tool_btn("settings", "설정", "", self.on_open_settings, min_w=48))
        manual_btn = self._make_tool_btn("help", "매뉴얼", "F1", self.open_manual, min_w=50)
        manual_btn.setToolTip("초보자 사용 매뉴얼 열기 (F1)")
        top_lay.addWidget(manual_btn)
        top_lay.addStretch()

        root_v.addWidget(self.top_bar)

        # 2. Sleek Sub-bar (Grouped tool properties — auto-saved on every change)
        self.sub_bar = QFrame()
        self.sub_bar.setStyleSheet("background-color: #F8FAFC; border-bottom: 1px solid #CBD5E1;")
        self._sub_lay = QHBoxLayout(self.sub_bar)
        sub_lay = self._sub_lay
        sub_lay.setContentsMargins(10, 5, 10, 5)
        sub_lay.setSpacing(7)

        self.color_btn = QPushButton("색상")
        self.color_btn.setFixedWidth(56)
        self.color_btn.setToolTip("대표 색상 팔레트 및 세부 색상 선택")
        self.color_btn.clicked.connect(self._pick_color)
        sub_lay.addWidget(self.color_btn)

        sub_lay.addWidget(QLabel("굵기:"))
        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 50)
        self.width_spin.setValue(3)
        self.width_spin.setToolTip("굵기 / 브러시 크기 (1~50px · Alt + 마우스 휠로 빠르게 조절)")
        self.width_spin.valueChanged.connect(self._on_width_changed)
        sub_lay.addWidget(self.width_spin)

        sub_lay.addWidget(QLabel("형광펜 투명도:"))
        self.hl_op_spin = QSpinBox()
        self.hl_op_spin.setRange(15, 80)
        self.hl_op_spin.setValue(35)
        self.hl_op_spin.setSuffix("%")
        self.hl_op_spin.valueChanged.connect(self._on_hl_opacity_changed)
        sub_lay.addWidget(self.hl_op_spin)

        sub_lay.addWidget(self._vline(22))

        self.fill_chk = QCheckBox("도형 채우기")
        self.fill_chk.toggled.connect(self._on_fill_changed)
        sub_lay.addWidget(self.fill_chk)

        self.fill_color_btn = QPushButton("채우기색")
        self.fill_color_btn.setToolTip("도형 내부 대표 색상 팔레트 및 세부 색상 선택")
        self.fill_color_btn.clicked.connect(self._pick_fill_color)
        sub_lay.addWidget(self.fill_color_btn)

        self.fill_op_spin = QSpinBox()
        self.fill_op_spin.setRange(10, 100)
        self.fill_op_spin.setValue(100)
        self.fill_op_spin.setSuffix("%")
        self.fill_op_spin.valueChanged.connect(self._on_fill_opacity_changed)
        sub_lay.addWidget(self.fill_op_spin)

        sub_lay.addWidget(self._vline(22))

        sub_lay.addWidget(QLabel("모자이크/블러:"))
        self.strength_spin = QSpinBox()
        self.strength_spin.setRange(4, 32)
        self.strength_spin.setValue(12)
        self.strength_spin.valueChanged.connect(self._on_strength_changed)
        sub_lay.addWidget(self.strength_spin)

        self.eff_rect_btn = QPushButton("□ 사각")
        self.eff_rect_btn.setCheckable(True)
        self.eff_rect_btn.setChecked(True)
        self.eff_rect_btn.setToolTip("사각형 모자이크/블러 (Shift: 정사각형)")
        self.eff_rect_btn.clicked.connect(lambda: self._set_effect_shape("rect"))
        sub_lay.addWidget(self.eff_rect_btn)

        self.eff_circle_btn = QPushButton("○ 원형")
        self.eff_circle_btn.setCheckable(True)
        self.eff_circle_btn.setToolTip("원형 모자이크/블러 (Shift: 정원)")
        self.eff_circle_btn.clicked.connect(lambda: self._set_effect_shape("circle"))
        sub_lay.addWidget(self.eff_circle_btn)

        sub_lay.addWidget(self._vline(22))

        sub_lay.addWidget(QLabel("메뉴크기:"))
        self.ui_scale_spin = QSpinBox()
        self.ui_scale_spin.setRange(70, 140)
        self.ui_scale_spin.setSingleStep(5)
        self.ui_scale_spin.setValue(100)
        self.ui_scale_spin.setSuffix("%")
        self.ui_scale_spin.setToolTip("상단 메뉴 아이콘·글자 크기 조절 (창 크기에 따라 반응형 자동 조절)")
        self.ui_scale_spin.valueChanged.connect(self._on_ui_scale_changed)
        sub_lay.addWidget(self.ui_scale_spin)

        sub_lay.addStretch()
        root_v.addWidget(self.sub_bar)

        # 3. Main Body
        body_h = QHBoxLayout()
        body_h.setContentsMargins(0, 0, 0, 0)
        body_h.setSpacing(0)

        center_wrap = QWidget()
        center_v = QVBoxLayout(center_wrap)
        center_v.setContentsMargins(0, 0, 0, 0)
        center_v.setSpacing(0)

        self.scroll = ZoomScrollArea(self._zoom_by_factor, on_width_wheel=self._adjust_width_by_delta)
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setStyleSheet("background-color: #E2E8F0; border: none;")
        self.scroll.setWidget(self.canvas)
        center_v.addWidget(self.scroll, 1)

        bottom_bar = QFrame()
        bottom_bar.setStyleSheet("background-color: #E2E8F0;")
        bot_h = QHBoxLayout(bottom_bar)
        bot_h.setContentsMargins(12, 4, 14, 8)

        self.toast_lbl = QLabel("")
        self.toast_lbl.setStyleSheet(
            "color: #065F46; background-color: #D1FAE5; border: 1px solid #6EE7B7; "
            "border-radius: 6px; padding: 3px 10px; font-size: 11px; font-weight: bold;"
        )
        self.toast_lbl.hide()
        bot_h.addWidget(self.toast_lbl)
        bot_h.addStretch()

        pill = QFrame()
        pill.setStyleSheet(
            """
            QFrame { background-color: #1E293B; border-radius: 8px; }
            QLabel { color: #F8FAFC; font-size: 11px; background: transparent; }
            QPushButton {
                background-color: #334155; color: #F8FAFC;
                border: 1px solid #475569; border-radius: 4px;
                padding: 2px 8px; font-size: 11px;
            }
            QPushButton:hover { background-color: #475569; }
            """
        )
        pill_h = QHBoxLayout(pill)
        pill_h.setContentsMargins(12, 5, 12, 5)
        pill_h.setSpacing(6)

        self.size_lbl = QLabel("이미지 사이즈 : 0 x 0")
        pill_h.addWidget(self.size_lbl)

        z_out = QPushButton("−")
        z_out.setFixedWidth(26)
        z_out.clicked.connect(lambda: self._zoom_by_factor(1.0 / 1.15))
        pill_h.addWidget(z_out)

        self.zoom_lbl = QLabel("100%")
        pill_h.addWidget(self.zoom_lbl)

        z_in = QPushButton("+")
        z_in.setFixedWidth(26)
        z_in.clicked.connect(lambda: self._zoom_by_factor(1.15))
        pill_h.addWidget(z_in)

        orig_btn = QPushButton("원본크기")
        orig_btn.clicked.connect(self.set_original_size)
        pill_h.addWidget(orig_btn)

        fit_btn = QPushButton("화면맞춤")
        fit_btn.clicked.connect(self.fit_to_window)
        pill_h.addWidget(fit_btn)

        quick_copy = QPushButton("❐ 복사")
        quick_copy.setStyleSheet("background-color: #2563EB; border-color: #3B82F6; font-weight: bold;")
        quick_copy.clicked.connect(self.copy_to_clipboard)
        pill_h.addWidget(quick_copy)

        bot_h.addWidget(pill)
        center_v.addWidget(bottom_bar)
        body_h.addWidget(center_wrap, 1)

        # Right White Panel
        right = QFrame()
        right.setFixedWidth(232)
        right.setStyleSheet("background-color: #FFFFFF; border-left: 1px solid #CBD5E1;")
        right_v = QVBoxLayout(right)
        right_v.setContentsMargins(10, 10, 10, 10)
        right_v.setSpacing(8)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self.tab_btns = []
        for idx, name in enumerate(["최근 캡처", "객체"]):
            tb = QPushButton(name)
            tb.setCheckable(True)
            tb.setFocusPolicy(Qt.NoFocus)
            tb.clicked.connect(lambda _, i=idx: self._switch_right_tab(i))
            tab_row.addWidget(tb)
            self.tab_btns.append(tb)
        self.tab_btns[0].setChecked(True)
        right_v.addLayout(tab_row)

        self.right_stack = QStackedWidget()

        # Page 0: 최근 캡처 (최대 999 보관, 화면 100개 표시 + 전체 폴더 검색)
        p_recent = QWidget()
        pr_v = QVBoxLayout(p_recent)
        pr_v.setContentsMargins(0, 0, 0, 0)
        pr_v.setSpacing(6)

        self.recent_search = QLineEdit()
        self.recent_search.setPlaceholderText("폴더 전체 파일명 검색...")
        self.recent_search.setStyleSheet(
            "background-color: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 5px; padding: 4px 8px; font-size: 11px;"
        )
        self.recent_search.textChanged.connect(self.refresh_recent_list)
        pr_v.addWidget(self.recent_search)

        self.recent_count_lbl = QLabel("최근 캡처 [0장/999장]")
        self.recent_count_lbl.setStyleSheet("font-weight: bold; font-size: 11px; color: #334155;")
        pr_v.addWidget(self.recent_count_lbl)

        self.recent_list = QListWidget()
        self.recent_list.setViewMode(QListWidget.IconMode)
        self.recent_list.setResizeMode(QListWidget.Adjust)
        self.recent_list.setMovement(QListWidget.Static)
        self.recent_list.setWrapping(True)
        self.recent_list.setSpacing(8)
        self.recent_list.setIconSize(QSize(166, 100))
        self.recent_list.setGridSize(QSize(190, 128))
        self.recent_list.setStyleSheet(
            """
            QListWidget { background-color: #FFFFFF; border: none; }
            QListWidget::item {
                background-color: #F8FAFC; border: 1.5px solid #E2E8F0;
                border-radius: 6px; padding: 3px; color: #475569; font-size: 10px;
            }
            QListWidget::item:selected { border: 2px solid #2563EB; background-color: #EFF6FF; color: #1D4ED8; font-weight: bold; }
            """
        )
        self.recent_list.itemClicked.connect(self._on_recent_clicked)
        pr_v.addWidget(self.recent_list, 1)

        footer_row = QHBoxLayout()
        footer_row.setSpacing(4)
        open_dir_btn = QPushButton("폴더")
        open_dir_btn.setToolTip("저장 폴더에서 전체 캡처 보기")
        open_dir_btn.clicked.connect(self._open_save_folder)
        save_all_btn = QPushButton("모두저장")
        save_all_btn.clicked.connect(self.batch_save_all)
        del_all_btn = QPushButton("모두삭제")
        del_all_btn.setStyleSheet("color: #DC2626; border-color: #FCA5A5;")
        del_all_btn.clicked.connect(self.delete_all_recent)
        footer_row.addWidget(open_dir_btn)
        footer_row.addWidget(save_all_btn)
        footer_row.addWidget(del_all_btn)
        pr_v.addLayout(footer_row)
        self.right_stack.addWidget(p_recent)

        # Page 1: 편집 객체 목록
        p_layers = QWidget()
        pl_v = QVBoxLayout(p_layers)
        pl_v.setContentsMargins(0, 0, 0, 0)
        pl_v.setSpacing(6)
        pl_v.addWidget(QLabel("그린 객체 (클릭 선택 / 개별 삭제)"))

        self.layer_list = QListWidget()
        self.layer_list.setStyleSheet("background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.layer_list.currentRowChanged.connect(self._on_layer_clicked)
        self.layer_list.itemDoubleClicked.connect(lambda _: self._reedit_selected_text())
        pl_v.addWidget(self.layer_list, 1)

        lb = QHBoxLayout()
        t_edit = QPushButton("텍스트 수정")
        t_edit.clicked.connect(self._reedit_selected_text)
        t_del = QPushButton("이 객체 삭제")
        t_del.setStyleSheet("color: #DC2626; border-color: #FCA5A5;")
        t_del.clicked.connect(self.canvas.delete_selected)
        lb.addWidget(t_edit)
        lb.addWidget(t_del)
        pl_v.addLayout(lb)
        self.right_stack.addWidget(p_layers)

        right_v.addWidget(self.right_stack, 1)
        body_h.addWidget(right)

        root_v.addLayout(body_h, 1)
        self.setCentralWidget(central)
        self.select_tool("pen")
        self._refresh_color_swatches()

    def refresh_shortcut_labels(self):
        """Show current user-configured shortcuts cleanly on every toolbar button."""
        gh = self.storage.settings.get("global_hotkeys", {})
        th = self.storage.settings.get("tool_hotkeys", {})
        ah = self.storage.settings.get("action_hotkeys", {})

        self.new_cap_btn.setText(f"새캡처 ▾\n{gh.get('fixed_capture', 'Ctrl+Shift+1')}")
        for aid, (btn, lbl) in self.action_buttons.items():
            hk = ah.get(aid, "")
            btn.setText(f"{lbl}\n{hk}" if hk else lbl)

        for tid, btn in self.tool_buttons.items():
            lbl = self.tool_meta[tid]
            hk = th.get(tid, "")
            btn.setText(f"{lbl}\n{hk}" if hk else lbl)

        p_hk = ah.get("paste", "Ctrl+V")
        self.paste_btn.setText(f"사진붙이기\n{p_hk}")
        self._reorder_tool_buttons()

    @staticmethod
    def _hotkey_sort_key(hk: str, fallback_idx: int):
        """Sort assigned tool shortcuts: Numbers (0-9) -> Alphabet (A-Z) -> Other combos -> Unassigned."""
        s = (hk or "").strip().upper()
        if not s:
            return (3, "", fallback_idx)
        if s.isdigit():
            return (0, f"{int(s):04d}", fallback_idx)
        if len(s) == 1 and "A" <= s <= "Z":
            return (1, s, fallback_idx)
        if s[0].isdigit():
            return (0, f"9999_{s}", fallback_idx)
        if "A" <= s[0] <= "Z":
            return (2, s, fallback_idx)
        return (2, f"~{s}", fallback_idx)

    def _reorder_tool_buttons(self):
        """Automatically reorder toolbar tool buttons: Numbers -> Alphabet -> Other -> Unassigned."""
        if not hasattr(self, "_tools_lay") or not self._sortable_tools:
            return
        th = self.storage.settings.get("tool_hotkeys", {})

        def _entry_key(entry):
            tid, _, orig_idx = entry
            hk = th.get(tid, "")
            return self._hotkey_sort_key(hk, orig_idx)

        ordered = sorted(self._sortable_tools, key=_entry_key)
        while self._tools_lay.count():
            self._tools_lay.takeAt(0)
        for _, btn, _ in ordered:
            self._tools_lay.addWidget(btn)
        self._tools_lay.activate()

    def _bind_hotkey_menu(self, btn: QToolButton, group: str, key_id: str, label: str):
        """Right-click any toolbar icon (including 형광펜) to change its shortcut immediately!"""
        btn.setContextMenuPolicy(Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(
            lambda pos, b=btn, g=group, k=key_id, l=label: self._show_hotkey_context_menu(b, pos, g, k, l)
        )

    def _show_hotkey_context_menu(self, btn: QToolButton, pos, group: str, key_id: str, label: str):
        menu = QMenu(self)
        cur_hk = self.storage.settings.get(group, {}).get(key_id, "")
        menu.addAction(f"⌨️ '{label}' 단축키 변경... (현재: {cur_hk or '없음'})", lambda: self._quick_change_hotkey(group, key_id, label))
        menu.exec_(btn.mapToGlobal(pos))

    def _quick_change_hotkey(self, group: str, key_id: str, label: str):
        dlg = QDialog(self)
        dlg.setWindowTitle(f"'{label}' 단축키 변경")
        dlg.resize(320, 130)
        dlg.setStyleSheet(
            "QDialog { background: #FFFFFF; color: #0F172A; } "
            "QLabel { color: #1E293B; font-family: '맑은 고딕'; font-size: 12px; } "
            "QKeySequenceEdit { background: #F8FAFC; color: #0F172A; border: 1.5px solid #2563EB; border-radius: 5px; padding: 6px; font-size: 13px; } "
            "QPushButton { background: #2563EB; color: #FFFFFF; border-radius: 5px; padding: 6px 14px; font-weight: bold; }"
        )
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(f"'{label}'에 지정할 단축키를 누르세요:"))
        seq_ed = QKeySequenceEdit()
        cur = self.storage.settings.get(group, {}).get(key_id, "")
        if cur:
            seq_ed.setKeySequence(QKeySequence(cur))
        lay.addWidget(seq_ed)

        btns = QHBoxLayout()
        clear_btn = QPushButton("지우기")
        clear_btn.setStyleSheet("background: #64748B;")
        clear_btn.clicked.connect(seq_ed.clear)
        ok_btn = QPushButton("적용")
        ok_btn.clicked.connect(dlg.accept)
        cancel_btn = QPushButton("취소")
        cancel_btn.setStyleSheet("background: #94A3B8;")
        cancel_btn.clicked.connect(dlg.reject)
        btns.addWidget(clear_btn)
        btns.addStretch()
        btns.addWidget(ok_btn)
        btns.addWidget(cancel_btn)
        lay.addLayout(btns)

        if dlg.exec_() == QDialog.Accepted:
            raw = seq_ed.keySequence().toString(QKeySequence.PortableText)
            val = raw.split(",")[0].strip() if raw else ""
            old_val = self.storage.settings.get(group, {}).get(key_id, "")
            swapped_msg = ""
            # Auto-swap with any conflicting shortcut across tool_hotkeys & action_hotkeys!
            if val:
                norm_val = QKeySequence(val).toString(QKeySequence.PortableText).upper()
                all_labels = {
                    **self.tool_meta,
                    "save": "저장",
                    "copy": "복사",
                    "undo": "이전",
                    "redo": "다시",
                    "paste": "사진붙이기",
                    "delete": "삭제",
                    "fit": "화면맞춤",
                }
                for gname in ("tool_hotkeys", "action_hotkeys"):
                    for k, v in list(self.storage.settings.get(gname, {}).items()):
                        if (gname, k) != (group, key_id) and v:
                            norm_existing = QKeySequence(v).toString(QKeySequence.PortableText).upper()
                            if norm_existing == norm_val:
                                self.storage.settings.setdefault(gname, {})[k] = old_val
                                other_lbl = all_labels.get(k, k)
                                swapped_msg = f"🔄 단축키 교체: '{label}'({val}) ↔ '{other_lbl}'({old_val or '없음'})"
                                break
                    if swapped_msg:
                        break
            self.storage.settings.setdefault(group, {})[key_id] = val
            self.storage.save_settings()
            self.refresh_shortcut_labels()
            if swapped_msg:
                self._show_toast(swapped_msg)
            else:
                self._show_toast(f"✓ '{label}' 단축키가 '{val or '없음'}'(으)로 변경·정렬되었습니다!")

    def _switch_right_tab(self, idx: int):
        self.right_stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setChecked(i == idx)
        if idx == 0:
            self._ensure_recent_loaded()

    def _native_100_zoom(self) -> float:
        """1:1 actual screen size accounting for Windows HiDPI scaling."""
        dpr = float(self.devicePixelRatioF() or 1.0)
        return 1.0 / max(1.0, dpr)

    def set_original_size(self):
        self.canvas.set_zoom(self._native_100_zoom())

    def load_image(self, image: QImage, capture_id: Optional[str], file_path: Optional[str], from_recent: bool = False):
        self.canvas.close_inline_editor(commit=False)
        self.capture_id = capture_id
        self.file_path = file_path
        # QImage is implicitly shared; the canvas replaces base_image with new objects instead of mutating in place,
        # so the original and the working image can share one buffer instead of keeping two full copies.
        orig = image.convertToFormat(QImage.Format_ARGB32)
        self._orig_image = orig
        self.canvas.base_image = orig
        self.canvas.release_render_cache()

        self.canvas.items.clear()
        self.canvas.undo_stack.clear()
        self.canvas.redo_stack.clear()
        self.canvas.selected_idx = None
        self.canvas.crop_rect = None
        self.canvas._update_widget_size()
        self.canvas.update()

        fname = os.path.basename(file_path) if file_path else "새 캡처"
        self.setWindowTitle(f"Capture Studio Lite - {fname}")
        self.refresh_shortcut_labels()
        self.refresh_recent_list()
        self._refresh_layer_list()

        self.showNormal()
        self.activateWindow()
        self.raise_()
        # Always display at exact 1:1 original screen size
        self.set_original_size()
        self._resize_window_to_capture(from_recent=from_recent)
        self._update_status()

    def _resize_window_to_capture(self, from_recent: bool = False):
        screen = QGuiApplication.primaryScreen().availableGeometry()
        z = self._native_100_zoom()
        disp_w = int(round(self.canvas.base_image.width() * z))
        disp_h = int(round(self.canvas.base_image.height() * z))
        need_w = max(920, min(screen.width() - 60, disp_w + 280))
        need_h = max(540, min(screen.height() - 60, disp_h + 190))

        if from_recent:
            # Keep current window size fixed if capture fits inside; grow only if capture is larger!
            new_w = max(self.width(), need_w) if need_w > self.width() else self.width()
            new_h = max(self.height(), need_h) if need_h > self.height() else self.height()
            self.resize(min(screen.width() - 40, new_w), min(screen.height() - 40, new_h))
        else:
            self.resize(need_w, need_h)

    def reset_edits(self):
        if self._orig_image is None:
            return
        self.canvas.push_undo()
        self.canvas.base_image = self._orig_image
        self.canvas.release_render_cache()
        self.canvas.items.clear()
        self.canvas.selected_idx = None
        self.canvas._update_widget_size()
        self.canvas.update()
        self._on_canvas_changed()

    def fit_to_window(self):
        vp = self.scroll.viewport().size()
        iw = max(1, self.canvas.base_image.width())
        ih = max(1, self.canvas.base_image.height())
        if vp.width() > 20 and vp.height() > 20:
            z = min((vp.width() - 16) / float(iw), (vp.height() - 16) / float(ih))
            self.canvas.set_zoom(max(0.1, min(4.0, z)))

    def _zoom_by_factor(self, factor: float):
        self.canvas.set_zoom(self.canvas.zoom * factor)

    def _adjust_width_by_delta(self, delta: int):
        """Adjust active tool width/brush size (or mosaic/blur strength) smoothly via Alt + Mouse Wheel."""
        if self.canvas.tool in ("mosaic", "blur"):
            new_v = max(self.strength_spin.minimum(), min(self.strength_spin.maximum(), self.strength_spin.value() + delta))
            self.strength_spin.setValue(new_v)
            self._show_toast(f"모자이크/블러 강도: {new_v} (Alt+휠)")
            return

        new_v = max(self.width_spin.minimum(), min(self.width_spin.maximum(), self.width_spin.value() + delta))
        self.width_spin.setValue(new_v)
        if self.canvas.tool == "highlighter":
            self._show_toast(f"형광펜 굵기: {new_v} px (Alt+휠)")
        else:
            self._show_toast(f"굵기: {new_v} px (Alt+휠)")

    def wheelEvent(self, event):
        mods = event.modifiers()
        if mods & Qt.AltModifier:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta == 0:
                delta = event.pixelDelta().y() or event.pixelDelta().x()
            if delta != 0:
                step = 2 if (mods & Qt.ShiftModifier) else 1
                self._adjust_width_by_delta(step if delta > 0 else -step)
                event.accept()
                return
        super().wheelEvent(event)

    def select_tool(self, tid: str):
        self.canvas.close_inline_editor(commit=True)
        self.canvas.tool = tid
        if tid != "select":
            self.canvas.selected_idx = None
        for k, b in self.tool_buttons.items():
            b.setChecked(k == tid)

        self.width_spin.blockSignals(True)
        self.width_spin.setRange(1, 50)
        if tid == "highlighter":
            self.width_spin.setValue(self.canvas.highlighter_width)
        else:
            self.width_spin.setValue(self.canvas.pen_width)
        self.width_spin.blockSignals(False)
        self._refresh_color_swatches()
        self.canvas.update()
        self._update_status()
        if tid == "crop":
            self._show_toast("✂️ 자를 영역을 드래그하고 마우스를 떼면 즉시 잘립니다 (Shift: 1:1 정사각형)")

    def _refresh_color_swatches(self):
        c = self.canvas.highlighter_color if self.canvas.tool == "highlighter" else self.canvas.color
        self.color_btn.setStyleSheet(
            f"background-color: {c.name()}; color: {contrast_text_color(c)}; "
            f"border: 1px solid #94A3B8; font-weight: bold;"
        )
        fc = self.canvas.shape_fill_color
        self.fill_color_btn.setStyleSheet(
            f"background-color: {fc.name()}; color: {contrast_text_color(fc)}; "
            f"border: 1px solid #94A3B8; font-weight: bold;"
        )

    def _schedule_auto_save(self):
        self._auto_save_timer.start(220)

    def _apply_toolbar_scale(self, force: bool = False):
        """Scale top toolbar icons, fonts, and spacing responsively to window width & user ui_scale."""
        user_f = max(0.70, min(1.40, self._ui_scale_pct / 100.0))
        if self._auto_responsive_toolbar:
            win_f = max(0.60, min(1.15, self.width() / 1360.0))
            eff = min(user_f * win_f, max(0.58, (self.width() - 28.0) / 1220.0))
        else:
            eff = user_f
        eff = max(0.58, min(1.40, eff))
        eff_q = round(eff * 25.0) / 25.0
        if not force and self._last_eff_scale == eff_q:
            return
        self._last_eff_scale = eff_q

        ico_sz = max(14, int(round(24 * eff_q)))
        font_px = max(8, int(round(11 * eff_q)))
        pad_y = max(3, int(round(4 * eff_q)))
        btn_h = max(56, int(round(ico_sz + font_px * 3.2 + pad_y * 2 + 10)))
        sp = max(1, int(round(3 * eff_q)))
        bar_my = max(3, int(round(5 * eff_q)))
        self._top_lay.setSpacing(sp)
        if hasattr(self, "_tools_lay"):
            self._tools_lay.setSpacing(sp)
        self._top_lay.setContentsMargins(max(4, int(round(8 * eff_q))), bar_my, max(4, int(round(8 * eff_q))), bar_my)
        self.top_bar.setFixedHeight(btn_h + bar_my * 2 + 2)

        for btn, ico_name, accent, base_min_w in self._toolbar_btn_specs:
            min_w = max(30, int(round(base_min_w * eff_q)))
            pad_x = max(2, int(round((6 if accent else 3) * eff_q)))
            btn.setIcon(get_icon(ico_name, "#6D28D9" if accent else "#1E293B", ico_sz))
            btn.setIconSize(QSize(ico_sz, ico_sz))
            btn.setMinimumWidth(min_w)
            btn.setFixedHeight(btn_h)
            if accent:
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: #F5F3FF; color: #5B21B6; border: 1px solid #DDD6FE; "
                    f"border-radius: 8px; padding: {pad_y}px {pad_x}px; font-family: '맑은 고딕'; font-size: {font_px}px; font-weight: bold; }} "
                    f"QToolButton:hover {{ background-color: #EDE9FE; border-color: #A78BFA; }} "
                    f"QToolButton:checked {{ background-color: #EDE9FE; border: 1.5px solid #7C3AED; color: #4C1D95; font-weight: bold; }} "
                    f"QToolButton::menu-indicator {{ image: none; width: 0px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: transparent; color: #1E293B; border: 1px solid transparent; "
                    f"border-radius: 8px; padding: {pad_y}px {pad_x}px; font-family: '맑은 고딕'; font-size: {font_px}px; }} "
                    f"QToolButton:hover {{ background-color: #F1F5F9; border-color: #E2E8F0; color: #0F172A; }} "
                    f"QToolButton:checked {{ background-color: #EFF6FF; border: 1.5px solid #2563EB; color: #1D4ED8; font-weight: bold; }} "
                    f"QToolButton::menu-indicator {{ image: none; width: 0px; }}"
                )
            btn.updateGeometry()
        self._top_lay.activate()

        sub_font = max(10, min(14, int(round(12 * eff_q))))
        sub_pad_x = max(5, int(round(8 * eff_q)))
        sub_pad_y = max(3, int(round(4 * eff_q)))
        self._sub_lay.setSpacing(max(4, int(round(7 * eff_q))))
        self.sub_bar.setStyleSheet(
            f"QFrame {{ background-color: #F8FAFC; border-bottom: 1px solid #CBD5E1; }} "
            f"QLabel, QCheckBox {{ color: #1E293B; font-family: '맑은 고딕'; font-size: {sub_font}px; background: transparent; }} "
            f"QSpinBox {{ background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 5px; padding: 2px 5px; font-size: {sub_font}px; }} "
            f"QPushButton {{ background-color: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 6px; padding: {sub_pad_y}px {sub_pad_x}px; font-size: {sub_font}px; }} "
            f"QPushButton:hover {{ background-color: #F1F5F9; border-color: #94A3B8; }} "
            f"QPushButton:checked {{ background-color: #EFF6FF; border-color: #2563EB; color: #1D4ED8; font-weight: bold; }}"
        )
        self._refresh_color_swatches()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_toolbar_scale()

    def _on_ui_scale_changed(self, pct: int):
        self._ui_scale_pct = max(70, min(140, pct))
        self._apply_toolbar_scale(force=True)
        self._schedule_auto_save()

    def load_editor_prefs(self):
        """Load all saved editor preferences (colors, widths, opacities, effect shape, UI scale, text styles)."""
        ep = self.storage.settings.get("editor_prefs", {})
        if not isinstance(ep, dict):
            return
        if ep.get("color"):
            self.canvas.color = QColor(ep["color"])
        if ep.get("highlighter_color"):
            self.canvas.highlighter_color = QColor(ep["highlighter_color"])
        self.canvas.pen_width = max(1, min(50, int(ep.get("pen_width", 3))))
        self.canvas.highlighter_width = max(1, min(50, int(ep.get("highlighter_width", 20))))
        self.canvas.highlighter_opacity = max(15, min(80, int(ep.get("highlighter_opacity", 35))))
        self.canvas.fill_shapes = bool(ep.get("fill_shapes", False))
        if ep.get("shape_fill_color"):
            self.canvas.shape_fill_color = QColor(ep["shape_fill_color"])
        self.canvas.shape_fill_opacity = max(10, min(100, int(ep.get("shape_fill_opacity", 100))))
        self.canvas.mosaic_strength = max(4, min(32, int(ep.get("mosaic_strength", 12))))
        self.canvas.blur_strength = max(4, min(32, int(ep.get("blur_strength", 10))))
        self.canvas.effect_shape = "circle" if ep.get("effect_shape") == "circle" else "rect"
        self._ui_scale_pct = max(70, min(140, int(ep.get("ui_scale", 100))))
        self._auto_responsive_toolbar = bool(ep.get("auto_responsive_toolbar", True))
        if isinstance(ep.get("color_hotkeys"), dict):
            self.canvas.color_hotkeys = {str(k): str(v).upper() for k, v in ep["color_hotkeys"].items() if str(k) in ("1", "2", "3", "4", "5") and v}
        if isinstance(ep.get("fill_color_hotkeys"), dict):
            self.canvas.fill_color_hotkeys = {str(k): str(v).upper() for k, v in ep["fill_color_hotkeys"].items() if str(k) in ("1", "2", "3", "4", "5") and v}

        if ep.get("last_text_color"):
            self.canvas.last_text_color = QColor(ep["last_text_color"])
        bg_hex = ep.get("last_text_bg_color", "")
        self.canvas.last_text_bg_color = QColor(bg_hex) if bg_hex else None
        bd_hex = ep.get("last_text_border_color", "")
        self.canvas.last_text_border_color = QColor(bd_hex) if bd_hex else None
        self.canvas.last_text_border_width = max(0, min(12, int(ep.get("last_text_border_width", 0))))
        self.canvas.last_text_font = str(ep.get("last_text_font", "맑은 고딕"))
        self.canvas.last_text_size = max(8, min(100, int(ep.get("last_text_size", 18))))
        self.canvas.last_text_bold = bool(ep.get("last_text_bold", False))
        self.canvas.last_text_italic = bool(ep.get("last_text_italic", False))
        self.canvas.last_text_underline = bool(ep.get("last_text_underline", False))
        self.canvas.last_text_align = str(ep.get("last_text_align", "center"))
        self.canvas.last_text_v_align = str(ep.get("last_text_v_align", "center"))

        # Sync toolbar widgets without emitting spurious signals
        for w in (self.width_spin, self.hl_op_spin, self.fill_chk, self.fill_op_spin, self.strength_spin, self.ui_scale_spin):
            w.blockSignals(True)
        if self.canvas.tool == "highlighter":
            self.width_spin.setValue(self.canvas.highlighter_width)
        else:
            self.width_spin.setValue(self.canvas.pen_width)
        self.hl_op_spin.setValue(self.canvas.highlighter_opacity)
        self.fill_chk.setChecked(self.canvas.fill_shapes)
        self.fill_op_spin.setValue(self.canvas.shape_fill_opacity)
        self.strength_spin.setValue(self.canvas.mosaic_strength)
        self.ui_scale_spin.setValue(self._ui_scale_pct)
        self.eff_rect_btn.setChecked(self.canvas.effect_shape == "rect")
        self.eff_circle_btn.setChecked(self.canvas.effect_shape == "circle")
        for w in (self.width_spin, self.hl_op_spin, self.fill_chk, self.fill_op_spin, self.strength_spin, self.ui_scale_spin):
            w.blockSignals(False)
        self._apply_toolbar_scale(force=True)

    def save_editor_prefs(self, show_toast: bool = False):
        """Persist ALL current editor widths, opacities, colors, shape fill, effect shape, UI scale, and text styles."""
        self.storage.settings["editor_prefs"] = {
            "color": self.canvas.color.name(),
            "highlighter_color": self.canvas.highlighter_color.name(),
            "pen_width": self.canvas.pen_width,
            "highlighter_width": self.canvas.highlighter_width,
            "highlighter_opacity": self.canvas.highlighter_opacity,
            "fill_shapes": self.canvas.fill_shapes,
            "shape_fill_color": self.canvas.shape_fill_color.name(),
            "shape_fill_opacity": self.canvas.shape_fill_opacity,
            "mosaic_strength": self.canvas.mosaic_strength,
            "blur_strength": self.canvas.blur_strength,
            "effect_shape": self.canvas.effect_shape,
            "ui_scale": self._ui_scale_pct,
            "auto_responsive_toolbar": self._auto_responsive_toolbar,
            "color_hotkeys": dict(self.canvas.color_hotkeys),
            "fill_color_hotkeys": dict(self.canvas.fill_color_hotkeys),
            "last_text_color": self.canvas.last_text_color.name(),
            "last_text_bg_color": self.canvas.last_text_bg_color.name() if self.canvas.last_text_bg_color else "",
            "last_text_border_color": self.canvas.last_text_border_color.name() if self.canvas.last_text_border_color else "",
            "last_text_border_width": self.canvas.last_text_border_width,
            "last_text_font": self.canvas.last_text_font,
            "last_text_size": self.canvas.last_text_size,
            "last_text_bold": self.canvas.last_text_bold,
            "last_text_italic": self.canvas.last_text_italic,
            "last_text_underline": self.canvas.last_text_underline,
            "last_text_align": self.canvas.last_text_align,
            "last_text_v_align": self.canvas.last_text_v_align,
        }
        self.storage.save_settings()
        if show_toast:
            self._show_toast("✓ 모든 편집 설정이 자동 저장되었습니다!")

    def apply_crop_and_record(self):
        """Crop image, save it into recent captures list, and copy to clipboard immediately."""
        if not self.canvas.apply_crop():
            return
        cropped = self.canvas.base_image
        self.canvas.release_render_cache()
        # 1. Copy cropped image to clipboard immediately
        QGuiApplication.clipboard().setImage(cropped)
        # 2. Save & add to recent captures list
        path = self.storage.next_capture_path()
        cropped.save(path, "PNG", 100)
        cid = self.storage.record_capture(path, "crop", cropped.width(), cropped.height())
        self.capture_id = cid
        self.file_path = path
        self._orig_image = cropped
        self.setWindowTitle(f"Capture Studio Lite - {os.path.basename(path)}")
        self.refresh_recent_list()
        self.set_original_size()
        self._show_toast("✓ 자르기 완료 및 클립보드 복사됨!")

    def _on_width_changed(self, v: int):
        if self.canvas.tool == "highlighter":
            self.canvas.highlighter_width = v
        else:
            self.canvas.pen_width = v
        self._schedule_auto_save()

    def _on_hl_opacity_changed(self, v: int):
        self.canvas.highlighter_opacity = v
        self._schedule_auto_save()

    def _pick_color(self):
        cur = self.canvas.highlighter_color if self.canvas.tool == "highlighter" else self.canvas.color
        title = "형광펜 색상 선택" if self.canvas.tool == "highlighter" else "선/도형 색상 선택"

        def _on_sel(c: Optional[QColor]):
            if c is not None and c.isValid():
                if self.canvas.tool == "highlighter":
                    self.canvas.highlighter_color = c
                else:
                    self.canvas.color = c
                self._refresh_color_swatches()
                self._schedule_auto_save()

        def _on_hk(new_map: dict):
            self.canvas.color_hotkeys = dict(new_map)
            self._schedule_auto_save()

        pick_color_with_palette(
            self.color_btn,
            cur,
            title,
            _on_sel,
            allow_transparent=False,
            hotkeys=self.canvas.color_hotkeys,
            on_hotkeys_changed=_on_hk,
        )

    def _pick_fill_color(self):
        def _on_sel(c: Optional[QColor]):
            if c is not None and c.isValid():
                self.canvas.shape_fill_color = c
                self._refresh_color_swatches()
                self._apply_fill_to_selected()
                self._schedule_auto_save()

        def _on_hk(new_map: dict):
            self.canvas.fill_color_hotkeys = dict(new_map)
            self._schedule_auto_save()

        pick_color_with_palette(
            self.fill_color_btn,
            self.canvas.shape_fill_color,
            "도형 채우기 색상 선택",
            _on_sel,
            allow_transparent=False,
            hotkeys=self.canvas.fill_color_hotkeys,
            on_hotkeys_changed=_on_hk,
        )

    def _on_fill_changed(self, checked: bool):
        self.canvas.fill_shapes = checked
        self._apply_fill_to_selected()
        self._schedule_auto_save()

    def _on_fill_opacity_changed(self, val: int):
        self.canvas.shape_fill_opacity = val
        self._apply_fill_to_selected()
        self._schedule_auto_save()

    def _apply_fill_to_selected(self):
        idx = self.canvas.selected_idx
        if idx is not None and 0 <= idx < len(self.canvas.items):
            it = self.canvas.items[idx]
            if it.kind in ("rect", "circle"):
                self.canvas.push_undo()
                if self.canvas.fill_shapes:
                    fc = QColor(self.canvas.shape_fill_color)
                    fc.setAlpha(int(255 * (self.canvas.shape_fill_opacity / 100.0)))
                    it.fill_color = fc
                else:
                    it.fill_color = None
                self.canvas.update()

    def _on_strength_changed(self, v: int):
        self.canvas.mosaic_strength = v
        self.canvas.blur_strength = v
        self._schedule_auto_save()

    def _set_effect_shape(self, shape: str):
        self.canvas.effect_shape = "circle" if shape == "circle" else "rect"
        self.eff_rect_btn.setChecked(self.canvas.effect_shape == "rect")
        self.eff_circle_btn.setChecked(self.canvas.effect_shape == "circle")
        idx = self.canvas.selected_idx
        if idx is not None and 0 <= idx < len(self.canvas.items):
            it = self.canvas.items[idx]
            if it.kind in ("mosaic", "blur"):
                self.canvas.push_undo()
                it.shape = self.canvas.effect_shape
                self.canvas.update()
        self._schedule_auto_save()

    def refresh_recent_list(self):
        """Query recent captures and (re)schedule on-demand thumbnail loading.
        Thumbnails are only decoded while the window is visible and the '최근 캡처' tab is active,
        in small event-loop chunks, so opening the editor after a capture is not blocked by 100 image decodes."""
        query = self.recent_search.text().strip() if hasattr(self, "recent_search") else ""
        items = self.storage.list_captures(query=query, newest_first=True, include_folder_scan=bool(query))
        max_h = int(self.storage.settings.get("max_history", 999))
        total = len(items)
        if query:
            self.recent_count_lbl.setText(f"검색 결과 [{total}건]")
        elif total > 100:
            self.recent_count_lbl.setText(f"최근 100장 표시 (전체 {total}/{max_h}장 · 폴더 보기)")
        else:
            self.recent_count_lbl.setText(f"최근 캡처 [{total}장/{max_h}장]")
        # Keep UI fast & light: render up to 100 thumbnails; rest accessible via folder or full search
        self._recent_pending = items[:100]
        self._recent_gen += 1
        self._recent_load_idx = 0
        self._recent_dirty = True
        self._recent_timer.stop()
        self.recent_list.blockSignals(True)
        self.recent_list.clear()
        self.recent_list.blockSignals(False)
        self._ensure_recent_loaded()

    def _ensure_recent_loaded(self):
        if not self._recent_dirty:
            return
        if not self.isVisible() or self.right_stack.currentIndex() != 0:
            return
        self._recent_dirty = False
        self._recent_timer.start(0)

    @staticmethod
    def _make_thumb_icon(file_path: str) -> QIcon:
        """Decode a capture straight to thumbnail size with QImageReader (avoids loading full 4K screenshots into RAM)."""
        reader = QImageReader(file_path)
        size = reader.size()
        if size.isValid() and size.width() > 0 and size.height() > 0:
            # Decode at 2x the 166x100 icon box for sharp HiDPI thumbnails, then let QIcon/Qt scale smoothly.
            size.scale(166 * 2, 100 * 2, Qt.KeepAspectRatio)
            reader.setScaledSize(size)
        img = reader.read()
        if img.isNull():
            return QIcon()
        return QIcon(QPixmap.fromImage(img))

    def _load_recent_chunk(self):
        if not self.isVisible() or self.right_stack.currentIndex() != 0:
            return
        gen = self._recent_gen
        end = min(len(self._recent_pending), self._recent_load_idx + 8)
        self.recent_list.blockSignals(True)
        try:
            for c in self._recent_pending[self._recent_load_idx:end]:
                icon = self._make_thumb_icon(c["file_path"])
                sz_txt = f"{c['width']}×{c['height']}" if c["width"] > 0 else os.path.basename(c["file_path"])[:16]
                it = QListWidgetItem(icon, sz_txt)
                it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
                it.setToolTip(f"{os.path.basename(c['file_path'])}\n{c['created_at']}")
                it.setData(Qt.UserRole, c)
                self.recent_list.addItem(it)
                if self.capture_id and c["id"] == self.capture_id:
                    it.setSelected(True)
        finally:
            self.recent_list.blockSignals(False)
        self._recent_load_idx = end
        if self._recent_load_idx < len(self._recent_pending) and gen == self._recent_gen:
            self._recent_timer.start(0)

    def _release_hidden_buffers(self):
        """Called when the editor window is hidden: free thumbnail icons and render caches, keep current edit state."""
        self._recent_timer.stop()
        self.recent_list.blockSignals(True)
        self.recent_list.clear()
        self.recent_list.blockSignals(False)
        self._recent_load_idx = 0
        self._recent_dirty = True
        self.canvas.release_render_cache()

    def showEvent(self, event):
        super().showEvent(event)
        # isVisible() may still be false while showEvent is being delivered, so schedule the chunk timer directly.
        if self._recent_dirty and self.right_stack.currentIndex() == 0:
            self._recent_dirty = False
            self._recent_timer.start(0)

    def hideEvent(self, event):
        super().hideEvent(event)
        self._release_hidden_buffers()

    def _open_save_folder(self):
        folder = self.storage.settings.get("auto_save_dir", CAPTURES_DIR) or CAPTURES_DIR
        os.makedirs(folder, exist_ok=True)
        os.startfile(folder)

    def _on_recent_clicked(self, item: QListWidgetItem):
        c = item.data(Qt.UserRole)
        if not c or c["id"] == self.capture_id:
            return
        img = QImage(c["file_path"])
        if not img.isNull():
            self.load_image(img, c["id"], c["file_path"], from_recent=True)

    def batch_save_all(self):
        items = self.storage.list_captures(newest_first=True)
        if not items:
            return
        folder = QFileDialog.getExistingDirectory(self, "모두 저장할 폴더 선택", EXPORTS_DIR)
        if not folder:
            return
        fmt, ok = QInputDialog.getItem(self, "저장 형식", "변환할 이미지 형식:", ["PNG", "JPG", "BMP", "WEBP"], 0, False)
        if not ok:
            return
        ext = fmt.lower()
        saved = 0
        for idx, c in enumerate(items, 1):
            img = QImage(c["file_path"])
            if not img.isNull():
                base = os.path.splitext(os.path.basename(c["file_path"]))[0]
                out = os.path.join(folder, f"{base}_{idx:02d}.{ext}")
                if img.save(out, fmt, 98 if fmt in ("JPG", "WEBP") else 100):
                    saved += 1
        QMessageBox.information(self, "모두 저장 완료", f"{saved}개 파일을 저장했습니다.\n{folder}")

    def delete_all_recent(self):
        items = self.storage.list_captures(newest_first=True)
        if not items:
            return
        if QMessageBox.question(self, "모두 삭제", f"최근 캡처 {len(items)}개를 모두 삭제하시겠습니까?") != QMessageBox.Yes:
            return
        for c in items:
            self.storage.delete_capture(c["id"], delete_file=True)
        self.refresh_recent_list()

    def _refresh_layer_list(self):
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        for idx, it in enumerate(self.canvas.items):
            self.layer_list.addItem(it.display_label(idx))
        if self.canvas.selected_idx is not None and 0 <= self.canvas.selected_idx < len(self.canvas.items):
            self.layer_list.setCurrentRow(self.canvas.selected_idx)
        self.layer_list.blockSignals(False)

    def _on_layer_clicked(self, row: int):
        if 0 <= row < len(self.canvas.items):
            self.canvas.selected_idx = row
            self.canvas.tool = "select"
            for k, b in self.tool_buttons.items():
                b.setChecked(k == "select")
            self.canvas.update()

    def _reedit_selected_text(self):
        if self.canvas.selected_idx is not None:
            self.canvas.edit_text_item(self.canvas.selected_idx)

    def _on_canvas_changed(self):
        self._refresh_layer_list()
        self._update_status()
        for k, b in self.tool_buttons.items():
            b.setChecked(k == self.canvas.tool)

    def _update_status(self):
        img = self.canvas.base_image
        base_z = self._native_100_zoom()
        pct = int(round((self.canvas.zoom / base_z) * 100))
        self.size_lbl.setText(f"이미지 사이즈 : {img.width()} x {img.height()}")
        self.zoom_lbl.setText(f"{pct}%")

    def _show_toast(self, text: str):
        self.toast_lbl.setText(text)
        self.toast_lbl.show()
        if not hasattr(self, "_toast_timer"):
            self._toast_timer = QTimer(self)
            self._toast_timer.setSingleShot(True)
            self._toast_timer.timeout.connect(self.toast_lbl.hide)
        self._toast_timer.start(3200)

    def paste_image_menu(self):
        cb_img = QGuiApplication.clipboard().image()
        if not cb_img.isNull():
            self.canvas.add_pasted_image(cb_img)
            return
        path, _ = QFileDialog.getOpenFileName(self, "붙여넣을 이미지 선택", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            img = QImage(path)
            if not img.isNull():
                self.canvas.add_pasted_image(img)

    def save_file(self):
        self.canvas.close_inline_editor(commit=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "이미지 저장",
            self.file_path or "",
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;BMP (*.bmp);;WEBP (*.webp)",
        )
        if not path:
            return
        final_img = render_composite(self.canvas.base_image, self.canvas.items)
        ext = os.path.splitext(path)[1].lower()
        final_img.save(path, None, 98 if ext in (".jpg", ".jpeg", ".webp") else 100)
        self.file_path = path
        self.copy_to_clipboard()
        self.refresh_recent_list()

    def copy_to_clipboard(self):
        self.canvas.close_inline_editor(commit=True)
        QGuiApplication.clipboard().setImage(render_composite(self.canvas.base_image, self.canvas.items))
        self._show_toast("✓ 수정된 이미지가 클립보드에 복사되었습니다!")

    def dragEnterEvent(self, event):
        md = event.mimeData()
        if md.hasUrls() or md.hasImage():
            event.acceptProposedAction()

    def dropEvent(self, event):
        md = event.mimeData()
        if md.hasUrls():
            for url in md.urls():
                local = url.toLocalFile()
                if local and os.path.isfile(local):
                    qimg = QImage(local)
                    if not qimg.isNull():
                        self.canvas.add_pasted_image(qimg)
            event.acceptProposedAction()
        elif md.hasImage():
            qimg = QImage(md.imageData())
            if not qimg.isNull():
                self.canvas.add_pasted_image(qimg)
                event.acceptProposedAction()

    def open_manual(self):
        dlg = ManualDialog(self, storage=self.storage)
        dlg.exec_()

    def keyPressEvent(self, event):
        if self.canvas.inline_editor is not None:
            return
        key = event.key()
        if key == Qt.Key_F1:
            self.open_manual()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if self.canvas.tool == "crop" and self.canvas.crop_rect is not None:
                self.apply_crop_and_record()
                return
        if key == Qt.Key_Escape:
            self.canvas.cancel_crop()
            return
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            return
        pressed_seq = QKeySequence(int(event.modifiers()) | key).toString(QKeySequence.PortableText).upper()

        def matches(configured: str) -> bool:
            return bool(configured) and QKeySequence(configured).toString(QKeySequence.PortableText).upper() == pressed_seq

        ah = self.storage.settings.get("action_hotkeys", {})
        if matches(ah.get("undo", "Ctrl+Z")):
            self.canvas.undo(); return
        if matches(ah.get("redo", "Ctrl+Y")):
            self.canvas.redo(); return
        if matches(ah.get("save", "Ctrl+S")):
            self.save_file(); return
        if matches(ah.get("copy", "Ctrl+C")):
            if self.canvas.selected_idx is not None:
                self.canvas.copy_selected()
            else:
                self.copy_to_clipboard()
            return
        if matches(ah.get("paste", "Ctrl+V")):
            cb_img = QGuiApplication.clipboard().image()
            if not cb_img.isNull():
                self.canvas.add_pasted_image(cb_img)
            else:
                self.canvas.paste_selected_item()
            return
        if matches(ah.get("delete", "Delete")) or key == Qt.Key_Backspace:
            self.canvas.delete_selected(); return
        if matches(ah.get("fit", "F")):
            self.fit_to_window(); return

        for tid, hk in self.storage.settings.get("tool_hotkeys", {}).items():
            if matches(hk) and tid in self.tool_buttons:
                self.select_tool(tid)
                return

    def closeEvent(self, event):
        self.save_editor_prefs(show_toast=False)
        if not self._allow_close:
            self.canvas.close_inline_editor(commit=True)
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)
