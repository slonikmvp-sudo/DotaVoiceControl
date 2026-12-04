from __future__ import annotations
from functools import lru_cache
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtSvg import QSvgRenderer
from .core import ROOT, ATTRS

ACCENT, MUTED, GREEN = "#ff7858", "#8c959f", "#65c89a"
ICONS = ROOT / "assets/ui"
STYLE = """
* {color:#e9ebed; font-family:Inter,'Segoe UI',sans-serif; font-size:12px; outline:none;}
QMainWindow,QDialog,QWidget#base {background:#101216;}
QLabel {background:transparent;}
QWidget#sidebar {background:#14171b;border-right:1px solid #30343a;}
QWidget#topbar,QWidget#footer {background:#14171b;}
QFrame#panel {background:#191c21;border:1px solid #31353b;border-radius:9px;}
QFrame#row {background:#1b1e23;border:1px solid #33373d;border-radius:6px;}
QFrame#divider {background:#30343b;max-height:1px;min-height:1px;}
QLabel#section {font-size:10px;color:#a0a7b1;font-weight:700;letter-spacing:1.3px;}
QLabel#muted {color:#98a1aa;font-size:12px;}
QLabel#small {color:#929aa5;font-size:10px;}
QLabel#title {font-size:30px;font-weight:650;letter-spacing:-1.1px;}
QLabel#cardtitle {font-size:16px;font-weight:630;letter-spacing:-0.3px;}
QLabel#strong {font-size:13px;font-weight:600;}
QLabel#brand {font-family:'Barlow Condensed';font-size:24px;font-weight:600;letter-spacing:0.4px;}
QLabel#brandSub {color:#acb1b8;font-size:10px;font-weight:600;letter-spacing:1.8px;}
QLabel#heroTitle {font-family:'Barlow Condensed';font-weight:600;font-size:62px;color:#fff4ec;}
QLabel#tag {color:#ff9a7b;font-size:10px;font-weight:650;letter-spacing:1.3px;}
QLabel#badge {background:#23272c;border:1px solid #363b42;border-radius:4px;color:#bbc0c6;padding:3px 6px;font-size:10px;}
QPushButton,QToolButton {background:#262a30;border:1px solid #393f46;border-radius:5px;padding:7px 11px;font-weight:550;}
QPushButton:hover,QToolButton:hover {background:#333940;border-color:#535960;}
QPushButton:pressed {background:#25292e;}
QPushButton#primary {background:#ef6b4c;color:#140f0e;border-color:#ff8869;font-weight:650;}
QPushButton#primary:hover {background:#ff8162;}
QPushButton#listening {background:#223b30;color:#89deb0;border-color:#385d47;}
QPushButton#flat {background:transparent;border:none;text-align:left;padding:5px 0;color:#b5bbc3;}
QPushButton#nav,QPushButton#navSelected {background:transparent;border:1px solid transparent;text-align:left;padding:11px 9px;font-size:13px;color:#a7aeb7;font-weight:500;}
QPushButton#nav:hover {background:#20242a;color:#eee;}
QPushButton#navSelected {color:#ff987c;background:#35231f;border:1px solid #57352c;font-weight:600;}
QPushButton#tab,QPushButton#tabSelected {background:transparent;border:0;border-bottom:2px solid transparent;border-radius:0;padding:9px 6px;font-size:11px;color:#a8afb8;}
QPushButton#tabSelected {color:#ff987d;border-bottom:2px solid #f37a59;font-weight:650;}
QPushButton#icon {padding:4px;background:transparent;border:none;}
QPushButton#icon:hover {background:#382924;}
QPushButton#danger {background:#2a2020;border:1px solid #523431;color:#f39b85;}
QLineEdit,QComboBox,QSpinBox {background:#121519;border:1px solid #3b4048;border-radius:5px;padding:6px 8px;selection-background-color:#773e30;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus {border:1px solid #ee805e;}
QComboBox::drop-down {border:none;width:16px;}
QComboBox::down-arrow {image:url(ARROW);width:11px;height:11px;}
QComboBox QAbstractItemView,QMenu {background:#23272d;color:#e5e7eb;border:1px solid #414750;selection-background-color:#58362b;}
QMenu::item {padding:7px 22px;}
QMenu::item:selected {background:#57392f;}
QSlider::groove:horizontal {background:#353a41;height:4px;border-radius:2px;}
QSlider::sub-page:horizontal {background:#e77a5b;border-radius:2px;}
QSlider::handle:horizontal {width:12px;height:12px;margin:-4px 0;border-radius:6px;background:#f6a48d;}
QScrollArea,QListWidget,QTableWidget {background:transparent;border:0;}
QScrollBar:vertical {background:transparent;width:7px;margin:0;}
QScrollBar::handle:vertical {background:#41464e;border-radius:3px;min-height:24px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QHeaderView::section {background:#20242a;color:#a6afb8;border:0;padding:8px;text-align:left;}
QTableWidget {gridline-color:#30343a;selection-background-color:#42312c;}
QListWidget::item {padding:4px;border:1px solid transparent;border-radius:5px;}
QListWidget::item:selected {background:#493229;border-color:#aa634b;}
QToolTip {background:#292d33;color:white;border:1px solid #535960;padding:4px;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:20px;height:12px;border:2px solid #525963;background:#333840;border-radius:7px;}
QCheckBox::indicator:checked {background:#ed7759;border-color:#ff9b7a;}
"""


