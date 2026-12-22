"""Event catalog from the midwaywiki dataset: souvenirs, antiques, shop items, hero pools.

The wiki ships one JSON per language with every souvenir/item description, the heroes each
souvenir is made for (`heroes_core` / `heroes_flex`) and the per-hero offer pools.
"""

import json
import logging
import re
import urllib.request
from dataclasses import dataclass, replace
from difflib import get_close_matches
from pathlib import Path

logger = logging.getLogger(__name__)

DATA_PAGE = "https://midwaywiki.com/souvenirs"  # references the current hashed dataset URL
_DATA_URL = re.compile(r"https://[^\"']+/assets/data-en-[0-9a-f]+\.json")

PHYS, MAGIC, ANY = "phys", "magic", "any"
_PHYS_GROUPS = {"weapons", "weapons_armor"}
_MAGIC_GROUPS = {"magics"}
_NEUTRAL_GROUPS = {"defense", "support"}  # survival/utility: fits any build
# ponytail: keyword heuristic for attack vs spell scaling; a hand-made tag table if it misfires.
_PHYS_WORDS = re.compile(r"\b(attack\w*|critical|crit|evasion|lifesteal|physical)\b", re.I)
_MAGIC_WORDS = re.compile(r"\b(spell\w*|abilit\w*|magic\w*|mana|cooldowns?|cast\w*)\b", re.I)
_ANY_BUILD = {"item_aghanims_shard"}  # upgrades the hero's own ability, whatever the build
_DEFENSIVE = re.compile(r"\b(magic|spell)\w*\s+(immun\w*|resist\w*|block\w*|shield\w*)", re.I)


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    kind: str  # souvenir | antique | item | special
    cost: int
    damage: str  # phys | magic | any
    core: frozenset[str] = frozenset()  # souvenirs: heroes it is built for
    flex: frozenset[str] = frozenset()  # souvenirs: heroes it also works on
    recipes: tuple[tuple[str, ...], ...] = ()  # items: alternative component lists


@dataclass(frozen=True)
class Skill:
    name: str
    ultimate: bool
    damage: str  # phys | magic | any (no damage of its own)
    gain: float  # damage per second of cooldown added from the first to the last level
    slot: int = 0  # 1-based place among the hero's abilities


def _numbers(value: object) -> list[float]:
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", str(value or ""))]


_NOT_LEVELLED = re.compile(r"NOT_LEARNABLE|HIDDEN")
_PASSIVE_COOLDOWN = 2.0  # passives have none: assume they matter about once per attack or two


def _skill(a: dict) -> Skill | None:
    """A levelled ability, or None for innate, granted and helper ones."""
    if (a.get("is_innate") or a.get("granted_by") or not a.get("name_en")
            or (_NOT_LEVELLED.search(a.get("behavior") or "") and not a.get("max_level"))):
        return None
    cooldown = _numbers(a.get("cooldown")) or [_PASSIVE_COOLDOWN]
    gain = 0.0
    for s in a.get("stats") or []:
        v = _numbers(s.get("value"))
        if s.get("is_damage") and len(v) > 1 and "%" not in str(s.get("value")):
            gain = max(gain, v[-1] / max(cooldown[-1], 1) - v[0] / max(cooldown[0], 1))
    kind = a.get("damage_type") or ""
    damage = PHYS if "PHYSICAL" in kind else MAGIC if "MAGICAL" in kind or "PURE" in kind else ANY
    ultimate = a.get("slot") == "Ability6" or a.get("max_level") == 3
    slot = int((_numbers(a.get("slot")) or [0])[0])
    return Skill(a["name_en"], ultimate, damage, round(gain, 2), slot)


# Other forms of an ability that is levelled together with them: form id -> main ability id.
_SAME_SKILL = {
    "kez_falcon_rush": "kez_echo_slash",
    "kez_talon_toss": "kez_grappling_claw",
    "kez_shodo_sai": "kez_kazurai_katana",
    "kez_ravens_veil": "kez_raptor_dance",
    "troll_warlord_whirling_axes_melee": "troll_warlord_whirling_axes_ranged",
}


def _skills(abilities: list[dict]) -> tuple[Skill, ...]:
    """Levelled abilities of a hero; two forms of one ability take one point and one place."""
    out: dict[str, Skill] = {}
    for a in abilities:
        s = _skill(a)
        if s is None:
            continue
        key = str(a.get("id") or s.name)
        main = out.get(_SAME_SKILL.get(key, ""))
        if main is None:
            out[key] = s
        elif s.gain > main.gain:  # the stronger form decides how much the levels are worth
            out[_SAME_SKILL[key]] = replace(main, damage=s.damage, gain=s.gain)
    return tuple(out.values())


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-zа-яё]", "", text.lower())


