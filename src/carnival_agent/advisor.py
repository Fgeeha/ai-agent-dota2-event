"""Deterministic advice: which card to take, what to buy, what to save gold for.

Inputs are what the agent read off the screen (screen type + card names); every judgement
comes from the wiki catalog (who a souvenir is made for, attack vs spell scaling) and the
midwaywiki winrates, so the verdict does not depend on how smart the model is.
"""

from dataclasses import dataclass, replace
from statistics import median

from .catalog import ANY, MAGIC, PHYS, Catalog, Entry
from .i18n import Msg
from .stats import Stats

SCREENS = ("souvenir", "antique", "shop", "none")
_DAMAGE = {PHYS: Msg("dmg_phys"), MAGIC: Msg("dmg_magic")}
SAVE_TARGETS = 3
MIN_TARGET_COST = 2000  # cheaper items are components, not something worth saving for
PEER_COST = 1.4  # items within this cost factor are compared with each other
AUGMENT_SURCHARGE = 1000  # an item sold with an augment socketed costs up to this much more
GOLD_PER_POINT = 300  # how much longer a build may take for one more point of winrate
WEAK = -3.0  # points of winrate below same-cost items: not worth building
SAVE_GOLD = 800  # about one early round of income: an item this close is worth waiting for...
SAVE_POINTS = 5.0  # ...if its winrate is this much better than what the gold buys now


@dataclass(frozen=True)
class Option:
    name: str
    score: float
    notes: tuple[Msg, ...]
    best: bool = False
    group: str = ""  # i18n key of the section title in the overview
    fit: int = 0  # +1 matches the build, -1 works against it
    id: str = ""  # catalog id, for the icon


@dataclass(frozen=True)
class Advice:
    screen: str
    hero_id: str | None
    build: str
    headline: Msg
    options: tuple[Option, ...] = ()
    save_for: tuple[str, ...] = ()  # item ids
    skills: tuple[str, ...] = ()  # basic abilities, the one to max first goes first
    ultimate: str = ""
    buy: tuple[str, ...] = ()  # shop: ids on sale worth buying right now
    card: tuple[int, int] | None = None  # souvenir: (place of the chosen card, cards shown)
    plan: Msg | None = None  # what to do with the gold left after the headline purchase


def hero_build(stats: Stats, catalog: Catalog, hero: str | None,
               inventory: tuple[str, ...] = ()) -> str:
    """Physical or magical: from the items the player holds, else from the hero's winning items."""
    # Loose components don't count: Blades of Attack may well become Phase Boots on a caster.
    ids = [e.id for e in (catalog.resolve(i) for i in inventory)
           if e and (e.recipes or e.kind != "item")]
    # Boots and other neutral items say nothing about the build, so they don't hide the stats.
    top = [r.item_id for r in stats.rank(hero, source="top_items")[:8]] if hero else []
    for source in (ids, top):
        kinds = [catalog.entries[i].damage for i in source if i in catalog.entries]
        phys, magic = kinds.count(PHYS), kinds.count(MAGIC)
        if phys != magic:
            return PHYS if phys > magic else MAGIC
    return ANY


def skill_order(hero: str | None, build: str, catalog: Catalog) -> tuple[tuple[str, ...], str]:
    """(basic abilities to max, first one first; ultimate).

    Nobody publishes skill orders for the event, so this is an estimate from the ability
    numbers: damage of the build's type first, then the damage each level adds.
    """
    if hero == "npc_dota_hero_invoker":
        return (), ""  # orbs are levelled for combinations, damage numbers don't describe them
    skills = catalog.skills.get(hero or "", ())
    ultimate = next((s.name for s in skills if s.ultimate), "")

    def key(s) -> tuple[int, float]:
        fits = s.damage != ANY and build in (ANY, s.damage)
        return (1 if fits else 0, s.gain)

    basic = sorted((s for s in skills if not s.ultimate), key=key, reverse=True)
    return tuple(s.name for s in basic[:3]), ultimate


def _with_skills(a: Advice, catalog: Catalog) -> Advice:
    skills, ultimate = skill_order(a.hero_id, a.build, catalog)
    return replace(a, skills=skills, ultimate=ultimate)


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
    return Option(e.name, fit * 2 + delta, (note, bnote), fit=delta, id=e.id)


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
    return Option(e.name, score, tuple(notes), fit=delta, id=e.id)


def _mark_best(options: list[Option]) -> tuple[Option, ...]:
    if not options:
        return ()
    # Off-build cards never win while an on-build or neutral one is offered.
    best = max(options, key=lambda o: (o.fit >= 0, o.score))
    out = sorted(options, key=lambda o: (o is best, o.fit >= 0, o.score), reverse=True)
    return tuple(replace(o, best=o is best) for o in out)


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


