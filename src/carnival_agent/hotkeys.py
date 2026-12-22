"""User-configurable global hotkeys: stored as Qt key sequences, listened to via pynput."""

import logging
from collections.abc import Callable

from PySide6.QtCore import QSettings

logger = logging.getLogger(__name__)

DEFAULTS = {"scan": "F9", "mode": "F8"}  # action -> Qt portable key sequence
LABELS = {"scan": "Подсказка по экрану", "mode": "Оверлей ⇄ панель"}

_MODIFIERS = {"ctrl": "<ctrl>", "shift": "<shift>", "alt": "<alt>", "meta": "<cmd>"}
_KEYS = {
    "space": "space", "tab": "tab", "esc": "esc", "backspace": "backspace", "return": "enter",
    "enter": "enter", "ins": "insert", "del": "delete", "home": "home", "end": "end",
    "pgup": "page_up", "pgdown": "page_down", "up": "up", "down": "down", "left": "left",
    "right": "right", "pause": "pause", "print": "print_screen", "scrolllock": "scroll_lock",
    "capslock": "caps_lock", "numlock": "num_lock", "menu": "menu",
}


def to_pynput(seq: str) -> str:
    """Qt portable text ("Ctrl+Shift+F9") -> pynput hotkey ("<ctrl>+<shift>+<f9>").

    Raises ValueError for empty sequences, modifier-only ones and unknown keys.
    """
    if seq.strip().endswith("++"):
        raise ValueError("клавиша «+» не поддерживается")  # pynput splits combos on "+"
    *mods, key = seq.strip().split("+")
    parts = []
    for m in mods:
        if m.lower() not in _MODIFIERS:
            raise ValueError(f"неизвестный модификатор «{m}»")
        parts.append(_MODIFIERS[m.lower()])
    k = key.lower()
    if k in _MODIFIERS or not k:
        raise ValueError("нужна клавиша, а не только Ctrl/Shift/Alt")
    if k[0] == "f" and k[1:].isdigit() and 1 <= int(k[1:]) <= 20:
        parts.append(f"<{k}>")
    elif k in _KEYS:
        parts.append(f"<{_KEYS[k]}>")
    elif len(k) == 1:
        parts.append(k)
    else:
        raise ValueError(f"клавиша «{key}» не поддерживается")
    return "+".join(parts)


def load(qs: QSettings) -> dict[str, str]:
    keys = {a: str(qs.value(f"hotkeys/{a}", d)) for a, d in DEFAULTS.items()}
    try:
        validate(keys)
    except ValueError as e:  # broken registry value: fall back instead of losing hotkeys
        logger.warning("Bad hotkeys %s (%s), using defaults", keys, e)
        return dict(DEFAULTS)
    return keys


def save(qs: QSettings, keys: dict[str, str]) -> None:
    for action, seq in keys.items():
        qs.setValue(f"hotkeys/{action}", seq)


def validate(keys: dict[str, str]) -> None:
    combos = [to_pynput(keys[a]) for a in DEFAULTS]
    if len(set(combos)) != len(combos):
        raise ValueError("у двух действий одинаковые клавиши")


def start(keys: dict[str, str], actions: dict[str, Callable[[], None]]):
    """Start a global listener; returns it (call .stop() to replace) or None if unavailable."""
    try:
        from pynput import keyboard
    except ImportError as e:  # no display backend (e.g. headless Linux)
        logger.warning("Global hotkeys unavailable: %s", e)
        return None
    try:
        listener = keyboard.GlobalHotKeys({to_pynput(keys[a]): fn for a, fn in actions.items()})
    except ValueError as e:
        logger.warning("Cannot register hotkeys %s: %s", keys, e)
        return None
    listener.daemon = True
    listener.start()
    return listener
