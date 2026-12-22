"""Qt window: overlay over the game or a panel on a second monitor."""

import ctypes
import logging
import sys
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import (
    QLocale,
    QObject,
    QRect,
    QSettings,
    QStandardPaths,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QGuiApplication, QIcon, QImage
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import (
    advisor,
    agent,
    catalog,
    gsi,
    highlight,
    hotkeys,
    i18n,
    icons,
    locate,
    ollama,
    settings,
    stats,
    updater,
    view,
    vision,
)
from .catalog import MAGIC, PHYS
from .providers import AgentError

logger = logging.getLogger(__name__)



class Bus(QObject):
    """Cross-thread signals (GSI server, hotkeys, workers -> UI thread)."""
    game = Signal(object)
    scan = Signal()
    toggle = Signal()
    data_ready = Signal(object, object)
    advice = Signal(object, object)  # result, the screenshot it was made from
    status = Signal(str)
    icons_ready = Signal()
    update_found = Signal(object)
    quit = Signal()


def _background(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


BUILDS = [("build_auto", None), ("build_phys", PHYS), ("build_magic", MAGIC)]
WATCH_MS = 1000  # how often the highlights are checked against the screen
OVERLAY_WIDTH = 380
OVERLAY_MARGIN = 20  # gap to the right edge of the game screen
SHOP_HALF_WIDTH = 385 / 656  # of the screen height: the shop is centred and scales with it
_MAX_SIZE = 16777215  # QWIDGETSIZE_MAX: lifts a fixed size
_PANEL_STYLE = ("QWidget{background:#140f1f;color:#f3e9ff;font-size:14px}"
                "QPushButton,QComboBox{background:#2a2140;border:1px solid #4a3d66;"
                "padding:4px 8px}")


class Window(QWidget):
    def __init__(self, bus: Bus) -> None:
        super().__init__()
        self.bus = bus
        self.settings = QSettings("CarnivalAgent", "CarnivalAgent")
        self.stats = stats.Stats({})
        self.catalog = catalog.Catalog({})
        self.game = gsi.GameState()
        self.icons = icons.Icons(Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation)))
        self.advice: advisor.Advice | None = None
        self.busy = False
        self.highlight = highlight.Highlight()
        self.ollama = ollama.Server()
        self.shot: QImage | None = None  # the screen the current advice was made from
        # What to buy or take: (place in screenshot pixels, label, its look when it was found)
        self.targets: list[tuple[QRect, str, list[float], float]] = []
        self.watch = QTimer(self)
        self.watch.timeout.connect(self._update_highlight)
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
        bus.status.connect(self._set_status)
        bus.icons_ready.connect(self.retranslate)
        bus.icons_ready.connect(self._find_targets)
        bus.update_found.connect(self.on_update)
        self.apply_mode(self.settings.value("mode", self._default_mode()))
        self.apply_hotkeys(hotkeys.load(self.settings))
        self.retranslate()
        self._set_body(self.t("loading"))

    @property
    def lang(self) -> str:
        return i18n.resolve(str(self.settings.value("ui/lang", "auto")), self.dota_lang,
                            QLocale.system().name())

    def t(self, key: str, *args: object) -> str:
        return i18n.tr(key, self.lang, *args)

    def retranslate(self) -> None:
        """Re-apply every visible text in the current language (no new scan needed)."""
        self.setWindowTitle(f'{self.t("title")} v{updater.current_version()}')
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
            self.show_advice(self.advice)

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
        # Start from a fresh native window: on Windows the panel's one, once turned into a
        # translucent overlay, stays completely blank until the next mode switch.
        self.destroy()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, mode == "overlay")
        if mode == "overlay":
            # Click-through, always on top; Dota must run in borderless/windowed mode.
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                                | Qt.WindowType.WindowStaysOnTopHint
                                | Qt.WindowType.WindowTransparentForInput)
            self.setStyleSheet("QWidget{background:rgba(15,10,25,190);color:#f3e9ff;"
                               "font-size:13px}")
            self.controls.hide()
            self.pickers.hide()
            self._fit_overlay()
        else:
            self.setWindowFlags(Qt.WindowType.Window)
            self.setMinimumSize(0, 0)
            self.setMaximumSize(_MAX_SIZE, _MAX_SIZE)
            self.setStyleSheet(_PANEL_STYLE)
            self.controls.show()
            self.pickers.show()
            others = [s for s in QGuiApplication.screens() if s != self.game_screen()]
            geo = (others[0] if others else self.game_screen()).availableGeometry()
            self.resize(480, 540)
            self.move(geo.left() + 40, geo.top() + 40)
        self.show()
        if mode == "overlay":
            self.watch.start(WATCH_MS)
        else:
            self.watch.stop()
            self.highlight.show_marks([], QRect())

    def _fit_overlay(self) -> None:
        """Size the overlay to its text (it also shrinks back) and keep it on the screen."""
        if self.mode != "overlay":
            return
        screen = self.game_screen()
        geo = screen.availableGeometry()
        # On 16:9 the usual width would cover the shop, so take only the room next to it.
        size = screen.geometry()
        room = int(size.width() / 2 - SHOP_HALF_WIDTH * size.height())
        width, margin = OVERLAY_WIDTH, OVERLAY_MARGIN
        if room < width + margin:
            width, margin = max(300, room - 8), 4
        layout = self.layout()
        layout.activate()  # drop the size hints of the hidden panel controls
        height = min(layout.totalHeightForWidth(width), geo.height() - 100)
        self.setFixedSize(width, height)
        self.move(geo.right() + 1 - width - margin, geo.top() + 80)

    def _set_body(self, text: str) -> None:
        self.body.setText(text)
        self._fit_overlay()

    def _set_status(self, text: str) -> None:
        self.status.setText(text)
        self._fit_overlay()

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
            self.shot, self.targets = None, []  # the frames belonged to the replaced advice

    def show_advice(self, a: advisor.Advice) -> None:
        self.advice = a
        self._set_body(view.render(a, self.catalog, self.lang, self.icons.file))
        missing = self.icons.missing(view.icon_paths(a, self.catalog))
        if missing:  # shown without them now, drawn again once they arrive
            _background(self._fetch_icons, missing)

    def _fetch_icons(self, paths: list[str]) -> None:
        """Worker thread."""
        if self.icons.fetch(paths):
            self.bus.icons_ready.emit()

    # ---- highlights over the game (overlay mode) ----------------------------
    def _find_targets(self) -> None:
        """Places of the advised items or card on the screenshot the advice was made from."""
        self.targets = []
        a, img = self.advice, self.shot
        if a is None or img is None:
            return
        places: list[tuple[QRect, str]] = []
        if a.buy:
            files = {i: self.icons.file(self.catalog.icons.get(i)) for i in a.buy}
            found = locate.shop_items(img, {i: QImage(str(f)) for i, f in files.items() if f})
            places = [(r, "act_buy") for r in found.values()]
        elif a.card and (r := locate.reward_card(img, *a.card)):
            places = [(r, "act_take")]
        self.targets = [(r, key, locate.thumbnail(img, r), locate.brightness(img, r))
                        for r, key in places]

    def _skill_mark(self, img: QImage) -> tuple[QRect, str] | None:
        """The ability to put the available point into, if there is one."""
        a = self.advice
        slots = locate.ability_slots(img) if a else None
        if a is None or slots is None:
            return None
        if a.ultimate and locate.can_level(img, slots.ultimate):
            return slots.ultimate, a.ultimate
        places = {s.name: s.slot for s in self.catalog.skills.get(a.hero_id or "", ())}
        for name in a.skills:
            place = places.get(name, 0)
            if 1 <= place <= len(slots.basic) and locate.can_level(img, slots.basic[place - 1]):
                return slots.basic[place - 1], name
        return None

    def _update_highlight(self) -> None:
        """Frames appear only while the thing they point at is really on the screen."""
        if self.mode != "overlay":
            return
        screen = self.game_screen()
        img = vision.capture(screen)
        if img.isNull():
            return
        ratio = img.width() / screen.geometry().width()

        def logical(r: QRect) -> QRect:
            return QRect(round(r.x() / ratio), round(r.y() / ratio),
                         round(r.width() / ratio), round(r.height() / ratio))

        marks = [highlight.Mark(logical(r), self.t(key), highlight.BUY)
                 for r, key, look, light in self.targets if locate.still_there(img, r, look, light)]
        skill = self._skill_mark(img)
        if skill:
            marks.append(highlight.Mark(logical(skill[0]), f"{self.t('mark_level')}: {skill[1]}",
                                        highlight.LEVEL))
        self.highlight.show_marks(marks, screen.geometry())

    # ---- agent ----------------------------------------------------------
    def _open_settings(self) -> None:
        dlg = settings.SettingsDialog(settings.load_config(self.settings), self.keys,
                                      str(self.settings.value("ui/lang", "auto")), self,
                                      self.ollama)
        if dlg.exec():
            settings.save_config(self.settings, dlg.config())
            hotkeys.save(self.settings, dlg.keys())
            self.settings.setValue("ui/lang", dlg.language())
            self.apply_hotkeys(dlg.keys())
            self.retranslate()
            self.status.clear()  # the last status line was written in the old language
            self.start_server()

    def start_server(self) -> None:
        """With the Ollama profile, have its server up before the first question."""
        cfg = settings.load_config(self.settings)
        if cfg.provider == "ollama":
            _background(self._start_server, cfg.base_url)

    def _start_server(self, base_url: str) -> None:
        """Worker thread."""
        try:
            if self.ollama.ensure(base_url):
                self.bus.status.emit(self.t("ollama_started"))
        except AgentError as e:
            self.bus.status.emit(self.t("error", e))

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
            self.watch.stop()
            self.highlight.show_marks([], QRect())
        # Icons may arrive during the scan: the old advice must not be looked for on a new screen.
        self.shot, self.targets = None, []

        def grab() -> None:
            shot = vision.capture(self.game_screen())
            jpeg = vision.to_jpeg(shot)
            if was_overlay:
                self.show()
                self.watch.start(WATCH_MS)
            _background(self._run_agent, cfg, jpeg, shot, self.stats, self.catalog, self.build)

        QTimer.singleShot(120, grab)

    def _run_agent(self, cfg: settings.LLMConfig, jpeg: bytes, shot: QImage, s: stats.Stats,
                   c: catalog.Catalog, build: str | None) -> None:
        """Worker thread: talks to the model, reports back through signals only."""
        try:
            if cfg.provider == "ollama":
                self.ollama.ensure(cfg.base_url)
                probe = agent.make_provider(cfg.provider, cfg.base_url, cfg.model, cfg.api_key)
                cfg = settings.installed_model(cfg, probe.list_models())
            provider = agent.make_provider(cfg.provider, cfg.base_url, cfg.model, cfg.api_key)
            self.bus.advice.emit(agent.run(provider, s, c, jpeg, lambda: self.game, build), shot)
        except AgentError as e:
            self.bus.advice.emit(e, None)
        except Exception as e:  # thread boundary: never leave the UI stuck in "busy"
            logger.exception("Agent crashed")
            self.bus.advice.emit(AgentError(f"внутренняя ошибка: {e}"), None)

    def on_advice(self, result: agent.Recommendation | AgentError, shot: QImage | None) -> None:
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
        self.shot = shot
        self.show_advice(a)
        self._find_targets()
        self._update_highlight()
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
    if sys.platform == "win32":  # otherwise the taskbar shows the icon of python.exe
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Fgeeha.CarnivalAgent")
    app = QApplication([])
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.ico"))))
    app.setApplicationName("CarnivalAgent")
    app.setApplicationVersion(updater.current_version())
    bus = Bus()
    bus.quit.connect(app.quit)
    win = Window(bus)
    data_dir = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation))
    _background(lambda: bus.data_ready.emit(stats.load(data_dir / "item_winrates.json"),
                                            catalog.load(data_dir / "catalog.json")))
    _background(_check_update, bus)
    _setup_gsi(bus, win)
    app.aboutToQuit.connect(win.ollama.stop)
    win.start_server()
    win.show()
    return app.exec()
