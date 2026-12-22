"""Settings: model provider, server URL, model name, API key and the hotkeys."""

import logging
import os
import threading
from dataclasses import dataclass, replace

from PySide6.QtCore import QSettings, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
)

from . import hotkeys, i18n, ollama
from .providers import AgentError

logger = logging.getLogger(__name__)

# provider key -> (title, default base URL, default model)
PROVIDERS = {
    # 127.0.0.1, not localhost: on Windows that tries IPv6 first and loses 2 s per request.
    "ollama": ("Ollama (на Windows запускается автоматически)",
               "http://127.0.0.1:11434/v1", "qwen3-vl:4b-instruct"),
    "openai": ("LM Studio / llama.cpp / vLLM / OpenAI-совместимый API",
               "http://127.0.0.1:1234/v1", "qwen3-vl:4b-instruct"),
    "anthropic": ("Anthropic Claude (облако)", "", "claude-opus-5-5"),
}


OLD_DEFAULT_MODEL = "qwen3-vl:8b-instruct"  # up to 0.2.1


@dataclass(frozen=True)
class LLMConfig:
    provider: str = "ollama"
    base_url: str = PROVIDERS["ollama"][1]
    model: str = PROVIDERS["ollama"][2]
    api_key: str = ""


def load_config(qs: QSettings) -> LLMConfig:
    d = LLMConfig()
    cfg = LLMConfig(
        provider=str(qs.value("llm/provider", d.provider)),
        base_url=str(qs.value("llm/base_url", d.base_url)),
        model=str(qs.value("llm/model", d.model)),
        api_key=str(qs.value("llm/api_key", "")),
    )
    # Up to 0.2.0 Ollama shared the "openai" profile, with a localhost URL.
    if cfg.provider == "openai" and ":11434" in cfg.base_url:
        cfg = replace(cfg, provider="ollama")
    if cfg.provider == "ollama":
        cfg = replace(cfg, base_url=cfg.base_url.replace("//localhost:", "//127.0.0.1:"))
    if cfg.provider == "anthropic" and not cfg.api_key:
        cfg = replace(cfg, api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
    return cfg if cfg.provider in PROVIDERS else d


def installed_model(cfg: LLMConfig, installed: list[str]) -> LLMConfig:
    """Keep the old default model for those who have it but not the new one."""
    if (cfg.model == PROVIDERS["ollama"][2] and cfg.model not in installed
            and OLD_DEFAULT_MODEL in installed):
        return replace(cfg, model=OLD_DEFAULT_MODEL)
    return cfg


def save_config(qs: QSettings, cfg: LLMConfig) -> None:
    for key in ("provider", "base_url", "model", "api_key"):
        qs.setValue(f"llm/{key}", getattr(cfg, key))


class SettingsDialog(QDialog):
    checked = Signal(str)  # connection check result, from its worker thread

    def __init__(self, cfg: LLMConfig, keys: dict[str, str], language: str = "auto",
                 parent=None, server: ollama.Server | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.server = server
        self.provider = QComboBox()
        for key, (title, _, _) in PROVIDERS.items():
            self.provider.addItem(title, key)
        self.base_url = QLineEdit(cfg.base_url)
        self.model = QLineEdit(cfg.model)
        self.api_key = QLineEdit(cfg.api_key)
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("для Ollama не нужен")
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.check_btn = QPushButton("Проверить подключение")
        self.check_btn.clicked.connect(self._check)
        self.checked.connect(self._show_check)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QFormLayout(self)
        form.addRow("Провайдер", self.provider)
        form.addRow("Адрес сервера", self.base_url)
        form.addRow("Модель", self.model)
        form.addRow("API-ключ", self.api_key)
        form.addRow(self.check_btn)
        form.addRow(self.result_label)
        self.lang_box = QComboBox()
        for key, title in i18n.LANGUAGES.items():
            self.lang_box.addItem(title, key)
        self.lang_box.setCurrentIndex(max(0, self.lang_box.findData(language)))
        form.addRow("Язык подсказок / Language", self.lang_box)
        form.addRow(QLabel("<b>Горячие клавиши</b> — кликните в поле и нажмите сочетание"))
        self.key_edits: dict[str, QKeySequenceEdit] = {}
        for action, label in hotkeys.LABELS.items():
            edit = QKeySequenceEdit(QKeySequence(keys[action]))
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            self.key_edits[action] = edit
            form.addRow(label, edit)
        reset = QPushButton("Вернуть F7 / F8")
        reset.clicked.connect(self._reset_keys)
        form.addRow(reset)
        self.keys_error = QLabel()
        self.keys_error.setStyleSheet("color:#d33")
        form.addRow(self.keys_error)
        form.addRow(buttons)

        self.provider.setCurrentIndex(max(0, self.provider.findData(cfg.provider)))
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.base_url.setEnabled(cfg.provider != "anthropic")

    def _provider_changed(self) -> None:
        _, url, model = PROVIDERS[self.provider.currentData()]
        self.base_url.setText(url)
        self.base_url.setEnabled(bool(url))
        self.model.setText(model)

    def language(self) -> str:
        return str(self.lang_box.currentData())

    def keys(self) -> dict[str, str]:
        fmt = QKeySequence.SequenceFormat.PortableText
        return {a: e.keySequence().toString(fmt) for a, e in self.key_edits.items()}

    def _reset_keys(self) -> None:
        for action, edit in self.key_edits.items():
            edit.setKeySequence(QKeySequence(hotkeys.DEFAULTS[action]))

    def accept(self) -> None:
        try:
            hotkeys.validate(self.keys())
        except ValueError as e:
            self.keys_error.setText(f"Горячие клавиши: {e}")
            return
        super().accept()

    def config(self) -> LLMConfig:
        return LLMConfig(self.provider.currentData(), self.base_url.text().strip(),
                         self.model.text().strip(), self.api_key.text().strip())

    def _check(self) -> None:
        """Starting Ollama takes up to half a minute, so the check runs in a worker thread."""
        self.check_btn.setEnabled(False)
        self.result_label.setText("Проверяю подключение…")
        threading.Thread(target=self._run_check, args=(self.config(),), daemon=True).start()

    def _show_check(self, text: str) -> None:
        self.result_label.setText(text)
        self.check_btn.setEnabled(True)

    def _run_check(self, cfg: LLMConfig) -> None:
        """Worker thread."""
        try:
            text = self._check_result(cfg)
        except AgentError as e:
            text = f"✗ {e}"
        except Exception as e:  # thread boundary: never leave the button disabled
            logger.exception("Connection check crashed")
            text = f"✗ {e}"
        self.checked.emit(text)

    def _check_result(self, cfg: LLMConfig) -> str:
        from .agent import make_provider

        if cfg.provider == "ollama" and self.server:
            self.server.ensure(cfg.base_url)
        models = make_provider(cfg.provider, cfg.base_url, cfg.model, cfg.api_key).list_models()
        if cfg.model in models:
            return f"✓ Подключено, модель «{cfg.model}» доступна."
        hint = f" Выполните: ollama pull {cfg.model}" if cfg.provider == "ollama" else ""
        return (f"⚠ Подключено, но модели «{cfg.model}» нет.{hint}\n"
                f"Доступны: {', '.join(models[:8]) or '—'}")
