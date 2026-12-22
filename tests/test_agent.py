"""Agent loop against fake model servers (OpenAI-compatible and Anthropic), no network."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from carnival_agent import agent
from carnival_agent.catalog import Catalog
from carnival_agent.gsi import GameState
from carnival_agent.i18n import tr
from carnival_agent.providers import AgentError, AnthropicProvider, OpenAICompatProvider
from carnival_agent.stats import Stats

FIX = Path(__file__).parent / "fixtures"
ARC = "npc_dota_hero_arc_warden"
CARDS = ["FLIGHTLESS TACHI", "FLUX CAPACITOR", "GUMMY VITAMIN"]


class FakeServer:
    """Replays scripted tool calls; records every request body."""

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if not outer.replies:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = json.dumps(outer.replies.pop(0)).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self):
        self.httpd.shutdown()


def _run(provider, state: GameState | None = None):
    stats = Stats(json.loads((FIX / "item_winrates.json").read_text(encoding="utf-8")))
    cat = Catalog(json.loads((FIX / "catalog.json").read_text(encoding="utf-8")))
    return agent.run(provider, stats, cat, b"\xff\xd8jpeg", lambda: state or GameState())


SUBMIT = {"screen": "souvenir", "cards": CARDS, "hero": None}


def _openai_reply(calls):
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{i}", "type": "function",
         "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)
    ]}}]}


def test_openai_compatible_agent_loop():
    srv = FakeServer([
        _openai_reply([("get_game_state", {})]),
        _openai_reply([("submit_screen", SUBMIT)]),
    ])
    try:
        provider = OpenAICompatProvider(srv.url + "/v1", "qwen3-vl:8b-instruct")
        rec = _run(provider, GameState(None, 900, ("item_desolator",)))
    finally:
        srv.close()
    assert [t.split("(")[0] for t in rec.trace] == ["get_game_state", "submit_screen"]
    # Hero comes from the cards (GSI silent), build from the inventory (Desolator = attacks).
    assert rec.advice.hero_id == ARC and tr(rec.advice.headline, "ru") == "Бери: Flightless Tachi"
    first, last = srv.requests[0], srv.requests[-1]
    assert first["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg")
    state = json.loads([m for m in last["messages"] if m["role"] == "tool"][0]["content"])
    assert state == {"hero": None, "gold": 900, "inventory": ["Desolator"]}


def test_shop_offers_reach_the_advisor():
    shop = {"screen": "shop", "cards": [], "builds": ["PHASE BOOTS"], "offers": [
        {"name": "CHAINMAIL", "price": 500, "old_price": 600},
        {"name": "BLADES OF ATTACK", "price": 450, "old_price": None}]}
    srv = FakeServer([_openai_reply([("submit_screen", shop)])])
    try:
        rec = _run(OpenAICompatProvider(srv.url + "/v1", "m"),
                   GameState(ARC, 945, ("item_boots",)))
    finally:
        srv.close()
    notes = [tr(n, "ru") for n in rec.advice.options[0].notes]
    assert "собрать: 1,050" in notes and "не хватает 105 золота" in notes


def test_souvenirs_called_antiques_are_corrected():
    srv = FakeServer([_openai_reply([("submit_screen", {**SUBMIT, "screen": "antique"})])])
    try:
        rec = _run(OpenAICompatProvider(srv.url + "/v1", "m"))
    finally:
        srv.close()
    assert rec.advice.screen == "souvenir" and rec.advice.card


def test_discounted_shard_is_bought():
    # Verbatim model output from a real match: the Shard is a limited offer at 1,120.
    shop = {"screen": "shop", "cards": [], "builds": ["ARMLET OF MORDIGGIAN", "BLACK KING BAR"],
            "offers": [{"name": "MITHRIL HAMMER", "price": 1600, "old_price": None},
                       {"name": "AGHANIM'S SHARD", "price": 1120, "old_price": 1600}]}
    srv = FakeServer([_openai_reply([("submit_screen", shop)])])
    try:
        rec = _run(OpenAICompatProvider(srv.url + "/v1", "m"), GameState(ARC, 2241, ()))
    finally:
        srv.close()
    assert tr(rec.advice.headline, "ru") == "Купи: Aghanim's Shard"
    assert "собрать: 1,120" in [tr(n, "ru") for n in rec.advice.options[0].notes]


def test_openai_missing_model_is_readable():
    srv = FakeServer([])
    try:
        provider = OpenAICompatProvider(srv.url + "/v1", "nope")
        with pytest.raises(AgentError, match="ollama pull nope"):
            _run(provider)
    finally:
        srv.close()


def _anthropic_reply(i, name, args, stop="tool_use"):
    return {"id": f"m{i}", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": args}],
            "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_anthropic_agent_loop():
    srv = FakeServer([
        _anthropic_reply(1, "list_heroes", {}),
        _anthropic_reply(2, "submit_screen", {**SUBMIT, "hero": "Arc Warden"}),
    ])
    try:
        provider = AnthropicProvider("claude-opus-5-5", "test-key")
        provider.client = provider.client.with_options(base_url=srv.url)
        rec = _run(provider)
    finally:
        srv.close()
    assert rec.advice.hero_id == ARC and tr(rec.advice.headline, "ru") == "Бери: Flightless Tachi"
    second = srv.requests[1]
    assert second["fallbacks"] == "default" and second["output_config"] == {"effort": "low"}
    # Assistant turn replayed verbatim, then tool results in one user message.
    assert second["messages"][1]["content"][0]["type"] == "tool_use"
    assert second["messages"][2]["content"][0]["tool_use_id"] == "t1"
