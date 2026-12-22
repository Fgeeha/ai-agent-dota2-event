"""Dota 2 Game State Integration: config installer and local listener.

GSI is Valve's official feed of game state over HTTP; it needs the Steam
launch option `-gamestateintegration` and gives us the hero, gold and inventory.
"""

import json
import logging
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

logger = logging.getLogger(__name__)

PORT = 53071
MAX_BODY = 1 << 20
CFG_NAME = "gamestate_integration_carnival_agent.cfg"
CFG_BODY = f'''"Carnival Agent"
{{
  "uri"       "http://127.0.0.1:{PORT}/"
  "timeout"   "5.0"
  "buffer"    "0.1"
  "throttle"  "0.5"
  "heartbeat" "10.0"
  "data"
  {{
    "provider" "1"
    "map"      "1"
    "player"   "1"
    "hero"     "1"
    "items"    "1"
  }}
}}
'''


def steam_libraries() -> list[Path]:
    """Steam library roots on this machine (Windows registry + libraryfolders.vdf)."""
    if sys.platform != "win32":
        return []
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return []
    libs = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text(encoding="utf-8", errors="ignore")
        libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    return libs


def find_dota(libraries: list[Path]) -> Path | None:
    for lib in libraries:
        dota = lib / "steamapps" / "common" / "dota 2 beta"
        if (dota / "game" / "dota").is_dir():
            return dota
    return None


def dota_language(dota: Path | None) -> str | None:
    """Steam language name ("russian", "english", ...) Dota runs in, if it can be found.

    Dota's own choice lives in its app manifest; without one Dota follows the Steam client.
    """
    if dota:
        manifest = dota.parent.parent / "appmanifest_570.acf"
        if manifest.exists():
            text = manifest.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'"language"\s+"([^"]+)"', text)
            if m:
                return m.group(1)
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                return str(winreg.QueryValueEx(key, "Language")[0]) or None
        except OSError:
            pass
    return None


def install_config(dota: Path) -> Path:
    """Write our GSI config into the Dota folder (idempotent)."""
    target = dota / "game" / "dota" / "cfg" / "gamestate_integration" / CFG_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_text(encoding="utf-8") != CFG_BODY:
        target.write_text(CFG_BODY, encoding="utf-8")
    return target


@dataclass(frozen=True)
class GameState:
    hero: str | None = None
    gold: int | None = None
    items: tuple[str, ...] = ()  # item ids in inventory slots


def hero_from_state(state: dict) -> str | None:
    name = (state.get("hero") or {}).get("name")
    return name if isinstance(name, str) and name.startswith("npc_dota_hero_") else None


def parse_state(state: dict) -> GameState:
    gold = (state.get("player") or {}).get("gold")
    slots = state.get("items") or {}
    items = tuple(v["name"] for k, v in sorted(slots.items())
                  if k.startswith("slot") and isinstance(v, dict)
                  and str(v.get("name", "empty")).startswith("item_"))
    return GameState(hero_from_state(state), gold if isinstance(gold, int) else None, items)


def serve(on_state: Callable[[GameState], None]) -> ThreadingHTTPServer:
    """Start a localhost listener in a daemon thread; calls on_state when the state changes."""
    last: list[GameState | None] = [None]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= MAX_BODY:
                try:
                    state = parse_state(json.loads(self.rfile.read(length)))
                except (ValueError, AttributeError):
                    state = None
                if state and state.hero and state != last[0]:
                    last[0] = state
                    on_state(state)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:  # silence per-request logs
            pass

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
