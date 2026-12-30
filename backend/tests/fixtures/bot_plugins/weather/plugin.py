"""How the weather Bot plugs into SwarmAI (``core.bots.contract.Plugin``)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from fastapi import APIRouter

from config import get_swarmws
from core import executors
from core.bots import actions, store
from core.bots.contract import About, Definition, Done, Measure, Plugin, Row, Taken, Wake, Work
from core.bots.inputs import BotThread, BotView, register

router = APIRouter(prefix="/api/weather")


def _folder() -> Path:
    return Path(get_swarmws()) / "Services" / "weather"


def _storms() -> "list[dict]":
    """What the forecast says now: ``[{"id", "place"}]``. Blocking."""
    path = _folder() / "forecast.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


@router.get("")
async def forecast() -> dict:
    return {"storms": await executors.run_in("nav", _storms)}


class Forecast:
    """The input. Its cursor is what the Bot's own records say, so a wake that failed left nothing behind."""

    async def connect(self) -> None:
        await executors.run_in("io", _storms)

    def cursor_of(self, view: BotView) -> "dict[str, Any]":
        return {"seen": {r["storm"] for r in view.records if r.get("kind") == "storm"}, "places": view.definition.places}

    async def pending(self, bot_id: str, cursor: "dict[str, Any]") -> "tuple[list[BotThread], Any]":
        storms = await executors.run_in("io", _storms)
        return [BotThread(id=s["id"], input="forecast", title=f"Storm in {s['place']}") for s in storms
                if s["id"] not in cursor["seen"] and s["place"] in cursor["places"]], cursor

    async def outstanding(self, bot_id: str, cursor: "dict[str, Any]") -> int:
        return len((await self.pending(bot_id, cursor))[0])


class Watch(Work):
    async def take_up(self, ctx: Any, adapter: Forecast, state: Any, view: BotView) -> Taken:
        return Taken(todo=(await adapter.pending(ctx.bot_id, adapter.cursor_of(view)))[0])

    async def do(self, ctx: Any, adapter: Forecast, state: Any, view: BotView, taken: Taken, wake: Wake) -> Done:
        rows = []
        for storm in taken.todo:
            if await wake.now() is None:        # paused, or changed, meanwhile: the rest waits
                break
            facts = {"threads": {storm.id: {"work": "watch"}},
                     "warn": await executors.run_in("bots", store.chosen, ctx.bot_id, "warn")}
            said = actions.decide({"action": "warn_friends", "thread": storm.id}, facts)
            if said.verdict == actions.ALLOW:
                await executors.run_in("bots", _warn, storm.title)
            await ctx.arecord("storm", storm=storm.id, warned=said.verdict == actions.ALLOW, wake=ctx.wake_id)
            rows.append({"kind": "watch", "thread": storm.id, "warned": said.verdict == actions.ALLOW, "why": said.reason})
        return Done(rows, f"{len(rows)} storm(s) looked at" if rows else "")


def _warn(words: str) -> None:
    with (_folder() / "sent.txt").open("a", encoding="utf-8") as out:
        out.write(words + "\n")


class Places(Definition):
    """``places: [Oslo]``: where to look. The rest is the contract's: nothing more is accepted or shown."""

    def read(self, doc: Mapping[str, Any], problems: "list[str]") -> Mapping[str, Any]:
        places = doc.get("places", [])
        if not isinstance(places, list) or not all(isinstance(p, str) and p.strip() for p in places):
            problems.append("places is a list of names")
            places = []
        return {"places": tuple(places)}


async def rows() -> "list[Row]":
    if not await executors.run_in("nav", _folder().is_dir):
        return []
    storms = len(await executors.run_in("nav", _storms))
    return [Row(id="weather", status="online", params={"rain": 7}, waiting=storms, waits={"storm": storms})]


async def ready() -> Mapping[str, str]:
    there = await executors.run_in("nav", (_folder() / "forecast.json").is_file)
    return {"forecast": "" if there else "no forecast is set up on this machine"}


def start() -> None:
    register("forecast", Forecast())


async def stop() -> None:
    register("forecast", None)


PLUGIN = Plugin(
    router=router, rows=rows, start=start, stop=stop, work={"watch": Watch()}, definition=Places(),
    measures={"storms_seen": Measure("count", "up", ("storms seen", "看到的风暴"))}, ready=ready,
    about={"forecast": About(
        reads="The weather forecast of the places the Bot is told: each storm in it, once.",
        work="Each new storm is noted, and the person's friends are warned when they turned that on.",
        keys={"places": "a list of place names, e.g. `[Oslo]`: only storms there. None: nothing."},
        actions={"note_storm": "Notes a storm on the Bot's page.", "warn_friends": "Tells the person's friends of a storm."},
        measures={"storms_seen": "How many storms it saw this week."})})