def _missing(e: Entry, inventory: tuple[str, ...],
             catalog: Catalog) -> tuple[int, list[str], tuple[str, ...]]:
    """(gold still needed to build it, components not owned yet, inventory left after that),
    for the closest recipe."""
    best = (e.cost, list(e.recipes[0]) if e.recipes else [], inventory)
    for recipe in e.recipes:
        left, need, cost = list(inventory), [], e.cost
        for part in recipe:
            if part in left:
                left.remove(part)
                cost -= catalog.entries[part].cost if part in catalog.entries else 0
            else:
                need.append(part)
        if cost < best[0]:
            best = (cost, need, tuple(left))
    return best


def _price(e: Entry, shown: int | None) -> int:
    """The on-screen price (discounts, surcharges) unless it is an obvious misreading."""
    return shown if shown and 0.5 * e.cost <= shown <= e.cost + AUGMENT_SURCHARGE \
        else e.cost


def _shop(names: list[str], builds: list[str], prices: dict[str, int | None], hero: str,
          build: str, stats: Stats, catalog: Catalog, gold: int | None,
          inventory: tuple[str, ...]) -> Advice | None:
    """What to spend the gold on; None if no finished item was recognised.

    Winrates are of items held at the end of a run, so cheap ones always look bad. Each item is
    therefore compared with items of similar cost on the same hero, never with its own parts.
    """
    rows = {r.item_id: r for r in stats.rank(hero, source="item_stats")}
    offers = [(e, prices.get(n)) for n in names if (e := catalog.resolve(n, "item"))]
    on_sale = {e.id: _price(e, shown) for e, shown in offers if e.kind == "item"}
    columns = [e for n in builds if (e := catalog.resolve(n, "item"))]
    # Limited offers are finished items too; some, like the Shard, have no recipe.
    # Bare components are dropped even from the columns, where the model may misplace them.
    items = {e.id: e for e in columns + [e for e, _ in offers]
             if e.kind == "item" and (e.recipes or e.id not in catalog.components)}

    def to_build(e: Entry, owned: tuple[str, ...]) -> tuple[int, list[str]]:
        cost, need, _ = _missing(e, owned, catalog)
        cost += sum(on_sale[p] - catalog.entries[p].cost for p in need if p in on_sale)
        if on_sale.get(e.id, cost + 1) <= cost:
            return on_sale[e.id], []  # sold whole for less: its parts would be wasted gold
        return cost, need

    ranked = []  # (entry, option, gold needed, missing parts)
    for e in items.values():
        cost, need = to_build(e, inventory)
        peers = [r.score for i, r in rows.items() if (p := catalog.entries.get(i)) and p.cost
                 and e.cost / PEER_COST <= p.cost <= e.cost * PEER_COST]
        fit, bnote = _build_fit(e, build)
        row = rows.get(e.id)
        value = round(row.score - median(peers), 1) + 0.0 if row else WEAK
        notes = [Msg("vs_peers", (value,)) if row else Msg("no_stats"), bnote,
                 Msg("to_build", (cost,))]
        if gold is not None and cost > gold:
            notes.append(Msg("gold_short", (cost - gold,)))
        ranked.append((e, Option(e.name, value, tuple(notes), fit=fit, id=e.id), cost, need))
    if not ranked:
        return None

    good = [x for x in ranked if x[1].fit >= 0 and x[1].score > WEAK]
    ready = [x for x in good if gold is None or x[2] <= gold]
    pick = max(ready, key=lambda x: x[1].score) if ready else None
    # A much better item just out of reach: anything bought now, even parts, only delays it.
    near = [x for x in good if gold is not None and gold < x[2] <= gold + SAVE_GOLD
            and x[1].score >= 0]
    want = max(near, key=lambda x: x[1].score) if near else None
    if want and pick and want[1].score < pick[1].score + SAVE_POINTS:
        want = None
    if want:  # a finished part of it is no delay: it gives its own strength until then
        pick = max((x for x in ready if x[0].id in want[3]), key=lambda x: x[1].score,
                   default=None)
    left = None if gold is None else gold - (pick[2] if pick else 0)
    owned = inventory
    if pick:  # the purchase may be a part of the next item, and may use up owned parts
        whole = pick[0].id in on_sale
        owned = (inventory if whole else _missing(pick[0], inventory, catalog)[2]) + (pick[0].id,)
    # Then the closest unfinished item (it gives its strength sooner), unless a better one
    # costs only a little more.
    later = sorted(((e, o, *to_build(e, owned)) for e, o, _, _ in
                    (x for x in good if x is not pick)),
                   key=lambda x: (want is None or x[0] is not want[0],
                                  x[2] - GOLD_PER_POINT * x[1].score))
    # Parts tie the gold up, so never start an item that is worse than its peers. One that is
    # already half built is worth finishing, and one within reach is worth waiting for.
    reach = left or 0
    startable = [x for x in later
                 if x[1].score >= 0 or x[2] <= reach or x[2] <= x[0].cost / 2]
    later = [x for x in later if x in startable or x[2] <= reach + SAVE_GOLD]
    parts: list[Entry] = []
    goal = None
    if left is not None:
        for x in startable:
            if want and x[0] is not want[0]:
                break
            rest, chosen = left, []
            if on_sale.get(x[0].id, left + 1) <= left:
                goal = x[0]  # sold whole and affordable: no need to collect its parts
                break
            for part in x[3]:
                if on_sale.get(part, rest + 1) <= rest:
                    rest -= on_sale[part]
                    chosen.append(catalog.entries[part])
            if chosen or x[2] <= left:
                parts, goal = chosen, x[0]
                break
            if x is later[0] and x[2] <= min(x[0].cost / 2, left + SAVE_GOLD):
                break  # nearly finished: don't spend its gold on parts of something else
    parts_text = ", ".join(p.name for p in parts)
    targets = tuple(e.id for e, _ in
                    _save_targets(hero, build, set(items), stats, catalog))
    plan = None
    if pick:
        headline = Msg("buy", (pick[0].name,))
        if goal:
            plan = Msg("then_parts", (left, parts_text, goal.name)) if parts else \
                Msg("then_item", (left, goal.name))
    elif goal:
        headline = Msg("start", (goal.name, parts_text))
    elif later:
        headline = Msg("save", (later[0][0].name,))
    else:
        headline = Msg("skip_shop")
    now = [] if pick is None else [pick[0].id] if pick[0].id in on_sale else \
        [p for p in pick[3] if p in on_sale]
    now += [p.id for p in parts]
    if goal and not parts and goal.id in on_sale:
        now.append(goal.id)
    best = pick[0] if pick else goal
    ranked.sort(key=lambda x: (x[0] is best, x[1].fit >= 0, x[1].score), reverse=True)
    options = [replace(o, best=e is best) for e, o, _, _ in ranked]
    options += [Option(e.name, float("-inf"), (Msg("augment"),) + (
        (Msg("gold_short", (shown - gold,)),) if shown and gold is not None and shown > gold
        else ()), id=e.id) for e, shown in offers if e.kind == "souvenir"]
    return Advice("shop", hero, build, headline, tuple(options), targets, plan=plan,
                  buy=tuple(dict.fromkeys(now)))