def init_style(app):
    for font in (ROOT / "assets/fonts").glob("*.ttf"):
        G.QFontDatabase.addApplicationFont(str(font))
    app.setStyle("Fusion")
    pal = app.palette()
    for role, color in [
        (G.QPalette.Window, "#101216"),
        (G.QPalette.Base, "#171a1f"),
        (G.QPalette.Text, "#e6e8ed"),
        (G.QPalette.WindowText, "#e6e8ed"),
        (G.QPalette.PlaceholderText, "#7b848e"),
        (G.QPalette.Button, "#24282e"),
        (G.QPalette.ButtonText, "#e6e8ed"),
        (G.QPalette.Highlight, "#624035"),
    ]:
        pal.setColor(role, G.QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(STYLE.replace("ARROW", (ICONS / "down.png").as_posix()))


@lru_cache(maxsize=256)
def icon(name, color=MUTED, size=18):
    path = ICONS / (name + ".svg")
    data = (
        path.read_text().replace("currentColor", color).replace('stroke-width="2"', 'stroke-width="1.65"')
    )
    img = G.QPixmap(size * 2, size * 2)
    img.fill(C.Qt.transparent)
    p = G.QPainter(img)
    QSvgRenderer(data.encode()).render(p)
    p.end()
    img.setDevicePixelRatio(2)
    return G.QIcon(img)


def label(text="", role=""):
    w = W.QLabel(text)
    w.setTextFormat(C.Qt.PlainText)
    w.setObjectName(role)
    return w


def symbol(name, color=MUTED, size=18):
    w = label()
    w.setPixmap(icon(name, color, size).pixmap(C.QSize(size, size), 2))
    w.setFixedSize(size, size)
    return w


def button(title, fn=None, glyph=None, role="", color=MUTED):
    w = W.QPushButton(title)
    w.setObjectName(role)
    if glyph:
        w.setIcon(icon(glyph, color))
        w.setIconSize(C.QSize(16, 16))
    w.setCursor(C.Qt.PointingHandCursor)
    if fn:
        w.clicked.connect(fn)
    return w


def box(parent=None, vertical=True, gap=10, margins=(0, 0, 0, 0)):
    layout = (W.QVBoxLayout if vertical else W.QHBoxLayout)(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(gap)
    return layout


def panel(gap=12, pad=16):
    w = W.QFrame()
    w.setObjectName("panel")
    return w, box(w, gap=gap, margins=(pad, pad, pad, pad))


def divider():
    w = W.QFrame()
    w.setObjectName("divider")
    return w


def heading(name, glyph, color=ACCENT):
    h = box(vertical=False, gap=8)
    h.addWidget(symbol(glyph, color, 17))
    h.addWidget(label(name, "cardtitle"))
    h.addStretch()
    return h


class Meter(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(19)
        self.value = 0

    def setValue(self, value):
        self.value = value
        self.update()

    def paintEvent(self, event):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        n = 26
        for i in range(n):
            p.setPen(C.Qt.NoPen)
            p.setBrush(
                G.QColor(("#82cca1" if i < 20 else ACCENT) if i * 100 / n < self.value else "#32383d")
            )
            p.drawRoundedRect(C.QRectF(i * self.width() / n, 1, max(1, self.width() / n - 3), 15), 1.5, 1.5)


class Banner(W.QWidget):
    def __init__(self, hero, library):
        super().__init__()
        self.setFixedHeight(190)
        self.pix = G.QPixmap(str(library.directory / (hero["banner"] or hero["portrait"])))
        l = box(self, gap=3, margins=(25, 20, 20, 21))
        l.addStretch()
        h = box(vertical=False, gap=7)
        h.addWidget(symbol("crosshair", "#fb916c", 13))
        h.addWidget(label("АКТИВНЫЙ ГЕРОЙ", "tag"))
        h.addStretch()
        l.addLayout(h)
        name = label(hero["name"].upper(), "heroTitle")
        if len(hero["name"]) > 14:
            name.setStyleSheet("font-size:40px;")
        l.addWidget(name)
        tags = box(vertical=False, gap=8)
        tags.addWidget(symbol("gem", "#ff997c", 14))
        tags.addWidget(label(ATTRS[hero["attr"]]))
        tags.addWidget(label("·", "muted"))
        tags.addWidget(label("Ближний бой" if hero["melee"] else "Дальний бой", "muted"))
        tags.addStretch()
        l.addLayout(tags)

    def paintEvent(self, event):
        p = G.QPainter(self)
        p.setRenderHints(G.QPainter.Antialiasing | G.QPainter.SmoothPixmapTransform)
        rect = C.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = G.QPainterPath()
        path.addRoundedRect(rect, 9, 9)
        p.setClipPath(path)
        p.fillRect(self.rect(), G.QColor("#211b1c"))
        if not self.pix.isNull():
            # Crop away the logo printed on the left of Valve's social artwork.
            src = self.pix.rect()
            src.setLeft(int(src.width() * 0.39))
            scale = max(self.width() * 0.76 / src.width(), self.height() / src.height())
            w, h = src.width() * scale, src.height() * scale
            p.drawPixmap(
                C.QRectF(self.width() - w, (self.height() - h) * 0.075, w, h), self.pix, C.QRectF(src)
            )
        g = G.QLinearGradient(0, 0, self.width(), 0)
        for pos, color in [
            (0, "#282021"),
            (0.25, "#272021"),
            (0.45, "#ef282022"),
            (0.70, "#65231d20"),
            (1, "#10211b1b"),
        ]:
            g.setColorAt(pos, G.QColor(color))
        p.fillRect(self.rect(), g)
        p.setClipping(False)
        p.setBrush(C.Qt.NoBrush)
        p.setPen(G.QColor("#51403b"))
        p.drawPath(path)


class HeroPicker(W.QDialog):
    def __init__(self, lib, active, parent):
        super().__init__(parent)
        self.setWindowTitle("Выбор героя")
        self.resize(760, 530)
        self.selected = None
        l = box(self, gap=13, margins=(20, 18, 20, 18))
        l.addWidget(label("Выберите героя", "title"))
        search = W.QLineEdit()
        search.setPlaceholderText("Поиск по названию героя…")
        search.addAction(icon("search"), W.QLineEdit.LeadingPosition)
        l.addWidget(search)
        listing = W.QListWidget()
        listing.setViewMode(W.QListView.IconMode)
        listing.setMovement(W.QListView.Static)
        listing.setResizeMode(W.QListView.Adjust)
        listing.setIconSize(C.QSize(91, 51))
        listing.setGridSize(C.QSize(130, 85))
        listing.setWordWrap(True)
        l.addWidget(listing)
        for h in lib.heroes.values():
            it = W.QListWidgetItem(G.QIcon(str(lib.directory / h["portrait"])), h["name"])
            it.setData(C.Qt.UserRole, h["id"])
            listing.addItem(it)
            if h["id"] == active:
                listing.setCurrentItem(it)

        def filter_items(value):
            first = None
            for i in range(listing.count()):
                it = listing.item(i)
                show = value.casefold() in it.text().casefold()
                it.setHidden(not show)
                if show and first is None:
                    first = it
            listing.setCurrentItem(first)

        def choose():
            item = listing.currentItem()
            if item and not item.isHidden():
                self.selected = item.data(C.Qt.UserRole)
                self.accept()

        search.textChanged.connect(filter_items)
        search.returnPressed.connect(choose)
        listing.itemActivated.connect(lambda _: choose())
        bar = box(vertical=False)
        bar.addStretch()
        bar.addWidget(button("Отмена", self.reject))
        bar.addWidget(button("Выбрать героя", choose, role="primary"))
        l.addLayout(bar)
        search.setFocus()
