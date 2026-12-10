"""Code host profiles: what a repository is, decided once, when its binding is written.

A new binding (``artifact_cli bind --local`` / ``--url`` → ``core.local_binding.record``)
gets its ``kind`` and ``delivery_contract`` from the profile its clone address's host
matches. Nothing reads a profile afterwards: every reader of ``bindings.yaml`` reads the
values stored there, so an existing binding, or a binding read on an install that has no
extra profiles (a Hive, a run worktree, a public build), behaves exactly as it was written.

A profile is data, never a command::

    profiles:
      - name: example-host                 # for messages only
        hosts: ["git.example.org", "*.example.org"]
        kind: internal                     # internal | external
        delivery_contract:
          remote_kind: self-hosted-main    # a short identifier (core.ddd_bindings.CONTRACT_VALUE)
          build_system: none               # likewise; default none
          review_path: local               # a label: lowercase letters, digits, '-' and '_'
          auto_send: manual-push

``hosts`` is matched with the same rule as the user's private host patterns
(``core.task_spec._private_host``: an fnmatch pattern, or a bare name covering itself and
its subdomains), against the host of the clone address (``core.task_spec._clone_host``).
A clone that is a local path has no host and gets the default profile. A profile of
``internal_profiles_dir()`` must name at least one host, and none that covers github.com or
every host: those clones are decided by the shipped profiles only.

``kind`` is what every reader routes on (an internal binding is never cloned, its Brain
gets the internal toolchain); the contract's ``remote_kind`` / ``build_system`` are open
data. So a profile whose contract names a value the product does not deliver or build
with itself (anything outside ``ddd_bindings.EXTERNAL_REMOTE_KINDS`` /
``EXTERNAL_BUILD_SYSTEMS``, ``ddd_bindings.own_contract_value``) must say
``kind: internal``: an ``external`` one would get its repositories cloned and treated as
public. A binding is held to the same rule when it is read (``ddd_bindings.Binding``).

Order, first match wins: the profiles of ``internal_profiles_dir()`` (``*.yaml``, by file
name), then the two this product ships: ``github.com`` (external, ``github-pr``) and the
default (external, ``self-hosted-main``). ``internal_profiles_dir()`` is the
``code-host-profiles/`` directory of the person's internal toolkit (``core.internal_toolkit``),
outside any checkout: a deployment that has hosts of its own keeps their profiles there, and
no agent may write it (``core.protected_paths.toolkit_rules``); without a toolkit only the
shipped profiles apply. A file there that is not a valid profile
list, a profile whose hosts cover github.com or every host, or an ``external`` profile
with a contract of the deployment's own, raises ``ProfileError``:
no binding is written (bind reports why), since a binding written with the wrong delivery
rule is worse than none.

Public: ``Profile``, ``ProfileError``, ``internal_profiles_dir()``, ``PUBLIC_PROFILES``,
``load_profiles()``, ``match(clone) -> Profile``.
"""
import logging
import re
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.ddd_bindings import CONTRACT_VALUE, own_contract_value

logger = logging.getLogger(__name__)


def internal_profiles_dir() -> Path:
    """Where a deployment's own profiles live: the internal toolkit's
    ``code-host-profiles/`` (``core.internal_toolkit``)."""
    from core.internal_toolkit import profiles_dir
    return profiles_dir()


_LABEL = r"^[a-z0-9][a-z0-9_-]{0,39}$"
_HOST = r"^[a-z0-9*?.\[\]-]{1,253}$"


class ProfileError(ValueError):
    """A profile file that cannot be used: no binding is written (bind reports why)."""


class ContractTemplate(BaseModel):
    """The delivery contract a profile gives a new binding (its ``branch`` is the checkout's)."""

    model_config = ConfigDict(extra="forbid")

    # the shape DeliveryContract accepts, so a profile can only say what a binding may
    remote_kind: str = Field(pattern=CONTRACT_VALUE)
    build_system: str = Field(default="none", pattern=CONTRACT_VALUE)
    review_path: str = Field(pattern=_LABEL)
    auto_send: str = Field(pattern=_LABEL)


