"""Colours, styles, the settings icon and list drawing for the Projects app."""
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

LIGHT = {"side": "#e9eeed", "page": "#fbfcfc", "raised": "#ffffff", "ink": "#17211f", "soft": "#56645f",
         "line": "#ced8d5", "field": "#84928d", "accent": "#0a6658", "on_accent": "#ffffff",
         "accent_hover": "#0d7a6a", "picked": "#cfe2dd", "hover": "#dde6e3", "temp": "#7a4a00",
         "temp_bg": "#fbe7c2", "error": "#a3211b", "ignored": "#e60000", "off": "#9aa5a1"}
DARK = {"side": "#18201e", "page": "#111716", "raised": "#1e2725", "ink": "#e6edeb", "soft": "#a0afaa",
        "line": "#323e3b", "field": "#71807b", "accent": "#6fcdb9", "on_accent": "#07231d",
        "accent_hover": "#86dbc9", "picked": "#264540", "hover": "#222d2a", "temp": "#f3c87d",
        "temp_bg": "#453212", "error": "#ff9b93", "ignored": "#ff5555", "off": "#5d6a66"}

STYLE = """
QWidget { color: %(ink)s; font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 15px; }
QMainWindow, QDialog, QMessageBox, #info, QScrollArea { background: %(page)s; }
QLabel, QRadioButton { background: transparent; }
#bar { background: %(side)s; border-bottom: 1px solid %(line)s; }
#side { background: %(side)s; border-right: 1px solid %(line)s; }
QStatusBar { background: %(side)s; border-top: 1px solid %(line)s; }
#appTitle { font-size: 18px; font-weight: 600; }
#pageTitle { font-size: 26px; font-weight: 600; }
#foot { background: %(side)s; border-top: 1px solid %(line)s; }
#folders { background: %(raised)s; border: 1px solid %(line)s; border-radius: 8px; }
#projectName { font-size: 30px; font-weight: 600; }
#popupTitle { font-size: 20px; font-weight: 600; }
#heading { font-weight: 600; }
#listTitle { font-size: 13px; font-weight: 600; color: %(soft)s; }
#soft { color: %(soft)s; }
#path { color: %(soft)s; font-family: "Cascadia Code", Consolas; font-size: 13px; }
#error { color: %(error)s; }
#badge { background: %(temp_bg)s; color: %(temp)s; border-radius: 4px; padding: 1px 8px;
  font-size: 12px; font-weight: 600; }
#convert { border: 1px solid %(line)s; border-radius: 8px; }
QPushButton { background: %(raised)s; border: 1px solid %(field)s; border-radius: 6px;
  padding: 0 14px; min-height: 34px; }
QPushButton:hover { background: %(hover)s; }
QPushButton:focus { border: 2px solid %(accent)s; padding: 0 13px; min-height: 32px; }
QPushButton:disabled { color: %(off)s; border-color: %(line)s; }
QPushButton#main { background: %(accent)s; border-color: %(accent)s; color: %(on_accent)s; font-weight: 600; }
QPushButton#main:hover { background: %(accent_hover)s; }
QPushButton#main:focus { border-color: %(ink)s; }
QPushButton#main:disabled { background: %(line)s; border-color: %(line)s; color: %(soft)s; }
QPushButton#settings { padding: 0; min-width: 34px; max-width: 34px; }
QLineEdit, QPlainTextEdit { background: %(raised)s; border: 1px solid %(field)s; border-radius: 6px;
  padding: 6px 9px; selection-background-color: %(accent)s; selection-color: %(on_accent)s; }
QLineEdit:focus, QPlainTextEdit:focus { border: 2px solid %(accent)s; padding: 5px 8px; }
#code { font-family: "Cascadia Code", Consolas; font-size: 13px; }
QRadioButton { background: %(raised)s; border: 1px solid %(field)s; border-radius: 6px; padding: 9px 12px; }
QRadioButton:checked { background: %(picked)s; border-color: %(accent)s; }
QRadioButton:focus { border: 2px solid %(accent)s; padding: 8px 11px; }
QListWidget, QTreeWidget { background: transparent; border: 0; outline: 0; }
QTreeWidget::item { padding: 3px 0; }
QTreeWidget#folders { padding: 6px; }
QTreeWidget#folders::item { padding: 5px 8px 5px 0; }
QTreeWidget#folders::item:hover { background: %(hover)s; }
QTreeWidget#folders::item:selected { background: %(picked)s; }
QProgressBar { background: %(line)s; border: 0; border-radius: 4px; max-height: 8px; }
QProgressBar::chunk { background: %(accent)s; border-radius: 4px; }
QScrollBar { background: transparent; border: 0; }
QScrollBar:vertical { width: 12px; }
QScrollBar:horizontal { height: 12px; }
QScrollBar::handle { background: %(field)s; border-radius: 4px; margin: 2px; min-height: 28px; min-width: 28px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QToolTip { background: %(raised)s; color: %(ink)s; border: 1px solid %(line)s; padding: 4px; }
"""

GEAR = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="%s"
stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/>
<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-2.8
1.17V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-2.8-1.17l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0
3.09 14H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.38-2.8l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0
10 3.09V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 2.7 1.28l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0
20.91 10H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>"""


def gear(color) -> QIcon:
    image = QPixmap(80, 80)  # drawn large so it stays sharp on scaled displays
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray((GEAR % color).encode())).render(painter, QRectF(0, 0, 80, 80))
    painter.end()
    return QIcon(image)


class ProjectRow(QStyledItemDelegate):
    """Draws a project's name on the left and its date on the right."""
    DATE = Qt.ItemDataRole.UserRole + 1
    colors = LIGHT

    def sizeHint(self, option, index):
        return QSize(100, 46)

    def paint(self, painter, option, index):
        picked = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = option.rect.adjusted(0, 1, 0, -1)
        if picked or hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors["picked" if picked else "hover"]))
            painter.drawRoundedRect(box, 6, 6)
        box = box.adjusted(10, 0, -10, 0)
        small = QFont(option.font)
        small.setPixelSize(13)
        painter.setFont(small)
        painter.setPen(QColor(self.colors["soft"]))
        date = index.data(self.DATE)
        side = Qt.AlignmentFlag.AlignVCenter
        painter.drawText(box, side | Qt.AlignmentFlag.AlignRight, date)
        box.setRight(box.right() - painter.fontMetrics().horizontalAdvance(date) - 12)
        font = QFont(option.font)
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.DemiBold if picked else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["ink"]))
        painter.drawText(box, side | Qt.AlignmentFlag.AlignLeft, painter.fontMetrics().elidedText(
            index.data(), Qt.TextElideMode.ElideRight, box.width()))
        painter.restore()
