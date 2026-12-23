"""The screen-reading agent: a screenshot in, a tool-using model, advice out.

The model only reads the screen and calls tools:
  list_heroes    -> hero names, to identify the hero from the screen when GSI is silent
  submit_screen  -> screen type + card names as printed; ends the loop
Local models spend most of the time printing the answer, so it is kept short: the hero comes with
the screenshot instead of a tool call, and shop offers are plain strings.
The verdict itself is computed by `advisor` from the wiki catalog and winrates.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from . import advisor
from .catalog import Catalog, Entry
from .gsi import GameState
from .i18n import tr
from .providers import AgentError, AnthropicProvider, OpenAICompatProvider, Tool
from .stats import Stats

SYSTEM = """You read the player's screen in the Dota 2 event "Midway of Madness" (Dark Carnival).
1. The player's hero is given with the screenshot (it may be unknown).
2. Decide which screen is shown:
   - "souvenir": free souvenir reward cards ("Выберите бесплатный сувенир" / "Choose a souvenir");
   - "antique": choosing an antique;
   - "shop": a big wooden panel with item columns and gold prices ("ЛАВКА" sign, "ВСЕГО" /
     "TOTAL" under each title). It is a shop even if nothing is affordable or some items are dimmed;
   - "none": no cards and no shop panel, only the game world.
3. Copy names exactly as printed (names are in English, e.g. "FLIGHTLESS TACHI").
   - souvenir and antique: put every offered card into cards, leave builds and
     offers empty.
   - shop: leave cards empty. The shop has three columns, each titled with the item it builds
     (the big caption above "ВСЕГО" / "TOTAL"). builds = those three titles, never the parts
     listed under them. offers = all items listed under the first title, then
     all under the second, then all under the third, then the limited offer on the right, one
     short string each: the name and every number of its price line from left to right, e.g.
     "CHAINMAIL 500", or "BUCKLER 425 340" when a crossed-out price stands before the new one.
     Skip items already owned and augment names.
4. If the hero is unknown, identify it from the screen (portrait, hero name, hero-specific ability
   names on the cards) using list_heroes; otherwise leave hero empty.
5. Call submit_screen exactly once. Do not write anything else."""

TOOLS = [
    Tool("list_heroes", "English names of all heroes in the event.",
         {"type": "object", "properties": {}}),
    # The shop fields are required: when optional, small models sometimes leave the offers out.
    Tool("submit_screen", "Final answer: what is on screen. Call once at the end.",
         {"type": "object",
          "properties": {"screen": {"type": "string", "enum": list(advisor.SCREENS)},
                         "cards": {"type": "array", "items": {"type": "string"}},
                         "builds": {"type": "array", "items": {"type": "string"}},
                         "offers": {"type": "array", "items": {"type": "string"}},
                         "hero": {"type": ["string", "null"]}},
          "required": ["screen", "cards", "builds", "offers"]}),
]


@dataclass
class Recommendation:
    advice: advisor.Advice | None = None
    trace: list[str] = field(default_factory=list)  # tool calls, for the log


# "1600", "1,600" and "1 600" are one number, "500 600" are two: no price is below 100.
_NUMBER = r"\d{1,2}[ ,]\d{3}(?!\d)|\d+"
# The number is atomic: a looping model may print "1 600 1 600 ...", and backtracking over the two
# ways to read each of them would hang the app.
_PRICES = re.compile(rf"(?:[\s|/:(,>→–—-]+(?>{_NUMBER})\)?)+$")
_CURRENCY = re.compile(r"(?<=\d)\s*(?:gold|g|золот\w*)\b\.?", re.IGNORECASE)


def _offer(raw: object) -> tuple[str, int | None, int | None]:
    """"BUCKLER 425 340" -> (name, price, old price) as printed, left to right.

    An object with these fields is fine too.
    """
    if isinstance(raw, dict):
        price, old = (p if isinstance(p, int) else None
                      for p in (raw.get("price"), raw.get("old_price")))
        return str(raw.get("name") or ""), price, old
    text = _CURRENCY.sub("", str(raw)).strip()
    found = _PRICES.search(text)
    if not found:
        return text, None, None
    numbers = [int(re.sub(r"\D", "", n)) for n in re.findall(_NUMBER, found.group())]
    return text[:found.start()].strip(), numbers[-1], numbers[0] if len(numbers) > 1 else None


def _second_useful(e: Entry, catalog: Catalog) -> bool:
    """Bare components go into many items, and Vambrace takes two Bracers."""
    if not e.recipes:
        return e.id in catalog.components
    return any(r.count(e.id) > 1 for other in catalog.entries.values() for r in other.recipes)


def make_provider(provider: str, base_url: str, model: str, api_key: str):
    if provider == "anthropic":
        return AnthropicProvider(model, api_key)
    return OpenAICompatProvider(base_url, model, api_key)


def run(provider, stats: Stats, catalog: Catalog, jpeg: bytes,
        game_state: Callable[[], GameState], build: str | None = None) -> Recommendation:
    """build: forced "phys"/"magic", or None to infer it from the inventory and stats."""
    rec = Recommendation()

    def dispatch(name: str, args: dict) -> tuple[object, bool]:
        rec.trace.append(f"{name}({', '.join(f'{k}={v}' for k, v in args.items())})")
        state = game_state()
        if name == "list_heroes":
            return sorted(catalog.hero_names.values()), False
        if name == "submit_screen":
            screen = str(args.get("screen"))
            screen = screen if screen in advisor.SCREENS else "none"
            cards = [str(c) for c in args.get("cards") or []]
            prices: dict[str, int | None] = {}
            for raw in args.get("offers") or []:
                item, price, old = _offer(raw)
                if item:
                    # Local models may swap the current and the crossed-out price. The latter is
                    # the regular one, so if "price" is the catalog cost, the other is current.
                    entry = catalog.resolve(item, "item")
                    # The model does not know the inventory, so owned items are skipped here.
                    if entry and entry.id in state.items and not _second_useful(entry, catalog):
                        continue
                    if old and entry and price == entry.cost:
                        price = old
                    prices[item] = price
            if screen in ("souvenir", "antique") and len(cards) == 1:
                screen = "none"  # one card is no choice: probably a caption of the HUD
            if screen in ("souvenir", "antique"):
                # Small models mix these two up; the catalog knows what the cards are.
                kinds = {e.kind for c in cards if (e := catalog.resolve(c, screen))}
                if screen not in kinds and len(kinds & {"souvenir", "antique"}) == 1:
                    screen = (kinds & {"souvenir", "antique"}).pop()
            if screen == "shop":
                cards += [n for n in prices if n not in cards]
            builds = [str(b) for b in args.get("builds") or []]
            hero = state.hero or catalog.resolve_hero(args.get("hero"))
            forced = build or (advisor.hero_build(stats, catalog, hero, state.items)
                               if hero and state.items else None)
            rec.advice = advisor.evaluate(screen, cards, hero, forced, stats, catalog, state.gold,
                                          builds, prices, state.items)
            return {"headline": tr(rec.advice.headline, "en")}, True
        return {"error": f"unknown tool {name}"}, False

    known = catalog.hero_names.get(game_state().hero or "", "unknown")
    provider.run(SYSTEM, f"Player's hero: {known}. Here is the current game screen.", jpeg, TOOLS,
                 dispatch)
    if rec.advice is None:
        raise AgentError("Модель не распознала экран. Попробуйте ещё раз или другую модель.")
    return rec
