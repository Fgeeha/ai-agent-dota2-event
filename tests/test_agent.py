"""Agent loop against fake model servers (OpenAI-compatible and Anthropic), no network."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from carnival_agent import agent
from carnival_agent.providers import AgentError, AnthropicProvider, OpenAICompatProvider
from carnival_agent.stats import Stats

FIXTURE = Path(__file__).parent / "fixtures" / "item_winrates.json"
HERO = "npc_dota_hero_venomancer"
OFFERED = ["item_dc_trident", "item_dc_spell_prism"]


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


def _stats():
    return Stats(json.loads(FIXTURE.read_text(encoding="utf-8")))


def _final_args():
    return {"hero_id": HERO, "offered": OFFERED + ["item_fake"], "best": "item_dc_trident",
            "reason": "Трезубец лучше."}


def _openai_reply(calls):
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{i}", "type": "function",
         "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)
    ]}}]}


def test_openai_compatible_agent_loop():
    srv = FakeServer([
        _openai_reply([("get_current_hero", {})]),
        _openai_reply([("rank_relics", {"hero_id": HERO, "offered": OFFERED})]),
        _openai_reply([("submit_recommendation", _final_args())]),
    ])
    try:
        provider = OpenAICompatProvider(srv.url + "/v1", "qwen3-vl:8b-instruct")
        rec = agent.run(provider, _stats(), b"\xff\xd8jpeg", lambda: HERO)
    finally:
        srv.close()
    assert rec.hero_id == HERO and rec.best == "item_dc_trident"
    assert rec.offered == OFFERED  # unknown ids dropped
    assert [t.split("(")[0] for t in rec.trace] == [
        "get_current_hero", "rank_relics", "submit_recommendation"]
    first, last = srv.requests[0], srv.requests[-1]
    assert first["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg")
    tool_msgs = [m for m in last["messages"] if m["role"] == "tool"]
    ranked = json.loads(tool_msgs[-1]["content"])
    assert {r["id"] for r in ranked} == set(OFFERED)  # model got our numbers back


def test_openai_missing_model_is_readable():
    srv = FakeServer([])
    try:
        provider = OpenAICompatProvider(srv.url + "/v1", "nope")
        with pytest.raises(AgentError, match="ollama pull nope"):
            agent.run(provider, _stats(), b"x", lambda: None)
    finally:
        srv.close()


def _anthropic_reply(i, name, args, stop="tool_use"):
    return {"id": f"m{i}", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": args}],
            "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_anthropic_agent_loop():
    srv = FakeServer([
        _anthropic_reply(1, "rank_relics", {"hero_id": HERO}),
        _anthropic_reply(2, "submit_recommendation", _final_args()),
    ])
    try:
        provider = AnthropicProvider("claude-opus-5-5", "test-key")
        provider.client = provider.client.with_options(base_url=srv.url)
        rec = agent.run(provider, _stats(), b"\xff\xd8jpeg", lambda: None)
    finally:
        srv.close()
    assert rec.best == "item_dc_trident" and rec.reason == "Трезубец лучше."
    second = srv.requests[1]
    assert second["fallbacks"] == "default" and second["output_config"] == {"effort": "low"}
    # Assistant turn replayed verbatim, then tool results in one user message.
    assert second["messages"][1]["content"][0]["type"] == "tool_use"
    assert second["messages"][2]["content"][0]["tool_use_id"] == "t1"
