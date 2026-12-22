"""Qt window: overlay over the game or a panel on a second monitor."""

import html
import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QTimer, Signal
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

from . import agent, gsi, settings, stats, updater, vision
from .providers import AgentError

logger = logging.getLogger(__name__)

HOTKEY_SCAN = "<f9>"
HOTKEY_MODE = "<f8>"
TOP_N = 8


class Bus(QObject):
    """Cross-thread signals (GSI server, hotkeys, agent worker -> UI thread)."""
    hero = Signal(str)
    scan = Signal()
    toggle = Signal()
    stats_ready = Signal(object)
    advice = Signal(object)
    status = Signal(str)
    update_found = Signal(object)
    quit = Signal()


def _background(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


class Window(QWidget):
    def __init__(self, bus: Bus) -> None:
        super().__init__()
        self.bus = bus
        self.settings = QSettings("CarnivalAgent", "CarnivalAgent")
        self.stats = stats.Stats({})
        self.hero: str | None = None
        self.offered: list[str] | None = None
        self.reason = ""
        self.busy = False
        self.setWindowTitle("Dark Carnival — реликвии")

        self.hero_box = QComboBox()
        self.hero_box.currentIndexChanged.connect(self._hero_picked)
        self.body = QLabel("Загрузка статистики…")
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        scan_btn = QPushButton("Спросить агента (F9)")
        scan_btn.clicked.connect(bus.scan.emit)
        mode_btn = QPushButton("Оверлей ⇄ панель (F8)")
        mode_btn.clicked.connect(bus.toggle.emit)
        cfg_btn = QPushButton("Настройки…")
        cfg_btn.clicked.connect(self._open_settings)
        self.update_btn = QPushButton()
        self.update_btn.hide()
        self.update_btn.clicked.connect(self._install_update)
        self.update: updater.Update | None = None

        buttons = QHBoxLayout()
        for b in (scan_btn, mode_btn, cfg_btn, self.update_btn):
            buttons.addWidget(b)
        self.controls = QWidget()
        self.controls.setLayout(buttons)
        layout = QVBoxLayout(self)
        for w in (self.hero_box, self.body, self.status, self.controls):
            layout.addWidget(w)

        bus.hero.connect(self.set_hero)
        bus.scan.connect(self.scan)
        bus.toggle.connect(self.toggle_mode)
        bus.stats_ready.connect(self.set_stats)
        bus.advice.connect(self.on_advice)
        bus.status.connect(self.status.setText)
        bus.update_found.connect(self.on_update)
        self.apply_mode(self.settings.value("mode", self._default_mode()))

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
            self.hero_box.setEnabled(False)
            geo = self.game_screen().availableGeometry()
            self.resize(340, 320)
            self.move(geo.right() - 360, geo.top() + 80)
        else:
            self.setWindowFlags(Qt.WindowType.Window)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            self.setStyleSheet("QWidget{font-size:14px}")
            self.controls.show()
            self.hero_box.setEnabled(True)
            others = [s for s in QGuiApplication.screens() if s != self.game_screen()]
            geo = (others[0] if others else self.game_screen()).availableGeometry()
            self.resize(480, 540)
            self.move(geo.left() + 40, geo.top() + 40)
        self.show()

    def toggle_mode(self) -> None:
        self.apply_mode("panel" if self.mode == "overlay" else "overlay")

    # ---- data -----------------------------------------------------------
    def set_stats(self, s: stats.Stats) -> None:
        self.stats = s
        self.hero_box.blockSignals(True)
        self.hero_box.clear()
        self.hero_box.addItem("— выберите героя —", None)
        for hid in s.hero_ids:
            self.hero_box.addItem(stats.hero_name(hid), hid)
        self.hero_box.blockSignals(False)
        self.bus.status.emit(f"Статистика midwaywiki.com от {s.fetched_at}")
        if self.hero:
            self.set_hero(self.hero)
        self.render()

    def _hero_picked(self) -> None:
        hid = self.hero_box.currentData()
        if hid and hid != self.hero:
            self.hero, self.offered, self.reason = hid, None, ""
            self.render()

    def set_hero(self, hero_id: str) -> None:
        idx = self.hero_box.findData(hero_id)
        if idx >= 0:
            self.hero_box.setCurrentIndex(idx)
        if hero_id != self.hero:
            self.hero, self.offered, self.reason = hero_id, None, ""
        self.render()

    def render(self) -> None:
        if not self.hero:
            self.body.setText("Герой не определён: запустите матч (GSI), выберите вручную "
                              "или нажмите F9 — агент попробует узнать его по экрану.")
            return
        rows = self.stats.rank(self.hero, self.offered)
        title = html.escape(stats.hero_name(self.hero))
        if self.offered is not None:
            head = f"<b>{title}</b> — на экране {len(self.offered)} реликв."
            if not rows:
                head += "<br>Для этих реликвий нет статистики."
        else:
            head = f"<b>{title}</b> — лучшие реликвии"
        lines = [head, "<table cellspacing=4>"]
        for i, r in enumerate(rows[:TOP_N]):
            name = f"<b>★ {html.escape(r.name)}</b>" if i == 0 else html.escape(r.name)
            lines.append(f"<tr><td>{name}</td><td align=right>{r.winrate:.1f}%</td>"
                         f"<td align=right style='color:gray'>{r.games:,}</td></tr>")
        lines.append("</table>")
        if self.reason:
            lines.append(f"<p><i>Агент:</i> {html.escape(self.reason)}</p>")
        self.body.setText("".join(lines))

    # ---- agent ----------------------------------------------------------
    def _open_settings(self) -> None:
        dlg = settings.SettingsDialog(settings.load_config(self.settings), self)
        if dlg.exec():
            settings.save_config(self.settings, dlg.config())

    def scan(self) -> None:
        if self.busy:
            return
        cfg = settings.load_config(self.settings)
        self.busy = True
        self.bus.status.emit(f"Агент смотрит на экран ({cfg.model})…")
        # Hide the overlay so it does not cover the relic cards in the screenshot.
        was_overlay = self.mode == "overlay"
        if was_overlay:
            self.hide()

        def grab() -> None:
            jpeg = vision.capture_jpeg(self.game_screen())
            if was_overlay:
                self.show()
            _background(self._run_agent, cfg, jpeg, self.stats)

        QTimer.singleShot(120, grab)

    def _run_agent(self, cfg: settings.LLMConfig, jpeg: bytes, s: stats.Stats) -> None:
        """Worker thread: talks to the model, reports back through signals only."""
        try:
            provider = agent.make_provider(cfg.provider, cfg.base_url, cfg.model, cfg.api_key)
            self.bus.advice.emit(agent.run(provider, s, jpeg, lambda: self.hero))
        except AgentError as e:
            self.bus.advice.emit(e)
        except Exception as e:  # thread boundary: never leave the UI stuck in "busy"
            logger.exception("Agent crashed")
            self.bus.advice.emit(AgentError(f"внутренняя ошибка: {e}"))

    def on_advice(self, result: agent.Recommendation | AgentError) -> None:
        self.busy = False
        if isinstance(result, AgentError):
            self.bus.status.emit(f"Агент: {result}")
            return
        logger.info("Agent trace: %s", " -> ".join(result.trace))
        if result.hero_id and result.hero_id != self.hero:
            self.set_hero(result.hero_id)
        self.offered = result.offered or None
        self.reason = result.reason
        steps = len(result.trace)
        self.bus.status.emit(f"Агент: найдено реликвий на экране — {len(result.offered)}, "
                             f"вызовов инструментов — {steps}.")
        self.render()

    # ---- updates --------------------------------------------------------
    def on_update(self, upd: updater.Update) -> None:
        self.update = upd
        self.update_btn.setText(f"Обновить до {upd.version}")
        self.update_btn.show()
        self.bus.status.emit(f"Доступна новая версия {upd.version} "
                             f"(у вас {updater.current_version()}).")

    def _install_update(self) -> None:
        upd = self.update
        if upd is None:
            return
        self.update_btn.setEnabled(False)
        self.bus.status.emit(f"Скачиваю версию {upd.version}…")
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
            self.bus.status.emit(f"Не удалось скачать обновление: {e}")


def _start_hotkeys(bus: Bus) -> None:
    try:
        from pynput import keyboard
    except ImportError as e:  # no display backend (e.g. headless Linux)
        logger.warning("Global hotkeys unavailable: %s", e)
        return
    hk = keyboard.GlobalHotKeys({HOTKEY_SCAN: bus.scan.emit, HOTKEY_MODE: bus.toggle.emit})
    hk.daemon = True
    hk.start()


def _setup_gsi(bus: Bus) -> None:
    dota = gsi.find_dota(gsi.steam_libraries())
    if dota:
        try:
            gsi.install_config(dota)
        except OSError as e:
            logger.warning("Cannot write GSI config: %s", e)
    try:
        gsi.serve(bus.hero.emit)
    except OSError as e:
        bus.status.emit(f"GSI-порт {gsi.PORT} занят: {e}")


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
    cache = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation)) / "item_winrates.json"
    _background(lambda: bus.stats_ready.emit(stats.load(cache)))
    _background(_check_update, bus)
    _setup_gsi(bus)
    _start_hotkeys(bus)
    win.show()
    return app.exec()
