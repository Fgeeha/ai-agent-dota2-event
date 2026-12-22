"""Advisor on real midwaywiki data subsets (Arc Warden, Venomancer, Legion Commander)."""

import json
import urllib.request
from pathlib import Path

from carnival_agent import advisor, catalog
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
    magic = advisor.evaluate("souvenir", SCREEN, None, MAGIC, stats, cat)
    assert ru(magic.headline) == "Бери: Flux Capacitor"


def test_shop_buy_or_save():
    stats, cat = _data()
    save = advisor.evaluate("shop", ["Desolator", "Octarine Core", "Bracer"], ARC, None,
                            stats, cat, gold=3000)
    assert ru(save.headline).startswith("Ничего не покупай — копи на")
    assert not any(o.best for o in save.options) and len(save.save_for) == 3
    assert any("не хватает 2,100 золота" in map(ru, o.notes) for o in save.options)
    buy = advisor.evaluate("shop", ["Desolator", "Satanic"], ARC, None, stats, cat)
    assert ru(buy.headline) == "Купи: Satanic"
    assert "Satanic" not in " ".join(buy.save_for)  # never "save for" what is on sale now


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
