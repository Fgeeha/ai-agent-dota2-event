"""Renders packaging/icon.svg into the package's icon.ico: uv run python packaging/make_icon.py"""

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
HERE = Path(__file__).resolve().parent
TARGET = HERE.parent / "src" / "carnival_agent" / "icon.ico"


def png(renderer: QSvgRenderer, size: int) -> bytes:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buffer, "PNG")
    return bytes(buffer.data())


def main() -> None:
    app = QGuiApplication([])  # noqa: F841  # Qt needs it to paint
    renderer = QSvgRenderer(str(HERE / "icon.svg"))
    images = [png(renderer, s) for s in SIZES]
    offset = 6 + 16 * len(SIZES)
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    for size, data in zip(SIZES, images, strict=True):
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    TARGET.write_bytes(header + b"".join(images))


if __name__ == "__main__":
    main()
