"""Icon files from the wiki, downloaded once and kept in the app data dir."""

import logging
import re
import urllib.request
from collections.abc import Iterable
from pathlib import Path

logger = logging.getLogger(__name__)

BASE_URL = "https://midwaywiki.com/"
MAX_BYTES = 1 << 20
# The paths come from a downloaded dataset, so only plain names inside icons/ are accepted.
_MAGIC = {".png": b"\x89PNG", ".webp": b"RIFF"}
_SAFE = re.compile(r"icons/[a-z_]+/[A-Za-z0-9_-]+\.(png|webp)")


class Icons:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._tried: set[str] = set()

    def file(self, path: str | None) -> Path | None:
        """Local file of a dataset icon path, if it is already downloaded."""
        if not path or not _SAFE.fullmatch(path):
            return None
        local = self.folder / path
        return local if local.exists() else None

    def missing(self, paths: Iterable[str | None]) -> list[str]:
        """Icons worth downloading; each is offered once per run, even if it fails."""
        new = [p for p in dict.fromkeys(paths)
               if p and _SAFE.fullmatch(p) and p not in self._tried and not self.file(p)]
        self._tried.update(new)
        return new

    def fetch(self, paths: list[str]) -> bool:
        """Download the icons (worker thread); True if at least one arrived."""
        done = False
        for path in paths:
            try:
                req = urllib.request.Request(BASE_URL + path,
                                             headers={"User-Agent": "carnival-agent"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    raw = resp.read(MAX_BYTES)
                    size = int(resp.headers.get("Content-Length") or len(raw))
                local = self.folder / path
                # Saved files are never downloaded again, so a cut one or an error page must not be.
                if len(raw) != size or not raw.startswith(_MAGIC[local.suffix]):
                    raise OSError("not a complete image")
                local.parent.mkdir(parents=True, exist_ok=True)
                part = local.with_suffix(".part")
                part.write_bytes(raw)
                part.replace(local)  # a half-written file is never shown
                done = True
            except OSError as e:
                logger.warning("Icon %s not loaded: %s", path, e)
        return done
