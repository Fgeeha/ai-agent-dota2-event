"""Advice as rich text for a QLabel: one big verdict card, then short coloured rows.

Only the HTML subset of Qt rich text works here: tables, bgcolor and img, no flexbox.
"""

import html
from collections.abc import Callable
from pathlib import Path

from .advisor import Advice, Option
from .catalog import Catalog
from .i18n import Msg, tr

GOOD, OKAY, BAD, MUTED = "#7dff8a", "#ffd36b", "#ff8f8f", "#a99fbd"
TITLED = {"souvenir", "antique", "shop"}
# headline key -> (short action, card background, accent)
_CARDS = {
    "take": ("act_take", "#17401f", GOOD),
    "buy": ("act_buy", "#17401f", GOOD),
    "start": ("act_start", "#183a5c", "#8fd0ff"),
    "save": ("act_save", "#4a3a10", OKAY),
    "skip_shop": ("act_skip", "#3a3346", "#d8cfe8"),
}
_HERO_FIT = {"made_for": ("tag_core", GOOD), "fits_hero": ("tag_flex", OKAY),
             "not_for": ("tag_other", BAD), "hero_unknown": ("tag_unknown", MUTED),
             "augment": ("tag_augment", MUTED), "not_in_db": ("tag_unrated", MUTED),
             "no_stats": ("tag_no_stats", MUTED)}

IconFile = Callable[[str | None], Path | None]


def icon_paths(a: Advice, c: Catalog) -> list[str | None]:
    """Dataset paths of every icon render() can show for this advice."""
    ids = [o.id for o in a.options] + [a.hero_id or ""]
    ids += (*a.buy, *a.save_for)
    ids += [c.ability_id(a.hero_id, n) for n in (a.ultimate, *a.skills)]
    return [c.icons.get(i) for i in ids]


def _tags(o: Option, lang: str) -> list[tuple[str, str]]:
    """Short coloured marks of an option instead of its full notes."""
    out = []
    for n in o.notes:
        if n.key == "vs_peers":
            value = n.args[0]
            out.append((f"{value:+.1f}%", GOOD if value >= 1 else BAD if value <= -3 else OKAY))
        elif n.key in ("winrate", "winrate_short"):
            out.append((f"{n.args[0]:.1f}%", GOOD))
        elif n.key in _HERO_FIT:
            key, color = _HERO_FIT[n.key]
            out.append((tr(key, lang), color))
        elif n.key == "off_build":
            out.append((tr("tag_off_build", lang), BAD))
        elif n.key == "gold_short":
            out.append((tr("tag_short", lang, *n.args), MUTED))
    return out


def render(a: Advice, c: Catalog, lang: str, icon: IconFile = lambda _: None) -> str:
    esc = html.escape

    def t(msg: Msg | str, *args: object) -> str:
        return esc(tr(msg, lang, *args))

    def img(entry_id: str, height: int) -> str:
        file = icon(c.icons.get(entry_id))
        # Double quotes: Qt breaks on an escaped apostrophe (a user folder like O'Neil) in single.
        return f'<img src="{esc(file.as_posix())}" height="{height}">' if file else ""

    def tags(o: Option) -> str:
        return " · ".join(f"<span style='color:{color}'>{esc(text)}</span>"
                          for text, color in _tags(o, lang))

    def section(title: str) -> str:
        return f"<div style='margin-top:10px;color:{MUTED};font-size:11px'>{title}</div>"

    def grid(cells: list[tuple[str, str]]) -> str:
        """Icons side by side with a caption under each."""
        width = 100 // max(len(cells), 1)
        tds = "".join(f"<td width='{width}%' align='center' valign='top'>{image}"
                      f"{'<br>' if image else ''}{text}</td>" for image, text in cells)
        return f"<table width='100%' cellpadding='3'><tr>{tds}</tr></table>"

    parts = []
    hero = c.hero_names.get(a.hero_id or "")
    if hero or a.screen in TITLED:
        title = f"{t('screen_' + a.screen)} · " if a.screen in TITLED else ""
        portrait = img(a.hero_id or "", 22)
        parts.append(f"<div style='color:{MUTED}'>{portrait} {title}<b>"
                     f"{esc(hero) if hero else t('hero_unknown')}</b> · {t(Msg(a.build))}</div>")

    card = _CARDS.get(a.headline.key)
    chosen = None
    if card:
        action, background, accent = card
        name = str(a.headline.args[0]) if a.headline.args else ""
        chosen = next((o for o in a.options if o.name == name), None)
        lines = [f"<span style='color:{accent};font-size:12px'><b>{t(action)}</b></span>"]
        if name:
            lines.append(f"<span style='font-size:20px;color:#ffffff'><b>{esc(name)}</b></span>")
        if a.headline.key == "start":
            lines.append(f"{t('buy_now')} <b>{esc(str(a.headline.args[1]))}</b>")
        if chosen and (marks := tags(chosen)):
            lines.append(marks)
        if a.plan:
            lines.append(t(a.plan))
        image = img(chosen.id, 52) if chosen else ""
        cell = f"<td width='76' align='center' valign='middle'>{image}</td>" if image else ""
        parts.append(f"<table width='100%' cellpadding='8' bgcolor='{background}'><tr>{cell}"
                     f"<td valign='middle'>{'<br>'.join(lines)}</td></tr></table>")
    elif a.headline.key != "overview":
        parts.append(f"<div style='font-size:16px;color:{OKAY}'><b>{t(a.headline)}</b></div>")

    rest = [o for o in a.options if o is not chosen]
    for group in dict.fromkeys(o.group for o in rest):
        options = [o for o in rest if o.group == group]
        if group:  # overview: what to look for, best first
            parts.append(section(t(group)))
            parts.append(grid([(img(o.id, 36), f"<b>{esc(o.name)}</b><br>{tags(o)}")
                               for o in options]))
            continue
        parts.append(section(t("others_shop" if a.screen == "shop" else "others")))
        rows = "".join(
            f"<tr><td width='44' align='center' valign='middle'>{img(o.id, 24)}</td>"
            f"<td valign='middle'>{esc(o.name)}</td>"
            f"<td align='right' valign='middle'>{tags(o)}</td></tr>" for o in options)
        parts.append(f"<table width='100%' cellpadding='2'>{rows}</table>")

    if a.skills or a.ultimate:
        order = [(a.ultimate, t("skill_ult"), OKAY)] if a.ultimate else []
        order += [(n, str(i), GOOD) for i, n in enumerate(a.skills, 1)]
        parts.append(section(t("skills")))
        parts.append(grid([(img(c.ability_id(a.hero_id, n), 34),
                            f"<span style='color:{color}'><b>{mark}</b></span> {esc(n)}")
                           for n, mark, color in order]))
    if a.save_for:
        parts.append(section(t("save_for")))
        parts.append(grid([(img(e.id, 34), f"{esc(e.name)}<br>"
                            f"<span style='color:{OKAY}'>{e.cost:,}</span>")
                           for e in (c.entries[i] for i in a.save_for)]))
    return "".join(parts)
