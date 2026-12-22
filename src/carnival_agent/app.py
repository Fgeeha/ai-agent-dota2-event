"""Qt window: overlay over the game or a panel on a second monitor."""

import html
import logging
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QLocale, QObject, QSettings, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import advisor, agent, catalog, gsi, hotkeys, i18n, settings, stats, updater, vision
from .catalog import MAGIC, PHYS
from .providers import AgentError

logger = logging.getLogger(__name__)



class Bus(QObject):
    """Cross-thread signals (GSI server, hotkeys, workers -> UI thread)."""
    game = Signal(object)
    scan = Signal()
    toggle = Signal()
    data_ready = Signal(object, object)
    advice = Signal(object)
    status = Signal(str)
    update_found = Signal(object)
    quit = Signal()


def _background(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


BUILDS = [("build_auto", None), ("build_phys", PHYS), ("build_magic", MAGIC)]
_TITLED = {"souvenir", "antique", "shop"}
_PANEL_STYLE = ("QWidget{background:#140f1f;color:#f3e9ff;font-size:14px}"
                "QPushButton,QComboBox{background:#2a2140;border:1px solid #4a3d66;"
                "padding:4px 8px}")


def render(a: advisor.Advice, c: catalog.Catalog, lang: str) -> str:
    """Advice as rich text: verdict first, then every option with its short reasons."""
    esc = html.escape

    def t(msg: i18n.Msg | str, *args: object) -> str:
        return esc(i18n.tr(msg, lang, *args))

    hero = c.hero_names.get(a.hero_id or "") or i18n.tr("hero_unknown", lang)
    head = t("head", hero, i18n.Msg(a.build))
    if a.screen in _TITLED:
        head = f"{t('screen_' + a.screen)} — {head}"
    parts = [f"<div style='color:#b9a7d6'>{head}</div>"] if a.hero_id or a.screen in _TITLED else []
    parts.append(f"<div style='font-size:20px;font-weight:bold;color:#ffd36b'>"
                 f"{t(a.headline)}</div>")
    group = ""
    for o in a.options:
        if o.group and o.group != group:
            group = o.group
            parts.append(f"<div style='margin-top:8px;color:#b9a7d6'><b>{t(group)}</b></div>")
        color = "#8dff8d" if o.best else "#ff9b9b" if o.fit < 0 else "#f3e9ff"
        parts.append(f"<div style='margin-top:6px'><b style='color:{color}'>"
                     f"{'★' if o.best else '•'} {esc(o.name)}</b><br>"
                     f"<span style='color:#a99fbd'>{' · '.join(t(n) for n in o.notes)}"
                     "</span></div>")
    if a.save_for:
        parts.append(f"<div style='margin-top:10px'><b>{t('save_for')}</b> "
                     f"{esc(', '.join(a.save_for))}</div>")
    return "".join(parts)


class Window(QWidget):
    def __init__(self, bus: Bus) -> None:
        super().__init__()
        self.bus = bus
        self.settings = QSettings("CarnivalAgent", "CarnivalAgent")
        self.stats = stats.Stats({})
        self.catalog = catalog.Catalog({})
        self.game = gsi.GameState()
        self.advice: advisor.Advice | None = None
        self.busy = False
        self.pending_update: updater.Update | None = None
        self.dota_lang: str | None = None  # Steam language of Dota, found by _setup_gsi
        self.keys = dict(hotkeys.DEFAULTS)

        self.hero_box = QComboBox()
        self.hero_box.currentIndexChanged.connect(self._hero_picked)
        self.build_box = QComboBox()
        for key, value in BUILDS:
            self.build_box.addItem(key, value)
        self.build_box.setCurrentIndex(max(0, self.build_box.findData(
            self.settings.value("build"))))
        self.build_box.currentIndexChanged.connect(self._build_picked)
        self.body = QLabel()
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setWordWrap(True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.scan_btn = QPushButton()
        self.scan_btn.clicked.connect(bus.scan.emit)
        self.mode_btn = QPushButton()
        self.mode_btn.clicked.connect(bus.toggle.emit)
        self.listener = None
        self.cfg_btn = QPushButton()
        self.cfg_btn.clicked.connect(self._open_settings)
        self.update_btn = QPushButton()
        self.update_btn.hide()
        self.update_btn.clicked.connect(self._install_update)

        buttons = QHBoxLayout()
        for b in (self.scan_btn, self.mode_btn, self.cfg_btn, self.update_btn):
            buttons.addWidget(b)
        self.controls = QWidget()
        self.controls.setLayout(buttons)
        pickers = QHBoxLayout()
        pickers.addWidget(self.hero_box, 2)
        pickers.addWidget(self.build_box, 1)
        self.pickers = QWidget()
        self.pickers.setLayout(pickers)
        layout = QVBoxLayout(self)
        for w in (self.pickers, self.body, self.status, self.controls):
            layout.addWidget(w)
        layout.setStretch(1, 1)

        bus.game.connect(self.set_game)
        bus.scan.connect(self.scan)
        bus.toggle.connect(self.toggle_mode)
        bus.data_ready.connect(self.set_data)
        bus.advice.connect(self.on_advice)
        bus.status.connect(self.status.setText)
        bus.update_found.connect(self.on_update)
        self.apply_mode(self.settings.value("mode", self._default_mode()))
        self.apply_hotkeys(hotkeys.load(self.settings))
        self.retranslate()
        self.body.setText(self.t("loading"))

    @property
    def lang(self) -> str:
        return i18n.resolve(str(self.settings.value("ui/lang", "auto")), self.dota_lang,
                            QLocale.system().name())

    def t(self, key: str, *args: object) -> str:
        return i18n.tr(key, self.lang, *args)

    def retranslate(self) -> None:
        """Re-apply every visible text in the current language (no new scan needed)."""
        self.setWindowTitle(self.t("title"))
        self.cfg_btn.setText(self.t("settings_btn"))
        self.scan_btn.setText(self.t("ask_btn", self.keys["scan"]))
        self.mode_btn.setText(self.t("mode_btn", self.keys["mode"]))
        for i, (key, _) in enumerate(BUILDS):
            self.build_box.setItemText(i, self.t(key))
        if self.hero_box.count():
            self.hero_box.setItemText(0, self.t("hero_pick"))
        if self.pending_update:
            self.update_btn.setText(self.t("update_btn", self.pending_update.version))
        if self.advice:
            self.body.setText(render(self.advice, self.catalog, self.lang))

    def apply_hotkeys(self, keys: dict[str, str]) -> None:
        """(Re)start the global listener; called at startup and after the settings dialog."""
        self.keys = keys
        self.scan_btn.setText(self.t("ask_btn", keys["scan"]))
        self.mode_btn.setText(self.t("mode_btn", keys["mode"]))
        if self.listener is not None:
            self.listener.stop()
        self.listener = hotkeys.start(keys, {"scan": self.bus.scan.emit,
                                             "mode": self.bus.toggle.emit})

    # ---- modes ----------------------------------------------------------
    @staticmethod
    def _default_mode() -> str:
        return "panel" if len(QGuiApplication.screens()) > 1 else "overlay"

    @staticmethod
    def game_screen():
        return QGuiApplication.primaryScreen()

    def apply_mode(self, mode: str) -> None:
        self.mode = mode
        self.settings.setValue("mode", mode)
        self.hide()
        if mode == "overlay":
            # Click-through, always on top; Dota must run in borderless/windowed mode.
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                                | Qt.WindowType.WindowStaysOnTopHint
                                | Qt.WindowType.WindowTransparentForInput)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setStyleSheet("QWidget{background:rgba(15,10,25,190);color:#f3e9ff;"
                               "font-size:13px}")
            self.controls.hide()
            self.pickers.hide()
            geo = self.game_screen().availableGeometry()
            self.resize(380, 360)
            self.move(geo.right() - 360, geo.top() + 80)
        else:
            self.setWindowFlags(Qt.WindowType.Window)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            self.setStyleSheet(_PANEL_STYLE)
            self.controls.show()
            self.pickers.show()
            others = [s for s in QGuiApplication.screens() if s != self.game_screen()]
            geo = (others[0] if others else self.game_screen()).availableGeometry()
            self.resize(480, 540)
            self.move(geo.left() + 40, geo.top() + 40)
        self.show()

    def toggle_mode(self) -> None:
        self.apply_mode("panel" if self.mode == "overlay" else "overlay")

    # ---- data -----------------------------------------------------------
    def set_data(self, s: stats.Stats, c: catalog.Catalog) -> None:
        self.stats, self.catalog = s, c
        self.hero_box.blockSignals(True)
        self.hero_box.clear()
        self.hero_box.addItem(self.t("hero_pick"), None)
        for hid, name in sorted(c.hero_names.items(), key=lambda x: x[1]):
            self.hero_box.addItem(name, hid)
        self.hero_box.blockSignals(False)
        self.bus.status.emit(self.t("stats_from", s.fetched_at))
        self.set_game(self.game)

    @property
    def build(self) -> str | None:
        return self.build_box.currentData()

    def _current_build(self) -> str:
        return self.build or advisor.hero_build(self.stats, self.catalog, self.game.hero,
                                                self.game.items)

    def _hero_picked(self) -> None:
        hid = self.hero_box.currentData()
        if hid and hid != self.game.hero:
            self.set_game(replace(self.game, hero=hid))

    def _build_picked(self) -> None:
        self.settings.setValue("build", self.build)
        self.set_game(self.game)

    def set_game(self, game: gsi.GameState) -> None:
        """New hero/gold/inventory: refresh the hero overview (a scan result stays until then)."""
        hero_changed = game.hero != self.game.hero
        self.game = game
        idx = self.hero_box.findData(game.hero)
        if idx >= 0:
            self.hero_box.blockSignals(True)
            self.hero_box.setCurrentIndex(idx)
            self.hero_box.blockSignals(False)
        if hero_changed or self.advice is None or self.advice.screen == "none":
            self.show_advice(advisor.overview(game.hero, self._current_build(),
                                              self.stats, self.catalog))

    def show_advice(self, a: advisor.Advice) -> None:
        self.advice = a
        self.body.setText(render(a, self.catalog, self.lang))

    # ---- agent ----------------------------------------------------------
    def _open_settings(self) -> None:
        dlg = settings.SettingsDialog(settings.load_config(self.settings), self.keys,
                                      str(self.settings.value("ui/lang", "auto")), self)
        if dlg.exec():
            settings.save_config(self.settings, dlg.config())
            hotkeys.save(self.settings, dlg.keys())
            self.settings.setValue("ui/lang", dlg.language())
            self.apply_hotkeys(dlg.keys())
            self.retranslate()
            self.status.clear()  # the last status line was written in the old language

    def scan(self) -> None:
        if self.busy:
            return
        cfg = settings.load_config(self.settings)
        self.busy = True
        self.bus.status.emit(self.t("looking", cfg.model))
        # Hide the overlay so it does not cover the cards in the screenshot.
        was_overlay = self.mode == "overlay"
        if was_overlay:
            self.hide()

        def grab() -> None:
            jpeg = vision.capture_jpeg(self.game_screen())
            if was_overlay:
                self.show()
            _background(self._run_agent, cfg, jpeg, self.stats, self.catalog, self.build)

        QTimer.singleShot(120, grab)

    def _run_agent(self, cfg: settings.LLMConfig, jpeg: bytes, s: stats.Stats,
                   c: catalog.Catalog, build: str | None) -> None:
        """Worker thread: talks to the model, reports back through signals only."""
        try:
            provider = agent.make_provider(cfg.provider, cfg.base_url, cfg.model, cfg.api_key)
            self.bus.advice.emit(agent.run(provider, s, c, jpeg, lambda: self.game, build))
        except AgentError as e:
            self.bus.advice.emit(e)
        except Exception as e:  # thread boundary: never leave the UI stuck in "busy"
            logger.exception("Agent crashed")
            self.bus.advice.emit(AgentError(f"внутренняя ошибка: {e}"))

    def on_advice(self, result: agent.Recommendation | AgentError) -> None:
        self.busy = False
        if isinstance(result, AgentError):
            self.bus.status.emit(self.t("error", result))
            return
        logger.info("Agent trace: %s", " -> ".join(result.trace))
        a = result.advice
        if a is None:
            return
        if a.hero_id and a.hero_id != self.game.hero:
            self.game = replace(self.game, hero=a.hero_id)
            idx = self.hero_box.findData(a.hero_id)
            self.hero_box.blockSignals(True)
            self.hero_box.setCurrentIndex(max(idx, 0))
            self.hero_box.blockSignals(False)
        self.show_advice(a)
        self.bus.status.emit(self.t("done", self.keys["scan"]))

    # ---- updates --------------------------------------------------------
    def on_update(self, upd: updater.Update) -> None:
        self.pending_update = upd
        self.update_btn.setText(self.t("update_btn", upd.version))
        self.update_btn.show()
        self.bus.status.emit(self.t("update_available", upd.version,
                                    updater.current_version()))

    def _install_update(self) -> None:
        upd = self.pending_update
        if upd is None:
            return
        self.update_btn.setEnabled(False)
        self.bus.status.emit(self.t("downloading", upd.version))
        temp = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.TempLocation)) / "CarnivalAgent"
        _background(self._download_update, upd, temp)

    def _download_update(self, upd: updater.Update, temp: Path) -> None:
        """Worker thread: the installer replaces the exe, so the app quits after launching it."""
        try:
            if updater.install(upd, temp):
                self.bus.quit.emit()
        except OSError as e:
            logger.warning("Update download failed: %s", e)
            self.bus.status.emit(self.t("download_failed", e))