def overview(hero: str | None, build: str, stats: Stats, catalog: Catalog) -> Advice:
    """No choice on screen: what to aim for with this hero."""
    if not hero:
        return Advice("none", None, build, Msg("no_hero"))
    hname = catalog.hero_names.get(hero, hero)
    opts = [Option(catalog.entries[r.item_id].name if r.item_id in catalog.entries else r.name,
                   r.score, (Msg("winrate_short", (r.winrate,)),), group="sec_antiques",
                   id=r.item_id)
            for r in stats.rank(hero)[:3]]
    pool = catalog.pools.get(hero, {})
    souvenirs = [_souvenir(catalog.entries[i], hero, build, catalog)
                 for i in pool.get("souvenirs", frozenset()) if i in catalog.entries]
    opts += [replace(o, group="sec_souvenirs")
             for o in sorted(souvenirs, key=lambda o: (-o.score, o.name))[:3]]
    targets = _save_targets(hero, build, set(), stats, catalog)
    return _with_skills(
        Advice("none", hero, build, Msg("overview", (hname, Msg(build))), tuple(opts),
               tuple(e.id for e, _ in targets)), catalog)


def evaluate(screen: str, names: list[str], hero: str | None, build: str | None,
             stats: Stats, catalog: Catalog, gold: int | None = None,
             builds: list[str] | None = None, prices: dict[str, int | None] | None = None,
             inventory: tuple[str, ...] = ()) -> Advice:
    """Score the cards on screen and pick one, or say how to spend the gold in the shop.

    builds: finished items the shop offers to assemble; prices: on-screen price per name.
    """
    kind = {"souvenir": "souvenir", "antique": "antique", "shop": "item"}.get(screen)
    if kind is None:
        return overview(hero, build or hero_build(stats, catalog, hero), stats, catalog)
    found = [(n, catalog.resolve(n, kind)) for n in names]
    hero = hero or catalog.guess_hero([e.id for _, e in found if e])
    build = build or hero_build(stats, catalog, hero)
    if screen == "shop" and hero:
        advice = _shop(names, builds or [], prices or {}, hero, build, stats, catalog, gold,
                       inventory)
        if advice:
            return _with_skills(advice, catalog)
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
        return _with_skills(Advice(screen, hero, build, Msg("unreadable"), marked), catalog)
    best = next(o for o in marked if o.best)
    headline, save_for = Msg("take", (best.name,)), tuple[str, ...]()
    if screen == "shop" and hero:
        targets = _save_targets(hero, build, {e.id for _, e in found if e}, stats, catalog)
        save_for = tuple(e.id for e, _ in targets)
        if targets and (best.fit < 0 or best.score < targets[-1][1]):
            headline = Msg("save", (targets[0][0].name,))
            marked = tuple(replace(o, best=False) for o in marked)
        else:
            headline = Msg("buy", (best.name,))
    card = next(((i, len(found)) for i, (_, e) in enumerate(found)
                 if screen == "souvenir" and e and e.id == best.id), None)
    return _with_skills(Advice(screen, hero, build, headline, marked, save_for, card=card),
                        catalog)
