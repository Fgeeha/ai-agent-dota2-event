"""Where things are on the Dota screen: shop rows, reward cards and ability slots.

Dota's HUD is centred and scales with the screen height, so positions are constants relative
to the centre. They are measured in units of 1/656 of the height (the size of a 3440x1440
screenshot scaled for the model). No model is involved, so this can run every second.
"""

from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage

UNITS = 656.0
_GRID = 12  # icons are compared as 12x12 thumbnails

# Shop: left edges of the item cards in the three columns, and their size.
_COLUMNS, _CARD_W, _CARD_H = (-356, -172, 12), 158, 37
_OFFER = (195, 205, 164, 60)  # the limited offer: x, y, width, height of its card
_ROWS = (172, 500)
_ICON_W, _ICON_H = 36, 26
MATCH = 0.82  # correlation that counts as the same icon

_CARDS = {3: ((-186, 7, 199), 182, 264)}  # number of rewards -> left edges, width, height
_CARDS_Y = 183
_HOVER = 2  # a card under the mouse grows by about this much on each side
_TALL = 100  # a shop card with an augment inside is up to this high

# Ability icons as (size, step, gap from the left end of the health bar to the first one).
# A hero with four abilities gets bigger icons than one with five or more.
_FOUR, _MORE = (33.8, 40.0, 26.4), (29, 35.1, 26.7)
_FOUR_BAR = 218  # a health bar shorter than this belongs to four abilities (210 against 226)
_BAR_Y, _BAR_X = 621, (-200, 160)  # the health bar runs under the ability slots
_SLOT_Y, _PLUS_Y, _PLUS_H = 574, 548, 20


@dataclass(frozen=True)
class Slots:
    basic: tuple[QRect, ...]  # the first three abilities
    ultimate: QRect


def _unit(img: QImage) -> float:
    return img.height() / UNITS


def rect(img: QImage, x: float, y: float, w: float, h: float) -> QRect:
    """Units from the centre line -> pixels of this screenshot."""
    u = _unit(img)
    return QRect(round(img.width() / 2 + x * u), round(y * u), round(w * u), round(h * u))


def thumbnail(img: QImage, r: QRect) -> list[float]:
    """Contrast-normalised colours of a region, so that dimmed icons still match."""
    small = img.copy(r).scaled(_GRID, _GRID, Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation
                               ).convertToFormat(QImage.Format.Format_RGB888)
    v = [c for y in range(_GRID) for c in bytes(small.constScanLine(y))[:3 * _GRID]]
    mean = sum(v) / len(v)
    norm = sum((c - mean) ** 2 for c in v) ** 0.5 or 1.0
    return [(c - mean) / norm for c in v]


