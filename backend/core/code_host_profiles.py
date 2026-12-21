"""Code host profiles: what a repository is, decided once, when its binding is written.

A new binding (``artifact_cli bind --local`` / ``--url`` → ``core.local_binding.record``)
gets its ``kind`` and ``delivery_contract`` from the profile its clone address's host
matches. Nothing reads a profile afterwards: every reader of ``bindings.yaml`` reads the
values stored there, so an existing binding, or a binding read on an install that has no
extra profiles (a Hive, a run worktree, a public build), behaves exactly as it was written.

A profile is data; the one command it may carry is its toolkit's own (``delivery`` below)::

    profiles:
      - name: example-host                 # for messages only
        hosts: ["git.example.org", "*.example.org"]
        kind: internal                     # internal | external
        delivery_contract:
          remote_kind: self-hosted-main    # a short identifier (core.ddd_bindings.CONTRACT_VALUE)
          build_system: none               # likewise; default none
        delivery:                          # optional, kind: internal only
          deliver: "bin/review-deliver --team widgets"
          readback: "bin/review-readback"
          multi_repo: false                # optional: one review across repositories
        workspace:                         # optional: a build workspace provider
          prepare: "bin/ws-provider prepare"
          list: "bin/ws-provider list"
          remove: "bin/ws-provider remove"
          reclaim: "bin/ws-provider reclaim"   # optional

``delivery`` is SHIP's command delivery for every repository whose origin matches the
profile (core/ship_policy ``delivery``, core/ship_engine "Delivery by command"), so such a
repository needs no per-repository delivery setting, and its ship grant defaults to
``auto``. ``multi_repo: true`` says the code host takes several repositories in one
review: SHIP then hands every delivery of such a repository to the commands as a set (one
or more repositories, linked by the owners of their landings within the bindings'
``delivery_contract.delivery_group``) in one manifest, ``<deliver> --set <manifest>`` and
``<readback> --set <ref> <manifest>`` (core/ship_sets; the exact contract is design
docs/design/2026-12-21-ship-delivery-sets.md §4), so a toolkit opts in only once its
commands meet it; without it every call carries one repository, as before. A release that
does not know ``multi_repo`` refuses the whole profile file (``extra`` forbidden), as for
``reclaim``. A command line's first word may be a path relative to the toolkit directory
(``core.internal_toolkit.toolkit_dir()``; a word with a ``/`` that is not absolute, such as
``bin/review-deliver``): it is resolved there, and one that leaves the toolkit directory or
names no file is refused; any other first word (an absolute path, a program on PATH) is
used as written, as a person-set command is. Both lines are checked as the person's own
delivery commands are (``ship_policy._command_value``). An older profile's
``inplace_markers`` is accepted and not read: a repository a run does not name is edited
in place anyway (core/worktree_write_gate). ``workspace`` names
the toolkit's build workspace provider for every repository whose origin matches: three
command lines (``prepare`` lends an owner a workspace, ``list`` names the owners holding
one, ``remove`` gives that owner's workspace back; a provider may keep long-lived
workspaces and lend them again, core/build_workspace) and an optional fourth (``reclaim``,
which frees the build tools' disk: design
docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.1) resolved and
checked exactly as ``delivery``'s are, that ``core/build_workspace`` runs so a build system
that wants its packages inside a workspace of its own can build a run's or a session's
worktree (design docs/design/2026-12-14-build-workspace-provider.md). The product reads
nothing of the build system: the binding's ``delivery_contract`` is passed to the provider
as it is. A release that does not know ``workspace`` (or ``reclaim``) refuses the whole
profile file (``extra`` forbidden), so a toolkit writes it only once its installs run a
release that knows it.
All three are read when they are used, unlike ``kind`` and ``delivery_contract``: the
toolkit is the person's and no agent writes it, so what it declares carries the person's
decision.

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
list, a profile whose hosts cover github.com or every host, an ``external`` profile
with a contract of the deployment's own or a ``delivery``, a delivery command that is not
a command line or leaves the toolkit, raises
``ProfileError``:
no binding is written (bind reports why), since a binding written with the wrong delivery
rule is worse than none.

``remote_cli`` (optional) declares the host's command-line client and the calls of it the
person approves every time: deleting something on the host, changing a repository's
visibility, owner or collaborators (design docs/design/2026-12-16-approval-model-redesign.md
§3.1 items 2-3; ``RemoteCli`` / ``RemoteVerb``). Unlike the fields above it is read by
dangerous_command_gate on every Bash command, from every loaded profile (``remote_clis``),
whatever host the command talks to. The shipped GitHub profile declares ``gh``
(``GITHUB_CLI``); a GitLab or internal host is covered by declaring its own CLI here.

Public: ``Profile``, ``ProfileDelivery``, ``ProfileWorkspace``, ``ProfileError``, ``internal_profiles_dir()``,
``PUBLIC_PROFILES``, ``GITHUB_CLI``, ``RemoteCli``, ``RemoteVerb``, ``load_profiles()``,
``remote_clis()``, ``match(clone) -> Profile``, ``for_origin(origin) -> Optional[Profile]``.
"""
import logging
import os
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
    # an older profile file's keys: still accepted (so it loads), read by nothing
    review_path: Optional[str] = Field(default=None, pattern=_LABEL)
    auto_send: Optional[str] = Field(default=None, pattern=_LABEL)


