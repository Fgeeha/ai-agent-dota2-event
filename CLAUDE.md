# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

CarnivalAgent is a Windows desktop helper for the Dota 2 event **Dark Carnival: Midway of Madness**. It shows the best relics for the current hero, either as an overlay or as a panel on a second monitor. On F9 it captures the screen and runs a tool-calling agent that reads the relic choice and picks one. Python 3.12+, PySide6, uv. The UI text and README are in Russian; code and comments are in English.

## Commands

```bash
make install                          # uv sync
make run                              # uv run carnival-agent
make check                            # ruff + pytest (same as CI)
make format                           # ruff format + ruff check --fix
make build                            # PyInstaller onefile → dist/CarnivalAgent(.exe)
uv run pytest tests/test_agent.py -k anthropic   # single test by name
```

CI (`.github/workflows/build.yml`) does three things:
- runs `uv sync --locked`, ruff and pytest on Ubuntu and Windows;
- builds the Windows exe;
- on a `v*` tag, publishes a GitHub Release.

The version lives only in `pyproject.toml`. CI fails if a `vX.Y.Z` tag does not match it. The MSI is built by WiX 6 (`packaging/CarnivalAgent.wxs`), and its `UpgradeCode` must never change.

Because CI uses `--locked`, keep `uv.lock` in sync whenever you change dependencies.

## Architecture

Data flows through these modules in `src/carnival_agent/`:

- **`stats.py`** is the only source of numbers.
  - It downloads `https://midwaywiki.com/api/stats/item_winrates.json` (`heroes[npc_id].top_relics`) and caches the raw bytes in the app data dir. If the network is down, it falls back to the cache.
  - `Stats.rank()` orders relics by a Bayesian-smoothed winrate (`PRIOR_GAMES=500` toward the hero's base winrate), so relics with few games don't jump to the top.
  - Ids are `npc_dota_hero_*` and `item_dc_*` / `item_dark_carnival_*`. `hero_name()` / `relic_name()` turn them into display names, with manual overrides for awkward ids.
- **`gsi.py`** handles Dota Game State Integration.
  - It finds the Dota install via the Windows registry and `libraryfolders.vdf`, then writes a cfg into `game/dota/cfg/gamestate_integration/`.
  - It listens on `127.0.0.1:53071` and fires a callback only when `hero.name` changes.
  - The user must add the `-gamestateintegration` launch option. Without GSI, the hero is taken from the screen or picked manually.
- **`agent.py`** holds the prompt, the 4 tools and the dispatch logic.
  - The tools are `get_current_hero`, `list_heroes`, `rank_relics` and `submit_recommendation`.
  - Design rule: the model only reads the screen and explains; every winrate comes from `stats` through the tools.
  - `dispatch` drops ids the model invents that are not in `Stats`.
  - `make_provider()` chooses the backend.
- **`providers.py`** runs the same agent loop (at most `MAX_STEPS=6`) over two wire formats:
  - `OpenAICompatProvider` uses plain urllib with `/v1/chat/completions`, a base64 `image_url` and `tools`. This covers Ollama, LM Studio, llama.cpp and vLLM.
  - `AnthropicProvider` uses `client.beta.messages.create` with `server-side-fallback-2026-07-01`. It passes the assistant content back verbatim and puts all tool_results in one user message.
  - All errors are mapped to `AgentError` with a user-facing Russian message.
- **`settings.py`** stores the provider, URL, model and API key in `QSettings`. The default is Ollama with `qwen3-vl:8b-instruct`, which supports both vision and tools; the non-thinking variant is used for latency. It also contains the settings dialog with a connection check.
- **`vision.py`** only does screen capture (`QScreen.grabWindow` → JPEG with the longest side at most 1568).
- **`updater.py`** checks the GitHub `releases/latest` tag against `importlib.metadata.version("carnival-agent")`. PyInstaller must keep `--copy-metadata carnival-agent`, otherwise the exe reports `0.0.0`. On Windows it downloads the `.msi` asset and runs `msiexec /passive`, after which the app quits.
- **`app.py`** is the Qt window, signal `Bus`, pynput hotkeys (F9 ask agent, F8 overlay⇄panel) and the GSI wiring.
  - Overlay mode is a frameless, click-through window that stays on top. It needs Dota in borderless mode.
  - Panel mode is a normal window placed on a non-primary screen.
  - The agent runs in a worker thread and reports back through `Bus` signals. Every exception must be caught there; otherwise `busy` stays set and F9 stops working.

## Testing notes

- Tests use no network and no real model.
  - `tests/fixtures/item_winrates.json` is a real stats subset (venomancer, legion_commander).
  - `tests/test_agent.py` runs a `FakeServer` that replays scripted model replies. This is the quickest way to see the agent loop step by step.
  - The Anthropic path is tested through `client.with_options(base_url=...)`.
- The Qt modules (`app.py`, `settings.py`, `vision.py`) have no automated tests. Check them by hand with `QT_QPA_PLATFORM=offscreen`.
- Not yet verified end to end:
  - a real in-game relic-choice screen;
  - GSI inside event matches;
  - running the Windows exe.
