"""Screen capture for the agent."""

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QScreen

MAX_SIDE = 1568  # enough for UI text; larger images only cost more tokens


def capture_jpeg(screen: QScreen) -> bytes:
    """Grab a whole screen as a downscaled JPEG (needs borderless/windowed Dota)."""
    img = screen.grabWindow(0).toImage()
    if max(img.width(), img.height()) > MAX_SIDE:
        img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG", 85)
    return bytes(buf.data())
