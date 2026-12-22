"""Screen geometry on drawn 3440x1440 and 1920x1080 screens (no real screenshots needed)."""

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from carnival_agent import locate


def _icon(a: str, b: str) -> QImage:
    img = QImage(88, 64, QImage.Format.Format_RGB32)
    img.fill(QColor(a))
    p = QPainter(img)
    p.fillRect(20, 10, 30, 40, QColor(b))
    p.end()
    return img


SHARD, AXE = _icon("#102060", "#80c0ff"), _icon("#402010", "#e0d0c0")


@pytest.fixture(params=[(3440, 1440), (1920, 1080)])
def screen(request):
    img = QImage(*request.param, QImage.Format.Format_RGB32)
    img.fill(QColor("#1b1430"))
    return img


def _draw(img, x, y, w, h, what):
    p = QPainter(img)
    r = locate.rect(img, x, y, w, h)
    if isinstance(what, QImage):
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(r, what)
    else:
        p.fillRect(r, QColor(what))
    p.end()


def test_shop_items_in_a_column_and_in_the_limited_offer(screen):
    _draw(screen, 18, 222, 36, 26, AXE)
    _draw(screen, 206, 212, 36, 26, SHARD)
    found = locate.shop_items(screen, {"axe": AXE, "shard": SHARD,
                                       "absent": _icon("#00a000", "#ff00ff")})
    assert set(found) == {"axe", "shard"}
    assert found["axe"].contains(locate.rect(screen, 18, 222, 36, 26).center())
    assert found["shard"].contains(locate.rect(screen, 206, 212, 36, 26).center())


def test_ability_slots_and_plus(screen):
    assert locate.ability_slots(screen) is None  # no HUD, no frames
    _draw(screen, -138, 616, 226, 18, "#40a030")  # health bar of a hero with five slots
    slots = locate.ability_slots(screen)
    assert slots.basic[0].left() < slots.basic[1].left() < slots.ultimate.left()
    assert not locate.can_level(screen, slots.basic[1])
    _draw(screen, -138 + 25 + 35.2, 548, 30, 20, "#a28e50")
    assert [locate.can_level(screen, s) for s in slots.basic] == [False, True, False]


@pytest.mark.parametrize("health", [1.0, 0.75, 0.15])
def test_ability_slots_of_a_wounded_hero(screen, health):
    # Colours and size of the bar are from a real match.
    _draw(screen, -138, 616, 226, 18, "#222c14")
    _draw(screen, -138, 616, 226 * health, 18, "#50a030")
    slots = locate.ability_slots(screen)
    want = locate.rect(screen, -138 + 26.7 + 4 * 35.1, 574, 29, 29)
    assert abs(slots.ultimate.left() - want.left()) <= 2


def test_four_abilities_have_bigger_icons(screen):
    # Legion Commander, measured at 3440x1440: Q starts at 1493 px, W at 1580, R at 1756.
    _draw(screen, -130, 616, 210, 18, "#40a030")
    slots = locate.ability_slots(screen)
    u = screen.height() / 1440
    for slot, x in zip((*slots.basic, slots.ultimate), (1493, 1580, 1668, 1756), strict=True):
        assert abs(slot.left() - (screen.width() / 2 + (x - 1720) * u)) <= 3
        assert abs(slot.width() - 74 * u) <= 2


def test_card_with_an_augment_is_framed_whole(screen):
    _draw(screen, 18, 222, 36, 26, AXE)
    assert locate.shop_items(screen, {"axe": AXE})["axe"].height() <= 40 * screen.height() / 656
    _draw(screen, 12, 308, 158, 1.5, "#9b8a6b")  # the golden bottom edge of a tall card
    bottom = locate.shop_items(screen, {"axe": AXE})["axe"].bottom()
    assert abs(bottom - 309 * screen.height() / 656) <= 3


def test_frame_does_not_stretch_over_the_next_card(screen):
    # The card's own bottom edge is not recognised; golden top and bottom of the next one are.
    _draw(screen, 18, 222, 36, 26, AXE)
    _draw(screen, 12, 262, 158, 1.5, "#9b8a6b")
    _draw(screen, 12, 298, 158, 1.5, "#9b8a6b")
    found = locate.shop_items(screen, {"axe": AXE})["axe"]
    assert found.height() <= 40 * screen.height() / 656


def test_highlight_disappears_with_its_target(screen):
    r = locate.rect(screen, 12, 200, 158, 37)
    _draw(screen, 18, 205, 36, 26, SHARD)
    look, light = locate.thumbnail(screen, r), locate.brightness(screen, r)
    assert locate.still_there(screen, r, look, light)
    closed = QImage(screen.size(), QImage.Format.Format_RGB32)
    closed.fill(QColor("#305030"))
    assert not locate.still_there(closed, r, look, light)


def test_reward_cards(screen):
    cards = [locate.reward_card(screen, i, 3) for i in range(3)]
    assert all(isinstance(c, QRect) for c in cards) and not cards[0].intersects(cards[1])
    assert locate.reward_card(screen, 0, 2) is None  # unknown layout: no wrong frame