class ProfileDelivery(BaseModel):
    """SHIP's command delivery a profile gives every repository it matches: the deliver and
    readback command lines, as written in the profile file; ``_internal_profiles`` replaces
    a toolkit-relative first word with its absolute path."""

    model_config = ConfigDict(extra="forbid")

    deliver: str = Field(min_length=1)
    readback: str = Field(min_length=1)
    #: the code host takes several repositories in one review: SHIP hands the commands a
    #: set of repositories in one manifest (core/ship_sets; design
    #: docs/design/2026-12-21-ship-delivery-sets.md), never one repository per call
    multi_repo: bool = False


class ProfileWorkspace(BaseModel):
    """A build workspace provider a profile gives every repository it matches: its
    ``prepare``, ``list`` and ``remove`` (gives an owner's workspace back) command lines and
    an optional ``reclaim`` (core/build_workspace runs them), as written in the profile file; ``_internal_profiles``
    resolves a toolkit-relative first word as for ``delivery``. ``lines()`` holds every line
    the profile sets, so the program checks (``_programs``) and the toolkit sync
    (core/toolkit_sync) carry ``reclaim``'s program too. A product older than ``reclaim``
    refuses a profile that sets it (``extra="forbid"``): a toolkit writes it only once the
    product that reads it is out."""

    model_config = ConfigDict(extra="forbid")

    prepare: str = Field(min_length=1)
    list: str = Field(min_length=1)
    remove: str = Field(min_length=1)
    reclaim: Optional[str] = Field(default=None, min_length=1)

    def lines(self) -> "tuple[tuple[str, str], ...]":
        out = (("prepare", self.prepare), ("list", self.list), ("remove", self.remove))
        return out + ((("reclaim", self.reclaim),) if self.reclaim is not None else ())


