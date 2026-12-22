"""Where a Bot runs (design docs/design/2026-11-27-bots.md §7, B4).

A Bot declares its home in ``bot.yaml`` (``runtime.home``): ``local`` (this machine),
``elastic`` (Elastic Workers), ``cloud-desktop:<name>`` (an SSH machine of the person's),
``hive:<name>`` (an EC2 Hive) or ``auto``. The OS checks that the place can meet the
Bot's needs and never moves it anywhere else:

- **Needs** (``bot_needs``) come from the definition only, never from anything the Bot
  itself says: ``private`` (``runtime.needs_private``, the person's reason, as a Swarm Out
  task's), ``personal_channels`` (the input kinds read with the person's own identity,
  ``inputs.READS_AS_OWNER``), ``private_context`` (an input that gives research the
  person's own facts, ``inputs.PERSONAL_INPUTS``) and ``always_on`` (``runtime.always_on``).
- **Offers** say what each place can meet: this machine (``local_offer``: every input,
  private context, the private network, not always on); the carriers' own offers for the
  others (core/carriers: an SSH machine is always on, reads the inputs it reports and
  holds private context only when the person allowed it for that machine; an EC2 Hive is
  always on only when its own idle stop is; Elastic Workers offer none of them).
- **The check** (``check``, pure): the declared place's offer against the needs. Every
  need it cannot meet is named in words for the Bot page ("Elastic Workers cannot read
  your Inbox ..."); a machine that does not answer, or runs a SwarmAI too old to keep a
  Bot (``bots`` in its admission answer), cannot be checked now and says so. Elastic
  Workers keep nothing between runs, so they are never a Bot's home (they are a place a
  step can be delegated to, core/bots/delegate). ``auto`` chooses with
  ``core.carriers.placement.place`` over this machine and every machine's offers, among
  the places that meet every need.

``check_home`` reads the offers (the machines are probed; Elastic Workers are not asked:
their offer is the same whatever they say) and keeps the result in memory
(``cached``); ``home_status`` is what ``runner.bot_status`` reads: this machine and
Elastic Workers are checked on the spot, a machine only from a check made for the same
home and needs.
A Bot whose check is missing or failed does not start.

Public: ``bot_needs``, ``local_offer``, ``unmet``, ``check``, ``check_home``,
``home_status``, ``cached``, ``HomeCheck``, ``parse_place``, ``place_label``,
``LOCAL_CARRIER``.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

from core.carriers.base import AGENTCORE, EC2, SSH, TIER_COLD, TIER_ELASTIC, TIER_WARM, Needs, Offer

logger = logging.getLogger(__name__)

#: this machine, as an offer's carrier (not a Swarm Out carrier: nothing is dispatched here)
LOCAL_CARRIER = "local"
LOCAL_ID = "local"

#: why a place cannot be a Bot's home, beyond its unmet needs
NOT_RESIDENT = "not_resident"       # Elastic Workers: nothing stays between runs
NO_ANSWER = "no_answer"             # the machine did not answer now
OUT_OF_DATE = "out_of_date"         # it serves no Bot hosting (``bots`` in admission-state)
NOT_FOUND = "not_found"             # no such machine of that kind
STOPPED = "stopped"                 # a stopped EC2 Hive: the Host starts none for a Bot
CERT_EXPIRED = "cert_expired"
DISK_FULL = "disk_full"             # an SSH machine's disk is nearly full (core/carriers/ssh)
CRASH_LOOP = "crash_loop"           # an SSH machine's Hive restarts in a loop
CERT_UNREADABLE = "cert_unreadable"  # an SSH machine's certificate files are there, none usable
SIGNIN_EXPIRED = "signin_expired"    # an SSH machine's sign-in for private work lapsed (a private Bot only)
CERT_MISSING = "cert_missing"        # an SSH machine has no SSH certificate file (a private Bot only)

#: what a check could not decide now: it says nothing about whether the place can meet
#: the Bot's needs (core/bots/hosting leaves a Bot hosted there alone on these)
TRANSIENT = frozenset({NO_ANSWER, CERT_EXPIRED, OUT_OF_DATE, STOPPED, DISK_FULL, CRASH_LOOP, CERT_UNREADABLE,
                       SIGNIN_EXPIRED, CERT_MISSING})

#: what one carrier's offers may take (as Swarm Out's ``OFFERS_TIMEOUT_S``)
OFFERS_TIMEOUT_S = 15.0

_KIND_OF_PREFIX = {"cloud-desktop:": SSH, "hive:": EC2}
_PREFIX_OF_KIND = {SSH: "cloud-desktop:", EC2: "hive:"}


def parse_place(place: str) -> tuple[str, Optional[str]]:
    """(kind, machine name): ``("local", None)``, ``(AGENTCORE, None)``, ``(SSH, name)``,
    ``(EC2, name)``, ``("auto", None)``; ValueError for anything else."""
    if place == "local":
        return LOCAL_CARRIER, None
    if place == "elastic":
        return AGENTCORE, None
    if place == "auto":
        return "auto", None
    for prefix, kind in _KIND_OF_PREFIX.items():
        if isinstance(place, str) and place.startswith(prefix) and len(place) > len(prefix):
            return kind, place[len(prefix):]
    raise ValueError(f"not a place: {place!r}")


def place_of(offer: Offer) -> str:
    """The place string a definition would name for *offer*."""
    if offer.carrier == LOCAL_CARRIER:
        return "local"
    if offer.carrier == AGENTCORE:
        return "elastic"
    return _PREFIX_OF_KIND.get(offer.carrier, f"{offer.carrier}:") + offer.name


def place_label(place: str) -> str:
    """How the Bot page names a place."""
    try:
        kind, name = parse_place(place)
    except ValueError:
        return str(place)
    return {LOCAL_CARRIER: "this machine", AGENTCORE: "Elastic Workers", "auto": "any place",
            SSH: f"Cloud Desktop {name}", EC2: f"Hive {name}"}[kind]


# ── needs and offers ─────────────────────────────────────────────────────────

def bot_needs(definition: Any) -> Needs:
    """What the Bot needs from a place, from its definition only."""
    from core.bots.inputs import PERSONAL_INPUTS, READS_AS_OWNER
    why = str(getattr(definition, "runtime_needs_private", "") or "")
    return Needs(private=(why,) if why else (),
                 personal_channels=tuple(sorted({k for k in definition.inputs if k in READS_AS_OWNER})),
                 private_context=any(k in PERSONAL_INPUTS for k in definition.inputs),
                 always_on=bool(getattr(definition, "runtime_always_on", False)))


def local_offer() -> Offer:
    """This machine: it reads every input with the person's own sign-ins, holds their
    private context and reaches their private network (it is where Swarm Out sends a task
    back to when no Hive reaches one); it is not up while it is off."""
    from core.bots.inputs import INPUT_KINDS
    return Offer(carrier=LOCAL_CARRIER, location_id=LOCAL_ID, name="this machine", tier=TIER_WARM,
                 reaches_private=True, personal_channels=tuple(sorted(INPUT_KINDS)),
                 private_context=True, always_on=False)


def _elastic_offer() -> Offer:
    return Offer(carrier=AGENTCORE, location_id="elastic", name="Elastic Workers", tier=TIER_ELASTIC)


def unmet(needs: Needs, offer: Offer) -> list[str]:
    """Every need *offer* cannot meet, as codes: ``private``, ``personal_channels:<kind>``,
    ``private_context``, ``always_on``."""
    out = []
    if needs.private and not offer.reaches_private:
        out.append("private")
    out.extend(f"personal_channels:{k}" for k in needs.personal_channels
               if k not in offer.personal_channels)
    if needs.private_context and not offer.private_context:
        out.append("private_context")
    if needs.always_on and not offer.always_on:
        out.append("always_on")
    return out


def words(code: str, place: str) -> str:
    """One unmet need or obstacle in plain words, for the Bot page."""
    from core.bots.inputs import INPUT_WORDS
    label = place_label(place)
    kind = parse_place(place)[0] if place != "auto" else "auto"
    if code == "private":
        return f"{label} cannot reach your private network"
    if code.startswith("personal_channels:"):
        what = INPUT_WORDS.get(code.split(":", 1)[1], code.split(":", 1)[1])
        tail = ": it has no sign-ins of its own for it" if kind == SSH else ""
        return f"{label} cannot read {what}{tail}"
    if code == "private_context":
        tail = " (allow it for this machine in Swarm Out settings)" if kind == SSH else ""
        return f"{label} may not hold your private context{tail}"
    if code == "always_on":
        return f"{label} is not always on"
    if code == NOT_RESIDENT:
        return "Elastic Workers keep nothing between runs, so they cannot be a Bot's home"
    if code == NO_ANSWER:
        return f"{label} does not answer now"
    if code == OUT_OF_DATE:
        return f"{label} runs a SwarmAI too old to keep a Bot (it updates itself when idle)"
    if code == NOT_FOUND:
        return f"Swarm Out has no {label}"
    if code == STOPPED:
        return f"{label} is stopped"
    if code == CERT_EXPIRED:
        return f"{label}'s SSH certificate has expired (renew it on the machine)"
    if code == CERT_UNREADABLE:
        return f"{label}'s SSH certificate cannot be read (renew it on the machine)"
    if code == SIGNIN_EXPIRED:
        return f"the sign-in private work needs has lapsed on {label} (sign in again there)"
    if code == CERT_MISSING:
        return f"{label} has no SSH certificate file in ~/.ssh (put one there with your SSH sign-in on the machine)"
    if code == DISK_FULL:
        return f"{label}'s disk is nearly full (update it to clear the Hive's build cache, or free space there)"
    if code == CRASH_LOOP:
        return f"{label}'s Hive keeps restarting (see docker logs swarmai-hive on the machine)"
    return f"{label} cannot take it now ({code})"


# ── the check ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class HomeCheck:
    """The result of checking a Bot's home. ``runs_at``: the place it runs (a place
    string), when accepted; ``location_id`` / ``carrier``: that place's machine (None for
    this machine). ``unmet``: codes; ``reasons``: the same in words."""
    home: str
    accepted: bool
    runs_at: Optional[str] = None
    carrier: Optional[str] = None
    location_id: Optional[str] = None
    unmet: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    needs: Needs = Needs()
    at: float = 0.0

    @property
    def remote(self) -> bool:
        """Accepted at a place other than this machine."""
        return self.accepted and self.carrier not in (None, LOCAL_CARRIER)

    def reason(self) -> str:
        return "; ".join(self.reasons)

    def to_dict(self) -> dict[str, Any]:
        return {"home": self.home, "accepted": self.accepted, "runs_at": self.runs_at,
                "runs_at_label": place_label(self.runs_at) if self.runs_at else None,
                "unmet": list(self.unmet), "reasons": list(self.reasons),
                # None: checked on the spot (this machine, Elastic Workers), not by asking
                "checked_at": self.at or None}


def _obstacles(offer: Offer, hosting: dict[str, Optional[int]]) -> list[str]:
    """What keeps a machine from keeping a Bot now, beyond its needs: Elastic Workers
    never can; a stopped Hive is not started for a Bot; a machine that did not answer, or
    answered without Bot hosting (``hosting``: location id -> the version it reports, None
    when it did not answer)."""
    if offer.carrier == LOCAL_CARRIER:
        return []
    if offer.carrier == AGENTCORE:
        return [NOT_RESIDENT]
    if offer.tier == TIER_COLD:
        return [STOPPED]
    if offer.blocked in (CERT_EXPIRED, DISK_FULL, CRASH_LOOP, CERT_UNREADABLE, SIGNIN_EXPIRED, CERT_MISSING):
        return [str(offer.blocked)]
    version = hosting.get(offer.location_id)
    if offer.blocked == "unreachable" or version is None:
        return [NO_ANSWER]
    if version < 1:
        return [OUT_OF_DATE]
    return []


def _result(home: str, needs: Needs, offer: Offer, codes: list[str], at: float) -> HomeCheck:
    place = place_of(offer)
    if codes:
        return HomeCheck(home=home, accepted=False, unmet=tuple(codes),
                         reasons=tuple(words(c, place) for c in codes), needs=needs, at=at)
    return HomeCheck(home=home, accepted=True, runs_at=place, carrier=offer.carrier,
                     location_id=None if offer.carrier == LOCAL_CARRIER else offer.location_id,
                     needs=needs, at=at)


def check(home: str, needs: Needs, offers: list[Offer], hosting: Optional[dict[str, Optional[int]]] = None,
          at: Optional[float] = None) -> HomeCheck:
    """Whether *home* can run a Bot with *needs* (module docstring). *offers*: the
    machines' offers (this machine's is added here); *hosting*: what each machine
    answered (``_obstacles``). Pure."""
    from core.carriers.placement import place
    hosting = hosting or {}
    at = time.time() if at is None else at
    try:
        kind, name = parse_place(home)
    except ValueError:
        return HomeCheck(home=home, accepted=False, unmet=("unknown",),
                         reasons=(f"{home!r} is not a place",), needs=needs, at=at)
    if kind == LOCAL_CARRIER:
        offer = local_offer()
        return _result(home, needs, offer, unmet(needs, offer), at)
    if kind == AGENTCORE:
        offer = _elastic_offer()
        return _result(home, needs, offer, unmet(needs, offer) + [NOT_RESIDENT], at)
    if kind in (SSH, EC2):
        named = [o for o in offers if o.carrier == kind and name in (o.name, o.location_id)]
        if not named:
            return HomeCheck(home=home, accepted=False, unmet=(NOT_FOUND,),
                             reasons=(words(NOT_FOUND, home),), needs=needs, at=at)
        offer = sorted(named, key=lambda o: (o.tier != TIER_WARM, o.name))[0]
        return _result(home, needs, offer, unmet(needs, offer) + _obstacles(offer, hosting), at)
    # auto: placement's own order over every place that meets every need
    candidates = [local_offer(), *(o for o in offers if o.carrier != AGENTCORE), _elastic_offer()]
    usable = []
    why: list[str] = []
    for o in candidates:
        codes = unmet(needs, o) + _obstacles(o, hosting)
        if codes:
            why.extend(f"{place_label(place_of(o))}: {words(c, place_of(o))}" for c in codes)
        else:
            # the Bot's own checks decided what this place can do; placement orders them.
            # A Bot's home is where it lives, not one more run: the machine's Swarm Out runs
            # at the moment (its capacity, core/carriers/capacity) never decide it
            usable.append(dataclasses.replace(o, blocked=None, capacity=None))
    chosen = place(Needs(), usable).offer if usable else None
    if chosen is None:
        return HomeCheck(home=home, accepted=False, unmet=("no_place",),
                         reasons=tuple(why) or ("no place can run it",), needs=needs, at=at)
    return _result(home, needs, chosen, [], at)


# ── reading the offers ───────────────────────────────────────────────────────

async def _carrier_offers(kind: str) -> list[Offer]:
    from core.carriers import registry
    try:
        car = registry.carrier(kind)
        return list(await asyncio.wait_for(car.offers(Needs()), OFFERS_TIMEOUT_S))
    except Exception as exc:  # noqa: BLE001 — unreadable: that kind offers nothing now
        logger.info("bots runtime: %s offers unreadable (%s)", kind, type(exc).__name__)
        return []


async def _hosting(offers: list[Offer]) -> dict[str, Optional[int]]:
    """What each running machine answers about Bot hosting: its admission answer's
    ``bots``, None when it did not answer (an SSH machine's from its probe that its offer
    just made, an EC2 Hive's probed again)."""
    from core import swarm_out
    from core.carriers import ssh
    out: dict[str, Optional[int]] = {}
    for o in offers:
        if o.tier != TIER_WARM:
            continue
        if o.carrier == SSH:
            last = ssh.last_admission(o.location_id)
            probe = last[1] if last else None
        elif o.carrier == EC2:
            try:
                probe = await swarm_out._admission(o.location_id)
            except Exception as exc:  # noqa: BLE001 — no answer
                logger.info("bots runtime: %s did not answer (%s)", o.name, type(exc).__name__)
                probe = None
        else:
            continue
        out[o.location_id] = int(probe.get("bots") or 0) if isinstance(probe, dict) else None
    return out


async def check_home(bot_id: str, definition: Any) -> HomeCheck:
    """Check the Bot's home now (module docstring) and keep the result (``cached``)."""
    home = definition.runtime_home
    needs = bot_needs(definition)
    try:
        kind, _ = parse_place(home)
    except ValueError:
        kind = ""
    offers: list[Offer] = []
    if kind in (SSH, EC2):
        offers = await _carrier_offers(kind)
    elif kind == "auto":
        got = await asyncio.gather(_carrier_offers(SSH), _carrier_offers(EC2))
        offers = [o for g in got for o in g]
    hosting = await _hosting(offers) if offers else {}
    result = check(home, needs, offers, hosting)
    _CHECKS[bot_id] = result
    return result


_CHECKS: dict[str, HomeCheck] = {}


def cached(bot_id: str) -> Optional[HomeCheck]:
    return _CHECKS.get(bot_id)


def home_status(bot_id: str, definition: Any) -> Optional[HomeCheck]:
    """The check ``bot_status`` uses: this machine is checked here (no I/O); another place
    only from the last ``check_home`` for the same home and the same needs, else None
    (not checked yet: the Bot does not start until it is)."""
    needs = bot_needs(definition)
    if definition.runtime_home in ("local", "elastic"):
        # no machine to ask: this machine, or Elastic Workers, which offer the same always
        return check(definition.runtime_home, needs, [], at=0.0)
    got = _CHECKS.get(bot_id)
    if got is None or got.home != definition.runtime_home or got.needs != needs:
        return None
    return got
