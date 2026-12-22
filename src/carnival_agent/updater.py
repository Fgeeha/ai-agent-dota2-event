"""Self-update: compare the running version with the latest GitHub release tag (vX.Y.Z)."""

import json
import logging
import re
import subprocess
import sys
import urllib.request
import webbrowser
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

logger = logging.getLogger(__name__)

REPO = "Fgeeha/ai-agent-dota2-event"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
TIMEOUT = 15


@dataclass(frozen=True)
class Update:
    version: str
    page_url: str
    msi_url: str | None


def current_version() -> str:
    try:
        return metadata.version("carnival-agent")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.3' -> (1, 2, 3); anything that is not a plain release tag -> ()."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", text.strip())
    return tuple(int(p) for p in m.group(1).split(".")) if m else ()


def check(current: str, url: str = LATEST_URL) -> Update | None:
    """Return the latest release if it is newer than `current`; None on any failure."""
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "carnival-agent"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.load(resp)
        tag = data["tag_name"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        logger.warning("Update check failed: %s", e)
        return None
    latest = parse_version(tag)
    if not latest or latest <= parse_version(current):
        return None
    msi = next((a["browser_download_url"] for a in data.get("assets", [])
                if a.get("name", "").endswith(".msi")), None)
    return Update(tag.lstrip("v"), data.get("html_url", ""), msi)


def install(update: Update, dest_dir: Path) -> bool:
    """Download the MSI and start the installer. False = opened the release page instead.

    The caller must quit right after True so the installer can replace the exe.
    """
    if sys.platform != "win32" or not update.msi_url:
        webbrowser.open(update.page_url)
        return False
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"CarnivalAgent-{update.version}.msi"
    req = urllib.request.Request(update.msi_url, headers={"User-Agent": "carnival-agent"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        path.write_bytes(resp.read())
    subprocess.Popen(["msiexec", "/i", str(path), "/passive"])
    return True