def similarity(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _inner(r: QRect) -> QRect:
    dx, dy = r.width() // 8, r.height() // 8
    return r.adjusted(dx, dy, -dx, -dy)


def shop_items(img: QImage, icons: dict[str, QImage]) -> dict[str, QRect]:
    """Item id -> its card in the shop, for the items that are really on sale there."""
    refs = {i: thumbnail(icon, _inner(icon.rect())) for i, icon in icons.items()
            if not icon.isNull()}
    best: dict[str, tuple[float, QRect]] = {}

    def look(x: float, y: float, card: QRect) -> None:
        seen = thumbnail(img, _inner(rect(img, x, y, _ICON_W, _ICON_H)))
        for i, ref in refs.items():
            score = similarity(seen, ref)
            if score > best.get(i, (MATCH, None))[0]:
                best[i] = (score, card)

    for left in _COLUMNS:
        for y in range(*_ROWS, 2):
            for dx in (4, 6):
                look(left + dx, y, rect(img, left, y - 4, _CARD_W, _CARD_H))
    x, y, w, h = _OFFER
    for dy in (4, 6, 8, 10):
        for dx in (9, 11, 13):
            look(x + dx, y + dy, rect(img, x, y, w, h))
    offer = rect(img, x, y, w, h)
    return {i: r if r == offer else _whole_card(img, r) for i, (_, r) in best.items()}


def reward_card(img: QImage, index: int, count: int) -> QRect | None:
    """The index-th card of a souvenir choice; None for a layout we have not seen."""
    layout = _CARDS.get(count)
    if layout is None or not 0 <= index < count:
        return None
    lefts, w, h = layout
    return rect(img, lefts[index] - _HOVER, _CARDS_Y - _HOVER, w + 2 * _HOVER, h + 2 * _HOVER)


def _whole_card(img: QImage, r: QRect) -> QRect:
    """Stretch a shop card down to its golden bottom edge: an augment inside makes it taller."""
    u = _unit(img)
    xs = [r.left() + round(r.width() * k / 24) for k in range(3, 22)]
    for y in range(r.top() + round((_CARD_H - 5) * u), r.top() + round(_TALL * u)):
        if y >= img.height():
            break
        edge = 0
        for x in xs:
            c = img.pixelColor(x, y)
            edge += c.red() > 85 and c.red() > 1.05 * c.green() and c.green() > 1.15 * c.blue()
        if edge > 0.8 * len(xs):
            if _CARD_H + 4 < (y - r.top()) / u < 2 * _CARD_H - 8:
                return r  # too low for a plain card, too high for a tall one: the next card
            return QRect(r.left(), r.top(), r.width(), y - r.top() + round(u))
    return r


def _filled(r: int, g: int, b: int) -> bool:
    return g > 70 and g > 1.4 * r and g > 1.4 * b


def _empty(r: int, g: int, b: int) -> bool:
    """The dark green rest of the health bar of a wounded hero."""
    return g > 35 and g > r and g > 1.3 * b


def _health_bar(img: QImage) -> tuple[int, int] | None:
    """First and last pixel of the health bar, with its empty part: its width gives the slots."""
    row = rect(img, _BAR_X[0], _BAR_Y, _BAR_X[1] - _BAR_X[0], 1)
    gap, longest = 4 * _unit(img), 60 * _unit(img)
    start = last = None
    for x in range(row.left(), row.right()):
        c = img.pixelColor(x, row.top())
        rgb = c.red(), c.green(), c.blue()
        inside = last is not None and x - last <= gap
        # The bar starts with its filled part; only after that does the dark green count.
        if not (_filled(*rgb) or inside and _empty(*rgb)):
            continue
        if not inside:
            if last is not None and last - start > longest:
                break
            start = x
        last = x
    return (start, last) if last is not None and last - start > longest else None


def ability_slots(img: QImage) -> Slots | None:
    """Ability icons, found from the health bar under them; None when there is no HUD."""
    bar = _health_bar(img)
    if bar is None:
        return None
    u = _unit(img)
    left, width = bar[0], (bar[1] - bar[0]) / u
    size, step, pad = _FOUR if width < _FOUR_BAR else _MORE
    count = 4 if width < _FOUR_BAR else round((width - 2 * pad) / step)
    if width < 0.9 * _FOUR_BAR or count > 8:
        return None

    def slot(i: int) -> QRect:
        return QRect(round(left + (pad + i * step) * u), round(_SLOT_Y * u),
                     round(size * u), round(size * u))

    return Slots(tuple(slot(i) for i in range(3)), slot(count - 1))


def can_level(img: QImage, slot: QRect) -> bool:
    """Is the golden "+" shown above this ability?"""
    u = _unit(img)
    r = QRect(slot.left(), round(_PLUS_Y * u), slot.width(), round(_PLUS_H * u))
    small = _inner(r)
    gold = total = 0
    for y in range(small.top(), small.bottom(), max(1, round(u))):
        for x in range(small.left(), small.right(), max(1, round(u))):
            c = img.pixelColor(x, y)
            total += 1
            gold += c.red() > 120 and 0.8 * c.red() < c.green() < c.red() \
                and c.blue() < 0.72 * c.red()
    return total > 0 and gold / total > 0.45


def brightness(img: QImage, r: QRect) -> float:
    c = img.copy(_inner(r)).scaled(1, 1, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation).pixelColor(0, 0)
    return float(c.red() + c.green() + c.blue())


def still_there(img: QImage, r: QRect, look: list[float], light: float) -> bool:
    """Same picture in the same place, and not dimmed the way bought items are."""
    return (similarity(thumbnail(img, r), look) > 0.8 and brightness(img, r) > 0.6 * light)
