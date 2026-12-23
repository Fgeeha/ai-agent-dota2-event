# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

CarnivalAgent is a Windows desktop helper for the Dota 2 event **Dark Carnival: Midway of Madness**. It runs either as an overlay or as a panel on a second monitor. On F7 it captures the screen, and a tool-calling agent reads which choice is shown (souvenir, antique or shop) and the card names. The deterministic advisor then says what to take, buy or save gold for, given the hero and the physical or magical build. Python 3.12+, PySide6, uv. The UI text and README are in Russian; code and comments are in English.

## Commands

```bash
make install                          # uv sync
make run                              # uv run carnival-agent
make check                            # ruff + pytest (same as CI)
make format                           # ruff format + ruff check --fix
make build                            # PyInstaller onefile → dist/CarnivalAgent-X.Y.Z(.exe)
uv run pytest tests/test_advisor.py -k souvenir  # single test by name
```

CI (`.github/workflows/build.yml`) does three things:
- runs `uv sync --locked`, ruff and pytest on Ubuntu and Windows;
- builds the Windows exe;
- on a `v*` tag, publishes a GitHub Release.

The version lives only in `pyproject.toml`. CI fails if a `vX.Y.Z` tag does not match it. The MSI is built by WiX 6 (`packaging/CarnivalAgent.wxs`), and its `UpgradeCode` must never change. The exe is built by `packaging/build.py`, locally and in CI: it puts the version into the file name and the file properties. The icon source is `packaging/icon.svg`; after changing it run `uv run python packaging/make_icon.py`.

Because CI uses `--locked`, keep `uv.lock` in sync whenever you change dependencies.

## Architecture

Data flows through these modules in `src/carnival_agent/`:

- **`catalog.py`** loads the midwaywiki dataset.
  - The URL is `assets/data-en-<hash>.json`. The hash changes on every wiki deploy, so the URL is read from the `https://midwaywiki.com/souvenirs` HTML each time. The dataset is cached.
  - Each souvenir carries `heroes_core` / `heroes_flex`, and each hero carries offer `pools` (items, antiques, souvenirs, flex_souvenirs).
  - `guess_hero()` uses the pools to name the hero from the cards alone.
  - `resolve()` fuzzy-matches on-screen names. Card names are English even in the Russian client.
  - `damage_kind()` tags entries `phys` / `magic` / `any`. It is a keyword heuristic over the description, ability names and `shop_group`; when it misclassifies something, fix the regexes or the group sets.
- **`advisor.py`** makes every decision; the model makes none.
  - `evaluate(screen, names, hero, build, …)` → `Advice` (headline, options with Russian notes, `save_for`).
  - Souvenirs: core > flex, plus build fit.
  - Antiques and shop items: smoothed winrate from `item_stats`. Off-build items never win while an on-build one is offered.
  - Shop (`_shop`): rates finished items, never their components, because winrates are of items held at the end of a run. Each item is compared with items of similar cost (`PEER_COST`). The cost to finish comes from the recipes minus the inventory; on-screen prices only adjust it when plausible (`_price`), since local models misread them.
  - `skill_order()` is an estimate from ability damage and cooldowns. No source publishes skill orders for the event, so the UI must keep calling it an estimate. Two forms of one ability (Kez, Troll Warlord) are merged through `catalog._SAME_SKILL`.
  - `hero_build()` comes from the GSI inventory, falling back to the hero's `top_items` when the inventory has no finished attack or spell items (boots and loose components are ignored).
