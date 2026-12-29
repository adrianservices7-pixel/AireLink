from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from .model import ASSETS


def icon(name, color="#a4b0c6"):
    svg = (
        (ASSETS / "icons" / (name + ".svg"))
        .read_bytes()
        .replace(b"#a4b0c6", color.encode())
    )
    image = QPixmap(72, 72)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg).render(painter)
    painter.end()
    return QIcon(image)


def box(horizontal=False, role="", pad=0, gap=8):
    w = QFrame()
    w.setObjectName(role)
    l = (QHBoxLayout if horizontal else QVBoxLayout)(w)
    l.setContentsMargins(pad, pad, pad, pad)
    l.setSpacing(gap)
    return w, l


def label(text, role=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(role)
    return w


def button(text, fn, glyph="", role=""):
    w = QPushButton(text)
    w.setObjectName(role)
    w.setCursor(Qt.PointingHandCursor)
    w.setMinimumHeight(40)
    w.setFocusPolicy(Qt.StrongFocus)
    if glyph:
        w.setIcon(icon(glyph, "#ffffff" if role == "primary" else "#8296b6"))
        w.setIconSize(QSize(20, 20))
    if fn:
        w.clicked.connect(lambda: fn())
    return w


def tool(title, fn, glyph):
    w = button("", fn, glyph, "tool")
    w.setToolTip(title)
    w.setAccessibleName(title)
    w.setFixedSize(40, 40)
    return w


class Tile(QPushButton):
    def __init__(self, name, glyph):
        super().__init__()
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.name = name
        self.glyph = glyph
        self.setMinimumHeight(72)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        color = (
            "#398bff"
            if self.isChecked()
            else self.palette().buttonText().color().name()
        )
        icon(self.glyph, color).paint(p, self.width() // 2 - 12, 12, 24, 24)
        p.setPen(QColor(color))
        p.drawText(0, 40, self.width(), 24, Qt.AlignCenter, self.name)


class Cover(QPushButton):
    def __init__(self):
        super().__init__()
        self.image = QPixmap(str(ASSETS / "lake.png"))
        self.title = self.detail = ""
        self.setMinimumHeight(164)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 13, 13)
        p.setClipPath(path)
        size = self.image.size().scaled(self.size(), Qt.KeepAspectRatioByExpanding)
        w, h = self.width(), self.height()
        p.drawPixmap(
            (w - size.width()) // 2,
            (h - size.height()) // 2,
            size.width(),
            size.height(),
            self.image,
        )
        g = QLinearGradient(0, h * 0.35, 0, h)
        g.setColorAt(0, QColor(5, 12, 29, 0))
        g.setColorAt(1, QColor(3, 9, 23, 245))
        p.fillRect(rect, g)
        p.setPen(Qt.white)
        f = p.font()
        f.setPixelSize(19)
        f.setBold(True)
        p.setFont(f)
        p.drawText(
            20, h - 44, p.fontMetrics().elidedText(self.title, Qt.ElideMiddle, w - 88)
        )
        f.setPixelSize(13)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#c2d5f7"))
        p.drawText(
            20, h - 21, p.fontMetrics().elidedText(self.detail, Qt.ElideRight, w - 88)
        )
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 60 if self.underMouse() else 35))
        p.drawEllipse(w - 56, h - 56, 40, 40)
        icon("down", "#ffffff").paint(p, w - 46, h - 46, 20, 20)
        if self.hasFocus() or self.underMouse():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#75afff"), 3))
            p.drawPath(path)


class Target(QPushButton):
    def __init__(self, d):
        super().__init__()
        self.device = d
        self.setCheckable(True)
        self.setFixedHeight(72)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(d.name + " " + d.family)
        self.setToolTip(d.name + " · " + d.host)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        selected = self.isChecked()
        tint = "#468eff" if selected else "#899cb9"
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(80, 133, 209, 32))
        p.drawRoundedRect(12, 14, 44, 44, 10, 10)
        icon("speaker" if self.device.audio_only else "tv", tint).paint(
            p, 22, 24, 24, 24
        )
        p.setPen(self.palette().buttonText().color())
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.drawText(
            68,
            32,
            p.fontMetrics().elidedText(
                self.device.name, Qt.ElideRight, self.width() - 116
            ),
        )
        f.setBold(False)
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor("#8496b1"))
        p.drawText(
            68,
            52,
            self.device.family + ("  ·  Audio" if self.device.audio_only else ""),
        )
        p.setPen(QPen(QColor(tint), 1.5))
        p.setBrush(QColor("#2876ff") if selected else Qt.NoBrush)
        p.drawRoundedRect(self.width() - 36, 26, 19, 19, 5, 5)
        if selected:
            icon("check", "#ffffff").paint(p, self.width() - 35, 27, 17, 17)


