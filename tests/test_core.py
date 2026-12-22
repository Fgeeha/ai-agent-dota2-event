import json
import urllib.request
from pathlib import Path

from carnival_agent import gsi, stats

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

    seen: list[str] = []
    server = gsi.serve(seen.append)
    try:
        body = json.dumps({"hero": {"name": LC}}).encode()
        for _ in range(2):  # duplicate updates must not re-fire
            req = urllib.request.Request(f"http://127.0.0.1:{gsi.PORT}/", data=body)
            urllib.request.urlopen(req, timeout=5).close()
    finally:
        server.shutdown()
    assert seen == [LC]
