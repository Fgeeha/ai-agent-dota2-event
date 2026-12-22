"""The relic advisor agent: a screenshot in, a tool-using model, a recommendation out.

The model sees the game screen and decides which tools to call:
  get_current_hero      -> hero reported by Dota GSI (or picked by the user)
  list_heroes           -> heroes that have statistics
  rank_relics           -> winrate ranking from midwaywiki stats (ground truth)
  submit_recommendation -> final answer; ends the loop
Numbers always come from our statistics, the model only reads the screen and explains.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from .providers import AgentError, AnthropicProvider, OpenAICompatProvider, Tool
from .stats import Stats, hero_name, relic_name

SYSTEM = """You are a coach for the Dota 2 event mode "Midway of Madness" (Dark Carnival).
You get a screenshot of the player's game screen. Your job:
1. Find out the player's hero: call get_current_hero; if it returns null, identify the hero
   from the screenshot (portrait, abilities) using ids from list_heroes.
2. Find relics/antiques the player is being offered to choose from right now (cards, reward
   selection or shop slots). Match on-screen names or icons to the relic catalog ids.
3. Call rank_relics with the hero and the offered relic ids (omit offered if no choice is on
   screen) and base your advice on its numbers. Never invent statistics.
4. Finish by calling submit_recommendation exactly once. The reason must be one or two short
   sentences in Russian.
Only use ids that exist in the catalog."""

ID_LIST = {"type": "array", "items": {"type": "string"}}

TOOLS = [
    Tool("get_current_hero", "Hero currently played, from the game integration. May be null.",
         {"type": "object", "properties": {}}),
    Tool("list_heroes", "All hero ids that have relic statistics.",
         {"type": "object", "properties": {}}),
    Tool("rank_relics",
         "Relics ranked by smoothed winrate for a hero. Pass offered to rank only those.",
         {"type": "object",
          "properties": {"hero_id": {"type": "string"}, "offered": ID_LIST},
          "required": ["hero_id"]}),
    Tool("submit_recommendation", "Final answer. Call once at the end.",
         {"type": "object",
          "properties": {"hero_id": {"type": ["string", "null"]},
                         "offered": ID_LIST,
                         "best": {"type": ["string", "null"]},
                         "reason": {"type": "string"}},
          "required": ["hero_id", "offered", "best", "reason"]}),
]


@dataclass
class Recommendation:
    hero_id: str | None = None
    offered: list[str] = field(default_factory=list)
    best: str | None = None
    reason: str = ""
    trace: list[str] = field(default_factory=list)  # tool calls, for the UI log


def make_provider(provider: str, base_url: str, model: str, api_key: str):
    if provider == "anthropic":
        return AnthropicProvider(model, api_key)
    return OpenAICompatProvider(base_url, model, api_key)


def run(provider, stats: Stats, jpeg: bytes,
        current_hero: Callable[[], str | None]) -> Recommendation:
    heroes, relics = set(stats.hero_ids), set(stats.relic_ids)
    rec = Recommendation()

    def dispatch(name: str, args: dict) -> tuple[object, bool]:
        rec.trace.append(f"{name}({', '.join(f'{k}={v}' for k, v in args.items())})")
        if name == "get_current_hero":
            return {"hero_id": current_hero()}, False
        if name == "list_heroes":
            return [{"id": h, "name": hero_name(h)} for h in stats.hero_ids], False
        if name == "rank_relics":
            hero = args.get("hero_id")
            if hero not in heroes:
                return {"error": f"unknown hero_id {hero!r}, use list_heroes"}, False
            offered = [r for r in args.get("offered") or [] if r in relics] or None
            return [{"id": r.item_id, "name": r.name, "winrate": r.winrate,
                     "smoothed": r.score, "games": r.games}
                    for r in stats.rank(hero, offered)[:10]], False
        if name == "submit_recommendation":
            hero = args.get("hero_id")
            rec.hero_id = hero if hero in heroes else None
            rec.offered = [r for r in args.get("offered") or [] if r in relics]
            rec.best = args.get("best") if args.get("best") in relics else None
            rec.reason = str(args.get("reason") or "")
            return {"ok": True}, True
        return {"error": f"unknown tool {name}"}, False

    catalog = "\n".join(f"{r} = {relic_name(r)}" for r in stats.relic_ids)
    text = f"Relic catalog (id = name):\n{catalog}\n\nAnalyse the screenshot and advise."
    final_text = provider.run(SYSTEM, text, jpeg, TOOLS, dispatch)
    if not rec.reason:  # weak local models sometimes answer in plain text instead
        rec.reason = final_text.strip()
    if not rec.reason and not rec.trace:
        raise AgentError("Модель не ответила. Попробуйте другую модель в настройках.")
    return rec
