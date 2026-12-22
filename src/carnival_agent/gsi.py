"""Dota 2 Game State Integration: config installer and local listener.

GSI is Valve's official feed of game state over HTTP; it needs the Steam
launch option `-gamestateintegration` and gives us the current hero.
"""

import json
import logging
import re
import sys
import threading
from collections.abc import Callable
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


def install_config(dota: Path) -> Path:
    """Write our GSI config into the Dota folder (idempotent)."""
    target = dota / "game" / "dota" / "cfg" / "gamestate_integration" / CFG_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_text(encoding="utf-8") != CFG_BODY:
        target.write_text(CFG_BODY, encoding="utf-8")
    return target


def hero_from_state(state: dict) -> str | None:
    name = (state.get("hero") or {}).get("name")
    return name if isinstance(name, str) and name.startswith("npc_dota_hero_") else None


def serve(on_hero: Callable[[str], None]) -> ThreadingHTTPServer:
    """Start a localhost listener in a daemon thread; calls on_hero when the hero changes."""
    last: list[str | None] = [None]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= MAX_BODY:
                try:
                    hero = hero_from_state(json.loads(self.rfile.read(length)))
                except ValueError:
                    hero = None
                if hero and hero != last[0]:
                    last[0] = hero
                    on_hero(hero)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:  # silence per-request logs
            pass

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