def stylesheet(light):
    bg, rail, panel, item, line, fg, sub, hover, sel, blue = (
        (
            "#f1f4f9",
            "#ffffff",
            "#ffffff",
            "#f6f8fc",
            "#dae1eb",
            "#142039",
            "#536581",
            "#e9effa",
            "#e4efff",
            "#135ecd",
        )
        if light
        else (
            "#0e1015",
            "#12151c",
            "#171b23",
            "#1d222d",
            "#2b3240",
            "#f1f4fb",
            "#98a6bc",
            "#252e3d",
            "#162d50",
            "#65a6ff",
        )
    )
    return f"""
    QWidget {{font: 14px 'Segoe UI';color:{fg};background:transparent;}}
    QMainWindow,QDialog,QMessageBox,QMenu,QToolTip,QComboBox QAbstractItemView {{background:{bg};}}
    QFrame#side {{background:{rail};border-right:1px solid {line};}}
    QFrame#panel {{background:{panel};border-radius:18px;border:1px solid {line};}}
    QLabel#title {{font-size:30px;font-weight:700;}}
    QLabel#brand {{font-size:23px;font-weight:700;}}
    QLabel#section {{font-size:18px;font-weight:600;}}
    QLabel#muted {{color:{sub};font-size:13px;}}
    QLabel#small {{color:{sub};font-size:12px;font-weight:600;letter-spacing:1px;}}
    QLabel#badge {{background:{item};border:1px solid {line};border-radius:16px;padding:6px 14px;color:{sub};font-weight:600;}}
    QPushButton,QComboBox,QSpinBox,QKeySequenceEdit,QLineEdit,QListWidget {{background:{item};border:1px solid {line};border-radius:10px;padding:0 12px;selection-background-color:#286de5;}}
    QComboBox,QSpinBox,QKeySequenceEdit,QLineEdit {{min-height:40px;}}
    QKeySequenceEdit QLineEdit {{border:0;min-height:32px;}}
    QComboBox::drop-down {{border:none;width:28px;}}
    QComboBox::down-arrow {{image:url("{(ASSETS / "icons/down.svg").as_posix()}");width:16px;height:16px;}}
    QAbstractItemView::item,QMenu::item {{padding:10px;}}
    QMenu::item:selected,QAbstractItemView::item:selected {{background:{sel};color:{blue};}}
    QPushButton#nav,QPushButton#tool,QPushButton#flat {{background:transparent;border:1px solid transparent;color:{sub};}}
    QPushButton#nav {{font-weight:600;text-align:left;min-height:44px;}}
    QPushButton#tool {{padding:0;}}
    QPushButton#nav:checked {{background:{sel};color:{blue};}}
    QPushButton:hover,QPushButton#nav:hover,QPushButton#tool:hover,QPushButton#flat:hover {{background:{hover};}}
    QPushButton:checked {{background:{sel};color:{blue};border:1px solid #387ff8;}}
    QPushButton#primary {{background:#226aff;border:none;color:white;min-height:48px;font-size:16px;font-weight:600;}}
    QPushButton#primary:hover {{background:#3881ff;}}
    QPushButton:pressed {{background:{sel};}}
    QPushButton:disabled {{color:{sub};}}
    QPushButton:focus,QPushButton#nav:focus,QPushButton#tool:focus,QComboBox:focus,QCheckBox:focus,QSpinBox:focus,QKeySequenceEdit:focus,QListWidget:focus {{border:2px solid #489aff;}}
    QCheckBox {{spacing:8px;min-height:36px;}}
    QCheckBox::indicator {{width:18px;height:18px;border:1px solid #65758c;border-radius:5px;}}
    QCheckBox::indicator:checked {{background:#2070ff;border-color:#2070ff;image:url("{(ASSETS / "icons/check.svg").as_posix()}");}}
    QScrollArea {{border:0;}}
    QScrollBar:vertical {{background:transparent;width:8px;margin:0;}}
    QScrollBar::handle:vertical {{background:{line};border-radius:4px;min-height:24px;}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    """
