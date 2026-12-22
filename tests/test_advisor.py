"""Advisor on real midwaywiki data subsets (Arc Warden, Venomancer, Legion Commander)."""

import json
import urllib.request
from pathlib import Path

from carnival_agent import advisor, catalog, icons, view
from carnival_agent.catalog import MAGIC, PHYS
from carnival_agent.i18n import Msg, tr
from carnival_agent.stats import Stats

FIX = Path(__file__).parent / "fixtures"
ARC = "npc_dota_hero_arc_warden"
VENO = "npc_dota_hero_venomancer"
# The free souvenir screen from a real Russian client screenshot.
SCREEN = ["FLIGHTLESS TACHI", "FLUX CAPACITOR", "GUMMY VITAMIN"]


def ru(msg):
    return tr(msg, "ru")


def _data():
    stats = Stats(json.loads((FIX / "item_winrates.json").read_text(encoding="utf-8")))
    cat = catalog.Catalog(json.loads((FIX / "catalog.json").read_text(encoding="utf-8")))
    return stats, cat


def test_catalog_resolves_card_names_and_hero():
    _, cat = _data()
    assert cat.resolve("FLIGHTLESS TACHI").id == "item_dark_carnival_relic_kazurai_katana"
    assert cat.resolve("Flux Capacitr").id == "item_dark_carnival_relic_flux_repulsor"
    assert cat.resolve("no such card") is None
    assert cat.resolve_hero("arc warden") == ARC
    # Flux Capacitor exists only in Arc Warden's pool, so the cards name the hero.
    assert cat.guess_hero([cat.resolve(n).id for n in SCREEN]) == ARC


def test_damage_kinds():
    _, cat = _data()
    kinds = {n: cat.resolve(n).damage for n in
             SCREEN + ["Desolator", "Octarine Core", "Black King Bar"]}
    assert kinds == {"FLIGHTLESS TACHI": PHYS, "FLUX CAPACITOR": MAGIC, "GUMMY VITAMIN": PHYS,
                     "Desolator": PHYS, "Octarine Core": MAGIC, "Black King Bar": "any"}


def test_build_from_stats_and_inventory():
    stats, cat = _data()
    assert advisor.hero_build(stats, cat, ARC) == PHYS
    assert advisor.hero_build(stats, cat, VENO) == MAGIC
    assert advisor.hero_build(stats, cat, ARC, ("item_octarine_core", "item_aether_lens")) == MAGIC


def test_souvenir_choice_depends_on_build():
    stats, cat = _data()
    phys = advisor.evaluate("souvenir", SCREEN, None, None, stats, cat)
    assert phys.hero_id == ARC and phys.build == PHYS
    assert ru(phys.headline) == "Бери: Flightless Tachi"
    assert [o.name for o in phys.options if o.best] == ["Flightless Tachi"]
    assert phys.card == (0, 3)
    magic = advisor.evaluate("souvenir", SCREEN, None, MAGIC, stats, cat)
    assert ru(magic.headline) == "Бери: Flux Capacitor"


def test_neutral_inventory_does_not_hide_the_hero_build():
    stats, cat = _data()
    assert advisor.hero_build(stats, cat, VENO, ("item_boots",)) == MAGIC
    parts = ("item_boots", "item_chainmail", "item_blades_of_attack")
    assert advisor.hero_build(stats, cat, VENO, parts) == MAGIC
    assert advisor.hero_build(stats, cat, VENO, ("item_desolator",)) == PHYS


# The shop from a real match: three items to assemble, their parts and a limited offer.
SHOP = {"Circlet": 155, "Gauntlets of Strength": 140, "Chainmail": 600, "Blades of Attack": 450,
        "Buckler": 425, "Hyperstone": 2250, "Platemail": 1400, "Falcon Blade": 900}
BUILDS = ["Bracer", "Phase Boots", "Assault Cuirass"]


def _shop(gold, inventory=("item_boots",)):
    stats, cat = _data()
    return advisor.evaluate("shop", list(SHOP), ARC, PHYS, stats, cat, gold, BUILDS, SHOP,
                            inventory)


def test_shop_rates_finished_items_not_parts():
    a = _shop(945)
    assert {o.name for o in a.options} == {*BUILDS, "Falcon Blade"}
    notes = {o.name: [ru(n) for n in o.notes] for o in a.options}
    # Boots are owned, Chainmail has a surcharge; the totals match the ones the game shows.
    assert "собрать: 1,050" in notes["Phase Boots"]
    assert "не хватает 105 золота" in notes["Phase Boots"]
    assert "собрать: 5,375" in notes["Assault Cuirass"]
    assert "собрать: 900" in notes["Falcon Blade"]
    best = [o.name for o in a.options if o.best]
    assert best in (["Bracer"], ["Falcon Blade"]) and ru(a.headline) == f"Купи: {best[0]}"