class RemoteVerb(BaseModel):
    """One shape of a code host CLI call the person approves every time (design
    2026-12-16-approval-model-redesign §3.1 items 2-3).

    ``words``: the positional words the call starts with after the program (``*`` = any
    word: ``["*", "delete"]`` is ``gh <noun> delete``). The rest narrow it, all that are
    set must hold: ``options`` (one of them is given, spaced or ``=``-joined), ``methods``
    (the HTTP method, read from the CLI's ``method_options``), ``writes`` (the call writes:
    a method other than GET, or a field or a body, which makes such a CLI send POST),
    ``fields`` (a field value starts with one of these, e.g. ``visibility=``),
    ``field_contains`` (a field value contains one of these, any case: a GraphQL
    mutation's name), ``unread_body`` (SwarmAI cannot read which fields the call sends: a
    body from a file or stdin, one of the CLI's ``body_options``, or a field whose name is
    held in a variable, ``-f "$KV"``), ``unread_fields`` (SwarmAI cannot read the value of
    one of these fields: it is held in a variable or a substitution, ``-f query="$Q"``, or
    read from a file by one of the CLI's ``file_field_options``, ``-F query=@q.graphql``),
    ``endpoint`` (the word after ``words`` contains one of these), ``endpoint_re`` (that word
    matches this regular expression whole). Every positional word is read as an API path
    first: a full URL's scheme and host (and a GitHub Enterprise ``api/v3/`` or ``api/``
    after them) and a leading ``/`` are dropped, so ``https://api.github.com/graphql`` and
    ``/graphql`` are the word ``graphql``.
    ``effect``: what it does, for the approval card: ``delete`` (item 2), ``visibility`` /
    ``transfer`` / ``collaborators`` (item 3), ``unknown`` (a call that may do one of these
    and cannot be read)."""

    model_config = ConfigDict(extra="forbid")

    effect: Literal["delete", "visibility", "transfer", "collaborators", "unknown"]
    words: list[str] = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    writes: bool = False
    fields: list[str] = Field(default_factory=list)
    field_contains: list[str] = Field(default_factory=list)
    unread_body: bool = False
    unread_fields: list[str] = Field(default_factory=list)
    endpoint: list[str] = Field(default_factory=list)
    endpoint_re: Optional[str] = Field(default=None, max_length=200)

    @field_validator("endpoint_re")
    @classmethod
    def _regex(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            re.compile(v)
        return v


class RemoteCli(BaseModel):
    """A code host's command-line client and the verbs of it the person approves every time:
    deleting something on the host, changing a repository's visibility, owner or
    collaborators. ``value_options`` take the next word as their value (so it is not read as
    a positional word); ``method_options`` / ``field_options`` / ``body_options`` name how the
    CLI's raw API call sets the HTTP method, a field and a body read from a file or stdin;
    ``file_field_options`` are the field options that read a value written ``@file`` from that
    file (GitHub's ``-F``; its ``-f`` sends ``@file`` as it is). dangerous_command_gate reads every loaded profile's
    declaration (``remote_clis``), so a code host is covered by declaring its verbs, with no
    gate change."""

    model_config = ConfigDict(extra="forbid")

    program: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
    value_options: list[str] = Field(default_factory=list)
    method_options: list[str] = Field(default_factory=lambda: ["-X", "--method"])
    field_options: list[str] = Field(default_factory=lambda: ["-f", "-F", "--field",
                                                               "--raw-field"])
    body_options: list[str] = Field(default_factory=lambda: ["--input"])
    file_field_options: list[str] = Field(default_factory=lambda: ["-F", "--field"])
    verbs: list[RemoteVerb] = Field(min_length=1)


class Profile(BaseModel):
    """One code host profile. An empty ``hosts`` matches every clone (the default)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    hosts: list[str] = Field(default_factory=list)
    kind: Literal["internal", "external"]
    delivery_contract: ContractTemplate
    delivery: Optional[ProfileDelivery] = None
    workspace: Optional[ProfileWorkspace] = None
    #: the host's CLI and its verbs the person approves every time (§3.1 items 2-3)
    remote_cli: Optional[RemoteCli] = None
    #: accepted from an older toolkit, never read (in-place markers were retired)
    inplace_markers: list = Field(default_factory=list)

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
#: the GitHub CLI's verbs the person approves every time (§3.1 items 2-3): ``gh <noun>
#: delete`` / ``delete-asset``, a ``gh api`` DELETE, ``gh repo edit --visibility``, a
#: ``gh api`` write that sets ``visibility=`` / ``private=`` (the REST update takes both) or
#: reaches a ``collaborators`` / ``transfer`` endpoint, a write to the repository itself
#: (``repos/<owner>/<repo>``) whose fields cannot be read (``--input``, ``-f "$KV"``: it may
#: set either), a GraphQL mutation that changes visibility or deletes or transfers a
#: repository, and a GraphQL call whose query is not written out (``-F query=@file``,
#: ``-f query="$Q"``, ``--input``). A query written out with GraphQL variables in single
#: quotes (``'query($o:String!){…}'``) is read like any other. Other
#: ``gh api`` PUT / PATCH calls change settings that can be changed back.
GITHUB_CLI = RemoteCli(
    program="gh",
    value_options=["-H", "--header", "-X", "--method", "-f", "-F", "--field", "--raw-field",
                   "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
                   "--hostname", "--cache", "-R", "--repo"],
    verbs=[
        RemoteVerb(effect="delete", words=["*", "delete"]),
        RemoteVerb(effect="delete", words=["*", "delete-asset"]),
        RemoteVerb(effect="delete", words=["api"], methods=["DELETE"]),
        RemoteVerb(effect="visibility", words=["repo", "edit"], options=["--visibility"]),
        RemoteVerb(effect="visibility", words=["api"], writes=True,
                   fields=["visibility=", "private="]),
        RemoteVerb(effect="visibility", words=["api"], writes=True, unread_body=True,
                   endpoint_re=r"repos/[^/]+/[^/]+/?"),
        RemoteVerb(effect="visibility", words=["api", "graphql"], writes=True,
                   field_contains=["updateRepository"]),
        RemoteVerb(effect="delete", words=["api", "graphql"], writes=True,
                   field_contains=["deleteRepository"]),
        RemoteVerb(effect="transfer", words=["api", "graphql"], writes=True,
                   field_contains=["transferRepository"]),
        RemoteVerb(effect="unknown", words=["api", "graphql"], unread_body=True),
        RemoteVerb(effect="unknown", words=["api", "graphql"], unread_fields=["query"]),
        RemoteVerb(effect="collaborators", words=["api"], writes=True,
                   endpoint=["collaborators"]),
        RemoteVerb(effect="transfer", words=["api"], writes=True, endpoint=["transfer"]),
    ])

PUBLIC_PROFILES: tuple[Profile, ...] = (
    Profile(name="github", hosts=["github.com"], kind="external",
            delivery_contract=ContractTemplate(remote_kind="github-pr"),
            remote_cli=GITHUB_CLI),
    Profile(name="default", hosts=[], kind="external",
            delivery_contract=ContractTemplate(remote_kind="self-hosted-main")),
)


#: the last profiles a directory loaded to: (directory, each file's name, inode, mtime and
#: size) -> (profiles, the state of each program their deliveries and workspace providers
#: name). Only a load that
#: worked is kept (a broken file is read again each time, so its fix is seen at once), and
#: it is used only while every program it resolved is still the same file
#: (``_programs``): a program removed or replaced reads the folder again, which refuses it.
#: SHIP reads the profiles for each repository on every grant read.
_LOADED: "dict[tuple, tuple[list[Profile], tuple]]" = {}


def _stat_sig(path: str) -> tuple:
    try:
        st = os.stat(path)
    except OSError:
        return (path, None)
    return (path, st.st_ino, st.st_mtime_ns, st.st_size)


def _signature(directory: Path) -> Optional[tuple]:
    try:
        files = sorted(directory.glob("*.yaml"))
        return (str(directory), tuple((f.name, *_stat_sig(str(f))[1:]) for f in files))
    except OSError:
        return None


def _command_lines(p: Profile) -> "list[str]":
    """Every command line *p* carries: its delivery's and its workspace provider's."""
    out = [] if p.delivery is None else [p.delivery.deliver, p.delivery.readback]
    return out + ([] if p.workspace is None else [line for _w, line in p.workspace.lines()])


def _programs(profiles: "list[Profile]", toolkit: Path) -> "Optional[tuple]":
    """The state of each absolute program the profiles' deliveries and workspace providers
    start with, or None when
    one inside *toolkit* (a toolkit-relative program ``_toolkit_command`` resolved) is no
    longer a file at its own resolved path (removed, or it or a folder on its way became a
    link): such a load is never kept, so the next read checks it again. A program outside
    the toolkit (written as an absolute path, used as written) is recorded by the state of
    the file it resolves to."""
    import shlex
    root = os.path.realpath(str(toolkit)).rstrip(os.sep) + os.sep
    out = []
    for p in profiles:
        for line in _command_lines(p):
            first = shlex.split(line)[0]
            if not os.path.isabs(first):
                continue
            if first.startswith(root):
                sig = _stat_sig(first)
                if os.path.realpath(first) != first or sig[1] is None:
                    return None
            else:
                sig = _stat_sig(os.path.realpath(first))
            out.append(sig)
    return tuple(out)


def _internal_profiles(directory: Path) -> list[Profile]:
    if not directory.is_dir():
        return []
    sig = _signature(directory)
    hit = _LOADED.get(sig) if sig is not None else None
    if hit is not None and _programs(hit[0], directory.parent) == hit[1]:
        return list(hit[0])
    out = _load_dir(directory)
    programs = _programs(out, directory.parent)
    # kept only while every program it checked is still a file at its own resolved path and
    # the profile files did not change during the load
    if sig is not None and programs is not None and _signature(directory) == sig:
        _LOADED.clear()          # one toolkit at a time: keep only the newest
        _LOADED[sig] = (list(out), programs)
    return out


def _load_dir(directory: Path) -> list[Profile]:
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
        out.extend(_resolved(prof, f.name, directory.parent) for prof in profiles)
    return out


def _resolved(prof: Profile, fname: str, toolkit: Path) -> Profile:
    """*prof* with its delivery's and workspace provider's toolkit-relative first words made
    absolute (the module doc's ``delivery`` and ``workspace``). ProfileError for a delivery
    on a profile that is not internal, a line that is not a command line, or a path that
    leaves *toolkit* or names no file."""
    where = f"code host profile {prof.name!r} in {fname}"
    update: dict = {}
    if prof.delivery is not None:
        if prof.kind != "internal":
            raise ProfileError(f"{where}: only a kind: internal profile may declare a delivery")
        update["delivery"] = ProfileDelivery(multi_repo=prof.delivery.multi_repo, **{
            what: _toolkit_command(line, f"{what} command", toolkit, where)
            for what, line in (("deliver", prof.delivery.deliver),
                               ("readback", prof.delivery.readback))})
    if prof.workspace is not None:
        update["workspace"] = ProfileWorkspace(**{
            what: _toolkit_command(line, f"workspace {what} command", toolkit, where)
            for what, line in prof.workspace.lines()})
    return prof.model_copy(update=update) if update else prof


def _toolkit_command(line: str, what: str, toolkit: Path, where: str) -> str:
    """The command line *line* with a toolkit-relative first word resolved in *toolkit*."""
    import os
    import shlex
    from core.ship_policy import PolicyError, _command_value
    try:
        text = _command_value(line, what)
    except PolicyError as e:
        raise ProfileError(f"{where}: {e}") from None
    if text is None:
        raise ProfileError(f"{where}: the {what} is empty")
    words = shlex.split(text)
    first = words[0]
    if os.path.isabs(first) or "/" not in first.replace("\\", "/"):
        return text                        # an absolute path or a program on PATH, as written
    root = os.path.realpath(str(toolkit))
    target = os.path.realpath(os.path.join(root, first))
    if not target.startswith(root.rstrip(os.sep) + os.sep):
        raise ProfileError(f"{where}: the {what}'s program {first[:80]!r} leaves the toolkit "
                           "directory")
    if not os.path.isfile(target):
        raise ProfileError(f"{where}: the {what}'s program {first[:80]!r} is not a file in the "
                           "toolkit directory")
    return shlex.join([target, *words[1:]])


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


def for_origin(origin: Optional[str], directory: Optional[Path] = None) -> Optional[Profile]:
    """The deployment profile (one of ``internal_profiles_dir()``'s) the origin URL *origin*
    matches, else None: no origin, a local path, or a host only a shipped profile covers.
    Raises ``ProfileError`` as ``load_profiles`` does."""
    if not origin:
        return None
    p = match(origin, directory)
    return None if any(p is q for q in PUBLIC_PROFILES) else p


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


def remote_clis(directory: Optional[Path] = None) -> "list[RemoteCli]":
    """Every loaded profile's ``remote_cli``, in match order (a deployment's first). A
    deployment profile file that cannot be used is left out (logged), so the shipped
    declarations always apply."""
    try:
        profiles = load_profiles(directory)
    except ProfileError as exc:
        logger.warning("code host profiles unreadable for the approval list (%s); "
                       "using the shipped ones", exc)
        profiles = list(PUBLIC_PROFILES)
    return [p.remote_cli for p in profiles if p.remote_cli is not None]
