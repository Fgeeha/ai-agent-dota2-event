"""Settings: model provider, server URL, model name, API key and the hotkeys."""

import os
from dataclasses import dataclass, replace

from PySide6.QtCore import QSettings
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

from . import hotkeys, i18n
from .providers import AgentError

# provider key -> (title, default base URL, default model)
PROVIDERS = {
    "openai": ("Локальная модель: Ollama / LM Studio / OpenAI-совместимый API",
               "http://localhost:11434/v1", "qwen3-vl:8b-instruct"),
    "anthropic": ("Anthropic Claude (облако)", "", "claude-opus-5-5"),
}


@dataclass(frozen=True)
class LLMConfig:
    provider: str = "openai"
    base_url: str = PROVIDERS["openai"][1]
    model: str = PROVIDERS["openai"][2]
    api_key: str = ""


def load_config(qs: QSettings) -> LLMConfig:
    d = LLMConfig()
    cfg = LLMConfig(
        provider=str(qs.value("llm/provider", d.provider)),
        base_url=str(qs.value("llm/base_url", d.base_url)),
        model=str(qs.value("llm/model", d.model)),
        api_key=str(qs.value("llm/api_key", "")),
    )
    if cfg.provider == "anthropic" and not cfg.api_key:
        cfg = replace(cfg, api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
    return cfg if cfg.provider in PROVIDERS else d


def save_config(qs: QSettings, cfg: LLMConfig) -> None:
    for key in ("provider", "base_url", "model", "api_key"):
        qs.setValue(f"llm/{key}", getattr(cfg, key))


class SettingsDialog(QDialog):
    def __init__(self, cfg: LLMConfig, keys: dict[str, str], language: str = "auto",
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки")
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
        check = QPushButton("Проверить подключение")
        check.clicked.connect(self._check)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QFormLayout(self)
        form.addRow("Провайдер", self.provider)
        form.addRow("Адрес сервера", self.base_url)
        form.addRow("Модель", self.model)
        form.addRow("API-ключ", self.api_key)
        form.addRow(check)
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
        reset = QPushButton("Вернуть F9 / F8")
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
        from .agent import make_provider

        cfg = self.config()
        try:
            models = make_provider(cfg.provider, cfg.base_url, cfg.model, cfg.api_key).list_models()
        except AgentError as e:
            self.result_label.setText(f"✗ {e}")
            return
        if cfg.model in models:
            self.result_label.setText(f"✓ Подключено, модель «{cfg.model}» доступна.")
        else:
            hint = f" Выполните: ollama pull {cfg.model}" if cfg.provider == "openai" else ""
            self.result_label.setText(f"⚠ Подключено, но модели «{cfg.model}» нет.{hint}\n"
                                      f"Доступны: {', '.join(models[:8]) or '—'}")
