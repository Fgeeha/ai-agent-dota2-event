"""UI and advice texts in Russian and English.

The advisor returns `Msg` keys instead of finished strings, so switching the language
re-renders the current advice without asking the model again.
"""

from dataclasses import dataclass

# Setting value -> label in the settings dialog.
LANGUAGES = {"auto": "Авто (как в Dota) / Auto", "ru": "Русский", "en": "English"}
RUSSIAN_STEAM = {"russian"}  # Steam language names that get the Russian UI

STRINGS: dict[str, dict[str, str]] = {
    "ru": {
        "take": "Бери: {0}",
        "buy": "Купи: {0}",
        "save": "Ничего не покупай — копи на {0}",
        "unreadable": "Не удалось распознать карточки на экране.",
        "no_hero": "Герой не определён: начните матч или запросите подсказку на экране выбора.",
        "overview": "{0} — {1} билд",
        "made_for": "сделан для {0}",
        "fits_hero": "подходит {0}",
        "not_for": "не для {0}",
        "hero_unknown": "герой не определён",
        "phys": "физический",
        "magic": "магический",
        "any": "смешанный",
        "dmg_phys": "усиливает атаки",
        "dmg_magic": "усиливает способности",
        "universal": "универсальный",
        "on_build": "{0} — под твой билд",
        "off_build": "{0} — не под твой билд",
        "winrate": "винрейт {0:.1f}% ({1:,} игр)",
        "winrate_short": "винрейт {0:.1f}%",
        "no_stats": "нет статистики на этом герое",
        "gold_short": "не хватает {0:,} золота",
        "not_in_db": "нет в базе ивента",
        "sec_antiques": "Антиквариат",
        "sec_souvenirs": "Сувениры",
        "screen_souvenir": "Выбор сувенира",
        "screen_antique": "Выбор антиквариата",
        "screen_shop": "Магазин",
        "save_for": "Копить на",
        "act_take": "БЕРИ",
        "ollama_started": "Сервер Ollama запущен.",
        "mark_level": "КАЧАЙ",
        "act_buy": "КУПИ",
        "act_start": "СОБИРАЙ",
        "act_save": "КОПИ НА",
        "act_skip": "НИЧЕГО НЕ ПОКУПАЙ — КОПИ ИЛИ ОБНОВИ ТОВАРЫ",
        "buy_now": "купи сейчас:",
        "others": "Остальные варианты",
        "others_shop": "Остальное (винрейт к предметам той же цены)",
        "tag_core": "для героя",
        "tag_flex": "подходит",
        "tag_other": "не для героя",
        "tag_unknown": "герой неизвестен",
        "tag_augment": "улучшение сувенира",
        "tag_unrated": "не оценивается",
        "tag_no_stats": "нет данных",
        "tag_off_build": "не под билд",
        "tag_short": "не хватает {0:,}",
        "skill_ult": "Ульта",
        "vs_peers": "винрейт {0:+.1f}% к предметам той же цены",
        "to_build": "собрать: {0:,}",
        "start": "Начни собирать {0}: {1}",
        "then_parts": "На остаток {0:,}: {1} → {2}",
        "then_item": "На остаток {0:,}: {1}",
        "skip_shop": "Здесь нет ничего стоящего — копи или обнови товары",
        "augment": "улучшение сувенира — не оцениваю",
        "skills": "Порядок прокачки (расчёт по урону)",
        "title": "Dark Carnival — помощник",
        "loading": "Загрузка данных ивента…",
        "hero_pick": "— герой —",
        "build_auto": "Билд: авто",
        "build_phys": "Билд: физический",
        "build_magic": "Билд: магический",
        "ask_btn": "Что выбрать? ({0})",
        "mode_btn": "Оверлей ⇄ панель ({0})",
        "settings_btn": "Настройки…",
        "stats_from": "Статистика midwaywiki.com от {0}",
        "looking": "Смотрю на экран ({0})…",
        "done": "Готово. {0} — проверить новый экран.",
        "error": "Ошибка: {0}",
        "update_btn": "Обновить до {0}",
        "update_available": "Доступна новая версия {0} (у вас {1}).",
        "downloading": "Скачиваю версию {0}…",
        "download_failed": "Не удалось скачать обновление: {0}",
        "gsi_busy": "GSI-порт {0} занят: {1}",
    },
    "en": {
        "take": "Take: {0}",
        "buy": "Buy: {0}",
        "save": "Buy nothing — save for {0}",
        "unreadable": "Couldn't read the cards on screen.",
        "no_hero": "Hero unknown: start a match or ask for advice on a choice screen.",
        "overview": "{0} — {1} build",
        "made_for": "made for {0}",
        "fits_hero": "works on {0}",
        "not_for": "not for {0}",
        "hero_unknown": "hero unknown",
        "phys": "physical",
        "magic": "magical",
        "any": "mixed",
        "dmg_phys": "boosts attacks",
        "dmg_magic": "boosts abilities",
        "universal": "universal",
        "on_build": "{0} — fits your build",
        "off_build": "{0} — off your build",
        "winrate": "winrate {0:.1f}% ({1:,} games)",
        "winrate_short": "winrate {0:.1f}%",
        "no_stats": "no stats for this hero",
        "gold_short": "{0:,} gold short",
        "not_in_db": "not in the event database",
        "sec_antiques": "Antiques",
        "sec_souvenirs": "Souvenirs",
        "screen_souvenir": "Souvenir choice",
        "screen_antique": "Antique choice",
        "screen_shop": "Shop",
        "save_for": "Save for",
        "act_take": "TAKE",
        "ollama_started": "Ollama server started.",
        "mark_level": "LEVEL UP",
        "act_buy": "BUY",
        "act_start": "BUILD",
        "act_save": "SAVE FOR",
        "act_skip": "BUY NOTHING — SAVE OR REROLL",
        "buy_now": "buy now:",
        "others": "Other options",
        "others_shop": "The rest (winrate vs items of similar cost)",
        "tag_core": "made for hero",
        "tag_flex": "works",
        "tag_other": "not for hero",
        "tag_unknown": "hero unknown",
        "tag_augment": "souvenir upgrade",
        "tag_unrated": "not rated",
        "tag_no_stats": "no data",
        "tag_off_build": "off build",
        "tag_short": "{0:,} short",
        "skill_ult": "Ult",
        "vs_peers": "winrate {0:+.1f}% vs items of similar cost",
        "to_build": "to finish: {0:,}",
        "start": "Start building {0}: {1}",
        "then_parts": "With the remaining {0:,}: {1} → {2}",
        "then_item": "With the remaining {0:,}: {1}",
        "skip_shop": "Nothing worth buying here — save or reroll",
        "augment": "souvenir upgrade — not rated",
        "skills": "Skill order (estimated from damage)",
        "title": "Dark Carnival — helper",
        "loading": "Loading event data…",
        "hero_pick": "— hero —",
        "build_auto": "Build: auto",
        "build_phys": "Build: physical",
        "build_magic": "Build: magical",
        "ask_btn": "What to pick? ({0})",
        "mode_btn": "Overlay ⇄ panel ({0})",
        "settings_btn": "Settings…",
        "stats_from": "midwaywiki.com stats from {0}",
        "looking": "Reading the screen ({0})…",
        "done": "Done. {0} — check a new screen.",
        "error": "Error: {0}",
        "update_btn": "Update to {0}",
        "update_available": "Version {0} is available (you have {1}).",
        "downloading": "Downloading version {0}…",
        "download_failed": "Update download failed: {0}",
        "gsi_busy": "GSI port {0} is busy: {1}",
    },
}


@dataclass(frozen=True)
class Msg:
    key: str
    args: tuple = ()


def tr(msg: "Msg | str", lang: str, *args: object) -> str:
    """Translate a Msg (or a bare key with args); Msg arguments are translated recursively."""
    if isinstance(msg, str):
        msg = Msg(msg, args)
    table = STRINGS.get(lang, STRINGS["en"])
    parts = [tr(a, lang) if isinstance(a, Msg) else a for a in msg.args]
    return table.get(msg.key, msg.key).format(*parts)


def resolve(setting: str, dota_language: str | None, system_language: str = "") -> str:
    """Setting "auto" follows Dota's language, then the system locale; otherwise the choice."""
    if setting in STRINGS:
        return setting
    if dota_language:
        return "ru" if dota_language.lower() in RUSSIAN_STEAM else "en"
    return "ru" if system_language.lower().startswith("ru") else "en"
