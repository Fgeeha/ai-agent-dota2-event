import json
import urllib.request
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from carnival_agent import gsi, hotkeys, i18n, stats

FIXTURE = Path(__file__).parent / "fixtures" / "item_winrates.json"
LC = "npc_dota_hero_legion_commander"


def _stats() -> stats.Stats:
    return stats.Stats(json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_rank_is_sorted_and_shrunk():
    rows = _stats().rank(LC)
    assert rows and [r.score for r in rows] == sorted((r.score for r in rows), reverse=True)
    # Shrinkage keeps every score between the hero baseline and the raw winrate.
    for r in rows:
        lo, hi = sorted((48.53, r.winrate))
        assert lo - 0.01 <= r.score <= hi + 0.01


def test_rank_filters_offered_and_unknown_hero():
    s = _stats()
    offered = [s.rank(LC)[-1].item_id, "item_not_real"]
    assert [r.item_id for r in s.rank(LC, offered)] == offered[:1]
    assert s.rank("npc_dota_hero_nobody") == []


def test_names():
    assert stats.relic_name("item_dc_timeless_relic") == "Timeless Relic"
    assert stats.relic_name("item_dark_carnival_fragile_egg") == "Fragile Egg"
    assert stats.hero_name("npc_dota_hero_windrunner") == "Windranger"
    assert stats.hero_name("npc_dota_hero_crystal_maiden") == "Crystal Maiden"


def test_load_falls_back_to_cache(tmp_path, monkeypatch):
    cache = tmp_path / "c.json"
    cache.write_bytes(FIXTURE.read_bytes())

    def offline(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    assert LC in stats.load(cache).hero_ids


def test_gsi_config_and_listener(tmp_path):
    dota = tmp_path / "steamapps" / "common" / "dota 2 beta"
    (dota / "game" / "dota").mkdir(parents=True)
    assert gsi.find_dota([tmp_path]) == dota
    cfg = gsi.install_config(dota)
    assert f"127.0.0.1:{gsi.PORT}" in cfg.read_text(encoding="utf-8")

    seen: list[gsi.GameState] = []
    server = gsi.serve(seen.append)
    try:
        body = json.dumps({"hero": {"name": LC}, "player": {"gold": 1234},
                           "items": {"slot0": {"name": "item_desolator"},
                                     "slot1": {"name": "empty"},
                                     "stash0": {"name": "item_bracer"}}}).encode()
        for _ in range(2):  # duplicate updates must not re-fire
            req = urllib.request.Request(f"http://127.0.0.1:{gsi.PORT}/", data=body)
            urllib.request.urlopen(req, timeout=5).close()
    finally:
        server.shutdown()
    assert seen == [gsi.GameState(LC, 1234, ("item_desolator",))]


def test_hotkeys_conversion_and_validation(tmp_path):
    assert hotkeys.to_pynput("F9") == "<f9>"
    assert hotkeys.to_pynput("Ctrl+Shift+F12") == "<ctrl>+<shift>+<f12>"
    assert hotkeys.to_pynput("Alt+Q") == "<alt>+q"
    assert hotkeys.to_pynput("PgDown") == "<page_down>"
    for bad in ("", "Ctrl+", "Ctrl++", "Hyper+F1", "F21"):
        with pytest.raises(ValueError):
            hotkeys.to_pynput(bad)
    with pytest.raises(ValueError, match="одинаковые"):
        hotkeys.validate({"scan": "F7", "mode": "F7"})

    qs = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert hotkeys.load(qs) == hotkeys.DEFAULTS
    hotkeys.save(qs, {"scan": "Ctrl+F1", "mode": "F2"})
    assert hotkeys.load(qs) == {"scan": "Ctrl+F1", "mode": "F2"}
    qs.setValue("hotkeys/mode", "Ctrl+F1")  # clash -> defaults rather than broken hotkeys
    assert hotkeys.load(qs) == hotkeys.DEFAULTS


def test_language_follows_dota(tmp_path):
    dota = tmp_path / "steamapps" / "common" / "dota 2 beta"
    dota.mkdir(parents=True)
    (tmp_path / "steamapps" / "appmanifest_570.acf").write_text(
        '"AppState"\n{\n\t"UserConfig"\n\t{\n\t\t"language"\t\t"russian"\n\t}\n}\n',
        encoding="utf-8")
    assert gsi.dota_language(dota) == "russian"
    assert i18n.resolve("auto", "russian") == "ru"
    assert i18n.resolve("auto", "english", "ru_RU") == "en"  # Dota wins over the OS locale
    assert i18n.resolve("auto", None, "ru_RU") == "ru"
    assert i18n.resolve("en", "russian") == "en"  # explicit choice wins over everything
    for key in i18n.STRINGS["ru"]:  # every text exists in both languages
        assert key in i18n.STRINGS["en"]
