import math
import os
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from PyQt5.QtCore import Qt, QEvent, QPoint, QPointF, QRect, QRectF, QTimer
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPolygonF,
    QPixmap,
)
from PyQt5.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFontComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


def contrast_text_color(c: QColor) -> str:
    """Return high-contrast text color (#111827 or #FFFFFF) using YIQ perceived luminance."""
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#111827" if lum >= 140 else "#FFFFFF"


POPULAR_COLORS = [
    # Row 1: Vivid primary / highlight colors
    "#EF4444", "#F97316", "#FFFF00", "#84CC16", "#22C55E", "#0EA5E9", "#2563EB", "#8B5CF6",
    # Row 2: Pastel / highlighter / accent colors
    "#FDA4AF", "#FDBA74", "#FEF08A", "#86EFAC", "#7DD3FC", "#C4B5FD", "#EC4899", "#14B8A6",
    # Row 3: Neutrals & deep professional colors
    "#FFFFFF", "#CBD5E1", "#64748B", "#334155", "#111827", "#B91C1C", "#1E3A8A", "#78350F",
]


class QuickColorPopup(QDialog):
    """
    Popular 24-color quick palette popup with:
    - 1~5 customizable color shortcuts (always shown FIRST in 1..5 order, with shortcut number inside swatch)
    - Modal keyboard priority: pressing 1~5 while open selects the color immediately without tool shortcut conflict
    - Right-click any swatch to assign/swap 1~5 shortcut or unassign
    - '세부 색상 직접 설정...' button at bottom
    """

    def __init__(
        self,
        current: Optional[QColor],
        title: str,
        on_selected,
        allow_transparent: bool = False,
        parent=None,
        hotkeys: Optional[dict] = None,
        on_hotkeys_changed=None,
    ):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.current = QColor(current) if current else QColor("#EF4444")
        self.title_text = title
        self.on_selected = on_selected
        self.owner = parent
        self.hotkeys = {str(k): str(v).upper() for k, v in (hotkeys or {}).items() if str(k) in ("1", "2", "3", "4", "5") and v}
        self.on_hotkeys_changed = on_hotkeys_changed
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #FFFFFF;
                border: 1.5px solid #94A3B8;
                border-radius: 10px;
            }
            QLabel { color: #334155; font-family: '맑은 고딕'; font-size: 11px; font-weight: bold; }
            """
        )

        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)

        hdr = QLabel(title or "대표 색상 선택")
        v.addWidget(hdr)

        sub_hint = QLabel("⌨️ 1~5 키로 즉시 선택 · 색상 우클릭으로 1~5번 지정")
        sub_hint.setStyleSheet("color: #2563EB; font-family: '맑은 고딕'; font-size: 10px; font-weight: normal;")
        v.addWidget(sub_hint)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 2, 0, 2)
        self.grid.setSpacing(5)
        v.addWidget(self.grid_host)

        self._rebuild_grid()

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #E2E8F0;")
        v.addWidget(sep)

        bot = QHBoxLayout()
        bot.setSpacing(6)
        if allow_transparent:
            tr_btn = QPushButton("투명 (없음)")
            tr_btn.setFocusPolicy(Qt.NoFocus)
            tr_btn.setCursor(Qt.PointingHandCursor)
            tr_btn.setStyleSheet(
                "QPushButton { background: #F8FAFC; color: #475569; border: 1px solid #CBD5E1; "
                "border-radius: 5px; padding: 5px 8px; font-family: '맑은 고딕'; font-size: 11px; }"
                "QPushButton:hover { background: #F1F5F9; }"
            )
            tr_btn.clicked.connect(lambda: self._choose(None))
            bot.addWidget(tr_btn)

        more_btn = QPushButton("🎨 세부 색상 직접 설정...")
        more_btn.setFocusPolicy(Qt.NoFocus)
        more_btn.setCursor(Qt.PointingHandCursor)
        more_btn.setStyleSheet(
            "QPushButton { background: #EFF6FF; color: #1D4ED8; border: 1px solid #93C5FD; "
            "border-radius: 5px; padding: 5px 10px; font-family: '맑은 고딕'; font-size: 11px; font-weight: bold; }"
            "QPushButton:hover { background: #DBEAFE; }"
        )
        more_btn.clicked.connect(self._open_custom_dialog)
        bot.addWidget(more_btn, 1)
        v.addLayout(bot)
        self.adjustSize()

    def _ordered_colors(self) -> List[Tuple[str, str]]:
        """Return [(hex_upper, hotkey_num_or_empty), ...] with 1..5 pinned FIRST in numeric order."""
        ordered: List[Tuple[str, str]] = []
        seen = set()
        for num in ("1", "2", "3", "4", "5"):
            hx = self.hotkeys.get(num, "").upper()
            if hx and QColor(hx).isValid() and hx not in seen:
                ordered.append((hx, num))
                seen.add(hx)
        cur_hex = self.current.name().upper() if self.current.isValid() else ""
        if cur_hex and cur_hex not in seen and cur_hex not in {c.upper() for c in POPULAR_COLORS}:
            ordered.append((cur_hex, ""))
            seen.add(cur_hex)
        for hx in POPULAR_COLORS:
            u = hx.upper()
            if u not in seen:
                ordered.append((u, ""))
                seen.add(u)
        return ordered

    def _rebuild_grid(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        cur_hex = self.current.name().upper() if self.current.isValid() else ""
        colors = self._ordered_colors()
        for idx, (hx, hk_num) in enumerate(colors):
            c = QColor(hx)
            is_cur = (cur_hex == hx)
            label = hk_num if hk_num else ("✓" if is_cur else "")
            btn = QPushButton(label)
            btn.setFixedSize(30, 30)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
            tip = f"[{hk_num}번 단축키] {hx} (우클릭: 1~5 단축키 변경/해제)" if hk_num else f"{hx} (우클릭: 1~5번 단축키 지정)"
            btn.setToolTip(tip)
            fg = contrast_text_color(c)
            if is_cur:
                bd, bw = "#2563EB", "2.5px"
            elif hk_num:
                bd, bw = "#475569", "1.5px"
            else:
                bd, bw = "#CBD5E1", "1px"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hx}; color: {fg}; border: {bw} solid {bd}; "
                f"border-radius: 6px; font-family: '맑은 고딕'; font-weight: bold; font-size: 13px; padding: 0; }}"
                f"QPushButton:hover {{ border: 2px solid #0F172A; }}"
            )
            btn.clicked.connect(lambda _, col=QColor(c): self._choose(col))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, b=btn, hex_c=hx, cur_n=hk_num: self._show_swatch_menu(b, pos, hex_c, cur_n))
            self.grid.addWidget(btn, idx // 8, idx % 8)

    def _show_swatch_menu(self, btn: QPushButton, pos, hex_c: str, cur_num: str):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px; font-family: '맑은 고딕'; font-size: 11px; } "
            "QMenu::item { padding: 5px 14px; border-radius: 4px; } "
            "QMenu::item:selected { background: #EFF6FF; color: #1D4ED8; }"
        )
        for num in ("1", "2", "3", "4", "5"):
            existing = self.hotkeys.get(num, "")
            suffix = " (현재)" if num == cur_num else (f" (기존 {existing}과 교체)" if existing and existing != hex_c else "")
            menu.addAction(f"⌨️ 단축키 {num}번 지정{suffix}", lambda n=num: self._assign_hotkey(hex_c, n))
        if cur_num:
            menu.addSeparator()
            menu.addAction(f"단축키 {cur_num}번 해제", lambda: self._unassign_hotkey(cur_num))
        menu.exec_(btn.mapToGlobal(pos))
        self.setFocus()

    def _assign_hotkey(self, hex_c: str, target_num: str):
        hex_u = hex_c.upper()
        # Find if this color already had another slot -> swap cleanly!
        old_num = next((k for k, v in self.hotkeys.items() if v.upper() == hex_u), None)
        displaced_color = self.hotkeys.get(target_num)
        self.hotkeys[target_num] = hex_u
        if old_num and old_num != target_num:
            if displaced_color and displaced_color.upper() != hex_u:
                self.hotkeys[old_num] = displaced_color.upper()
            else:
                self.hotkeys.pop(old_num, None)
        if self.on_hotkeys_changed:
            self.on_hotkeys_changed(dict(self.hotkeys))
        self._rebuild_grid()
        self.adjustSize()

    def _unassign_hotkey(self, num: str):
        self.hotkeys.pop(num, None)
        if self.on_hotkeys_changed:
            self.on_hotkeys_changed(dict(self.hotkeys))
        self._rebuild_grid()
        self.adjustSize()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.close()
            event.accept()
            return
        num_map = {Qt.Key_1: "1", Qt.Key_2: "2", Qt.Key_3: "3", Qt.Key_4: "4", Qt.Key_5: "5"}
        if key in num_map:
            hx = self.hotkeys.get(num_map[key])
            if hx and QColor(hx).isValid():
                self._choose(QColor(hx))
                event.accept()
                return
        # Swallow other single-key presses while popup is active so tool shortcuts don't conflict!
        event.accept()

    def _choose(self, col: Optional[QColor]):
        self.close()
        self.on_selected(col)

    def _open_custom_dialog(self):
        self.close()
        c = QColorDialog.getColor(self.current, self.owner, self.title_text)
        if c.isValid():
            self.on_selected(c)


def pick_color_with_palette(
    anchor: QWidget,
    current: Optional[QColor],
    title: str,
    on_selected,
    allow_transparent: bool = False,
    hotkeys: Optional[dict] = None,
    on_hotkeys_changed=None,
):
    """Show QuickColorPopup anchored neatly below `anchor` (clamped inside screen, capturing 1~5 keys)."""
    pop = QuickColorPopup(
        current,
        title,
        on_selected,
        allow_transparent=allow_transparent,
        parent=anchor.window(),
        hotkeys=hotkeys,
        on_hotkeys_changed=on_hotkeys_changed,
    )
    gp = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
    scr = QGuiApplication.screenAt(gp) or QGuiApplication.primaryScreen()
    if scr is not None:
        ag = scr.availableGeometry()
        x = max(ag.left() + 6, min(gp.x(), ag.right() - pop.width() - 6))
        y = gp.y()
        if y + pop.height() > ag.bottom() - 6:
            y = max(ag.top() + 6, anchor.mapToGlobal(QPoint(0, 0)).y() - pop.height() - 4)
        gp = QPoint(x, y)
    pop.move(gp)
    pop.setFocus()
    pop.exec_()

KIND_LABELS = {
    "pen": "펜",
    "highlighter": "형광펜",
    "rect": "사각형",
    "circle": "원형",
    "arrow": "화살표",
    "text": "텍스트",
    "mosaic": "모자이크",
    "blur": "블러",
    "image": "붙여넣은 사진",
}


@dataclass
class EditorItem:
    kind: str  # pen, highlighter, rect, circle, arrow, text, mosaic, blur, image
    rect: QRectF = field(default_factory=QRectF)
    points: List[QPointF] = field(default_factory=list)
    color: QColor = field(default_factory=lambda: QColor("#EF4444"))
    fill_color: Optional[QColor] = None
    width: int = 3
    opacity: int = 100
    strength: int = 12
    shape: str = "rect"  # rect, circle (used by mosaic & blur)
    text: str = ""
    font_family: str = "맑은 고딕"
    font_size: int = 18
    bold: bool = False
    italic: bool = False
    underline: bool = False
    align: str = "center"  # left, center, right
    v_align: str = "center"  # top, center, bottom
    bg_color: Optional[QColor] = None
    border_color: Optional[QColor] = None
    border_width: int = 0
    image: Optional[QImage] = None

    def clone(self) -> "EditorItem":
        return EditorItem(
            kind=self.kind,
            rect=QRectF(self.rect),
            points=[QPointF(p) for p in self.points],
            color=QColor(self.color),
            fill_color=QColor(self.fill_color) if self.fill_color else None,
            width=self.width,
            opacity=self.opacity,
            strength=self.strength,
            shape=self.shape,
            text=self.text,
            font_family=self.font_family,
            font_size=self.font_size,
            bold=self.bold,
            italic=self.italic,
            underline=self.underline,
            align=self.align,
            v_align=self.v_align,
            bg_color=QColor(self.bg_color) if self.bg_color else None,
            border_color=QColor(self.border_color) if self.border_color else None,
            border_width=self.border_width,
            image=self.image.copy() if self.image is not None else None,
        )

    def display_label(self, idx: int) -> str:
        base = KIND_LABELS.get(self.kind, self.kind)
        if self.kind == "text":
            snippet = self.text.replace("\n", " ")[:14]
            return f"{idx + 1}. {base}: {snippet}"
        return f"{idx + 1}. {base}"


def _point_to_segment_dist(p: QPointF, a: QPointF, b: QPointF) -> float:
    dx = b.x() - a.x()
    dy = b.y() - a.y()
    if dx == 0 and dy == 0:
        return math.hypot(p.x() - a.x(), p.y() - a.y())
    t = max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / (dx * dx + dy * dy)))
    proj_x = a.x() + t * dx
    proj_y = a.y() + t * dy
    return math.hypot(p.x() - proj_x, p.y() - proj_y)


def apply_mosaic(img: QImage, rect: QRect, block_size: int, shape: str = "rect") -> QImage:
    r = rect.intersected(img.rect())
    if r.width() < 2 or r.height() < 2:
        return img
    b = max(4, block_size)
    sub = img.copy(r)
    small_w = max(1, r.width() // b)
    small_h = max(1, r.height() // b)
    pixelated = sub.scaled(small_w, small_h, Qt.IgnoreAspectRatio, Qt.FastTransformation).scaled(
        r.width(), r.height(), Qt.IgnoreAspectRatio, Qt.FastTransformation
    )
    out = img.copy()
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    if shape == "circle":
        clip = QPainterPath()
        clip.addEllipse(QRectF(r))
        p.setClipPath(clip)
    p.drawImage(r.topLeft(), pixelated)
    p.end()
    return out


def apply_blur(img: QImage, rect: QRect, radius: int, shape: str = "rect") -> QImage:
    r = rect.intersected(img.rect())
    if r.width() < 2 or r.height() < 2:
        return img
    sub = img.copy(r)
    qblur = None
    try:
        from PIL import Image, ImageFilter

        sub_rgba = sub.convertToFormat(QImage.Format_RGBA8888)
        ptr = sub_rgba.bits()
        if hasattr(ptr, "setsize"):
            ptr.setsize(sub_rgba.byteCount())
        pil_img = Image.frombuffer(
            "RGBA",
            (sub_rgba.width(), sub_rgba.height()),
            bytes(ptr),
            "raw",
            "RGBA",
            sub_rgba.bytesPerLine(),
            1,
        )
        pil_blur = pil_img.filter(ImageFilter.GaussianBlur(radius=max(1.0, float(radius) * 0.35)))
        raw = pil_blur.tobytes("raw", "RGBA")
        qblur = QImage(raw, pil_blur.width, pil_blur.height, pil_blur.width * 4, QImage.Format_RGBA8888).copy()
    except Exception:
        qblur = None
    if qblur is None:
        # Pillow을 쓸 수 없는 환경: 축소 후 부드럽게 확대해 Qt만으로 유사 블러 처리
        factor = max(2, radius // 2)
        qblur = sub.scaled(max(1, r.width() // factor), max(1, r.height() // factor), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(
            r.width(), r.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation
        )

    out = img.copy()
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    if shape == "circle":
        clip = QPainterPath()
        clip.addEllipse(QRectF(r))
        p.setClipPath(clip)
    p.drawImage(r.topLeft(), qblur)
    p.end()
    return out


def draw_arrow(p: QPainter, start: QPointF, end: QPointF, color: QColor, width: int):
    pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.drawLine(start, end)
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    angle = math.atan2(dy, dx)
    head_len = max(12.0, width * 3.2)
    a1 = angle + math.pi * 0.82
    a2 = angle - math.pi * 0.82
    p1 = QPointF(end.x() + head_len * math.cos(a1), end.y() + head_len * math.sin(a1))
    p2 = QPointF(end.x() + head_len * math.cos(a2), end.y() + head_len * math.sin(a2))
    p.setBrush(color)
    p.drawPolygon(QPolygonF([end, p1, p2]))


def render_composite(base_image: QImage, items: List[EditorItem], skip_idx: Optional[int] = None) -> QImage:
    res = base_image.convertToFormat(QImage.Format_ARGB32).copy()
    for idx, it in enumerate(items):
        if skip_idx is not None and idx == skip_idx:
            continue
        if it.kind == "mosaic":
            res = apply_mosaic(res, it.rect.normalized().toRect(), it.strength, shape=it.shape)
        elif it.kind == "blur":
            res = apply_blur(res, it.rect.normalized().toRect(), it.strength, shape=it.shape)
        else:
            p = QPainter(res)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.TextAntialiasing, True)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            _draw_vector_item(p, it)
            p.end()
    return res


def _draw_vector_item(p: QPainter, it: EditorItem):
    p.save()
    try:
        if it.kind == "pen":
            if len(it.points) >= 2:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(it.color, it.width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                path = QPainterPath()
                path.moveTo(it.points[0])
                for pt in it.points[1:]:
                    path.lineTo(pt)
                p.drawPath(path)
        elif it.kind == "highlighter":
            if len(it.points) >= 2:
                p.setBrush(Qt.NoBrush)
                c = QColor(it.color)
                c.setAlpha(int(255 * (it.opacity / 100.0)))
                p.setPen(QPen(c, it.width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                path = QPainterPath()
                path.moveTo(it.points[0])
                for pt in it.points[1:]:
                    path.lineTo(pt)
                p.drawPath(path)
        elif it.kind == "rect":
            r = it.rect.normalized()
            p.setPen(QPen(it.color, it.width))
            p.setBrush(it.fill_color if it.fill_color else Qt.NoBrush)
            p.drawRect(r)
        elif it.kind == "circle":
            r = it.rect.normalized()
            p.setPen(QPen(it.color, it.width))
            p.setBrush(it.fill_color if it.fill_color else Qt.NoBrush)
            p.drawEllipse(r)
        elif it.kind == "arrow":
            if len(it.points) >= 2:
                draw_arrow(p, it.points[0], it.points[1], it.color, it.width)
        elif it.kind == "text":
            r = it.rect.normalized()
            if it.bg_color:
                p.fillRect(r, it.bg_color)
            if it.border_color and it.border_width > 0:
                bw = float(it.border_width)
                br = r.adjusted(bw / 2.0, bw / 2.0, -bw / 2.0, -bw / 2.0)
                p.setPen(QPen(it.border_color, bw, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
                p.setBrush(Qt.NoBrush)
                p.drawRect(br)
            font = QFont(it.font_family, it.font_size)
            font.setBold(it.bold)
            font.setItalic(it.italic)
            font.setUnderline(it.underline)
            font.setStyleStrategy(QFont.PreferAntialias | QFont.ForceOutline)
            font.setHintingPreference(QFont.PreferFullHinting)
            p.setRenderHint(QPainter.TextAntialiasing, True)
            p.setFont(font)
            p.setPen(it.color)
            h_map = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}
            v_map = {"top": Qt.AlignTop, "center": Qt.AlignVCenter, "bottom": Qt.AlignBottom}
            h_align = h_map.get(it.align, Qt.AlignHCenter)
            v_align = v_map.get(it.v_align, Qt.AlignVCenter)
            pad_x = max(6.0, float(it.border_width) + 6.0)
            pad_y = max(4.0, float(it.border_width) + 4.0)
            inner = r.adjusted(pad_x, pad_y, -pad_x, -pad_y)
            p.drawText(inner, h_align | v_align | Qt.TextWordWrap, it.text)
        elif it.kind == "image" and it.image is not None:
            r = it.rect.normalized()
            p.drawImage(r, it.image)
    finally:
        p.restore()


class InlineTextEditor(QWidget):
    """
    Popup-free inline text editor:
    - Places [글자 입력] directly at the exact clicked mouse position on the canvas.
    - Places the formatting option bar on the viewport host (never clipped by small captures),
      automatically adapting to 1-row or 2-row layout and auto-positioning ABOVE or BELOW the text box.
    """

    def __init__(self, parent_canvas: "EditorCanvas", img_pos: QPointF, item: Optional[EditorItem], edit_idx: Optional[int], on_commit, on_cancel):
        super().__init__(parent_canvas)
        self.canvas = parent_canvas
        self.host = parent_canvas.parentWidget() if parent_canvas.parentWidget() is not None else parent_canvas
        self.img_pos = QPointF(img_pos)
        self.edit_idx = edit_idx
        self.on_commit = on_commit
        self.on_cancel = on_cancel

        self.font_family = item.font_family if item else parent_canvas.last_text_font
        self.font_size = item.font_size if item else parent_canvas.last_text_size
        self.bold = item.bold if item else parent_canvas.last_text_bold
        self.italic = item.italic if item else parent_canvas.last_text_italic
        self.underline = item.underline if item else parent_canvas.last_text_underline
        self.align = item.align if item else parent_canvas.last_text_align
        self.v_align = item.v_align if item else parent_canvas.last_text_v_align
        self.text_color = QColor(item.color) if item else QColor(parent_canvas.last_text_color)
        self.bg_color = QColor(item.bg_color) if (item and item.bg_color) else (QColor(parent_canvas.last_text_bg_color) if (not item and parent_canvas.last_text_bg_color) else None)
        self.border_color = QColor(item.border_color) if (item and item.border_color) else (QColor(parent_canvas.last_text_border_color) if (not item and parent_canvas.last_text_border_color) else None)
        self.border_width = item.border_width if item else parent_canvas.last_text_border_width

        # Standalone floating toolbar mounted on viewport host (compact 2-row so every option is crisp & unclipped)
        self.toolbar = QWidget(self.host)
        self.toolbar.setStyleSheet(
            """
            QWidget {
                background-color: rgba(15, 23, 42, 245);
                border: 1px solid #38BDF8;
                border-radius: 7px;
                color: #F8FAFC;
            }
            QPushButton, QComboBox, QSpinBox {
                background-color: #1E293B; color: #F8FAFC;
                border: 1px solid #475569; border-radius: 4px;
                padding: 2px 6px; font-size: 11px;
            }
            QPushButton:checked { background-color: #0284C7; border-color: #38BDF8; font-weight: bold; }
            """
        )

        use_two_rows = True  # Compact 2 rows: Row1=Font/Size/Style/Align, Row2=Colors/Border/OK
        tb_root = QVBoxLayout(self.toolbar)
        tb_root.setContentsMargins(7, 5, 7, 5)
        tb_root.setSpacing(4)
        row1 = QHBoxLayout()
        row1.setSpacing(3)
        row2 = QHBoxLayout()
        row2.setSpacing(4)

        self.font_cb = QFontComboBox()
        self.font_cb.setMaximumWidth(115)
        self.font_cb.setCurrentFont(QFont(self.font_family))
        self.font_cb.currentFontChanged.connect(self._apply_style)
        row1.addWidget(self.font_cb)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 100)
        self.size_spin.setValue(self.font_size)
        self.size_spin.valueChanged.connect(self._apply_style)
        row1.addWidget(self.size_spin)

        self.b_btn = QPushButton("B")
        self.b_btn.setCheckable(True)
        self.b_btn.setChecked(self.bold)
        self.b_btn.setFixedWidth(24)
        self.b_btn.toggled.connect(self._apply_style)
        row1.addWidget(self.b_btn)

        self.i_btn = QPushButton("I")
        self.i_btn.setCheckable(True)
        self.i_btn.setChecked(self.italic)
        self.i_btn.setFixedWidth(24)
        self.i_btn.toggled.connect(self._apply_style)
        row1.addWidget(self.i_btn)

        self.u_btn = QPushButton("U")
        self.u_btn.setCheckable(True)
        self.u_btn.setChecked(self.underline)
        self.u_btn.setFixedWidth(24)
        self.u_btn.toggled.connect(self._apply_style)
        row1.addWidget(self.u_btn)

        self.align_btns = {}
        for ak, albl in (("left", "좌"), ("center", "중"), ("right", "우")):
            ab = QPushButton(albl)
            ab.setCheckable(True)
            ab.setChecked(self.align == ak)
            ab.setFixedWidth(24)
            ab.clicked.connect(lambda _, k=ak: self._set_align(k))
            row1.addWidget(ab)
            self.align_btns[ak] = ab

        self.valign_btns = {}
        for vk, vlbl in (("top", "상"), ("center", "세로중"), ("bottom", "하")):
            vb = QPushButton(vlbl)
            vb.setCheckable(True)
            vb.setChecked(self.v_align == vk)
            vb.setFixedWidth(42 if vk == "center" else 24)
            vb.clicked.connect(lambda _, k=vk: self._set_v_align(k))
            row1.addWidget(vb)
            self.valign_btns[vk] = vb

        self.tc_btn = QPushButton("글자색")
        self.tc_btn.clicked.connect(self._pick_tc)
        row2.addWidget(self.tc_btn)

        self.bg_btn = QPushButton("배경색")
        self.bg_btn.clicked.connect(self._pick_bg)
        row2.addWidget(self.bg_btn)

        no_bg_btn = QPushButton("배경투명")
        no_bg_btn.clicked.connect(self._clear_bg)
        row2.addWidget(no_bg_btn)

        self.bd_btn = QPushButton("테두리색")
        self.bd_btn.clicked.connect(self._pick_border)
        row2.addWidget(self.bd_btn)

        self.bd_spin = QSpinBox()
        self.bd_spin.setRange(0, 12)
        self.bd_spin.setValue(self.border_width)
        self.bd_spin.setPrefix("선 ")
        self.bd_spin.valueChanged.connect(self._on_border_w_changed)
        row2.addWidget(self.bd_spin)

        ok_btn = QPushButton("✓ 완료")
        ok_btn.setStyleSheet("background-color: #059669; border-color: #10B981; font-weight: bold;")
        ok_btn.clicked.connect(self.commit)
        row2.addWidget(ok_btn)

        tb_root.addLayout(row1)
        row2.addStretch()
        tb_root.addLayout(row2)
        self.toolbar.adjustSize()
        self.toolbar.setFixedSize(self.toolbar.sizeHint())

        # Inline text input box placed directly at the mouse click point
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(item.text if item else "")
        self.text_edit.setPlaceholderText("글자 입력")
        self.text_edit.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.text_edit.setLineWrapMode(QTextEdit.NoWrap)
        self.text_edit.textChanged.connect(self._auto_resize)
        self.text_edit.installEventFilter(self)
        lay.addWidget(self.text_edit)

        self._apply_style()
        self._position_on_canvas()
        self.show()
        self.toolbar.show()
        self.toolbar.raise_()
        self.text_edit.setFocus()

    def cleanup(self):
        if self.toolbar is not None:
            self.toolbar.hide()
            self.toolbar.deleteLater()
            self.toolbar = None
        self.hide()
        self.deleteLater()

    def _pick_tc(self):
        def _on_sel(c: Optional[QColor]):
            if c is not None and c.isValid():
                self.text_color = c
                self.canvas.last_text_color = QColor(c)
                self._apply_style()
            self.text_edit.setFocus()

        def _on_hk(new_map: dict):
            self.canvas.color_hotkeys = dict(new_map)
            if self.canvas.on_prefs_changed:
                self.canvas.on_prefs_changed()

        pick_color_with_palette(
            self.tc_btn,
            self.text_color,
            "글자색 선택",
            _on_sel,
            allow_transparent=False,
            hotkeys=self.canvas.color_hotkeys,
            on_hotkeys_changed=_on_hk,
        )

    def _pick_bg(self):
        def _on_sel(c: Optional[QColor]):
            self.bg_color = QColor(c) if (c is not None and c.isValid()) else None
            self.canvas.last_text_bg_color = QColor(self.bg_color) if self.bg_color else None
            self._apply_style()
            self.text_edit.setFocus()

        def _on_hk(new_map: dict):
            self.canvas.fill_color_hotkeys = dict(new_map)
            if self.canvas.on_prefs_changed:
                self.canvas.on_prefs_changed()

        pick_color_with_palette(
            self.bg_btn,
            self.bg_color or QColor("#FFFF00"),
            "배경색 선택",
            _on_sel,
            allow_transparent=True,
            hotkeys=self.canvas.fill_color_hotkeys,
            on_hotkeys_changed=_on_hk,
        )

    def _clear_bg(self):
        self.bg_color = None
        self.canvas.last_text_bg_color = None
        self._apply_style()
        self.text_edit.setFocus()

    def _set_align(self, ak: str):
        self.align = ak
        for k, b in self.align_btns.items():
            b.setChecked(k == ak)
        self._apply_style()
        self.text_edit.setFocus()

    def _set_v_align(self, vk: str):
        self.v_align = vk
        for k, b in self.valign_btns.items():
            b.setChecked(k == vk)
        self._apply_style()
        self.text_edit.setFocus()

    def _pick_border(self):
        def _on_sel(c: Optional[QColor]):
            if c is None:
                self.border_color = None
                self.border_width = 0
                self.bd_spin.blockSignals(True)
                self.bd_spin.setValue(0)
                self.bd_spin.blockSignals(False)
                self.canvas.last_text_border_color = None
                self.canvas.last_text_border_width = 0
            elif c.isValid():
                self.border_color = c
                self.canvas.last_text_border_color = QColor(c)
                if self.border_width == 0:
                    self.border_width = 2
                    self.bd_spin.blockSignals(True)
                    self.bd_spin.setValue(2)
                    self.bd_spin.blockSignals(False)
                    self.canvas.last_text_border_width = 2
            self._apply_style()
            self.text_edit.setFocus()

        def _on_hk(new_map: dict):
            self.canvas.color_hotkeys = dict(new_map)
            if self.canvas.on_prefs_changed:
                self.canvas.on_prefs_changed()

        pick_color_with_palette(
            self.bd_btn,
            self.border_color or QColor("#111827"),
            "테두리 색상 선택",
            _on_sel,
            allow_transparent=True,
            hotkeys=self.canvas.color_hotkeys,
            on_hotkeys_changed=_on_hk,
        )

    def _on_border_w_changed(self, val: int):
        self.border_width = val
        if val > 0 and self.border_color is None:
            self.border_color = QColor("#111827")
            self.canvas.last_text_border_color = QColor("#111827")
        self.canvas.last_text_border_width = val
        self._apply_style()

    def _apply_style(self):
        self.font_family = self.font_cb.currentFont().family()
        self.font_size = self.size_spin.value()
        self.bold = self.b_btn.isChecked()
        self.italic = self.i_btn.isChecked()
        self.underline = self.u_btn.isChecked()

        self.canvas.last_text_font = self.font_family
        self.canvas.last_text_size = self.font_size
        self.canvas.last_text_bold = self.bold
        self.canvas.last_text_italic = self.italic
        self.canvas.last_text_underline = self.underline
        self.canvas.last_text_align = self.align
        self.canvas.last_text_v_align = self.v_align
        self.canvas.last_text_color = QColor(self.text_color)
        self.canvas.last_text_bg_color = QColor(self.bg_color) if self.bg_color else None
        self.canvas.last_text_border_color = QColor(self.border_color) if self.border_color else None
        self.canvas.last_text_border_width = self.border_width
        if self.canvas.on_prefs_changed:
            self.canvas.on_prefs_changed()

        fg_on_tc = contrast_text_color(self.text_color)
        self.tc_btn.setStyleSheet(
            f"background-color: {self.text_color.name()}; color: {fg_on_tc}; border: 1px solid #94A3B8; font-weight: bold;"
        )
        if self.bg_color:
            fg_on_bg = contrast_text_color(self.bg_color)
            self.bg_btn.setStyleSheet(
                f"background-color: {self.bg_color.name()}; color: {fg_on_bg}; border: 1px solid #94A3B8; font-weight: bold;"
            )
        else:
            self.bg_btn.setStyleSheet("background-color: #1E293B; color: #F8FAFC; border: 1px solid #475569;")

        if self.border_color and self.border_width > 0:
            fg_on_bd = contrast_text_color(self.border_color)
            self.bd_btn.setStyleSheet(
                f"background-color: {self.border_color.name()}; color: {fg_on_bd}; border: 1px solid #94A3B8; font-weight: bold;"
            )
        else:
            self.bd_btn.setStyleSheet("background-color: #1E293B; color: #F8FAFC; border: 1px solid #475569;")

        display_pt = max(8, int(round(self.font_size * self.canvas.zoom)))
        f = QFont(self.font_family, display_pt)
        f.setBold(self.bold)
        f.setItalic(self.italic)
        f.setUnderline(self.underline)
        f.setStyleStrategy(QFont.PreferAntialias | QFont.ForceOutline)
        self.text_edit.setFont(f)

        qt_align = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}.get(self.align, Qt.AlignHCenter)
        cur = self.text_edit.textCursor()
        cur.select(cur.Document)
        bf = cur.blockFormat()
        bf.setAlignment(qt_align)
        cur.setBlockFormat(bf)
        self.text_edit.setAlignment(qt_align)

        bg_css = self.bg_color.name() if self.bg_color else "rgba(255, 255, 255, 190)"
        if self.border_color and self.border_width > 0:
            bw_disp = max(1, int(round(self.border_width * self.canvas.zoom)))
            border_css = f"{bw_disp}px solid {self.border_color.name()}"
        else:
            border_css = "1.5px solid #38BDF8"
        self.text_edit.setStyleSheet(
            f"QTextEdit {{ background-color: {bg_css}; color: {self.text_color.name()}; "
            f"border: {border_css}; border-radius: 3px; padding: 2px; }}"
        )
        self._auto_resize()

    def _auto_resize(self):
        txt = self.text_edit.toPlainText()
        lines = txt.split("\n") if txt else [""]
        fm = QFontMetrics(self.text_edit.font())
        max_line_w = max((fm.horizontalAdvance(line) for line in lines), default=0)
        edit_w = max(120, min(620, max_line_w + 28))
        edit_h = max(34, len(lines) * fm.lineSpacing() + 14)
        self.text_edit.setFixedSize(edit_w, edit_h)
        self.setFixedSize(edit_w, edit_h)
        self._position_toolbar()

    def _position_on_canvas(self):
        self._auto_resize()
        # Pin text box directly where the user clicked on the canvas!
        cx = int(round(self.img_pos.x() * self.canvas.zoom))
        cy = int(round(self.img_pos.y() * self.canvas.zoom))
        cx = max(2, min(cx, max(2, self.canvas.width() - self.width() - 2)))
        cy = max(2, min(cy, max(2, self.canvas.height() - self.height() - 2)))
        self.move(cx, cy)
        self._position_toolbar()

    def _position_toolbar(self):
        if self.toolbar is None:
            return
        top_left_in_host = self.canvas.mapTo(self.host, self.pos())
        tb_w = self.toolbar.width()
        tb_h = self.toolbar.height()

        # Auto ABOVE or BELOW depending on vertical room!
        if top_left_in_host.y() >= tb_h + 8:
            ty = top_left_in_host.y() - tb_h - 6
        else:
            ty = top_left_in_host.y() + self.height() + 6
        ty = max(4, min(ty, max(4, self.host.height() - tb_h - 4)))

        # Clamp horizontally inside host so option bar is NEVER clipped!
        tx = max(4, min(top_left_in_host.x(), max(4, self.host.width() - tb_w - 4)))
        self.toolbar.move(tx, ty)
        self.toolbar.raise_()

    def eventFilter(self, obj, event):
        if obj is self.text_edit and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape:
                self.on_cancel()
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and (event.modifiers() & Qt.ControlModifier):
                self.commit()
                return True
        return super().eventFilter(obj, event)

    def commit(self):
        txt = self.text_edit.toPlainText()
        if not txt.strip():
            self.on_cancel()
            return
        self.on_commit(
            self.edit_idx,
            self.img_pos,
            txt,
            self.font_family,
            self.font_size,
            self.bold,
            self.italic,
            self.underline,
            self.align,
            self.v_align,
            QColor(self.text_color),
            QColor(self.bg_color) if self.bg_color else None,
            QColor(self.border_color) if (self.border_color and self.border_width > 0) else None,
            self.border_width if self.border_color else 0,
        )


class EditorCanvas(QWidget):
    def __init__(
        self,
        image: QImage,
        on_change,
        on_zoom_wheel,
        parent=None,
        on_status_message=None,
        on_width_wheel=None,
        on_crop_finished=None,
        on_prefs_changed=None,
    ):
        super().__init__(parent)
        self.base_image = image.convertToFormat(QImage.Format_ARGB32)
        self.items: List[EditorItem] = []
        self.undo_stack: List[Tuple[QImage, List[EditorItem]]] = []
        self.redo_stack: List[Tuple[QImage, List[EditorItem]]] = []
        # Rendering caches: reused until the base image or effect items change (cuts idle CPU during repaint).
        self._effect_cache: Optional[QImage] = None
        self._effect_cache_sig = None
        self._checker_brush: Optional[QBrush] = None
        self.on_change = on_change
        self.on_zoom_wheel = on_zoom_wheel
        self.on_status_message = on_status_message
        self.on_width_wheel = on_width_wheel
        self.on_crop_finished = on_crop_finished
        self.on_prefs_changed = on_prefs_changed

        self.tool = "pen"
        self.color = QColor("#EF4444")
        self.highlighter_color = QColor("#FACC15")
        self.pen_width = 3
        self.highlighter_width = 20
        self.highlighter_opacity = 35
        self.mosaic_strength = 12
        self.blur_strength = 10
        self.effect_shape = "rect"  # rect or circle for mosaic & blur
        self.color_hotkeys = {"1": "#EF4444", "2": "#FFFF00", "3": "#2563EB", "4": "#22C55E", "5": "#111827"}
        self.fill_color_hotkeys = {"1": "#FFFF00", "2": "#EF4444", "3": "#2563EB", "4": "#22C55E", "5": "#FFFFFF"}
        self.fill_shapes = False
        self.shape_fill_color = QColor("#EF4444")
        self.shape_fill_opacity = 100  # 10..100%
        self.last_text_color = QColor("#111827")
        self.last_text_bg_color: Optional[QColor] = None
        self.last_text_border_color: Optional[QColor] = None
        self.last_text_border_width = 0
        self.last_text_font = "맑은 고딕"
        self.last_text_size = 18
        self.last_text_bold = False
        self.last_text_italic = False
        self.last_text_underline = False
        self.last_text_align = "center"
        self.last_text_v_align = "center"
        self.crop_ratio = None
        self.zoom = 1.0

        self.selected_idx: Optional[int] = None
        self.editing_text_idx: Optional[int] = None
        self.inline_editor: Optional[InlineTextEditor] = None
        self.clipboard_item: Optional[EditorItem] = None
        self.active_item: Optional[EditorItem] = None
        self.crop_rect: Optional[QRectF] = None
        self.dragging_mode: Optional[str] = None
        self.drag_start = QPointF()
        self.orig_rect = QRectF()
        self.orig_points: List[QPointF] = []

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(True)
        self._update_widget_size()

    def _update_widget_size(self):
        self.setFixedSize(
            max(100, int(round(self.base_image.width() * self.zoom))),
            max(100, int(round(self.base_image.height() * self.zoom))),
        )
        if self.inline_editor is not None:
            self.inline_editor._apply_style()
            self.inline_editor._position_on_canvas()

    def set_zoom(self, new_zoom: float):
        self.zoom = max(0.1, min(8.0, new_zoom))
        self._update_widget_size()
        self.update()
        self.on_change()

    def release_render_cache(self):
        """Drop cached pixel-effect image (keeps base image and undo history)."""
        self._effect_cache = None
        self._effect_cache_sig = None

    def push_undo(self):
        snap_items = [it.clone() for it in self.items]
        # QImage is implicitly shared and base_image is always replaced as a new object (never mutated in place),
        # so keep a reference instead of a full deep copy per undo step (large RAM saving on 4K screenshots).
        self.undo_stack.append((self.base_image, snap_items))
        self.redo_stack.clear()

    def undo(self):
        self.close_inline_editor(commit=False)
        if not self.undo_stack:
            return
        self.redo_stack.append((self.base_image, [it.clone() for it in self.items]))
        img, items = self.undo_stack.pop()
        self.base_image = img
        self.items = items
        self.selected_idx = None
        self._update_widget_size()
        self.update()
        self.on_change()

    def redo(self):
        self.close_inline_editor(commit=False)
        if not self.redo_stack:
            return
        self.undo_stack.append((self.base_image, [it.clone() for it in self.items]))
        img, items = self.redo_stack.pop()
        self.base_image = img
        self.items = items
        self.selected_idx = None
        self._update_widget_size()
        self.update()
        self.on_change()

    def to_img_pos(self, pos: QPointF) -> QPointF:
        return QPointF(pos.x() / self.zoom, pos.y() / self.zoom)

    def _item_bounds(self, it: EditorItem) -> QRectF:
        if it.kind in ("rect", "circle", "text", "mosaic", "blur", "image"):
            return it.rect.normalized()
        if it.points:
            xs = [pt.x() for pt in it.points]
            ys = [pt.y() for pt in it.points]
            pad = max(8, it.width)
            return QRectF(min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + pad * 2, max(ys) - min(ys) + pad * 2)
        return QRectF()

    def _hit_test(self, pt: QPointF) -> Optional[int]:
        for i in range(len(self.items) - 1, -1, -1):
            it = self.items[i]
            if it.kind in ("pen", "highlighter", "arrow"):
                tol = max(10.0, it.width * 0.8 + 6.0)
                for j in range(len(it.points) - 1):
                    if _point_to_segment_dist(pt, it.points[j], it.points[j + 1]) <= tol:
                        return i
            else:
                b = self._item_bounds(it).adjusted(-6, -6, 6, 6)
                if b.contains(pt):
                    return i
        return None

    def open_inline_text(self, img_pos: QPointF, edit_idx: Optional[int] = None):
        self.close_inline_editor(commit=True)
        item = self.items[edit_idx] if (edit_idx is not None and 0 <= edit_idx < len(self.items)) else None
        self.editing_text_idx = edit_idx
        self.selected_idx = None
        self.inline_editor = InlineTextEditor(
            self,
            item.rect.topLeft() if item else img_pos,
            item,
            edit_idx,
            self._commit_inline_text,
            self._cancel_inline_text,
        )
        self.update()

    def _commit_inline_text(
        self,
        edit_idx,
        img_pos,
        txt,
        font_family,
        font_size,
        bold,
        italic,
        underline,
        align,
        v_align,
        color,
        bg_color,
        border_color,
        border_width,
    ):
        self.push_undo()
        if edit_idx is not None and 0 <= edit_idx < len(self.items):
            it = self.items[edit_idx]
            it.text = txt
            it.font_family = font_family
            it.font_size = font_size
            it.bold = bold
            it.italic = italic
            it.underline = underline
            it.align = align
            it.v_align = v_align
            it.color = color
            it.bg_color = bg_color
            it.border_color = border_color
            it.border_width = border_width
            self._auto_size_text_rect(it)
        else:
            it = EditorItem(
                kind="text",
                rect=QRectF(img_pos.x(), img_pos.y(), 120, 40),
                color=color,
                text=txt,
                font_family=font_family,
                font_size=font_size,
                bold=bold,
                italic=italic,
                underline=underline,
                align=align,
                v_align=v_align,
                bg_color=bg_color,
                border_color=border_color,
                border_width=border_width,
            )
            self._auto_size_text_rect(it)
            self.items.append(it)
        self._destroy_inline_editor()
        self.selected_idx = None
        self.update()
        self.on_change()

    def _cancel_inline_text(self):
        self._destroy_inline_editor()
        self.update()

    def _destroy_inline_editor(self):
        if self.inline_editor is not None:
            self.inline_editor.cleanup()
            self.inline_editor = None
        self.editing_text_idx = None

    def close_inline_editor(self, commit: bool = True):
        if self.inline_editor is not None:
            if commit:
                self.inline_editor.commit()
            else:
                self._destroy_inline_editor()

    def edit_text_item(self, idx: int):
        if 0 <= idx < len(self.items) and self.items[idx].kind == "text":
            self.open_inline_text(self.items[idx].rect.topLeft(), edit_idx=idx)

    def _auto_size_text_rect(self, it: EditorItem):
        font = QFont(it.font_family, it.font_size)
        font.setBold(it.bold)
        font.setItalic(it.italic)
        fm = QFontMetrics(font)
        rect = fm.boundingRect(QRect(0, 0, 1200, 1200), Qt.TextWordWrap, it.text or "Text")
        pad_x = max(6, it.border_width + 6)
        pad_y = max(4, it.border_width + 4)
        it.rect.setWidth(max(44, rect.width() + pad_x * 2 + 8))
        it.rect.setHeight(max(28, rect.height() + pad_y * 2 + 6))

    def add_pasted_image(self, qimg: QImage, drop_pos: Optional[QPointF] = None):
        if qimg.isNull():
            return
        self.close_inline_editor(commit=True)
        self.push_undo()
        img = qimg.convertToFormat(QImage.Format_ARGB32)
        max_w = max(80, int(self.base_image.width() * 0.6))
        max_h = max(80, int(self.base_image.height() * 0.6))
        if img.width() > max_w or img.height() > max_h:
            scaled = img.scaled(max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            w, h = scaled.width(), scaled.height()
        else:
            w, h = img.width(), img.height()
        if drop_pos is not None:
            x = max(0, min(int(drop_pos.x() - w / 2), max(0, self.base_image.width() - w)))
            y = max(0, min(int(drop_pos.y() - h / 2), max(0, self.base_image.height() - h)))
        else:
            x = max(0, (self.base_image.width() - w) // 2)
            y = max(0, (self.base_image.height() - h) // 2)
        it = EditorItem(kind="image", rect=QRectF(x, y, w, h), image=img)
        self.items.append(it)
        self.selected_idx = len(self.items) - 1
        self.tool = "select"
        self.update()
        self.on_change()

    def dragEnterEvent(self, event):
        md = event.mimeData()
        if md.hasUrls() or md.hasImage():
            event.acceptProposedAction()

    def dropEvent(self, event):
        md = event.mimeData()
        img_pos = self.to_img_pos(event.pos())
        if md.hasUrls():
            for url in md.urls():
                local = url.toLocalFile()
                if local and os.path.isfile(local):
                    qimg = QImage(local)
                    if not qimg.isNull():
                        self.add_pasted_image(qimg, drop_pos=img_pos)
                        img_pos = QPointF(img_pos.x() + 24, img_pos.y() + 24)
            event.acceptProposedAction()
        elif md.hasImage():
            qimg = QImage(md.imageData())
            if not qimg.isNull():
                self.add_pasted_image(qimg, drop_pos=img_pos)
                event.acceptProposedAction()

    def delete_selected(self):
        if self.selected_idx is not None and 0 <= self.selected_idx < len(self.items):
            self.push_undo()
            self.items.pop(self.selected_idx)
            self.selected_idx = None
            self.update()
            self.on_change()

    def copy_selected(self):
        if self.selected_idx is not None and 0 <= self.selected_idx < len(self.items):
            self.clipboard_item = self.items[self.selected_idx].clone()

    def paste_selected_item(self):
        if self.clipboard_item is not None:
            self.push_undo()
            it = self.clipboard_item.clone()
            it.rect.translate(20, 20)
            it.points = [QPointF(p.x() + 20, p.y() + 20) for p in it.points]
            self.items.append(it)
            self.selected_idx = len(self.items) - 1
            self.update()
            self.on_change()

    def apply_crop(self) -> bool:
        if not self.crop_rect:
            return False
        self.close_inline_editor(commit=True)
        r = self.crop_rect.normalized().toRect().intersected(self.base_image.rect())
        if r.width() < 10 or r.height() < 10:
            self.crop_rect = None
            self.update()
            return False
        self.push_undo()
        flattened = render_composite(self.base_image, self.items)
        self.base_image = flattened.copy(r)
        self.items.clear()
        self.selected_idx = None
        self.crop_rect = None
        self._update_widget_size()
        self.update()
        self.on_change()
        return True

    def cancel_crop(self):
        self.crop_rect = None
        self.update()

    def wheelEvent(self, event):
        mods = event.modifiers()
        if mods & Qt.AltModifier:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta == 0:
                delta = event.pixelDelta().y() or event.pixelDelta().x()
            if delta != 0 and self.on_width_wheel is not None:
                step = 2 if (mods & Qt.ShiftModifier) else 1
                self.on_width_wheel(step if delta > 0 else -step)
                event.accept()
                return
        if mods & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta != 0:
                self.on_zoom_wheel(1.15 if delta > 0 else 1.0 / 1.15)
                event.accept()
                return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        # Commit open inline text if clicking anywhere outside it on canvas
        if self.inline_editor is not None:
            self.close_inline_editor(commit=True)

        pt = self.to_img_pos(event.pos())

        if event.button() == Qt.RightButton:
            hit = self._hit_test(pt)
            if hit is not None:
                self.selected_idx = hit
                self.tool = "select"
                self.update()
                self.on_change()
            return

        if event.button() != Qt.LeftButton:
            return
        self.drag_start = pt

        if self.tool == "select":
            if self.selected_idx is not None and 0 <= self.selected_idx < len(self.items):
                b = self._item_bounds(self.items[self.selected_idx])
                handle = QRectF(b.right() - 12, b.bottom() - 12, 24, 24)
                if handle.contains(pt) and self.items[self.selected_idx].kind in ("rect", "circle", "mosaic", "blur", "image", "text"):
                    self.push_undo()
                    self.dragging_mode = "resize"
                    self.orig_rect = QRectF(self.items[self.selected_idx].rect)
                    return

            hit = self._hit_test(pt)
            self.selected_idx = hit
            if hit is not None:
                self.push_undo()
                self.dragging_mode = "move"
                self.orig_rect = QRectF(self.items[hit].rect)
                self.orig_points = [QPointF(p) for p in self.items[hit].points]
            self.update()
            self.on_change()
            return

        if self.tool == "crop":
            self.dragging_mode = "crop"
            self.crop_rect = QRectF(pt, pt)
            self.update()
            return

        if self.tool == "eraser":
            self.dragging_mode = "erase"
            self._erased_in_stroke = False
            self._erase_at(pt)
            return

        if self.tool == "text":
            hit = self._hit_test(pt)
            if hit is not None and self.items[hit].kind == "text":
                self.open_inline_text(self.items[hit].rect.topLeft(), edit_idx=hit)
            else:
                self.open_inline_text(pt, edit_idx=None)
            return

        # Drawing tools: clear selection box so no dashed outline distracts
        self.selected_idx = None
        self.dragging_mode = "draw"
        if self.tool == "pen":
            self.active_item = EditorItem(kind="pen", points=[pt], color=QColor(self.color), width=self.pen_width)
        elif self.tool == "highlighter":
            self.active_item = EditorItem(
                kind="highlighter",
                points=[pt],
                color=QColor(self.highlighter_color),
                width=self.highlighter_width,
                opacity=self.highlighter_opacity,
            )
        elif self.tool in ("rect", "circle"):
            if self.fill_shapes:
                fc = QColor(self.shape_fill_color)
                fc.setAlpha(int(255 * (self.shape_fill_opacity / 100.0)))
                fill = fc
            else:
                fill = None
            self.active_item = EditorItem(kind=self.tool, rect=QRectF(pt, pt), color=QColor(self.color), fill_color=fill, width=self.pen_width)
        elif self.tool == "arrow":
            self.active_item = EditorItem(kind="arrow", points=[pt, pt], color=QColor(self.color), width=self.pen_width)
        elif self.tool == "mosaic":
            self.active_item = EditorItem(kind="mosaic", rect=QRectF(pt, pt), strength=self.mosaic_strength, shape=self.effect_shape)
        elif self.tool == "blur":
            self.active_item = EditorItem(kind="blur", rect=QRectF(pt, pt), strength=self.blur_strength, shape=self.effect_shape)
        self.update()

    def mouseMoveEvent(self, event):
        pt = self.to_img_pos(event.pos())
        if self.dragging_mode == "move" and self.selected_idx is not None:
            dx = pt.x() - self.drag_start.x()
            dy = pt.y() - self.drag_start.y()
            it = self.items[self.selected_idx]
            it.rect = self.orig_rect.translated(dx, dy)
            it.points = [QPointF(p.x() + dx, p.y() + dy) for p in self.orig_points]
            self.update()
        elif self.dragging_mode == "resize" and self.selected_idx is not None:
            it = self.items[self.selected_idx]
            r = QRectF(self.orig_rect)
            r.setBottomRight(pt)
            if r.width() >= 12 and r.height() >= 12:
                it.rect = r
            self.update()
        elif self.dragging_mode == "crop" and self.crop_rect is not None:
            shift = bool(event.modifiers() & Qt.ShiftModifier)
            if shift:
                dx = pt.x() - self.drag_start.x()
                dy = pt.y() - self.drag_start.y()
                side = max(abs(dx), abs(dy))
                ex = self.drag_start.x() + (side if dx >= 0 else -side)
                ey = self.drag_start.y() + (side if dy >= 0 else -side)
                self.crop_rect = QRectF(self.drag_start, QPointF(ex, ey))
            elif self.crop_ratio:
                rw, rh = self.crop_ratio
                dx = pt.x() - self.drag_start.x()
                dy = abs(dx) * (rh / rw) * (1 if pt.y() >= self.drag_start.y() else -1)
                self.crop_rect = QRectF(self.drag_start, QPointF(pt.x(), self.drag_start.y() + dy))
            else:
                self.crop_rect = QRectF(self.drag_start, pt)
            self.update()
        elif self.dragging_mode == "erase":
            self._erase_at(pt)
        elif self.dragging_mode == "draw" and self.active_item is not None:
            shift = bool(event.modifiers() & Qt.ShiftModifier)
            if self.active_item.kind in ("pen", "highlighter"):
                if shift:
                    snapped = self._snap_line_point(self.drag_start, pt)
                    self.active_item.points = [self.drag_start, snapped]
                else:
                    self.active_item.points.append(pt)
            elif self.active_item.kind == "arrow":
                end_pt = self._snap_line_point(self.drag_start, pt) if shift else pt
                self.active_item.points[1] = end_pt
            elif self.active_item.kind in ("rect", "circle", "mosaic", "blur") and shift:
                dx = pt.x() - self.drag_start.x()
                dy = pt.y() - self.drag_start.y()
                side = max(abs(dx), abs(dy))
                ex = self.drag_start.x() + (side if dx >= 0 else -side)
                ey = self.drag_start.y() + (side if dy >= 0 else -side)
                self.active_item.rect = QRectF(self.drag_start, QPointF(ex, ey))
            else:
                self.active_item.rect = QRectF(self.drag_start, pt)
            self.update()

    def _snap_line_point(self, start: QPointF, end: QPointF) -> QPointF:
        """Snap to straight 0/45/90/135/180 degree lines when holding Shift."""
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            return end
        angle = math.atan2(dy, dx)
        snapped_angle = round(angle / (math.pi / 4.0)) * (math.pi / 4.0)
        return QPointF(start.x() + dist * math.cos(snapped_angle), start.y() + dist * math.sin(snapped_angle))

    def _erase_at(self, pt: QPointF):
        hit = self._hit_test(pt)
        if hit is not None:
            if not getattr(self, "_erased_in_stroke", False):
                self.push_undo()
                self._erased_in_stroke = True
            self.items.pop(hit)
            self.selected_idx = None
            self.update()
            self.on_change()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if self.dragging_mode == "crop" and self.crop_rect is not None:
            r = self.crop_rect.normalized().toRect().intersected(self.base_image.rect())
            self.dragging_mode = None
            if r.width() >= 10 and r.height() >= 10:
                if self.on_crop_finished is not None:
                    self.on_crop_finished()
                else:
                    self.apply_crop()
            else:
                self.crop_rect = None
                self.update()
            return

        if self.dragging_mode == "draw" and self.active_item is not None:
            valid = True
            if self.active_item.kind in ("rect", "circle", "mosaic", "blur"):
                r = self.active_item.rect.normalized()
                valid = r.width() >= 4 and r.height() >= 4
                self.active_item.rect = r
            elif self.active_item.kind == "arrow":
                valid = (self.active_item.points[1] - self.active_item.points[0]).manhattanLength() >= 6
            if valid:
                self.push_undo()
                self.items.append(self.active_item)
                # Keep selected_idx = None so NO dashed border appears around newly drawn strokes/shapes!
                self.selected_idx = None
            self.active_item = None
        self.dragging_mode = None
        self.update()
        self.on_change()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            pt = self.to_img_pos(event.pos())
            hit = self._hit_test(pt)
            if hit is not None:
                if self.items[hit].kind == "text":
                    self.open_inline_text(self.items[hit].rect.topLeft(), edit_idx=hit)
                else:
                    self.selected_idx = hit
                    self.tool = "select"
                    self.update()
                    self.on_change()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.scale(self.zoom, self.zoom)

        tile = 16
        w, h = self.base_image.width(), self.base_image.height()
        if self._checker_brush is None:
            # Build one 32x32 checkerboard tile and fill once (replaces tens of thousands of fillRect calls per repaint on 4K images).
            tile_pm = QPixmap(tile * 2, tile * 2)
            tile_pm.fill(QColor("#FFFFFF"))
            tp = QPainter(tile_pm)
            gray_c = QColor("#E2E8F0")
            tp.fillRect(tile, 0, tile, tile, gray_c)
            tp.fillRect(0, tile, tile, tile, gray_c)
            tp.end()
            self._checker_brush = QBrush(tile_pm)
        p.fillRect(0, 0, w, h, self._checker_brush)

        all_items = list(self.items)
        if self.active_item is not None:
            all_items.append(self.active_item)

        # Pixel-level effects (mosaic/blur) are cached while their items and base image are unchanged; vector-only changes reuse the cache.
        effect_items = []
        for idx, it in enumerate(all_items):
            if self.editing_text_idx is not None and idx == self.editing_text_idx:
                continue
            if it.kind in ("mosaic", "blur"):
                effect_items.append(it)
        if not effect_items:
            p.drawImage(0, 0, self.base_image)
        else:
            sig = (
                self.base_image.cacheKey(),
                tuple(
                    (
                        it.kind,
                        round(it.rect.x(), 2),
                        round(it.rect.y(), 2),
                        round(it.rect.width(), 2),
                        round(it.rect.height(), 2),
                        it.strength,
                        it.shape,
                    )
                    for it in effect_items
                ),
            )
            if self._effect_cache is not None and self._effect_cache_sig == sig:
                bg = self._effect_cache
            else:
                bg = self.base_image.copy()
                for it in effect_items:
                    if it.kind == "mosaic":
                        bg = apply_mosaic(bg, it.rect.normalized().toRect(), it.strength, shape=it.shape)
                    else:
                        bg = apply_blur(bg, it.rect.normalized().toRect(), it.strength, shape=it.shape)
                self._effect_cache = bg
                self._effect_cache_sig = sig
            p.drawImage(0, 0, bg)

        for idx, it in enumerate(all_items):
            if self.editing_text_idx is not None and idx == self.editing_text_idx:
                continue
            if it.kind not in ("mosaic", "blur"):
                _draw_vector_item(p, it)

        # Live outline guide while dragging mosaic or blur so rect/circle boundary is crystal clear
        if self.active_item is not None and self.active_item.kind in ("mosaic", "blur"):
            ar = self.active_item.rect.normalized()
            p.setPen(QPen(QColor("#0284C7"), max(1.0, 1.8 / self.zoom), Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            if self.active_item.shape == "circle":
                p.drawEllipse(ar)
            else:
                p.drawRect(ar)

        # Selection highlight ONLY when explicitly selected (select mode / right-click / layer list)
        if self.selected_idx is not None and 0 <= self.selected_idx < len(self.items):
            b = self._item_bounds(self.items[self.selected_idx])
            p.setPen(QPen(QColor("#0284C7"), max(1.0, 2.0 / self.zoom), Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(b)
            if self.items[self.selected_idx].kind in ("rect", "circle", "mosaic", "blur", "image", "text"):
                hs = max(6.0, 10.0 / self.zoom)
                p.fillRect(QRectF(b.right() - hs / 2, b.bottom() - hs / 2, hs, hs), QColor("#0284C7"))

        if self.tool == "crop" and self.crop_rect is not None:
            cr = self.crop_rect.normalized()
            p.setPen(QPen(QColor("#F59E0B"), max(1.2, 2.0 / self.zoom), Qt.DashLine))
            p.setBrush(QColor(245, 158, 11, 35))
            p.drawRect(cr)
            # Live pixel dimension pill while dragging instant crop
            cw, ch = int(round(cr.width())), int(round(cr.height()))
            if cw >= 4 and ch >= 4:
                f = QFont("맑은 고딕", max(8, int(round(10 / self.zoom))), QFont.Bold)
                p.setFont(f)
                badge_txt = f"{cw} × {ch}"
                fm = QFontMetrics(f)
                bw = fm.horizontalAdvance(badge_txt) + max(8, int(12 / self.zoom))
                bh = fm.height() + max(4, int(6 / self.zoom))
                bx = cr.left()
                by = cr.top() - bh - max(2, int(4 / self.zoom))
                if by < 0:
                    by = cr.top() + max(2, int(4 / self.zoom))
                p.fillRect(QRectF(bx, by, bw, bh), QColor(15, 23, 42, 215))
                p.setPen(QColor("#FDE68A"))
                p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter, badge_txt)


class ZoomScrollArea(QScrollArea):
    def __init__(self, on_zoom_wheel, parent=None, on_width_wheel=None):
        super().__init__(parent)
        self.on_zoom_wheel = on_zoom_wheel
        self.on_width_wheel = on_width_wheel

    def wheelEvent(self, event):
        mods = event.modifiers()
        if mods & Qt.AltModifier:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta == 0:
                delta = event.pixelDelta().y() or event.pixelDelta().x()
            if delta != 0 and self.on_width_wheel is not None:
                step = 2 if (mods & Qt.ShiftModifier) else 1
                self.on_width_wheel(step if delta > 0 else -step)
                event.accept()
                return
        if mods & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta != 0:
                self.on_zoom_wheel(1.15 if delta > 0 else 1.0 / 1.15)
                event.accept()
                return
        super().wheelEvent(event)


class EditorWindow(QMainWindow):
    def __init__(self, image: QImage, capture_id: Optional[str], file_path: Optional[str], storage, on_saved_callback=None):
        super().__init__()
        self.storage = storage
        self.capture_id = capture_id
        self.file_path = file_path
        self.on_saved_callback = on_saved_callback
        self._did_initial_fit = False

        self.setWindowTitle("Capture Studio Lite - 이미지 편집기 (Ctrl+휠 확대/축소 · 탐색기 사진 드래그 지원)")
        self.resize(1340, 860)
        self.setAcceptDrops(True)
        self.setStyleSheet(
            """
            QMainWindow { background-color: #0F172A; color: #F8FAFC; }
            QLabel, QCheckBox { color: #F8FAFC; font-family: '맑은 고딕'; }
            QSpinBox, QComboBox {
                background-color: #1E293B; color: #F8FAFC;
                border: 1px solid #475569; border-radius: 4px; padding: 3px 6px;
            }
            QListWidget {
                background-color: #1E293B; color: #F8FAFC;
                border: 1px solid #334155; border-radius: 5px;
            }
            QPushButton {
                background-color: #1E293B; color: #F8FAFC;
                border: 1px solid #334155; border-radius: 5px;
                padding: 6px 10px; font-family: '맑은 고딕'; font-size: 12px;
            }
            QPushButton:hover { background-color: #334155; }
            QPushButton:checked { background-color: #0284C7; border-color: #38BDF8; font-weight: bold; }
            """
        )

        self.canvas = EditorCanvas(image, self._on_canvas_changed, self._zoom_by_factor)
        self._build_ui()
        self._refresh_layer_list()
        self._update_status()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._did_initial_fit:
            self._did_initial_fit = True
            QTimer.singleShot(20, self.fit_to_window)

    def fit_to_window(self):
        vp = self.scroll.viewport().size()
        iw = max(1, self.canvas.base_image.width())
        ih = max(1, self.canvas.base_image.height())
        if vp.width() > 20 and vp.height() > 20:
            z = min((vp.width() - 12) / float(iw), (vp.height() - 12) / float(ih))
            self.canvas.set_zoom(max(0.1, min(4.0, z)))

    def _zoom_by_factor(self, factor: float):
        self.canvas.set_zoom(self.canvas.zoom * factor)

    def _build_ui(self):
        top = QWidget()
        top_lay = QHBoxLayout(top)
        top_lay.setContentsMargins(8, 6, 8, 6)
        top_lay.setSpacing(6)

        for label, cb in [
            ("저장 (Ctrl+S)", self.save_file),
            ("다른 이름으로 저장", self.save_as),
            ("클립보드 복사", self.copy_to_clipboard),
            ("실행 취소 (Ctrl+Z)", self.canvas.undo),
            ("다시 실행 (Ctrl+Y)", self.canvas.redo),
            ("사진 붙여넣기 (Ctrl+V)", self.paste_image_menu),
            ("화면 꽉차게", self.fit_to_window),
            ("100%", lambda: self.canvas.set_zoom(1.0)),
        ]:
            btn = QPushButton(label)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(cb)
            top_lay.addWidget(btn)
        top_lay.addStretch()

        left = QWidget()
        left.setFixedWidth(152)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(6, 6, 6, 6)
        left_lay.setSpacing(5)

        self.tool_buttons = {}
        tools = [
            ("select", "선택 / 이동"),
            ("pen", "펜"),
            ("highlighter", "형광펜"),
            ("rect", "사각형"),
            ("circle", "원형"),
            ("arrow", "화살표"),
            ("text", "텍스트"),
            ("mosaic", "모자이크"),
            ("blur", "블러"),
            ("crop", "자르기"),
        ]
        hk_map = self.storage.settings.get("tool_hotkeys", {})
        for tid, tname in tools:
            hk = hk_map.get(tid, "")
            btn = QPushButton(f"{tname} ({hk})" if hk else tname)
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _, k=tid: self.select_tool(k))
            left_lay.addWidget(btn)
            self.tool_buttons[tid] = btn
        self.tool_buttons["pen"].setChecked(True)
        left_lay.addStretch()

        self.scroll = ZoomScrollArea(self._zoom_by_factor)
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setStyleSheet("background-color: #1E293B; border: 1px solid #334155;")
        self.scroll.setWidget(self.canvas)

        right = QWidget()
        right.setFixedWidth(295)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(8, 8, 8, 8)
        right_lay.setSpacing(6)

        prop_lbl = QLabel("도구 속성")
        prop_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #38BDF8;")
        right_lay.addWidget(prop_lbl)

        c_row = QHBoxLayout()
        color_btn = QPushButton("선/도형 색상")
        color_btn.clicked.connect(self._pick_color)
        c_row.addWidget(color_btn)
        hl_btn = QPushButton("형광펜 색상")
        hl_btn.clicked.connect(self._pick_hl_color)
        c_row.addWidget(hl_btn)
        right_lay.addLayout(c_row)

        w_row = QHBoxLayout()
        w_row.addWidget(QLabel("선 굵기:"))
        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 20)
        self.width_spin.setValue(3)
        self.width_spin.valueChanged.connect(lambda v: setattr(self.canvas, "pen_width", v))
        w_row.addWidget(self.width_spin)
        right_lay.addLayout(w_row)

        hw_row = QHBoxLayout()
        hw_row.addWidget(QLabel("형광펜 굵기:"))
        self.hl_width_spin = QSpinBox()
        self.hl_width_spin.setRange(5, 50)
        self.hl_width_spin.setValue(20)
        self.hl_width_spin.valueChanged.connect(lambda v: setattr(self.canvas, "highlighter_width", v))
        hw_row.addWidget(self.hl_width_spin)
        right_lay.addLayout(hw_row)

        ho_row = QHBoxLayout()
        ho_row.addWidget(QLabel("형광펜 투명도(%):"))
        self.hl_op_spin = QSpinBox()
        self.hl_op_spin.setRange(15, 80)
        self.hl_op_spin.setValue(35)
        self.hl_op_spin.valueChanged.connect(lambda v: setattr(self.canvas, "highlighter_opacity", v))
        ho_row.addWidget(self.hl_op_spin)
        right_lay.addLayout(ho_row)

        mb_row = QHBoxLayout()
        mb_row.addWidget(QLabel("모자이크/블러 강도:"))
        self.strength_spin = QSpinBox()
        self.strength_spin.setRange(4, 32)
        self.strength_spin.setValue(12)
        self.strength_spin.valueChanged.connect(self._on_strength_changed)
        mb_row.addWidget(self.strength_spin)
        right_lay.addLayout(mb_row)

        self.fill_chk = QCheckBox("도형 내부 채우기 (사각형/원형)")
        self.fill_chk.toggled.connect(self._on_fill_changed)
        right_lay.addWidget(self.fill_chk)

        fill_row = QHBoxLayout()
        fill_color_btn = QPushButton("채우기 색상")
        fill_color_btn.clicked.connect(self._pick_fill_color)
        fill_row.addWidget(fill_color_btn)
        fill_row.addWidget(QLabel("불투명도:"))
        self.fill_op_spin = QSpinBox()
        self.fill_op_spin.setRange(10, 100)
        self.fill_op_spin.setValue(100)
        self.fill_op_spin.setSuffix("%")
        self.fill_op_spin.valueChanged.connect(self._on_fill_opacity_changed)
        fill_row.addWidget(self.fill_op_spin)
        right_lay.addLayout(fill_row)

        crop_row = QHBoxLayout()
        self.ratio_cb = QComboBox()
        self.ratio_cb.addItem("자르기 비율: 자유", None)
        self.ratio_cb.addItem("1 : 1", (1, 1))
        self.ratio_cb.addItem("4 : 3", (4, 3))
        self.ratio_cb.addItem("16 : 9", (16, 9))
        self.ratio_cb.currentIndexChanged.connect(lambda i: setattr(self.canvas, "crop_ratio", self.ratio_cb.itemData(i)))
        crop_row.addWidget(self.ratio_cb)
        apply_crop_btn = QPushButton("자르기 적용")
        apply_crop_btn.clicked.connect(self.canvas.apply_crop)
        crop_row.addWidget(apply_crop_btn)
        right_lay.addLayout(crop_row)

        layer_lbl = QLabel("편집 객체 목록 (클릭 선택 / 개별 삭제)")
        layer_lbl.setStyleSheet("font-weight: bold; font-size: 12px; color: #38BDF8; margin-top: 4px;")
        right_lay.addWidget(layer_lbl)

        self.layer_list = QListWidget()
        self.layer_list.setMaximumHeight(135)
        self.layer_list.currentRowChanged.connect(self._on_layer_clicked)
        self.layer_list.itemDoubleClicked.connect(lambda _: self._reedit_selected_text())
        right_lay.addWidget(self.layer_list)

        layer_btns = QHBoxLayout()
        edit_txt_btn = QPushButton("텍스트 수정")
        edit_txt_btn.clicked.connect(self._reedit_selected_text)
        del_obj_btn = QPushButton("이 객체만 삭제")
        del_obj_btn.setStyleSheet("background-color: #991B1B; border-color: #EF4444;")
        del_obj_btn.clicked.connect(self.canvas.delete_selected)
        layer_btns.addWidget(edit_txt_btn)
        layer_btns.addWidget(del_obj_btn)
        right_lay.addLayout(layer_btns)

        central = QWidget()
        root_v = QVBoxLayout(central)
        root_v.setContentsMargins(0, 0, 0, 0)
        root_v.setSpacing(0)
        root_v.addWidget(top)

        body_h = QHBoxLayout()
        body_h.addWidget(left)
        body_h.addWidget(self.scroll, 1)
        body_h.addWidget(right)
        root_v.addLayout(body_h, 1)

        self.status_lbl = QLabel()
        self.status_lbl.setStyleSheet("padding: 4px 10px; background: #0B1120; color: #94A3B8; font-size: 11px;")
        root_v.addWidget(self.status_lbl)

        self.setCentralWidget(central)

    def select_tool(self, tid: str):
        self.canvas.close_inline_editor(commit=True)
        self.canvas.tool = tid
        if tid != "select":
            self.canvas.selected_idx = None
        for k, b in self.tool_buttons.items():
            b.setChecked(k == tid)
        self.canvas.update()
        self._update_status()

    def _pick_color(self):
        c = QColorDialog.getColor(self.canvas.color, self, "색상 선택")
        if c.isValid():
            self.canvas.color = c

    def _pick_hl_color(self):
        c = QColorDialog.getColor(self.canvas.highlighter_color, self, "형광펜 색상 선택")
        if c.isValid():
            self.canvas.highlighter_color = c

    def _pick_fill_color(self):
        c = QColorDialog.getColor(self.canvas.shape_fill_color, self, "도형 채우기 색상 선택")
        if c.isValid():
            self.canvas.shape_fill_color = c
            self._apply_fill_to_selected()

    def _on_fill_changed(self, checked: bool):
        self.canvas.fill_shapes = checked
        self._apply_fill_to_selected()

    def _on_fill_opacity_changed(self, val: int):
        self.canvas.shape_fill_opacity = val
        self._apply_fill_to_selected()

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

    def _on_strength_changed(self, v: int):
        self.canvas.mosaic_strength = v
        self.canvas.blur_strength = v

    def _reedit_selected_text(self):
        if self.canvas.selected_idx is not None:
            self.canvas.edit_text_item(self.canvas.selected_idx)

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
            self._update_status()

    def _on_canvas_changed(self):
        self._refresh_layer_list()
        self._update_status()
        for k, b in self.tool_buttons.items():
            b.setChecked(k == self.canvas.tool)

    def _update_status(self):
        img = self.canvas.base_image
        self.status_lbl.setText(
            f"원본 해상도: {img.width()} × {img.height()} px  |  확대: {int(round(self.canvas.zoom * 100))}% (Ctrl+휠 조절)  |  "
            f"객체 수: {len(self.canvas.items)}  |  실행취소: {len(self.canvas.undo_stack)}"
        )

    def paste_image_menu(self):
        cb_img = QGuiApplication.clipboard().image()
        if not cb_img.isNull():
            self.canvas.add_pasted_image(cb_img)
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("다른 캡처 사진 붙여넣기")
        dlg.resize(460, 360)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("최근 캡처 목록에서 선택하거나 파일 열기를 클릭하세요:"))

        lst = QListWidget()
        captures = self.storage.list_captures()[:30]
        for c in captures:
            it = QListWidgetItem(f"{c['created_at']}  ({c['width']}×{c['height']})  {os.path.basename(c['file_path'])}")
            it.setData(Qt.UserRole, c["file_path"])
            lst.addItem(it)
        lay.addWidget(lst)

        btns = QHBoxLayout()
        from_file = QPushButton("파일에서 선택...")
        from_file.clicked.connect(lambda: self._paste_from_file(dlg))
        ok = QPushButton("선택 사진 붙여넣기")
        ok.clicked.connect(lambda: self._paste_from_list(lst, dlg))
        cancel = QPushButton("취소")
        cancel.clicked.connect(dlg.reject)
        btns.addWidget(from_file)
        btns.addStretch()
        btns.addWidget(ok)
        btns.addWidget(cancel)
        lay.addLayout(btns)
        dlg.exec_()

    def _paste_from_list(self, lst: QListWidget, dlg: QDialog):
        cur = lst.currentItem()
        if cur:
            path = cur.data(Qt.UserRole)
            img = QImage(path)
            if not img.isNull():
                self.canvas.add_pasted_image(img)
                dlg.accept()

    def _paste_from_file(self, dlg: QDialog):
        path, _ = QFileDialog.getOpenFileName(self, "이미지 선택", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            img = QImage(path)
            if not img.isNull():
                self.canvas.add_pasted_image(img)
                dlg.accept()

    def _save_image_high_quality(self, img: QImage, path: str) -> bool:
        ext = os.path.splitext(path)[1].lower()
        if ext in (".jpg", ".jpeg", ".webp"):
            return img.save(path, None, 98)
        return img.save(path, None, 100)

    def save_file(self):
        self.canvas.close_inline_editor(commit=True)
        if not self.file_path:
            self.save_as()
            return
        final_img = render_composite(self.canvas.base_image, self.canvas.items)
        self._save_image_high_quality(final_img, self.file_path)
        self.copy_to_clipboard()
        if self.on_saved_callback:
            self.on_saved_callback()
        QMessageBox.information(self, "저장 완료", f"최고 해상도로 저장되었습니다:\n{self.file_path}")

    def save_as(self):
        self.canvas.close_inline_editor(commit=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "다른 이름으로 저장",
            self.file_path or "",
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;BMP (*.bmp);;WEBP (*.webp)",
        )
        if not path:
            return
        final_img = render_composite(self.canvas.base_image, self.canvas.items)
        self._save_image_high_quality(final_img, path)
        self.file_path = path
        if self.on_saved_callback:
            self.on_saved_callback()
        QMessageBox.information(self, "저장 완료", f"최고 해상도로 저장되었습니다:\n{path}")

    def copy_to_clipboard(self):
        self.canvas.close_inline_editor(commit=True)
        final_img = render_composite(self.canvas.base_image, self.canvas.items)
        QGuiApplication.clipboard().setImage(final_img)

    def keyPressEvent(self, event):
        if self.canvas.inline_editor is not None:
            return
        key = event.key()
        if key == Qt.Key_Escape:
            self.canvas.cancel_crop()
            return

        # Build normalized QKeySequence from pressed key + modifiers
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            return
        pressed_seq = QKeySequence(int(event.modifiers()) | key).toString(QKeySequence.PortableText).upper()

        def matches(configured: str) -> bool:
            if not configured:
                return False
            return QKeySequence(configured).toString(QKeySequence.PortableText).upper() == pressed_seq

        ah = self.storage.settings.get("action_hotkeys", {})
        if matches(ah.get("undo", "Ctrl+Z")):
            self.canvas.undo()
            return
        if matches(ah.get("redo", "Ctrl+Y")):
            self.canvas.redo()
            return
        if matches(ah.get("save", "Ctrl+S")):
            self.save_file()
            return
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
            self.canvas.delete_selected()
            return
        if matches(ah.get("fit", "F")):
            self.fit_to_window()
            return

        for tid, hk in self.storage.settings.get("tool_hotkeys", {}).items():
            if matches(hk) and tid in self.tool_buttons:
                self.select_tool(tid)
                return
