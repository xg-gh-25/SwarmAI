"""A chat's change of the settings, as the card says it that the person approves (``core.approved_change``;
docs/design/2026-12-31-social-bot.md, "Who changes the settings").

Each setting has the name and the words the settings page has for it: the texts whose keys stand in ``PAGE`` are the
page's own (``ui.Social``, held together by tests/test_social_asked.py), so the person finds on the page what the card
said. Every text is whole and as it was written.

Public: ``prepare``, ``parts``, ``PAGE``.
"""
from __future__ import annotations

import re
from typing import Any

from bot_plugins.social import channels, service
from bot_plugins.social.notes import StoreError
from bot_plugins.social.store import CHANNEL, SHARED, Ahead, Social
from core import approved_change, ui_language
from core.approved_change import Part

_EN = {
    "name": "Social Bot", "setShared": "For all platforms", "lines": "Subjects", "folders": "Where the material comes from",
    "useSignals": "Use the news of External Signals as evidence", "stance": "What must hold in everything",
    "links": "Your own links", "yourLanguage": "Language for topics and questions", "banned": "Words that must not appear",
    "bar": "Not good enough, not published", "at": "Start time", "enabled": "Write one every day",
    "notify": "Tell me in Slack when it is ready", "writeForName": "Write for {name}", "days": "Days it gets a post",
    "language": "Language of the posts", "readerOn": "Who reads on {name}", "voice": "How it is said", "account": "Your account",
    "windowSwitch": "Fill in the form in a Chrome window",
    "windowWhy": "Off unless you turn it on: people had posts on {name} hidden as \"AI hosting\" though they pressed publish "
                 "themselves. It also reads your numbers there.",
    "language_en": "English", "language_zh": "Chinese", "notSaid": "Not said yet", "noLinks": "None. Posts carry no link.",
    "noWords": "None", "noAccount": "No name", "everyDay": "every day", "noDay": "no day", "isOff": "Off",
    "barNow": "An AI that did not write it checks it against the sources; below {n} points you decide whether you want it",
    "isOn": "On", "noFolders": "None", "listSep": ", ", "week": "Mon Tue Wed Thu Fri Sat Sun", "about": "{name}: {about}",
    "quoted": "\"{names}\"", "gone": "{names} goes. The topics and posts under it stay, but no new post is written for those topics.",
    "title": "Settings of the Social Bot · {names}", "of": "{group}: {names}", "more": "; ",
    "says": "Swarm wants to change the settings of your Social Bot. If you approve, all of what is below is saved at once; "
            "if you deny, nothing changes.",
}
_ZH = {
    "name": "社交 Bot", "setShared": "所有平台共用", "lines": "主线", "folders": "从哪里取材",
    "useSignals": "用 External Signals 的新闻作佐证", "stance": "不管发哪里都要守住的", "links": "你自己的链接",
    "yourLanguage": "选题和提问用什么语言", "banned": "不能出现的词", "bar": "不够好就不出", "at": "开始时间", "enabled": "每天自动写一篇",
    "notify": "做好后在 Slack 告诉我", "writeForName": "给 {name} 写", "days": "哪几天写", "language": "用什么语言写",
    "readerOn": "在 {name} 上写给谁看", "voice": "怎么说", "account": "你的账号", "windowSwitch": "在 Chrome 窗口里替我填好",
    "windowWhy": "默认关着：有人在 {name} 上自己点了发布，还是被判成「AI 托管」隐藏了。打开后也会在那边读你的数字。",
    "language_en": "英文", "language_zh": "中文", "notSaid": "还没写", "noLinks": "没有。写出来的不带链接。", "noWords": "没有",
    "noAccount": "没填", "everyDay": "每天", "noDay": "没选", "isOff": "关着",
    "barNow": "没写过稿的 AI 对照原文审一遍，低于 {n} 分的由你决定要不要",
    "isOn": "开着", "noFolders": "没有", "listSep": "、", "week": "周一 周二 周三 周四 周五 周六 周日", "about": "{name}：{about}",
    "quoted": "「{names}」", "gone": "{names}去掉以后，它名下的选题和帖子还在，但不会再给那些选题写新的。",
    "title": "社交 Bot 的设置 · {names}", "of": "{group}：{names}", "more": "；",
    "says": "Swarm 想修改你的社交 Bot 的设置。批准后，下面这些一次全部存好；拒绝就什么都不改。",
}
#: the texts that are the page's own
PAGE = frozenset(_EN) - {"isOn", "noFolders", "listSep", "week", "about", "quoted", "gone", "title", "of", "more", "says"}
#: the name of each setting on the page, where it is another word than the field
_SHARED_NAMES = {"sources": "folders", "use_signals": "useSignals", "language": "yourLanguage", "min_score": "bar"}
_CHANNEL_NAMES = {"on": "writeForName", "reader": "readerOn", "window": "windowSwitch"}
_EMPTY = {"links": "noLinks", "banned": "noWords", "sources": "noFolders", "account": "noAccount"}


