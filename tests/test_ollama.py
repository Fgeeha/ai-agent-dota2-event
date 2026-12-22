"""Ollama autostart without a real Ollama: a small HTTP script plays the server."""

import socket
import subprocess
import sys

import pytest
from PySide6.QtCore import QSettings

from carnival_agent import ollama, settings
from carnival_agent.providers import AgentError

FAKE = """
import http.server, os
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
host, port = os.environ["OLLAMA_HOST"].split(":")
http.server.HTTPServer((host, int(port)), H).serve_forever()
"""


@pytest.fixture
def url(monkeypatch):
    monkeypatch.setattr(ollama.sys, "platform", "win32")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}/v1"


def test_starts_once_and_reuses(url, monkeypatch):
    started = []
    popen = subprocess.Popen

    def fake(cmd, env, **kwargs):
        assert cmd == ["ollama.exe", "serve"]
        started.append(popen([sys.executable, "-c", FAKE], env=env))
        return started[-1]

    monkeypatch.setattr(ollama, "find_exe", lambda: "ollama.exe")
    monkeypatch.setattr(ollama.subprocess, "Popen", fake)
    server = ollama.Server()
    try:
        assert server.ensure(url) is True
        assert server.ensure(url) is False
        assert ollama.Server().ensure(url) is False  # started by someone else: just used
        assert len(started) == 1
    finally:
        for p in started:
            p.kill()
            p.wait()


def test_changed_port_restarts_our_server(url, monkeypatch):
    popen, started = subprocess.Popen, []

    def fake(cmd, env, **kwargs):
        started.append(popen([sys.executable, "-c", FAKE], env=env))
        return started[-1]

    monkeypatch.setattr(ollama, "find_exe", lambda: "ollama.exe")
    monkeypatch.setattr(ollama.subprocess, "Popen", fake)
    monkeypatch.setattr(ollama.subprocess, "run", lambda *a, **k: started[0].kill())  # taskkill
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        other = f"http://127.0.0.1:{s.getsockname()[1]}/v1"
    server = ollama.Server()
    try:
        assert server.ensure(url) is True
        assert server.ensure(other) is True
        assert len(started) == 2 and started[0].wait(5) is not None
    finally:
        for p in started:
            p.kill()
            p.wait()


def test_bad_address_is_readable():
    with pytest.raises(AgentError, match="адрес"):
        ollama.Server().ensure("http://127.0.0.1:abc/v1")


def test_exe_in_the_current_folder_is_not_run(tmp_path, monkeypatch):
    planted, installed = tmp_path / "downloads", tmp_path / "bin"
    for d in (planted, installed):
        d.mkdir()
        (d / "ollama.exe").write_bytes(b"MZ")
    monkeypatch.chdir(planted)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "none"))
    monkeypatch.setenv("PATH", ".")
    assert ollama.find_exe() is None
    monkeypatch.setenv("PATH", str(installed))
    assert ollama.find_exe() == str(installed / "ollama.exe")


def test_not_installed_and_remote(url, monkeypatch):
    monkeypatch.setattr(ollama, "find_exe", lambda: None)
    with pytest.raises(AgentError, match="winget install"):
        ollama.Server().ensure(url)
    assert ollama.Server().ensure("http://192.168.1.5:11434/v1") is False


def test_old_default_model_is_kept_until_the_new_one_is_pulled():
    cfg, old = settings.LLMConfig(), settings.OLD_DEFAULT_MODEL
    assert settings.installed_model(cfg, [old]).model == old
    assert settings.installed_model(cfg, [old, cfg.model]) == cfg
    assert settings.installed_model(cfg, []) == cfg
    mine = settings.LLMConfig(model="my-model")
    assert settings.installed_model(mine, [old]) == mine


def test_old_profile_becomes_ollama(tmp_path):
    qs = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert settings.load_config(qs).provider == "ollama"
    qs.setValue("llm/provider", "openai")
    qs.setValue("llm/base_url", "http://localhost:11434/v1")
    cfg = settings.load_config(qs)
    assert (cfg.provider, cfg.base_url) == ("ollama", "http://127.0.0.1:11434/v1")
    qs.setValue("llm/base_url", "http://localhost:1234/v1")
    assert settings.load_config(qs).provider == "openai"
