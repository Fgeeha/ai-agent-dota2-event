"""Screen capture for the agent."""

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QScreen

MAX_SIDE = 1568  # enough for UI text; larger images only cost more tokens


def capture(screen: QScreen) -> QImage:
    """Grab a whole screen (needs borderless/windowed Dota)."""
    return screen.grabWindow(0).toImage()


def to_jpeg(img: QImage) -> bytes:
    """Downscaled JPEG for the model."""
    if max(img.width(), img.height()) > MAX_SIDE:
        img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG", 85)
    return bytes(buf.data())