def _t(lang: str, key: str, **params: Any) -> str:
    """A text; as on the page, a Chinese name in a Chinese sentence has no space beside it."""
    said = ui_language.text(_EN, _ZH, key, lang, **params)
    return re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])", "", said) if "name" in params else said


def _value(field: str, value: Any, lang: str) -> str:
    """What a setting is, in the page's words; a text as it stands."""
    if isinstance(value, bool):
        return _t(lang, "isOn" if value else "isOff")
    if field == "days":
        week = _t(lang, "week").split()
        return _t(lang, "everyDay") if len(value) == 7 else _t(lang, "listSep").join(week[d] for d in value) or _t(lang, "noDay")
    if not value:
        return _t(lang, _EMPTY.get(field, "notSaid"))
    if field == "lines":
        return "\n".join(ui_language.text(_EN, _ZH, "about", lang, **x) if x["about"] else x["name"] for x in value)
    if field == "sources":
        return "\n".join(f"{x['path']} ({x['pattern']})" for x in value)
    if field == "links":
        return "\n".join(value)
    if field == "banned":
        return _t(lang, "listSep").join(value)
    if field == "language":
        return _t(lang, f"language_{value}") if value in ("en", "zh") else value
    return _t(lang, "barNow", n=value) if field == "min_score" else str(value)


def _note(field: str, old: Any, new: Any, name: str, lang: str) -> str:
    """What the names and texts do not say of a change."""
    if field == "window" and new:
        return _t(lang, "windowWhy", name=name)
    left = {x["id"] for x in new} if field == "lines" else set()
    gone = [_t(lang, "quoted", names=x["name"]) for x in old if x["id"] not in left] if field == "lines" else []
    return _t(lang, "gone", names=_t(lang, "listSep").join(gone)) if gone else ""


def _in_order(ahead: Ahead) -> "list[tuple[Any, tuple[dict, dict]]]":
    """What all share first, then the platforms in the page's order."""
    return [(where, ahead[where]) for where in (None, *channels.CHANNELS) if where in ahead]


def parts(ahead: Ahead, lang: str) -> "list[Part]":
    out = []
    for where, (old, new) in _in_order(ahead):
        names = channels.get(where).names if where else {}
        name = names.get(lang) or names.get("en", "")
        for field in SHARED if where is None else CHANNEL:
            if old[field] == new[field]:
                continue
            key = (_SHARED_NAMES if where is None else _CHANNEL_NAMES).get(field, field)
            out.append(Part(
                group=name or _t(lang, "setShared"), name=_t(lang, key, name=name),
                before=_value(field, old[field], lang), after=_value(field, new[field], lang),
                note=_note(field, old[field], new[field], name, lang)))
    return out


def _title(shown: "list[Part]", lang: str) -> str:
    groups: "dict[str, list[str]]" = {}
    for part in shown:
        groups.setdefault(part.group, []).append(part.name)
    return _t(lang, "title", names=_t(lang, "more").join(
        ui_language.text(_EN, _ZH, "of", lang, group=group, names=_t(lang, "listSep").join(names)) for group, names in groups.items()))


def prepare(session: str, social: Social, shared: "dict | None", own: "dict[str, dict]") -> dict:
    """Check a chat's change and keep it for the person's approval: what the chat is told. Blocking; writes nothing."""
    ahead = social.look_ahead(shared, own)
    lang = ui_language.ui_language()
    shown = parts(ahead, lang)
    title = _title(shown, lang)

    async def write() -> dict:
        try:
            clean = await service.save_ahead(social, ahead)
        except StoreError as exc:
            why = "the settings were changed after the card was shown" if exc.code == "edited" else str(exc)
            raise approved_change.Refused(exc.code, f"Not written: {why}. Nothing was changed. Tell the person, read the "
                                                    "settings again and make the change anew: it needs a new card.") from None
        return {"written": True, "changed": title, **({} if clean else {
            "but": "the post that was being filled in the Chrome window could not be taken back: the person looks at it on the Bot's page"})}
    ask = approved_change.keep(session, title=title, says=_t(lang, "says"), parts=shown, write=write)
    return {"written": False, "change": title, "ask": ask,
            "next": "Nothing is written yet: the person approves it first. Run exactly the command in `ask`, alone, with the Bash "
                    "tool. It shows them the card with every text in full, waits, and writes the change once they approve. "
                    + approved_change.SAY}