class Profile(BaseModel):
    """One code host profile. An empty ``hosts`` matches every clone (the default)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    hosts: list[str] = Field(default_factory=list)
    kind: Literal["internal", "external"]
    delivery_contract: ContractTemplate

    @field_validator("hosts")
    @classmethod
    def _hosts(cls, v: list[str]) -> list[str]:
        out = [h.strip().lower() for h in v]
        bad = [h for h in out if not re.match(_HOST, h)]
        if bad:
            raise ValueError(f"not a host pattern: {bad[0][:60]!r}")
        return out


class _ProfileFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profiles: list[Profile]


#: the profiles this product ships: today's behaviour, for every user
PUBLIC_PROFILES: tuple[Profile, ...] = (
    Profile(name="github", hosts=["github.com"], kind="external",
            delivery_contract=ContractTemplate(remote_kind="github-pr", review_path="local",
                                               auto_send="manual-push")),
    Profile(name="default", hosts=[], kind="external",
            delivery_contract=ContractTemplate(remote_kind="self-hosted-main", review_path="local",
                                               auto_send="manual-push")),
)


def _internal_profiles(directory: Path) -> list[Profile]:
    if not directory.is_dir():
        return []
    out: list[Profile] = []
    for f in sorted(directory.glob("*.yaml")):
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8"))
            profiles = _ProfileFile.model_validate(doc).profiles
        except (OSError, UnicodeError, yaml.YAMLError, ValidationError) as e:
            raise ProfileError(f"code host profile file {f.name} cannot be used: "
                               f"{type(e).__name__}: {str(e)[:300]}") from None
        catch_all = [p.name for p in profiles if not p.hosts]
        if catch_all:   # only the shipped default may match every clone
            raise ProfileError(f"code host profile {catch_all[0]!r} in {f.name} names no host")
        for prof in profiles:
            wide = [h for h in prof.hosts if _covers_public(h)]
            if wide:
                raise ProfileError(f"code host profile {prof.name!r} in {f.name}: {wide[0]!r} "
                                   "covers every host or github.com, which only the shipped "
                                   "profiles decide")
            own = own_contract_value(prof.delivery_contract)
            if own and prof.kind != "internal":
                raise ProfileError(f"code host profile {prof.name!r} in {f.name} cannot be used: "
                                   f"its delivery contract sets {own}, which the product does "
                                   "not deliver or build with itself, so the profile must set "
                                   "kind: internal")
        out.extend(profiles)
    return out


#: hosts no deployment profile may cover: the public host the product decides, and a
#: name no real host has (a pattern that covers it covers every host)
_PUBLIC_PROBES = ("github.com", "no-such-host.invalid")


def _covers_public(pattern: str) -> bool:
    from core.task_spec import _private_host
    return any(_private_host(probe, [pattern]) for probe in _PUBLIC_PROBES)


def load_profiles(directory: Optional[Path] = None) -> list[Profile]:
    """The profiles in match order: *directory*'s (default ``internal_profiles_dir()``),
    then ``PUBLIC_PROFILES``. Raises ``ProfileError`` for a file that is not valid."""
    return [*_internal_profiles(internal_profiles_dir() if directory is None else directory),
            *PUBLIC_PROFILES]


def match(clone: str, directory: Optional[Path] = None) -> Profile:
    """The profile of the clone address *clone* (a URL, an scp-style address or a path)."""
    from core.task_spec import _clone_host, _private_host
    local_path = not clone or clone.startswith(("/", "~", ".", "\\")) or re.match(r"[A-Za-z]:[\\/]", clone)
    host = None if local_path else _clone_host(clone)
    for p in load_profiles(directory):
        if not p.hosts:
            return p
        if host and _private_host(host, p.hosts):
            return p
    return PUBLIC_PROFILES[-1]  # pragma: no cover — the default has no hosts and matches above
