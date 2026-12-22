"""Click-through window that draws frames over the game: what to buy, take or level up."""

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

BUY, LEVEL = "#5dff6e", "#ffd24a"
_BORDER, _GAP, _LABEL_PX = 4, 3, 15


@dataclass(frozen=True)
class Mark:
    rect: QRect  # logical pixels relative to the screen
    text: str
    color: str


class Highlight(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowTransparentForInput
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.marks: tuple[Mark, ...] = ()

    def show_marks(self, marks: list[Mark], screen: QRect) -> None:
        """Replace the frames; the window covers only them, not the whole game."""
        if tuple(marks) == self.marks and (self.isVisible() or not marks):
            return
        self.marks = tuple(marks)
        if not marks:
            self.hide()
            return
        area = QRect()
        for m in marks:
            area = area.united(m.rect.adjusted(-140, -90, 140, 10))
        area = area.intersected(QRect(QPoint(0, 0), screen.size()))
        self.origin = area.topLeft()
        self.setGeometry(area.translated(screen.topLeft()))
        self.show()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont("Segoe UI")
        font.setPixelSize(_LABEL_PX)
        font.setBold(True)
        p.setFont(font)
        metrics = QFontMetrics(font)
        for m in self.marks:
            # Outside the card itself: the icon under the frame is compared every second.
            r = m.rect.translated(-self.origin).adjusted(-_GAP, -_GAP, _GAP, _GAP)
            p.setPen(QPen(QColor(m.color), _BORDER))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 5, 5)
            label = QRect(0, 0, metrics.horizontalAdvance(m.text) + 14, _LABEL_PX + 8)
            if m.color == LEVEL:
                # Above the "+" button: covering it would hide the point from locate.can_level.
                label.moveCenter(QPoint(r.center().x(), 0))
                label.moveBottom(r.top() - m.rect.height())
            else:
                label.moveBottomRight(QPoint(r.right(), r.top() + 2))
                # Cards in a column are close: a label over the card above would change its look,
                # and locate.still_there would drop that card's frame.
                if any(label.intersects(o.rect.translated(-self.origin))
                       for o in self.marks if o is not m):
                    continue
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(m.color))
            p.drawRoundedRect(label, 4, 4)
            p.setPen(QColor("#101010"))
            p.drawText(label, Qt.AlignmentFlag.AlignCenter, m.text)
        p.end()