- **`stats.py`** is the only source of winrates.
  - It downloads `https://midwaywiki.com/api/stats/item_winrates.json` (`heroes[npc_id].top_relics`) and caches the raw bytes in the app data dir. If the network is down, it falls back to the cache.
  - `Stats.rank(hero, offered, source)` (`top_relics` = antiques, `item_stats` = every item, `top_items`) orders by a Bayesian-smoothed winrate (`PRIOR_GAMES=500` toward the hero's base winrate), so relics with few games don't jump to the top.
  - Ids are `npc_dota_hero_*` and `item_dc_*` / `item_dark_carnival_*`. `hero_name()` / `relic_name()` turn them into display names, with manual overrides for awkward ids.
- **`gsi.py`** handles Dota Game State Integration.
  - It finds the Dota install via the Windows registry and `libraryfolders.vdf`, then writes a cfg into `game/dota/cfg/gamestate_integration/`.
  - It listens on `127.0.0.1:53071` and fires `GameState(hero, gold, items)` only when that state changes.
  - The user must add the `-gamestateintegration` launch option. Without GSI, the hero is taken from the screen or picked manually.
- **`agent.py`** holds the prompt and 2 tools: `list_heroes` and `submit_screen(screen, cards, builds, offers, hero)` (`builds` and `offers` are for the shop).
  - Keep the answer short: printing it is most of the latency on local models. The hero goes in the first message instead of a tool call, and `offers` are strings `"NAME [OLD PRICE] PRICE"`, in screen order, parsed by `_offer()`.
  - The model only transcribes what is on screen; `submit_screen` hands it to `advisor.evaluate`.
  - The catalog is deliberately kept out of the prompt, so local models stay fast (warm `qwen3-vl:4b-instruct`: about 1 s for cards, about 2 s for a shop).
- **`providers.py`** runs the same agent loop (at most `MAX_STEPS=6`) over two wire formats:
  - `OpenAICompatProvider` uses plain urllib with `/v1/chat/completions`, a base64 `image_url` and `tools`. This covers Ollama, LM Studio, llama.cpp and vLLM.
  - `AnthropicProvider` uses `client.beta.messages.create` with `server-side-fallback-2026-07-01`. It passes the assistant content back verbatim and puts all tool_results in one user message.
  - All errors are mapped to `AgentError` with a user-facing Russian message.
- **`settings.py`** stores the provider, URL, model and API key in `QSettings`. Profiles are `ollama`, `openai` (any other compatible server) and `anthropic`. The default is Ollama with `qwen3-vl:4b-instruct`, which supports both vision and tools and reads the real test screens as well as 8b (2b, `qwen3.5:2b` and LFM2.5-VL-3B do not); the non-thinking variant is used for latency. It also contains the settings dialog with a connection check.
- **`ollama.py`** starts `ollama serve` (hidden, Windows only) when the `ollama` profile is active and nothing answers on its URL: at startup, after the settings dialog and before each scan. It stops only the server it started itself.
- **`view.py`** renders `Advice` as Qt rich text (verdict card, icon rows). Only the QLabel HTML subset works; always escape names, they come from the screen.
- **`icons.py`** downloads wiki icons on demand into the app data dir and validates the dataset paths.
- **`locate.py`** finds shop rows (by icon), reward cards, ability slots and the "+" button on a screenshot, without the model. All constants are in 1/656 of the screen height from the centre, measured on a 3440x1440 screenshot; if Valve moves the UI, re-measure them there. Heroes with four abilities have bigger, wider-spaced icons than heroes with five; six and more have not been measured.
- **`highlight.py`** is the click-through window with frames over the game (overlay mode only). `Window._update_highlight()` runs every second and drops a frame once its target is gone. Nothing may be drawn over the "+" button or the item icons, because the next check reads them from the same screen.
- **`vision.py`** only does screen capture (`QScreen.grabWindow` → JPEG with the longest side at most 1568).
- **`updater.py`** checks the GitHub `releases/latest` tag against `importlib.metadata.version("carnival-agent")`. PyInstaller must keep `--copy-metadata carnival-agent`, otherwise the exe reports `0.0.0`. On Windows it downloads the `.msi` asset and runs `msiexec /passive`, after which the app quits.
- **`hotkeys.py`** handles user-configurable global hotkeys. Defaults are F7 (ask agent) and F8 (overlay⇄panel).
  - They are stored in QSettings as Qt portable text (`"Ctrl+Shift+F5"`) and converted by `to_pynput()` to `"<ctrl>+<shift>+<f5>"`.
  - Only F1–F20 are allowed, because pynput on Linux rejects F21+.
  - `start()` returns a listener; `Window.apply_hotkeys()` stops the old one and starts a new one after the settings dialog closes.
- **`i18n.py`** holds the Russian/English texts.
  - The advisor returns `Msg(key, args)` rather than finished strings. `render()` and `Window.t()` translate them, so a language switch re-renders without a new scan.
  - Setting `ui/lang` takes `auto`, `ru` or `en`. With `auto`, `gsi.dota_language()` reads `appmanifest_570.acf` `UserConfig.language` and falls back to the Steam registry `Language`, then to the OS locale.
  - Add every new UI string to both tables; a test checks that the key sets match.
- **`app.py`** is the Qt window, signal `Bus`, the render of `Advice`, the build picker and the GSI wiring.
  - Overlay mode is a frameless, click-through window that stays on top. It needs Dota in borderless mode.
  - `apply_mode()` must `destroy()` the native window before changing flags; otherwise the first panel → overlay switch shows an empty overlay on Windows. `_fit_overlay()` sizes the overlay to its text, so set texts through `_set_body()` / `_set_status()`.
  - Panel mode is a normal window placed on a non-primary screen.
  - The agent runs in a worker thread and reports back through `Bus` signals. Every exception must be caught there; otherwise `busy` stays set and the scan hotkey stops working.

## Testing notes

- Tests use no network and no real model.
  - The fixtures are real data subsets: `item_winrates.json` (venomancer, legion_commander, arc_warden) and `catalog.json` (three heroes with their pools, the souvenirs in those pools, and all items).
  - `tests/test_advisor.py` encodes the real souvenir screenshot: Tachi / Flux Capacitor / Gummy Vitamin → Arc Warden.
  - `tests/test_agent.py` runs a `FakeServer` that replays scripted model replies. This is the quickest way to see the agent loop step by step.
  - The Anthropic path is tested through `client.with_options(base_url=...)`.
- The Qt modules (`app.py`, `settings.py`, `vision.py`) have no automated tests. Check them by hand with `QT_QPA_PLATFORM=offscreen`.
- Not yet verified end to end:
  - a real shop screen and an antique-choice screen (only the souvenir screen has been tested live);
  - GSI inside event matches;
  - running the Windows exe.