def test_shop_starts_a_build_when_nothing_is_affordable():
    a = _shop(300)
    assert ru(a.headline) == "Начни собирать Bracer: Circlet, Gauntlets of Strength"
    assert a.buy == ("item_circlet", "item_gauntlets")
    assert ru(_shop(50).headline).startswith("Ничего не покупай — копи на")


def _legion_shop(gold, limited=("Aghanim's Shard",)):
    """A real shop: the Shard is 168 gold away, Ring of Health is affordable."""
    prices = {"Chainmail": 500, "Blades of Attack": 700, "Eaglesong": 2800,
              "Talisman of Evasion": 1300, "Quarterstaff": 720, "Vitality Booster": 1250,
              "Ring of Health": 700, "Aghanim's Shard": 1120}
    names = [n for n in prices if n != "Aghanim's Shard" or n in limited]
    stats, cat = _data()
    return advisor.evaluate("shop", names, "npc_dota_hero_legion_commander", PHYS, stats, cat,
                            gold, ["Phase Boots", "Butterfly", "Vanguard"], prices,
                            ("item_boots",))


def test_shop_saves_for_a_much_better_item_nearby():
    a = _legion_shop(952)
    assert ru(a.headline) == "Ничего не покупай — копи на Aghanim's Shard"
    assert a.buy == () and a.plan is None
    assert ru(_legion_shop(1120).headline) == "Купи: Aghanim's Shard"


def test_shop_does_not_start_an_item_worse_than_its_peers():
    a = _legion_shop(952, limited=())
    assert "item_ring_of_health" not in a.buy
    assert a.headline.key == "skip_shop"


def test_shop_finishes_a_half_built_item_first():
    # A real shop: one Mithril Hammer is missing for Desolator, Satanic is 3,234 gold away.
    prices = {"Mithril Hammer": 1600, "Buckler": 675, "Ring of Basilius": 675,
              "Blades of Attack": 450, "Reaver": 2800, "Claymore": 1350, "Moon Shard": 3200}
    stats, cat = _data()
    owned = ("item_boots", "item_lifesteal", "item_blight_stone", "item_mithril_hammer")
    assert set(owned) <= set(cat.entries)
    for gold in (916, 1400):  # 1,400 would buy Claymore for Satanic
        a = advisor.evaluate("shop", list(prices), "npc_dota_hero_legion_commander", PHYS, stats,
                             cat, gold, ["Desolator", "Vladmir's Offering", "Satanic"], prices,
                             owned)
        assert ru(a.headline) == "Ничего не покупай — копи на Desolator" and not a.buy


LEGION = "npc_dota_hero_legion_commander"


def test_parts_are_not_bought_for_an_item_sold_whole_for_less():
    stats, cat = _data()
    prices = {"Ristul's Devotion": 2470, "Vladmir's Offering": 2200, "Bracer": 505}
    a = advisor.evaluate("shop", list(prices), ARC, None, stats, cat, 2350, [], prices)
    assert a.headline.key != "start" and "item_vladmir" not in a.buy


def test_affordable_part_of_the_item_to_save_for_is_bought():
    stats, cat = _data()
    a = advisor.evaluate("shop", [], LEGION, PHYS, stats, cat, 3800, ["Sange and Yasha", "Yasha"])
    assert ru(a.headline) == "Купи: Yasha"


def test_item_a_few_gold_short_is_not_called_worthless():
    stats, cat = _data()
    for gold, want in ((1990, "Ничего не покупай — копи на Yasha"), (2000, "Купи: Yasha")):
        a = advisor.evaluate("shop", [], LEGION, PHYS, stats, cat, gold, ["Yasha"])
        assert ru(a.headline) == want


def test_plan_counts_the_headline_purchase_as_owned():
    stats, cat = _data()
    a = advisor.evaluate("shop", ["Vanguard"], VENO, None, stats, cat, 3500, ["Crimson Guard"])
    assert ru(a.headline) == "Купи: Vanguard"
    assert a.plan is None or a.plan.key == "then_item" or "Vanguard" not in a.plan.args[1]


def test_second_item_sold_whole_is_highlighted_too():
    stats, cat = _data()
    a = advisor.evaluate("shop", ["Aghanim's Shard", "Bracer"], ARC, PHYS, stats, cat, 5000)
    assert a.plan.key == "then_item"
    assert set(a.buy) == {"item_aghanims_shard", "item_bracer"}


def test_shard_has_stats_and_augmented_parts_keep_their_price():
    # From a real match: Gloves of Haste cost 450, or 950 with an augment inside.
    prices = {"Helm of Iron Will": 975, "Gloves of Haste": 950}
    stats, cat = _data()
    a = advisor.evaluate("shop", list(prices), ARC, None, stats, cat, 1168,
                         ["Aghanim's Shard", "Armlet of Mordiggian"], prices,
                         ("item_blades_of_attack",))
    notes = {o.name: [ru(n) for n in o.notes] for o in a.options}
    assert "собрать: 2,550" in notes["Armlet of Mordiggian"]
    assert notes["Aghanim's Shard"][0].startswith("винрейт +")
    assert "Aghanim's Shard" in ru(a.headline)