def damage_kind(text: str, group: str = "", ability_names: frozenset[str] = frozenset()) -> str:
    """Does this scale with attacks (phys), with spells (magic) or with neither (any)?"""
    if group in _PHYS_GROUPS:
        return PHYS
    if group in _MAGIC_GROUPS:
        return MAGIC
    if group in _NEUTRAL_GROUPS:
        return ANY
    text = _DEFENSIVE.sub("", text)  # surviving magic is not dealing it
    phys = len(_PHYS_WORDS.findall(text))
    magic = len(_MAGIC_WORDS.findall(text)) + sum(
        1 for a in ability_names if re.search(rf"\b{re.escape(a)}\b", text))
    return PHYS if phys > magic else MAGIC if magic > phys else ANY


class Catalog:
    def __init__(self, data: dict) -> None:
        heroes = data.get("heroes", [])
        self.hero_names = {h["id"]: h.get("name_en", h["id"]) for h in heroes}
        self.pools: dict[str, dict[str, frozenset[str]]] = {
            h["id"]: {k: frozenset(v) for k, v in (h.get("pools") or {}).items()} for h in heroes}
        self.hero_abilities = {h["id"]: frozenset(a["name_en"] for a in h.get("abilities", [])
                                                  if a.get("name_en")) for h in heroes}
        self.skills = {h["id"]: _skills(h.get("abilities", [])) for h in heroes}
        self._ability_ids = {h["id"]: {a["name_en"]: a["id"] for a in h.get("abilities", [])
                                       if a.get("name_en") and a.get("id")} for h in heroes}
        # Entry, hero or ability id -> icon path on the wiki.
        self.icons: dict[str, str] = {
            i: path for kind in ("abilities", "heroes", "souvenirs", "items")
            for i, path in ((data.get("icons") or {}).get(kind) or {}).items()
            if isinstance(path, str)}
        abilities = frozenset().union(*self.hero_abilities.values())
        self.entries: dict[str, Entry] = {}
        for s in data.get("souvenirs", []):
            self.entries[s["id"]] = Entry(
                s["id"], s["name_en"], "souvenir", s.get("cost") or 0,
                damage_kind(s.get("description_en") or "", "", abilities),
                frozenset(s.get("heroes_core", [])), frozenset(s.get("heroes_flex", [])))
        for i in data.get("items", []):
            kind = {"antique": "antique", "normal": "item"}.get(i.get("category"), "special")
            group = i.get("shop_group") or ""
            text = (i.get("description_en") or "") + " " + " ".join(i.get("values") or {})
            self.entries[i["id"]] = Entry(i["id"], i["name_en"], kind, i.get("cost") or 0,
                                          ANY if i["id"] in _ANY_BUILD
                                          else damage_kind(text, group),
                                          recipes=tuple(tuple(v) for v in (
                                              i.get("recipe") or {}).get("variants") or []))
        self.components = frozenset(
            p for e in self.entries.values() for recipe in e.recipes for p in recipe)
        self._by_name: dict[str, list[str]] = {}
        for e in self.entries.values():
            self._by_name.setdefault(_norm(e.name), []).append(e.id)
        self._hero_by_name = {_norm(n): h for h, n in self.hero_names.items()}

    def resolve(self, name: str, kind: str | None = None) -> Entry | None:
        """On-screen card name (any case, OCR-ish typos) -> catalog entry."""
        if name in self.entries:
            return self.entries[name]
        key = _norm(name)
        if key not in self._by_name:
            close = get_close_matches(key, self._by_name, n=1, cutoff=0.8)
            if not close:
                return None
            key = close[0]
        ids = self._by_name[key]
        preferred = [i for i in ids if self.entries[i].kind == kind]
        return self.entries[(preferred or ids)[0]]

    def ability_id(self, hero: str | None, name: str) -> str:
        return self._ability_ids.get(hero or "", {}).get(name, "")

    def resolve_hero(self, name: str | None) -> str | None:
        if not name:
            return None
        if name in self.hero_names:
            return name
        key = _norm(name.removeprefix("npc_dota_hero_"))
        close = get_close_matches(key, self._hero_by_name, n=1, cutoff=0.75)
        return self._hero_by_name[close[0]] if close else None

    def guess_hero(self, ids: list[str]) -> str | None:
        """The only hero whose offer pools contain every given card, if exactly one does."""
        if not ids:
            return None
        fits = [h for h, p in self.pools.items()
                if p and set(ids) <= frozenset().union(*p.values())]
        return fits[0] if len(fits) == 1 else None


def load(cache_file: Path) -> Catalog:
    """Fresh dataset from the wiki; falls back to the cached copy when offline."""
    try:
        headers = {"User-Agent": "carnival-agent"}
        req = urllib.request.Request(DATA_PAGE, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            page = resp.read().decode("utf-8", "replace")
        m = _DATA_URL.search(page)
        if not m:
            raise ValueError("dataset URL not found on the wiki page")
        req = urllib.request.Request(m.group(0), headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
        data = json.loads(raw)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(raw)
        return Catalog(data)
    except (OSError, ValueError) as e:
        logger.warning("Catalog download failed (%s), using cache", e)
    if cache_file.exists():
        return Catalog(json.loads(cache_file.read_text(encoding="utf-8")))
    return Catalog({})