def _setup_gsi(bus: Bus, win: Window) -> None:
    dota = gsi.find_dota(gsi.steam_libraries())
    win.dota_lang = gsi.dota_language(dota)
    win.retranslate()
    if dota:
        try:
            gsi.install_config(dota)
        except OSError as e:
            logger.warning("Cannot write GSI config: %s", e)
    try:
        gsi.serve(bus.game.emit)
    except OSError as e:
        bus.status.emit(win.t("gsi_busy", gsi.PORT, e))


def _check_update(bus: Bus) -> None:
    upd = updater.check(updater.current_version())
    if upd:
        bus.update_found.emit(upd)


def run() -> int:
    logging.basicConfig(level=logging.INFO)
    app = QApplication([])
    app.setApplicationName("CarnivalAgent")
    app.setApplicationVersion(updater.current_version())
    bus = Bus()
    bus.quit.connect(app.quit)
    win = Window(bus)
    win.setWindowTitle(f"{win.windowTitle()} v{app.applicationVersion()}")
    data_dir = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation))
    _background(lambda: bus.data_ready.emit(stats.load(data_dir / "item_winrates.json"),
                                            catalog.load(data_dir / "catalog.json")))
    _background(_check_update, bus)
    _setup_gsi(bus, win)
    win.show()
    return app.exec()