def test_misread_price_is_ignored():
    _, cat = _data()
    hyperstone = cat.resolve("Hyperstone")
    assert advisor._price(hyperstone, 125) == hyperstone.cost
    assert advisor._price(hyperstone, 2250) == 2250


def test_skill_order():
    _, cat = _data()
    order, ultimate = advisor.skill_order(VENO, MAGIC, cat)
    assert order[0] == "Venomous Gale" and ultimate == "Noxious Plague"
    assert advisor.skill_order(VENO, PHYS, cat)[0][0] == "Plague Ward"
    assert advisor.skill_order(None, MAGIC, cat) == ((), "")


def test_shard_is_rated_once_by_its_real_games():
    # Numbers of Invoker, the hero with the Shard in both places.
    stats = Stats({"heroes": {"h": {
        "sample_winrate": 37.17, "shard": {"games": 118101, "pickrate": 59.47, "winrate": 46.85},
        "item_stats": [{"item_id": "item_aghanims_shard", "games": 201, "wins": 14,
                        "winrate": 6.97, "pickrate": 0.1}]}}})
    assert [r.games for r in stats.rank("h", source="item_stats")] == [118101]


def test_two_forms_of_an_ability_are_one_skill():
    axes = [{"id": f"troll_warlord_whirling_axes_{form}", "slot": slot, "name_en": form,
             "max_level": 4, "cooldown": "9", "damage_type": "DAMAGE_TYPE_MAGICAL",
             "stats": [{"is_damage": True, "value": value}]}
            for form, slot, value in (("ranged", "Ability2", "60 / 120"),
                                      ("melee", "Ability3", "75 / 210"))]
    cat = catalog.Catalog({"heroes": [{"id": "h", "abilities": axes}]})
    assert [(s.name, s.slot, s.gain) for s in cat.skills["h"]] == [("ranged", 2, 15.0)]


def test_unknown_cards_and_overview():
    stats, cat = _data()
    a = advisor.evaluate("antique", ["Trident", "???"], VENO, None, stats, cat)
    assert ru(a.headline) == "Бери: Trident" and a.options[-1].notes == (Msg("not_in_db"),)
    o = advisor.overview(ARC, PHYS, stats, cat)
    assert {ru(x.group) for x in o.options} == {"Антиквариат", "Сувениры"} and o.save_for


def test_catalog_load_falls_back_to_cache(tmp_path, monkeypatch):
    cache = tmp_path / "catalog.json"
    cache.write_bytes((FIX / "catalog.json").read_bytes())

    def offline(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    assert ARC in catalog.load(cache).hero_names


def test_english_texts():
    stats, cat = _data()
    a = advisor.evaluate("souvenir", SCREEN, None, None, stats, cat)
    assert tr(a.headline, "en") == "Take: Flightless Tachi"
    assert [tr(n, "en") for n in a.options[0].notes] == [
        "made for Arc Warden", "boosts attacks — fits your build"]
    assert tr(Msg("winrate", (65.48, 49739)), "en") == "winrate 65.5% (49,739 games)"


def test_view_shows_verdict_and_skills():
    stats, cat = _data()
    text = view.render(advisor.evaluate("souvenir", SCREEN, None, None, stats, cat), cat, "ru")
    assert "БЕРИ" in text and "Flightless Tachi" in text and "Spark Wraith" in text
    evil = advisor.evaluate("souvenir", [*SCREEN, "<img src=x>"], ARC, None, stats, cat)
    assert "<img src=x>" not in view.render(evil, cat, "ru")  # names from the screen are escaped


def test_save_targets_have_icons():
    stats, cat = _data()
    a = advisor.evaluate("none", [], ARC, None, stats, cat)
    cat.icons = {i: f"icons/items/{i}.png" for i in a.save_for}
    assert a.save_for and set(cat.icons.values()) <= set(view.icon_paths(a, cat))
    text = view.render(a, cat, "ru", lambda p: Path(p) if p else None)
    for i in a.save_for:
        assert f"{i}.png" in text and f"{cat.entries[i].cost:,}" in text


def test_icon_path_with_an_apostrophe():
    stats, cat = _data()
    cat.icons = {ARC: "icons/heroes/arc.webp"}
    a = advisor.evaluate("souvenir", SCREEN, None, None, stats, cat)
    text = view.render(a, cat, "ru", lambda p: Path("C:/Users/O'Neil/i.png") if p else None)
    assert '<img src="C:/Users/O' in text and "<img src='" not in text


def test_icon_paths_are_checked(tmp_path):
    store = icons.Icons(tmp_path)
    good = "icons/items/item_bracer.png"
    assert store.missing([good, "../../evil.png", "icons/items/../x.png", None]) == [good]
    assert store.missing([good]) == []  # not asked for again
