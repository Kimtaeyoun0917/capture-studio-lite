import ctypes
from ctypes import wintypes
from typing import Callable, List, Optional, Tuple
from PyQt5.QtCore import Qt, QPoint, QPointF, QRect, QRectF
from PyQt5.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QWidget,
)

# Win32 GDI native full-resolution screen capture (1:1 physical pixels, zero downscaling)
try:
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
except AttributeError:  # Windows가 아닌 테스트 환경에서는 Qt 화면 캡처로 대체
    user32 = None
    gdi32 = None

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def grab_virtual_desktop_native() -> Tuple[QImage, QPixmap, QRect]:
    """
    Capture the full virtual desktop at 100% native physical resolution via Win32 BitBlt.
    Returns (native_qimage, display_pixmap, logical_virtual_rect).
    """
    screens = QGuiApplication.screens()
    vrect = QRect()
    for s in screens:
        vrect = vrect.united(s.geometry())
    if vrect.isNull():
        vrect = QRect(0, 0, 1920, 1080)

    try:
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)

        hdc_screen = user32.GetDC(0)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, vw, vh)
        old_bmp = gdi32.SelectObject(hdc_mem, hbmp)

        gdi32.BitBlt(hdc_mem, 0, 0, vw, vh, hdc_screen, vx, vy, SRCCOPY | CAPTUREBLT)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = vw
        bmi.bmiHeader.biHeight = -vh  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        buf_size = vw * vh * 4
        buf = (ctypes.c_ubyte * buf_size)()
        gdi32.GetDIBits(hdc_mem, hbmp, 0, vh, buf, ctypes.byref(bmi), DIB_RGB_COLORS)

        gdi32.SelectObject(hdc_mem, old_bmp)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)

        native_img = QImage(bytes(buf), vw, vh, vw * 4, QImage.Format_RGB32).convertToFormat(QImage.Format_ARGB32)
        display_pix = QPixmap.fromImage(native_img)
        return native_img, display_pix, vrect
    except Exception:
        # Fallback to Qt screen grab at highest available devicePixelRatio
        canvas = QImage(vrect.size(), QImage.Format_ARGB32)
        canvas.fill(Qt.black)
        p = QPainter(canvas)
        for s in screens:
            geo = s.geometry()
            shot = s.grabWindow(0)
            p.drawPixmap(geo.x() - vrect.x(), geo.y() - vrect.y(), geo.width(), geo.height(), shot)
        p.end()
        return canvas, QPixmap.fromImage(canvas), vrect


