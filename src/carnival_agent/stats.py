"""Relic statistics for Midway of Madness: download, cache, rank."""

import json
import logging
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

STATS_URL = "https://midwaywiki.com/api/stats/item_winrates.json"
# Pseudo-count for shrinking low-sample winrates toward the hero baseline.
PRIOR_GAMES = 500

_HERO_NAMES = {
    "npc_dota_hero_windrunner": "Windranger",
    "npc_dota_hero_shredder": "Timbersaw",
    "npc_dota_hero_bex": "Bex & Bogg",
    "npc_dota_hero_keeper_of_the_light": "Keeper of the Light",
}
_ITEM_PREFIXES = ("item_dark_carnival_", "item_dc_", "item_")


def hero_name(hero_id: str) -> str:
    """Human-readable hero name from an npc id."""
    if hero_id in _HERO_NAMES:
        return _HERO_NAMES[hero_id]
    return hero_id.removeprefix("npc_dota_hero_").replace("_", " ").title()


def relic_name(item_id: str) -> str:
    """Human-readable relic name from an item id."""
    for prefix in _ITEM_PREFIXES:
        if item_id.startswith(prefix):
            item_id = item_id[len(prefix):]
            break
    return item_id.replace("_", " ").title()


@dataclass(frozen=True)
class RelicScore:
    item_id: str
    name: str
    games: int
    winrate: float
    pickrate: float
    score: float  # shrunk winrate, %


class Stats:
    def __init__(self, data: dict) -> None:
        self.fetched_at: str = data.get("fetched_at", "?")
        self._heroes: dict = data.get("heroes", {})

    @property
    def hero_ids(self) -> list[str]:
        return sorted(self._heroes, key=hero_name)

    @property
    def relic_ids(self) -> list[str]:
        """Every relic seen in any hero's top list."""
        ids = {r["item_id"] for h in self._heroes.values() for r in h.get("top_relics", [])}
        return sorted(ids)

    def base_winrate(self, hero_id: str | None) -> float:
        return float((self._heroes.get(hero_id or "") or {}).get("sample_winrate", 0.0))

    def rank(self, hero_id: str, offered: list[str] | None = None,
             source: str = "top_relics") -> list[RelicScore]:
        """Items for a hero, best first. `offered` limits the list to on-screen choices.

        source: "top_relics" (antiques only) or "item_stats" (every item the hero ended with).
        """
        hero = self._heroes.get(hero_id)
        if not hero:
            return []
        base = hero.get("sample_winrate", 0.0)
        rows = []
        entries = list(hero.get(source, []))
        shard = hero.get("shard")
        if source == "item_stats" and shard:  # consumed on use, so the wiki keeps it apart
            # A row in the list itself counts only the few runs that ended with it unused.
            entries = [r for r in entries if r["item_id"] != "item_aghanims_shard"]
            entries.append({"item_id": "item_aghanims_shard", **shard,
                            "wins": shard["games"] * shard["winrate"] / 100})
        for r in entries:
            if offered is not None and r["item_id"] not in offered:
                continue
            score = (r["wins"] + PRIOR_GAMES * base / 100) / (r["games"] + PRIOR_GAMES) * 100
            rows.append(RelicScore(r["item_id"], relic_name(r["item_id"]), r["games"],
                                   r["winrate"], r["pickrate"], round(score, 2)))
        return sorted(rows, key=lambda x: x.score, reverse=True)


def load(cache_file: Path) -> Stats:
    """Fresh stats from the web; falls back to the cached copy when offline."""
    try:
        req = urllib.request.Request(STATS_URL, headers={"User-Agent": "carnival-agent"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
        data = json.loads(raw)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(raw)
        return Stats(data)
    except (OSError, ValueError) as e:
        logger.warning("Stats download failed (%s), using cache", e)
    if cache_file.exists():
        return Stats(json.loads(cache_file.read_text(encoding="utf-8")))
    return Stats({})
