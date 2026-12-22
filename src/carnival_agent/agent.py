"""The screen-reading agent: a screenshot in, a tool-using model, advice out.

The model only reads the screen and calls tools:
  get_game_state -> hero, gold and inventory from Dota GSI (hero may be null)
  list_heroes    -> hero names, to identify the hero from the screen when GSI is silent
  submit_screen  -> screen type + card names as printed; ends the loop
The verdict itself is computed by `advisor` from the wiki catalog and winrates.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from . import advisor
from .catalog import Catalog
from .gsi import GameState
from .i18n import tr
from .providers import AgentError, AnthropicProvider, OpenAICompatProvider, Tool
from .stats import Stats

SYSTEM = """You read the player's screen in the Dota 2 event "Midway of Madness" (Dark Carnival).
1. Call get_game_state to learn the player's hero (it may be null).
2. Decide which screen is shown:
   - "souvenir": free souvenir reward cards ("Выберите бесплатный сувенир" / "Choose a souvenir");
   - "antique": choosing an antique;
   - "shop": a big wooden panel with item columns and gold prices ("ЛАВКА" sign, "ВСЕГО" /
     "TOTAL" under each title). It is a shop even if nothing is affordable or some items are dimmed;
   - "none": no cards and no shop panel, only the game world.
3. Copy names exactly as printed (names are in English, e.g. "FLIGHTLESS TACHI").
   - souvenir and antique: put every offered card into cards.
   - shop: leave cards empty. The shop has three columns, each titled with the item it builds
     (the big caption above "ВСЕГО" / "TOTAL"). builds = those three titles, never the parts
     listed under them. offers = every named item for sale below the headers and
     on the right: price is what it costs now, old_price is the crossed-out number if there is
     one. Skip items already owned.
4. If the hero is null, identify it from the screen (portrait, hero name, hero-specific ability
   names on the cards) using list_heroes; otherwise leave hero empty.
5. Call submit_screen exactly once. Do not write anything else."""

TOOLS = [
    Tool("get_game_state", "Player hero, gold and inventory from the game. Hero may be null.",
         {"type": "object", "properties": {}}),
    Tool("list_heroes", "English names of all heroes in the event.",
         {"type": "object", "properties": {}}),
    # The shop fields are optional so that the card screens stay as short as before.
    Tool("submit_screen", "Final answer: what is on screen. Call once at the end.",
         {"type": "object",
          "properties": {"screen": {"type": "string", "enum": list(advisor.SCREENS)},
                         "cards": {"type": "array", "items": {"type": "string"}},
                         "builds": {"type": "array", "items": {"type": "string"}},
                         "offers": {"type": "array", "items": {
                             "type": "object",
                             "properties": {"name": {"type": "string"},
                                            "old_price": {"type": ["integer", "null"]},
                                            "price": {"type": ["integer", "null"]}},
                             "required": ["name", "price"]}},
                         "hero": {"type": ["string", "null"]}},
          "required": ["screen", "cards"]}),
]


@dataclass
class Recommendation:
    advice: advisor.Advice | None = None
    trace: list[str] = field(default_factory=list)  # tool calls, for the log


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
        if name == "get_game_state":
            names = [catalog.entries[i].name for i in state.items if i in catalog.entries]
            return {"hero": catalog.hero_names.get(state.hero or ""), "gold": state.gold,
                    "inventory": names}, False
        if name == "list_heroes":
            return sorted(catalog.hero_names.values()), False
        if name == "submit_screen":
            screen = str(args.get("screen"))
            screen = screen if screen in advisor.SCREENS else "none"
            cards = [str(c) for c in args.get("cards") or []]
            prices: dict[str, int | None] = {}
            for o in args.get("offers") or []:
                if isinstance(o, dict) and o.get("name"):
                    # Local models may swap the current and the crossed-out price. The latter is
                    # the regular one, so if "price" is the catalog cost, the other is current.
                    price, old = (p if isinstance(p, int) else None
                                  for p in (o.get("price"), o.get("old_price")))
                    entry = catalog.resolve(str(o["name"]), "item")
                    if old and entry and price == entry.cost:
                        price = old
                    prices[str(o["name"])] = price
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

    provider.run(SYSTEM, "Here is the current game screen.", jpeg, TOOLS, dispatch)
    if rec.advice is None:
        raise AgentError("Модель не распознала экран. Попробуйте ещё раз или другую модель.")
    return rec