class FixedCaptureOverlay(QWidget):
    """
    사각형 드래그 캡처 + 지정 크기 프리셋/직접 입력 겸용 오버레이.
    - 마우스 드래그로 원하는 사각형 크기를 자유롭게 지정
    - 8개 모서리/변 핸들로 미세 크기 조절 및 내부 드래그 이동
    - 최고 해상도(1:1 네이티브 물리 픽셀)로 크롭하여 반환
    """

    HANDLE_SIZE = 10

    def __init__(self, storage, on_captured: Callable[[QImage, str], None], on_cancel: Callable[[], None], instant_mode: bool = True):
        super().__init__(None, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.storage = storage
        self.on_captured = on_captured
        self.on_cancel = on_cancel
        self.instant_mode = instant_mode

        self.native_img, self.bg_pixmap, self.vrect = grab_virtual_desktop_native()
        self.setGeometry(self.vrect)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

        self.scale_x = self.native_img.width() / max(1.0, float(self.vrect.width()))
        self.scale_y = self.native_img.height() / max(1.0, float(self.vrect.height()))

        self.sel: Optional[QRect] = None
        self.mode: Optional[str] = None  # 'draw', 'move', 'tl', 'tr', 'bl', 'br', 't', 'b', 'l', 'r'
        self.drag_start = QPoint()
        self.orig_sel = QRect()

        self._build_toolbar()
        if not self.instant_mode:
            self._apply_spin_size()

    def _build_toolbar(self):
        self.bar = QWidget(self)
        self.bar.setStyleSheet(
            "background-color: rgba(15, 23, 42, 238); border: 1px solid #38BDF8; border-radius: 8px; color: #F8FAFC;"
        )
        lay = QHBoxLayout(self.bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)

        lbl = QLabel("사각형 드래그 캡처:")
        lbl.setStyleSheet("border: none; font-weight: bold;")
        lay.addWidget(lbl)

        self.preset_cb = QComboBox()
        self.preset_cb.setStyleSheet("background: #1E293B; padding: 3px 6px; border: 1px solid #475569; border-radius: 4px;")
        self.preset_cb.addItem("마우스 드래그 지정", None)
        for p in self.storage.list_presets():
            self.preset_cb.addItem(p["name"], (p["width"], p["height"]))
        self.preset_cb.currentIndexChanged.connect(self._on_preset_changed)
        lay.addWidget(self.preset_cb)

        self.w_spin = QSpinBox()
        self.w_spin.setRange(10, max(10, self.native_img.width()))
        self.w_spin.setValue(int(self.storage.settings.get("last_fixed_width", 800)))
        self.w_spin.setStyleSheet("background: #1E293B; padding: 2px 4px; border: 1px solid #475569;")
        self.w_spin.editingFinished.connect(self._apply_spin_size)
        lay.addWidget(self.w_spin)

        x_lbl = QLabel("×")
        x_lbl.setStyleSheet("border: none;")
        lay.addWidget(x_lbl)

        self.h_spin = QSpinBox()
        self.h_spin.setRange(10, max(10, self.native_img.height()))
        self.h_spin.setValue(int(self.storage.settings.get("last_fixed_height", 600)))
        self.h_spin.setStyleSheet("background: #1E293B; padding: 2px 4px; border: 1px solid #475569;")
        self.h_spin.editingFinished.connect(self._apply_spin_size)
        lay.addWidget(self.h_spin)

        self.instant_chk = QCheckBox("드래그 후 즉시 캡처")
        self.instant_chk.setStyleSheet("border: none;")
        self.instant_chk.setChecked(self.instant_mode)
        self.instant_chk.toggled.connect(self._on_instant_toggled)
        lay.addWidget(self.instant_chk)

        ok_btn = QPushButton("캡처 (Enter)")
        ok_btn.setStyleSheet("background: #0284C7; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        ok_btn.clicked.connect(self._confirm)
        lay.addWidget(ok_btn)

        cancel_btn = QPushButton("취소 (ESC)")
        cancel_btn.setStyleSheet("background: #475569; padding: 4px 8px; border-radius: 4px;")
        cancel_btn.clicked.connect(self._cancel)
        lay.addWidget(cancel_btn)

        self.bar.adjustSize()
        primary = QGuiApplication.primaryScreen().geometry()
        bx = (primary.x() - self.vrect.x()) + (primary.width() - self.bar.width()) // 2
        by = (primary.y() - self.vrect.y()) + 16
        self.bar.move(bx, by)

    def _on_instant_toggled(self, checked: bool):
        self.storage.settings["instant_drag_capture"] = checked
        self.storage.save_settings()

    def _on_preset_changed(self, idx: int):
        data = self.preset_cb.itemData(idx)
        if data:
            pw, ph = data
            self.w_spin.setValue(pw)
            self.h_spin.setValue(ph)
            self._apply_spin_size()

    def _apply_spin_size(self):
        lw = max(10, int(round(self.w_spin.value() / self.scale_x)))
        lh = max(10, int(round(self.h_spin.value() / self.scale_y)))
        if self.sel is None:
            primary = QGuiApplication.primaryScreen().geometry()
            cx = (primary.x() - self.vrect.x()) + (primary.width() - lw) // 2
            cy = (primary.y() - self.vrect.y()) + (primary.height() - lh) // 2
            self.sel = QRect(cx, cy, lw, lh)
        else:
            self.sel.setWidth(lw)
            self.sel.setHeight(lh)
        self._clamp_sel()
        self.update()

    def _sync_spins_from_sel(self):
        if self.sel is None:
            return
        nr = self._native_sel_rect()
        self.w_spin.blockSignals(True)
        self.h_spin.blockSignals(True)
        self.w_spin.setValue(nr.width())
        self.h_spin.setValue(nr.height())
        self.w_spin.blockSignals(False)
        self.h_spin.blockSignals(False)

    def _clamp_sel(self):
        if self.sel is None:
            return
        r = self.sel.normalized()
        w = min(r.width(), self.width())
        h = min(r.height(), self.height())
        x = max(0, min(r.x(), self.width() - w))
        y = max(0, min(r.y(), self.height() - h))
        self.sel = QRect(x, y, w, h)

    def _native_sel_rect(self) -> QRect:
        if self.sel is None:
            return QRect()
        r = self.sel.normalized()
        nx = max(0, int(round(r.x() * self.scale_x)))
        ny = max(0, int(round(r.y() * self.scale_y)))
        nw = max(1, int(round(r.width() * self.scale_x)))
        nh = max(1, int(round(r.height() * self.scale_y)))
        return QRect(nx, ny, nw, nh).intersected(self.native_img.rect())

    def _hit_handle(self, pos: QPoint) -> Optional[str]:
        if self.sel is None:
            return None
        r = self.sel.normalized()
        hs = self.HANDLE_SIZE
        pts = {
            "tl": r.topLeft(),
            "tr": r.topRight(),
            "bl": r.bottomLeft(),
            "br": r.bottomRight(),
            "t": QPoint(r.center().x(), r.top()),
            "b": QPoint(r.center().x(), r.bottom()),
            "l": QPoint(r.left(), r.center().y()),
            "r": QPoint(r.right(), r.center().y()),
        }
        for name, p in pts.items():
            if QRect(p.x() - hs, p.y() - hs, hs * 2, hs * 2).contains(pos):
                return name
        if r.contains(pos):
            return "move"
        return None

    def _confirm(self):
        if self.sel is None or self.sel.width() < 4 or self.sel.height() < 4:
            return
        nr = self._native_sel_rect()
        self.storage.settings["last_fixed_width"] = nr.width()
        self.storage.settings["last_fixed_height"] = nr.height()
        self.storage.save_settings()
        img = self.native_img.copy(nr).convertToFormat(QImage.Format_ARGB32)
        self.close()
        self.on_captured(img, "rect")

    def _cancel(self):
        self.close()
        self.on_cancel()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.pos()
        hit = self._hit_handle(pos)
        if hit:
            self.mode = hit
            self.drag_start = pos
            self.orig_sel = QRect(self.sel.normalized())
        else:
            self.mode = "draw"
            self.drag_start = pos
            self.sel = QRect(pos, pos)
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.pos()
        if self.mode == "draw":
            self.sel = QRect(self.drag_start, pos).normalized()
            self._sync_spins_from_sel()
            self.update()
        elif self.mode == "move" and self.sel is not None:
            delta = pos - self.drag_start
            self.sel = self.orig_sel.translated(delta)
            self._clamp_sel()
            self.update()
        elif self.mode in ("tl", "tr", "bl", "br", "t", "b", "l", "r") and self.sel is not None:
            r = QRect(self.orig_sel)
            if "l" in self.mode:
                r.setLeft(pos.x())
            if "r" in self.mode:
                r.setRight(pos.x())
            if "t" in self.mode:
                r.setTop(pos.y())
            if "b" in self.mode:
                r.setBottom(pos.y())
            self.sel = r.normalized()
            self._clamp_sel()
            self._sync_spins_from_sel()
            self.update()
        else:
            hit = self._hit_handle(pos)
            if hit in ("tl", "br"):
                self.setCursor(Qt.SizeFDiagCursor)
            elif hit in ("tr", "bl"):
                self.setCursor(Qt.SizeBDiagCursor)
            elif hit in ("t", "b"):
                self.setCursor(Qt.SizeVerCursor)
            elif hit in ("l", "r"):
                self.setCursor(Qt.SizeHorCursor)
            elif hit == "move":
                self.setCursor(Qt.SizeAllCursor)
            else:
                self.setCursor(Qt.CrossCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            was_draw = (self.mode == "draw")
            self.mode = None
            if self.sel is not None:
                self._clamp_sel()
                self._sync_spins_from_sel()
                if was_draw and self.instant_chk.isChecked() and self.sel.width() >= 6 and self.sel.height() >= 6:
                    self._confirm()
                    return
            self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.sel is not None and self.sel.contains(event.pos()):
            self._confirm()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._confirm()
        elif event.key() == Qt.Key_Escape:
            self._cancel()

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawPixmap(self.rect(), self.bg_pixmap)
        p.fillRect(self.rect(), QColor(0, 0, 0, 140))

        if self.sel is None or self.sel.width() < 2 or self.sel.height() < 2:
            p.setPen(QColor("#F8FAFC"))
            p.setFont(QFont("맑은 고딕", 14, QFont.Bold))
            p.drawText(self.rect(), Qt.AlignCenter, "마우스로 드래그하여 캡처할 사각형 영역을 지정하세요 (ESC: 취소)")
            return

        r = self.sel.normalized()
        nr = self._native_sel_rect()
        p.drawPixmap(r, self.bg_pixmap, nr)
        p.setPen(QPen(QColor("#38BDF8"), 2))
        p.drawRect(r)

        # Draw 8 resize handles
        p.setBrush(QColor("#38BDF8"))
        p.setPen(QPen(QColor("#0F172A"), 1))
        for pt in (
            r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight(),
            QPoint(r.center().x(), r.top()), QPoint(r.center().x(), r.bottom()),
            QPoint(r.left(), r.center().y()), QPoint(r.right(), r.center().y()),
        ):
            p.drawRect(pt.x() - 4, pt.y() - 4, 8, 8)

        badge = f" {nr.width()} × {nr.height()} px (고해상도 원본)  |  Enter 또는 더블클릭 확정 "
        p.setFont(QFont("맑은 고딕", 10, QFont.Bold))
        fm = p.fontMetrics()
        bw = fm.horizontalAdvance(badge) + 10
        bh = 24
        bx = r.left()
        by = r.top() - bh - 6 if r.top() > bh + 8 else r.bottom() + 6
        p.fillRect(bx, by, bw, bh, QColor("#0F172A"))
        p.setPen(QColor("#38BDF8"))
        p.drawText(QRect(bx, by, bw, bh), Qt.AlignCenter, badge)


class FreeformCaptureOverlay(QWidget):
    def __init__(self, on_captured: Callable[[QImage, str], None], on_cancel: Callable[[], None]):
        super().__init__(None, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.on_captured = on_captured
        self.on_cancel = on_cancel

        self.native_img, self.bg_pixmap, self.vrect = grab_virtual_desktop_native()
        self.setGeometry(self.vrect)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

        self.scale_x = self.native_img.width() / max(1.0, float(self.vrect.width()))
        self.scale_y = self.native_img.height() / max(1.0, float(self.vrect.height()))

        self.polygon_mode = False
        self.drawing = False
        self.points: List[QPointF] = []
        self.hover_pos: Optional[QPointF] = None

        self._build_toolbar()

    def _build_toolbar(self):
        self.bar = QWidget(self)
        self.bar.setStyleSheet(
            "background-color: rgba(15, 23, 42, 238); border: 1px solid #C084FC; border-radius: 8px; color: #F8FAFC;"
        )
        lay = QHBoxLayout(self.bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)

        lbl = QLabel("자유형 캡처:")
        lbl.setStyleSheet("border: none; font-weight: bold;")
        lay.addWidget(lbl)

        self.mode_btn = QPushButton("모드: 자유 드래그")
        self.mode_btn.setStyleSheet("background: #334155; padding: 4px 8px; border-radius: 4px;")
        self.mode_btn.clicked.connect(self._toggle_mode)
        lay.addWidget(self.mode_btn)

        reset_btn = QPushButton("다시 그리기 (R)")
        reset_btn.setStyleSheet("background: #334155; padding: 4px 8px; border-radius: 4px;")
        reset_btn.clicked.connect(self._reset_points)
        lay.addWidget(reset_btn)

        ok_btn = QPushButton("확정 (Enter)")
        ok_btn.setStyleSheet("background: #9333EA; font-weight: bold; padding: 4px 10px; border-radius: 4px;")
        ok_btn.clicked.connect(self._confirm)
        lay.addWidget(ok_btn)

        cancel_btn = QPushButton("취소 (ESC)")
        cancel_btn.setStyleSheet("background: #475569; padding: 4px 8px; border-radius: 4px;")
        cancel_btn.clicked.connect(self._cancel)
        lay.addWidget(cancel_btn)

        self.bar.adjustSize()
        primary = QGuiApplication.primaryScreen().geometry()
        bx = (primary.x() - self.vrect.x()) + (primary.width() - self.bar.width()) // 2
        by = (primary.y() - self.vrect.y()) + 16
        self.bar.move(bx, by)

    def _toggle_mode(self):
        self.polygon_mode = not self.polygon_mode
        self._reset_points()
        self.mode_btn.setText("모드: 다각형 클릭" if self.polygon_mode else "모드: 자유 드래그")

    def _reset_points(self):
        self.points.clear()
        self.drawing = False
        self.update()

    def _build_path(self, sx: float = 1.0, sy: float = 1.0) -> QPainterPath:
        path = QPainterPath()
        if not self.points:
            return path
        path.moveTo(self.points[0].x() * sx, self.points[0].y() * sy)
        for pt in self.points[1:]:
            path.lineTo(pt.x() * sx, pt.y() * sy)
        if not self.drawing or self.polygon_mode:
            path.closeSubpath()
        return path

    def _confirm(self):
        if len(self.points) < 3:
            return
        native_path = QPainterPath()
        native_path.moveTo(self.points[0].x() * self.scale_x, self.points[0].y() * self.scale_y)
        for pt in self.points[1:]:
            native_path.lineTo(pt.x() * self.scale_x, pt.y() * self.scale_y)
        native_path.closeSubpath()

        bounds = native_path.boundingRect().toAlignedRect().intersected(self.native_img.rect())
        if bounds.width() < 4 or bounds.height() < 4:
            return

        out = QImage(bounds.size(), QImage.Format_ARGB32)
        out.fill(Qt.transparent)

        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        local_path = native_path.translated(-bounds.x(), -bounds.y())
        p.setClipPath(local_path)
        p.drawImage(0, 0, self.native_img, bounds.x(), bounds.y(), bounds.width(), bounds.height())
        p.end()

        self.close()
        self.on_captured(out, "freeform")

    def _cancel(self):
        self.close()
        self.on_cancel()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self._reset_points()
            return
        if event.button() == Qt.LeftButton:
            if self.polygon_mode:
                self.points.append(QPointF(event.pos()))
                self.update()
            else:
                self.points = [QPointF(event.pos())]
                self.drawing = True
                self.update()

    def mouseMoveEvent(self, event):
        self.hover_pos = QPointF(event.pos())
        if not self.polygon_mode and self.drawing:
            if (self.hover_pos - self.points[-1]).manhattanLength() >= 4:
                self.points.append(self.hover_pos)
                self.update()
        elif self.polygon_mode and self.points:
            self.update()

    def mouseReleaseEvent(self, event):
        if not self.polygon_mode and self.drawing and event.button() == Qt.LeftButton:
            self.drawing = False
            if len(self.points) >= 5:
                self._confirm()
            else:
                self.update()

    def mouseDoubleClickEvent(self, event):
        if self.polygon_mode and len(self.points) >= 3:
            self._confirm()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._confirm()
        elif event.key() == Qt.Key_R:
            self._reset_points()
        elif event.key() == Qt.Key_Escape:
            self._cancel()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.drawPixmap(self.rect(), self.bg_pixmap)
        p.fillRect(self.rect(), QColor(0, 0, 0, 145))

        if len(self.points) >= 2:
            path = self._build_path(1.0, 1.0)
            if len(self.points) >= 3:
                p.save()
                p.setClipPath(path)
                p.drawPixmap(self.rect(), self.bg_pixmap)
                p.restore()
            p.setPen(QPen(QColor("#C084FC"), 2.5))
            p.drawPath(path)

            if self.polygon_mode and self.hover_pos is not None:
                p.setPen(QPen(QColor("#E9D5FF"), 1.5, Qt.DashLine))
                p.drawLine(self.points[-1], self.hover_pos)
                for pt in self.points:
                    p.setBrush(QColor("#C084FC"))
                    p.drawEllipse(pt, 4, 4)
