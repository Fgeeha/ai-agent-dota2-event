"""Deterministic advice: which card to take, what to buy, what to save gold for.

Inputs are what the agent read off the screen (screen type + card names); every judgement
comes from the wiki catalog (who a souvenir is made for, attack vs spell scaling) and the
midwaywiki winrates, so the verdict does not depend on how smart the model is.
"""

from dataclasses import dataclass

from .catalog import ANY, MAGIC, PHYS, Catalog, Entry
from .i18n import Msg
from .stats import Stats

SCREENS = ("souvenir", "antique", "shop", "none")
_DAMAGE = {PHYS: Msg("dmg_phys"), MAGIC: Msg("dmg_magic")}
SAVE_TARGETS = 3
MIN_TARGET_COST = 2000  # cheaper items are components, not something worth saving for


@dataclass(frozen=True)
class Option:
    name: str
    score: float
    notes: tuple[Msg, ...]
    best: bool = False
    group: str = ""  # i18n key of the section title in the overview
    fit: int = 0  # +1 matches the build, -1 works against it


@dataclass(frozen=True)
class Advice:
    screen: str
    hero_id: str | None
    build: str
    headline: Msg
    options: tuple[Option, ...] = ()
    save_for: tuple[str, ...] = ()


def hero_build(stats: Stats, catalog: Catalog, hero: str | None,
               inventory: tuple[str, ...] = ()) -> str:
    """Physical or magical: from the items the player holds, else from the hero's winning items."""
    ids = [e.id for e in (catalog.resolve(i) for i in inventory) if e]
    if not ids and hero:
        ids = [r.item_id for r in stats.rank(hero, source="top_items")[:8]]
    kinds = [catalog.entries[i].damage for i in ids if i in catalog.entries]
    phys, magic = kinds.count(PHYS), kinds.count(MAGIC)
    return PHYS if phys > magic else MAGIC if magic > phys else ANY


def _build_fit(e: Entry, build: str) -> tuple[int, Msg]:
    if e.damage == ANY:
        return 0, Msg("universal")
    if build == ANY:
        return 0, _DAMAGE[e.damage]
    if e.damage == build:
        return 1, Msg("on_build", (_DAMAGE[e.damage],))
    return -1, Msg("off_build", (_DAMAGE[e.damage],))


def _souvenir(e: Entry, hero: str | None, build: str, catalog: Catalog) -> Option:
    if hero is None:
        fit, note = 0, Msg("hero_unknown")
    else:
        hname = catalog.hero_names.get(hero, hero)
        fit, note = (2, Msg("made_for", (hname,))) if hero in e.core else \
            (1, Msg("fits_hero", (hname,))) if hero in e.flex else (0, Msg("not_for", (hname,)))
    delta, bnote = _build_fit(e, build)
    return Option(e.name, fit * 2 + delta, (note, bnote), fit=delta)


def _ranked(e: Entry, hero: str | None, build: str, stats: Stats,
            gold: int | None) -> Option:
    rows = stats.rank(hero, [e.id], "item_stats") if hero else []
    delta, bnote = _build_fit(e, build)
    if rows:
        r = rows[0]
        score, note = r.score, Msg("winrate", (r.winrate, r.games))
    else:
        score, note = stats.base_winrate(hero) - 1, Msg("no_stats")
    notes = [note, bnote]
    if gold is not None and e.cost > gold:
        notes.append(Msg("gold_short", (e.cost - gold,)))
    return Option(e.name, score, tuple(notes), fit=delta)


def _mark_best(options: list[Option]) -> tuple[Option, ...]:
    if not options:
        return ()
    # Off-build cards never win while an on-build or neutral one is offered.
    best = max(options, key=lambda o: (o.fit >= 0, o.score))
    out = sorted(options, key=lambda o: (o is best, o.fit >= 0, o.score), reverse=True)
    return tuple(Option(o.name, o.score, o.notes, o is best, o.group, o.fit) for o in out)


def _save_targets(hero: str, build: str, skip: set[str], stats: Stats,
                  catalog: Catalog) -> list[tuple[Entry, float]]:
    pool = catalog.pools.get(hero, {}).get("items")
    out = []
    for r in stats.rank(hero, source="item_stats"):
        e = catalog.entries.get(r.item_id)
        if (e and e.kind == "item" and e.cost >= MIN_TARGET_COST and e.id not in skip
                and (not pool or e.id in pool) and _build_fit(e, build)[0] >= 0):
            out.append((e, r.score))
        if len(out) == SAVE_TARGETS:
            break
    return out


def overview(hero: str | None, build: str, stats: Stats, catalog: Catalog) -> Advice:
    """No choice on screen: what to aim for with this hero."""
    if not hero:
        return Advice("none", None, build, Msg("no_hero"))
    hname = catalog.hero_names.get(hero, hero)
    opts = [Option(catalog.entries[r.item_id].name if r.item_id in catalog.entries else r.name,
                   r.score, (Msg("winrate_short", (r.winrate,)),), group="sec_antiques")
            for r in stats.rank(hero)[:3]]
    pool = catalog.pools.get(hero, {})
    souvenirs = [_souvenir(catalog.entries[i], hero, build, catalog)
                 for i in pool.get("souvenirs", frozenset()) if i in catalog.entries]
    opts += [Option(o.name, o.score, o.notes, group="sec_souvenirs")
             for o in sorted(souvenirs, key=lambda o: (-o.score, o.name))[:3]]
    targets = _save_targets(hero, build, set(), stats, catalog)
    return Advice("none", hero, build, Msg("overview", (hname, Msg(build))), tuple(opts),
                  tuple(f"{e.name} ({e.cost:,})" for e, _ in targets))


def evaluate(screen: str, names: list[str], hero: str | None, build: str | None,
             stats: Stats, catalog: Catalog, gold: int | None = None) -> Advice:
    """Score the cards on screen and pick one (or tell the player to keep the gold)."""
    kind = {"souvenir": "souvenir", "antique": "antique", "shop": "item"}.get(screen)
    if kind is None:
        return overview(hero, build or hero_build(stats, catalog, hero), stats, catalog)
    found = [(n, catalog.resolve(n, kind)) for n in names]
    hero = hero or catalog.guess_hero([e.id for _, e in found if e])
    build = build or hero_build(stats, catalog, hero)
    options, missing = [], []
    for name, e in found:
        if e is None:
            missing.append(name)
        elif screen == "souvenir":
            options.append(_souvenir(e, hero, build, catalog))
        else:
            options.append(_ranked(e, hero, build, stats, gold))
    marked = _mark_best(options) + tuple(
        Option(n, float("-inf"), (Msg("not_in_db"),)) for n in missing)
    if not options:
        return Advice(screen, hero, build, Msg("unreadable"), marked)
    best = next(o for o in marked if o.best)
    headline, save_for = Msg("take", (best.name,)), tuple[str, ...]()
    if screen == "shop" and hero:
        targets = _save_targets(hero, build, {e.id for _, e in found if e}, stats, catalog)
        save_for = tuple(f"{e.name} ({e.cost:,})" for e, _ in targets)
        if targets and (best.fit < 0 or best.score < targets[-1][1]):
            headline = Msg("save", (targets[0][0].name,))
            marked = tuple(Option(o.name, o.score, o.notes, False, o.group, o.fit)
                           for o in marked)
        else:
            headline = Msg("buy", (best.name,))
    return Advice(screen, hero, build, headline, marked, save_for)
