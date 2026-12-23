import math
from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def _make_icon(draw_fn, size: int = 24, color: str = "#1E293B") -> QIcon:
    # Render at 2x for crisp HiDPI / 4K sharpness, scaling the 24x24 design grid cleanly to any target size
    scale = 2
    px = QPixmap(size * scale, size * scale)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing, True)
    unit = (size / 24.0) * scale
    p.scale(unit, unit)
    draw_fn(p, 24, QColor(color))
    p.end()
    px.setDevicePixelRatio(scale)
    return QIcon(px)


def get_icon(name: str, color: str = "#1E293B", size: int = 24) -> QIcon:
    def _pen(c: QColor, w: float = 1.9, style=Qt.SolidLine) -> QPen:
        return QPen(c, w, style, Qt.RoundCap, Qt.RoundJoin)

    def draw(p: QPainter, s: int, c: QColor):
        m = 3.5
        w = s - m * 2

        if name == "rect_capture":
            p.setPen(_pen(c, 1.8, Qt.DashLine))
            p.drawRoundedRect(QRectF(m, m, w - 3, w - 3), 2, 2)
            p.setPen(_pen(QColor("#2563EB"), 2.1))
            p.drawLine(QPointF(s - 7, s - 4), QPointF(s - 3, s - 4))
            p.drawLine(QPointF(s - 5, s - 6), QPointF(s - 5, s - 2))

        elif name == "freeform":
            p.setPen(_pen(c, 1.9))
            path = QPainterPath()
            path.moveTo(5, 16)
            path.cubicTo(3, 7, 11, 3, 17, 6)
            path.cubicTo(22, 9, 20, 19, 13, 19)
            path.cubicTo(9, 19, 7, 18, 5, 16)
            p.drawPath(path)
            p.setBrush(QColor("#2563EB"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(5, 16), 2.2, 2.2)

        elif name == "fullscreen":
            p.setPen(_pen(c, 2.0))
            L = 5.5
            # 4 corner brackets
            p.drawLine(QPointF(m, m + L), QPointF(m, m))
            p.drawLine(QPointF(m, m), QPointF(m + L, m))
            p.drawLine(QPointF(s - m - L, m), QPointF(s - m, m))
            p.drawLine(QPointF(s - m, m), QPointF(s - m, m + L))
            p.drawLine(QPointF(m, s - m - L), QPointF(m, s - m))
            p.drawLine(QPointF(m, s - m), QPointF(m + L, s - m))
            p.drawLine(QPointF(s - m - L, s - m), QPointF(s - m, s - m))
            p.drawLine(QPointF(s - m, s - m), QPointF(s - m, s - m - L))

        elif name == "fixed_size":
            p.setPen(_pen(c, 1.8))
            p.drawRect(QRectF(5, 5, 14, 14))
            p.setBrush(c)
            for cx, cy in ((5, 5), (19, 5), (5, 19), (19, 19)):
                p.drawRect(QRectF(cx - 1.5, cy - 1.5, 3, 3))

        elif name == "history":
            p.setPen(_pen(c, 1.8))
            p.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 2, 2)
            p.drawLine(QPointF(8, 4.5), QPointF(8, 19.5))
            p.drawLine(QPointF(16, 4.5), QPointF(16, 19.5))
            p.drawLine(QPointF(3.5, 9.5), QPointF(8, 9.5))
            p.drawLine(QPointF(3.5, 14.5), QPointF(8, 14.5))
            p.drawLine(QPointF(16, 9.5), QPointF(20.5, 9.5))
            p.drawLine(QPointF(16, 14.5), QPointF(20.5, 14.5))

        elif name == "menu":
            p.setPen(_pen(c, 2.0))
            for y in (6.5, 12.0, 17.5):
                p.drawLine(QPointF(4.5, y), QPointF(19.5, y))

        elif name == "new_capture":
            p.setPen(_pen(c, 1.8))
            p.drawLine(QPointF(6.5, 3.5), QPointF(6.5, 17.5))
            p.drawLine(QPointF(6.5, 17.5), QPointF(20.5, 17.5))
            p.drawLine(QPointF(3.5, 6.5), QPointF(17.5, 6.5))
            p.drawLine(QPointF(17.5, 6.5), QPointF(17.5, 20.5))

        elif name == "save":
            p.setPen(_pen(c, 1.9))
            p.drawLine(QPointF(12, 4), QPointF(12, 14.5))
            p.drawLine(QPointF(8, 11), QPointF(12, 15))
            p.drawLine(QPointF(16, 11), QPointF(12, 15))
            p.drawLine(QPointF(4.5, 16.5), QPointF(4.5, 19.5))
            p.drawLine(QPointF(4.5, 19.5), QPointF(19.5, 19.5))
            p.drawLine(QPointF(19.5, 19.5), QPointF(19.5, 16.5))

        elif name == "copy":
            p.setPen(_pen(c, 1.8))
            p.drawRoundedRect(QRectF(8, 8, 11.5, 12), 2, 2)
            p.drawLine(QPointF(6, 15), QPointF(5, 15))
            p.drawLine(QPointF(5, 15), QPointF(5, 4.5))
            p.drawLine(QPointF(5, 4.5), QPointF(15, 4.5))
            p.drawLine(QPointF(15, 4.5), QPointF(15, 6))

        elif name == "undo":
            p.setPen(_pen(c, 1.9))
            p.drawLine(QPointF(5, 10), QPointF(9.5, 6))
            p.drawLine(QPointF(5, 10), QPointF(9.5, 14))
            path = QPainterPath()
            path.moveTo(5.5, 10)
            path.lineTo(14.5, 10)
            path.cubicTo(19, 10, 19.5, 18, 14, 18)
            path.lineTo(9, 18)
            p.drawPath(path)

        elif name == "redo":
            p.setPen(_pen(c, 1.9))
            p.drawLine(QPointF(19, 10), QPointF(14.5, 6))
            p.drawLine(QPointF(19, 10), QPointF(14.5, 14))
            path = QPainterPath()
            path.moveTo(18.5, 10)
            path.lineTo(9.5, 10)
            path.cubicTo(5, 10, 4.5, 18, 10, 18)
            path.lineTo(15, 18)
            p.drawPath(path)

        elif name == "reset":
            p.setPen(_pen(c, 1.9))
            p.drawArc(QRectF(5, 5, 14, 14), 30 * 16, 290 * 16)
            p.drawLine(QPointF(18.5, 5.5), QPointF(18.5, 10))
            p.drawLine(QPointF(18.5, 10), QPointF(14, 10))

        elif name == "shape":
            p.setPen(_pen(c, 1.8))
            p.drawRect(QRectF(4.5, 4.5, 10, 10))
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QRectF(10.5, 10.5, 9, 9))

        elif name == "rect":
            p.setPen(_pen(c, 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(4.5, 5.5, 15, 13), 1.5, 1.5)

        elif name == "circle":
            p.setPen(_pen(c, 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(4.5, 4.5, 15, 15))

        elif name == "arrow":
            p.setPen(_pen(c, 2.0))
            p.drawLine(QPointF(5.0, 19.0), QPointF(17.5, 6.5))
            p.setBrush(c)
            p.setPen(_pen(c, 1.4))
            p.drawPolygon(QPolygonF([QPointF(19.0, 5.0), QPointF(12.2, 6.2), QPointF(17.8, 11.8)]))

        elif name == "pen":
            p.setPen(_pen(c, 1.9))
            p.drawLine(QPointF(5, 19), QPointF(16.5, 7.5))
            p.drawLine(QPointF(14, 5), QPointF(19, 10))
            p.drawLine(QPointF(5, 19), QPointF(7.5, 13.5))
            p.drawLine(QPointF(5, 19), QPointF(10.5, 16.5))

        elif name == "highlighter":
            p.setPen(_pen(c, 1.8))
            p.drawPolygon(QPolygonF([QPointF(6, 15), QPointF(14, 5), QPointF(19, 9), QPointF(11, 19)]))
            p.setPen(_pen(QColor("#EAB308"), 2.8))
            p.drawLine(QPointF(4, 20.5), QPointF(19, 20.5))

        elif name == "text":
            p.setPen(_pen(c, 1.8))
            p.drawRoundedRect(QRectF(4, 4, 16, 16), 2.5, 2.5)
            p.setFont(QFont("맑은 고딕", 11, QFont.Bold))
            p.drawText(QRectF(4, 4, 16, 16), Qt.AlignCenter, "T")

        elif name == "mosaic":
            p.setPen(Qt.NoPen)
            for r in range(3):
                for col in range(3):
                    shade = c if (r + col) % 2 == 0 else QColor("#94A3B8")
                    p.setBrush(shade)
                    p.drawRect(QRectF(4.5 + col * 5, 4.5 + r * 5, 4.5, 4.5))

        elif name == "blur":
            p.setPen(Qt.NoPen)
            for rad, alpha in ((8.5, 45), (6.0, 95), (3.5, 180)):
                cc = QColor(c)
                cc.setAlpha(alpha)
                p.setBrush(cc)
                p.drawEllipse(QPointF(12, 12), rad, rad)

        elif name == "crop":
            p.setPen(_pen(c, 1.9))
            p.drawLine(QPointF(7, 3.5), QPointF(7, 17))
            p.drawLine(QPointF(7, 17), QPointF(20.5, 17))
            p.drawLine(QPointF(3.5, 7), QPointF(17, 7))
            p.drawLine(QPointF(17, 7), QPointF(17, 20.5))

        elif name == "select":
            p.setPen(_pen(c, 1.8))
            p.setBrush(QColor("#EBF5FF"))
            p.drawPolygon(QPolygonF([QPointF(6, 4), QPointF(6, 19), QPointF(10.5, 15), QPointF(14, 20), QPointF(16.5, 18.5), QPointF(13, 13.5), QPointF(18, 13.5)]))

        elif name == "paste_img":
            p.setPen(_pen(c, 1.8))
            p.drawRoundedRect(QRectF(4, 5, 16, 14), 2, 2)
            p.drawEllipse(QPointF(9, 9.5), 1.5, 1.5)
            p.drawPolyline(QPolygonF([QPointF(5, 17), QPointF(10, 12.5), QPointF(13.5, 15.5), QPointF(16.5, 13), QPointF(19, 17)]))

        elif name == "settings":
            p.setPen(_pen(c, 1.8))
            p.drawEllipse(QPointF(12, 12), 4.0, 4.0)
            for i in range(8):
                ang = i * math.pi / 4.0
                p.drawLine(
                    QPointF(12 + 6.0 * math.cos(ang), 12 + 6.0 * math.sin(ang)),
                    QPointF(12 + 8.5 * math.cos(ang), 12 + 8.5 * math.sin(ang)),
                )

        elif name == "eraser":
            p.setPen(_pen(c, 1.8))
            p.drawPolygon(QPolygonF([QPointF(5, 14), QPointF(13, 6), QPointF(19, 12), QPointF(11, 20), QPointF(6, 20)]))
            p.drawLine(QPointF(9.5, 9.5), QPointF(15.5, 15.5))
            p.setPen(_pen(QColor("#EC4899"), 2.2))
            p.drawLine(QPointF(5, 20), QPointF(19.5, 20))

        elif name == "help":
            p.setPen(_pen(c, 1.9))
            p.setBrush(QColor("#EFF6FF"))
            p.drawEllipse(QRectF(3.5, 3.5, 17, 17))
            p.setPen(QColor("#1D4ED8"))
            p.setFont(QFont("맑은 고딕", 11, QFont.Bold))
            p.drawText(QRectF(3.5, 3.5, 17, 17), Qt.AlignCenter, "?")

    return _make_icon(draw, size=size, color=color)
