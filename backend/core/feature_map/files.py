"""The feature folder: its files, their schemas, where the folder lives.

A feature folder holds ``features.yaml`` (the feature knowledge), ``targets/<id>.yaml``
(how to start each runnable part of the product), ``specs/*.spec.ts`` (standard
Playwright tests) and ``fixtures/`` (stub bodies, start-state data). Files are read
with a strict schema: an unknown key, a missing key, a key given twice in one mapping (what
a line-by-line merge of two edits leaves) or a newer schema major is refused,
naming the file and the key (``FeatureMapError``). Schema 2 adds two optional, narrowing
declarations (design 2026-11-23-feature-map-replay-conditions §3): a target's ``ignore``
(repo-relative globs that do not count as a change to it) and a feature's ``owns``
(repo-relative prefixes it alone depends on); a schema-1 folder that uses them is
refused with "needs schema: 2". Nothing in a feature file is ever
run as a command except the argv lists of a target, and those only by the sandbox.

Where the folder lives (design §4.4) is decided once per binding and recorded on it in
``bindings.yaml`` as ``features: repo`` or ``features: brain``:

- ``repo``  — ``<checkout>/.swarmai/features/`` (a working checkout: ``local`` or
  ``repos_dir``), so specs change in the same commit as the UI;
- ``brain`` — ``<Brain>/.artifacts/feature-map/<repo>/`` (a managed ``mirror``, or the
  person asked to keep it out of the repo).

``location()`` is the one resolver every reader uses; ``choose_location()`` records the
first value by that rule. Exports: FeatureMapError, NewerSchemaError, Feature, Target, FeatureMap,
load_folder, location, choose_location, content_hash, REPO_FOLDER.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml

from core.compiled_names import COMPILED_FROM

SCHEMA_MAJOR = 2
_SCHEMA_2_KEYS = ("ignore", "owns")   # what schema 2 adds
REPO_FOLDER = ".swarmai/features"
BRAIN_FOLDER = ".artifacts/feature-map"
TARGET_KINDS = ("web", "command")
_ID_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


class FeatureMapError(ValueError):
    """A feature folder file is invalid: names the file and the key."""

    def __init__(self, file: str, key: str, problem: str):
        self.file, self.key, self.problem = file, key, problem
        super().__init__(f"{file}: {key}: {problem}")


class NewerSchemaError(FeatureMapError):
    """features.yaml declares a schema newer than this install reads: the folder is not
    wrong, this SwarmAI is older than it (a Hive behind the Host)."""


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    target: str
    spec: str | None = None              # folder-relative spec path (web walks)
    run: tuple[str, ...] | None = None   # argv of a command walk
    owns: tuple[str, ...] = ()           # repo-relative prefixes only this feature depends on
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class Service:
    id: str
    argv: tuple[str, ...]
    ready: str
    shared: bool = False                 # keeps no state: one instance serves every group of walks


@dataclass(frozen=True)
class StartState:
    setup: tuple[tuple[str, ...], ...] = ()
    fixture: str | None = None
    to: str | None = None


@dataclass(frozen=True)
class Target:
    id: str
    kind: str
    root: str = ""
    paths: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    prepare: tuple[tuple[str, ...], ...] = ()
    services: tuple[Service, ...] = ()
    base_url: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    start_states: Mapping[str, StartState] = field(default_factory=dict)
    locale: str = "en-US"
    ready_timeout_s: int = 120
    ignore: tuple[str, ...] = ()         # repo-relative globs that are no change to it


@dataclass(frozen=True)
class FeatureMap:
    folder: Path
    features: tuple[Feature, ...]
    targets: Mapping[str, Target]

    def feature(self, feature_id: str) -> Feature | None:
        return next((f for f in self.features if f.id == feature_id), None)


# ── schema helpers ───────────────────────────────────────────────────────────

def _keys(obj: Any, file: str, where: str, required: set[str], optional: set[str]) -> dict:
    if not isinstance(obj, Mapping):
        raise FeatureMapError(file, where or "(root)", "must be a mapping")
    unknown = sorted(set(obj) - required - optional)
    if unknown:
        raise FeatureMapError(file, f"{where}.{unknown[0]}" if where else unknown[0],
                              "unknown key")
    missing = sorted(k for k in required if k not in obj)
    if missing:
        raise FeatureMapError(file, f"{where}.{missing[0]}" if where else missing[0],
                              "required key missing")
    return dict(obj)


def _str(value: Any, file: str, key: str, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise FeatureMapError(file, key, "must be a non-empty string")
    return value


def _ident(value: Any, file: str, key: str) -> str:
    text = _str(value, file, key)
    if len(text) > 80 or not set(text) <= _ID_CHARS:
        raise FeatureMapError(file, key, "must be lowercase letters, digits, - or _ (≤80)")
    return text


def _argv(value: Any, file: str, key: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(a, str) for a in value):
        raise FeatureMapError(file, key, "must be an argv list of strings (never a shell string)")
    return tuple(value)


def _argvs(value: Any, file: str, key: str) -> tuple[tuple[str, ...], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise FeatureMapError(file, key, "must be a list of argv lists")
    return tuple(_argv(v, file, f"{key}[{i}]") for i, v in enumerate(value))


def _strs(value: Any, file: str, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
        raise FeatureMapError(file, key, "must be a list of strings")
    return tuple(value)


def _rel(value: str, file: str, key: str) -> str:
    """A folder- or repo-relative path that stays inside its base."""
    p = Path(value)
    if p.is_absolute() or ".." in p.parts:
        raise FeatureMapError(file, key, "must be a relative path inside the folder")
    return p.as_posix()


def _no_duplicate_keys(root: yaml.Node, file: str) -> None:
    """Refuse a mapping that gives a key twice. YAML forbids it, PyYAML keeps the last one
    without a word: a merge that kept both sides' version of a line would drop one."""
    todo: list[tuple[yaml.Node, str]] = [(root, "")]
    seen_nodes: set[int] = set()            # an alias is the node it names: read once
    while todo:
        node, where = todo.pop()
        if id(node) in seen_nodes:
            continue
        seen_nodes.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            todo += [(v, f"{where}[{i}]") for i, v in enumerate(node.value)]
        elif isinstance(node, yaml.MappingNode):
            lines: dict[tuple[str, str], int] = {}
            for key, value in node.value:
                if not isinstance(key, yaml.ScalarNode):
                    continue                # no key of a feature file; refused when built
                name = f"{where}.{key.value}" if where else key.value
                line, ident = key.start_mark.line + 1, (key.tag, key.value)
                if ident in lines:
                    raise FeatureMapError(
                        file, name, f"given twice (lines {lines[ident]} and {line}): keep one. "
                        "A git merge that keeps both sides leaves this when both changed the same entry")
                lines[ident] = line
                todo.append((value, name))


def _read_yaml(path: Path, folder: Path) -> Any:
    rel = path.relative_to(folder).as_posix() if path.is_relative_to(folder) else str(path)
    try:
        loader = yaml.SafeLoader(path.read_text(encoding="utf-8"))
        try:
            node = loader.get_single_node()
            if node is None:
                return None
            _no_duplicate_keys(node, rel)
            return loader.construct_document(node)
        finally:
            loader.dispose()
    except (OSError, UnicodeDecodeError) as exc:
        raise FeatureMapError(rel, "(file)", f"unreadable: {exc}") from exc
    except yaml.YAMLError as exc:
        raise FeatureMapError(rel, "(file)", f"not valid YAML: {exc}") from exc


def _schema(value: Any, file: str) -> None:
    if not isinstance(value, int) or value < 1:
        raise FeatureMapError(file, "schema", "must be a positive integer")
    if value > SCHEMA_MAJOR:
        raise NewerSchemaError(file, "schema", f"is {value}, newer than this SwarmAI reads "
                              f"({SCHEMA_MAJOR}); update SwarmAI")


def _schema_2(d: Mapping[str, Any], schema: int, file: str, where: str) -> None:
    """A schema-2 key in a schema-1 folder: refused with what it needs, so an older
    reader's "newer schema" message and this one tell the same story."""
    if schema >= 2:
        return
    for key in _SCHEMA_2_KEYS:
        if key in d:
            raise FeatureMapError(file, f"{where}.{key}" if where else key,
                                  "needs schema: 2 in features.yaml")


_MAX_GLOBS, _MAX_GLOB_LEN = 50, 200


def _globs(value: Any, file: str) -> tuple[str, ...]:
    """A target's ``ignore``: repo-relative globs, bounded in number and length."""
    out = tuple(_rel(g, file, "ignore") for g in _strs(value, file, "ignore"))
    if len(out) > _MAX_GLOBS:
        raise FeatureMapError(file, "ignore", f"at most {_MAX_GLOBS} patterns")
    for g in out:
        if len(g) > _MAX_GLOB_LEN:
            raise FeatureMapError(file, "ignore", f"a pattern is longer than {_MAX_GLOB_LEN} characters")
    return out


def _parse_target(obj: Any, file: str, schema: int = SCHEMA_MAJOR) -> Target:
    d = _keys(obj, file, "", {"id", "kind"},
              {"root", "paths", "needs", "prepare", "services", "base_url", "env",
               "start_states", "teardown", "locale", "ready_timeout_s", "ignore"})
    _schema_2(d, schema, file, "")
    tid = _ident(d["id"], file, "id")
    kind = _str(d["kind"], file, "kind")
    if kind not in TARGET_KINDS:
        raise FeatureMapError(file, "kind", f"must be one of {', '.join(TARGET_KINDS)}")
    root = d.get("root", "") or ""
    if root:
        root = _rel(_str(root, file, "root"), file, "root").rstrip("/") + "/"
    services = []
    for i, s in enumerate(d.get("services") or []):
        sd = _keys(s, file, f"services[{i}]", {"id", "argv", "ready"}, {"shared"})
        shared = sd.get("shared", False)
        if not isinstance(shared, bool):
            raise FeatureMapError(file, f"services[{i}].shared", "must be true or false")
        services.append(Service(_ident(sd["id"], file, f"services[{i}].id"),
                                _argv(sd["argv"], file, f"services[{i}].argv"),
                                _str(sd["ready"], file, f"services[{i}].ready"), shared))
    states: dict[str, StartState] = {}
    raw_states = d.get("start_states") or {}
    if not isinstance(raw_states, Mapping):
        raise FeatureMapError(file, "start_states", "must be a mapping")
    for name, st in raw_states.items():
        sname = _ident(name, file, f"start_states.{name}")
        sd = _keys(st or {}, file, f"start_states.{sname}", set(), {"setup", "fixture", "to"})
        fixture = sd.get("fixture")
        states[sname] = StartState(
            _argvs(sd.get("setup"), file, f"start_states.{sname}.setup"),
            _rel(_str(fixture, file, f"start_states.{sname}.fixture"), file,
                 f"start_states.{sname}.fixture") if fixture else None,
            _str(sd["to"], file, f"start_states.{sname}.to") if sd.get("to") else None)
    states.setdefault("default", StartState())
    env = d.get("env") or {}
    if not isinstance(env, Mapping) or not all(isinstance(k, str) and isinstance(v, str)
                                               for k, v in env.items()):
        raise FeatureMapError(file, "env", "must map names to strings")
    timeout = d.get("ready_timeout_s", 120)
    if not isinstance(timeout, int) or not 1 <= timeout <= 1800:
        raise FeatureMapError(file, "ready_timeout_s", "must be an integer from 1 to 1800")
    _argvs(d.get("teardown"), file, "teardown")      # accepted and checked, never run
    return Target(
        id=tid, kind=kind, root=root,
        paths=tuple(_rel(p, file, "paths") for p in _strs(d.get("paths"), file, "paths")),
        needs=tuple(_ident(n, file, "needs") for n in _strs(d.get("needs"), file, "needs")),
        prepare=_argvs(d.get("prepare"), file, "prepare"),
        services=tuple(services),
        base_url=_str(d["base_url"], file, "base_url") if d.get("base_url") else None,
        env=dict(env), start_states=states,
        locale=_str(d.get("locale", "en-US"), file, "locale"),
        ready_timeout_s=timeout,
        ignore=_globs(d.get("ignore"), file))


def _parse_feature(obj: Any, file: str, i: int, folder: Path,
                   schema: int = SCHEMA_MAJOR) -> Feature:
    where = f"features[{i}]"
    d = _keys(obj, file, where, {"id", "title", "target"},
              {"reach", "expect", "spec", "run", "notes", "owns"})
    _schema_2(d, schema, file, where)
    has_spec, has_run = d.get("spec") is not None, d.get("run") is not None
    if has_spec == has_run:
        raise FeatureMapError(file, f"{where}.spec", "give exactly one of spec or run")
    spec = None
    if has_spec:
        spec = _rel(_str(d["spec"], file, f"{where}.spec"), file, f"{where}.spec")
        if not (folder / spec).is_file():
            raise FeatureMapError(file, f"{where}.spec", f"no such file: {spec}")
    # words for a person or an agent reading the file: checked here, read from ``raw``
    for key in ("reach", "expect"):
        _str(d.get(key, ""), file, f"{where}.{key}", empty=True)
    _strs(d.get("notes"), file, f"{where}.notes")
    return Feature(
        id=_ident(d["id"], file, f"{where}.id"),
        title=_str(d["title"], file, f"{where}.title"),
        target=_ident(d["target"], file, f"{where}.target"),
        spec=spec,
        run=_argv(d["run"], file, f"{where}.run") if has_run else None,
        owns=tuple(_rel(o, file, f"{where}.owns")
                   for o in _strs(d.get("owns"), file, f"{where}.owns")),
        raw=dict(d))


def load_folder(folder: Path) -> FeatureMap:
    """Read and validate a feature folder; raises FeatureMapError naming file and key."""
    folder = Path(folder)
    path = folder / "features.yaml"
    if not path.is_file():
        raise FeatureMapError("features.yaml", "(file)", "missing")
    doc = _keys(_read_yaml(path, folder), "features.yaml", "", {"schema", "features"}, set())
    _schema(doc["schema"], "features.yaml")
    if not isinstance(doc["features"], list):
        raise FeatureMapError("features.yaml", "features", "must be a list")
    targets: dict[str, Target] = {}
    tdir = folder / "targets"
    for tpath in sorted(tdir.glob("*.yaml")) if tdir.is_dir() else ():
        rel = tpath.relative_to(folder).as_posix()
        target = _parse_target(_read_yaml(tpath, folder), rel, doc["schema"])
        if target.id != tpath.stem:
            raise FeatureMapError(rel, "id", f"must equal the file name ({tpath.stem})")
        targets[target.id] = target
    features, seen = [], set()
    for i, obj in enumerate(doc["features"]):
        f = _parse_feature(obj, "features.yaml", i, folder, doc["schema"])
        if f.id in seen:
            raise FeatureMapError("features.yaml", f"features[{i}].id", f"duplicate id {f.id}")
        if f.target not in targets:
            raise FeatureMapError("features.yaml", f"features[{i}].target",
                                  f"no target {f.target} in targets/")
        if f.spec and targets[f.target].kind != "web":
            raise FeatureMapError("features.yaml", f"features[{i}].spec",
                                  f"target {f.target} is not a web target")
        seen.add(f.id)
        features.append(f)
    for t in targets.values():
        for need in t.needs:
            if need not in targets:
                raise FeatureMapError(f"targets/{t.id}.yaml", "needs", f"no target {need}")
    return FeatureMap(folder, tuple(features), targets)


_LOCAL_IMPORT = re.compile(r"""(?:\bfrom|\bimport)\s*\(?\s*['"](\.{1,2}/[^'"\n]+)['"]""")
_IMPORT_SUFFIXES = ("", ".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs",
                    "/index.ts", "/index.js")


def _local_imports(folder: Path, spec: Path) -> list[Path]:
    """Files *spec* imports by a relative path, and theirs in turn, inside *folder*, in
    the order first met. A shared helper changes what a walk does as much as the spec
    itself, so it belongs to the walk's identity. A name that is no file and stands for a
    TypeScript source by what it compiles to (``./x.js`` for ``x.ts``) is that source; it is
    looked for last, so what any other import resolves to stays as it was."""
    root = folder.resolve()
    seen: list[Path] = []
    todo = [spec]
    while todo:
        current = todo.pop(0)
        try:
            text = current.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for ref in _LOCAL_IMPORT.findall(text):
            stem, ext = os.path.splitext(ref)
            for name in [ref + s for s in _IMPORT_SUFFIXES] + [stem + e for e in COMPILED_FROM.get(ext, ())]:
                hit = (current.parent / name).resolve()
                if hit.is_file():
                    if hit.is_relative_to(root) and hit != spec.resolve() and hit not in seen:
                        seen.append(hit)
                        todo.append(hit)
                    break
    return seen


def content_hash(fmap: FeatureMap, feature: Feature) -> str:
    """The walk's identity in the ledger: its feature entry, its spec file and the files
    the spec imports from the folder. Editing any of them starts the walk's history over
    (design §7). ``owns`` is left out: it decides when a walk is selected, not what the
    walk does, so tuning it keeps the walk's history and quarantine."""
    entry = {k: v for k, v in feature.raw.items() if k != "owns"}
    h = hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode())
    if feature.spec:
        spec = fmap.folder / feature.spec
        try:
            h.update(spec.read_bytes())
        except OSError:
            h.update(b"(spec unreadable)")
        root = fmap.folder.resolve()
        for dep in _local_imports(fmap.folder, spec):
            h.update(b"\0" + dep.relative_to(root).as_posix().encode() + b"\0" + dep.read_bytes())
    return h.hexdigest()[:16]


# ── where the folder lives ───────────────────────────────────────────────────

def _binding_doc(project_dir: Path) -> tuple[Path, dict]:
    path = Path(project_dir) / "bindings.yaml"
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, yaml.YAMLError):
        loaded = {}
    return path, loaded if isinstance(loaded, dict) else {}


def recorded(project_dir: Path, repo: str) -> str | None:
    """The ``features`` value recorded on *repo*'s binding, or None."""
    _path, doc = _binding_doc(project_dir)
    for b in doc.get("bindings") or []:
        if isinstance(b, Mapping) and b.get("repo") == repo:
            value = b.get("features")
            return value if value in ("repo", "brain") else None
    return None


def brain_folder(project_dir: Path, repo: str) -> Path:
    return Path(project_dir) / BRAIN_FOLDER / repo


def location(project_dir: Path | None, repo: str | None, root: Path) -> tuple[Path | None, str]:
    """The feature folder for *repo* checked out at *root*: ``(folder, mode)`` where
    mode is ``repo`` / ``brain`` / ``none``. The recorded value decides; with none
    recorded, an existing folder does (repo first). The one resolver every reader uses."""
    root = Path(root)
    value = recorded(project_dir, repo) if project_dir and repo else None
    in_repo, in_brain = root / REPO_FOLDER, (brain_folder(project_dir, repo)
                                             if project_dir and repo else None)
    if value == "repo":
        return (in_repo, "repo") if (in_repo / "features.yaml").is_file() else (None, "none")
    if value == "brain":
        return ((in_brain, "brain") if in_brain and (in_brain / "features.yaml").is_file()
                else (None, "none"))
    if (in_repo / "features.yaml").is_file():
        return in_repo, "repo"
    if in_brain is not None and (in_brain / "features.yaml").is_file():
        return in_brain, "brain"
    return None, "none"


def rule(project_dir: Path, repo: str) -> str:
    """The first location by checkout kind: ``brain`` for a managed mirror, ``repo``
    for a working checkout (``local``, ``repos_dir``), and ``repo`` when the kind cannot
    be read (an unbound checkout is the person's own)."""
    try:
        from core.repo_placement import placement
        kind = (placement(Path(project_dir)).get(repo) or {}).get("checkout")
    except Exception:  # noqa: BLE001 — no placement = a working checkout
        logging.getLogger(__name__).debug("no placement for %s in %s; treated as a working checkout",
                                          repo, project_dir, exc_info=True)
        kind = None
    return "brain" if kind == "mirror" else "repo"


def choose_location(project_dir: Path, repo: str, root: Path, *,
                    keep_out_of_repo: bool = False) -> tuple[Path, str]:
    """The folder to write the first feature in: the recorded value, else the rule (or
    ``brain`` when the person asked), recorded on the binding now."""
    value = recorded(project_dir, repo) or ("brain" if keep_out_of_repo else rule(project_dir, repo))
    if recorded(project_dir, repo) is None:
        _record(project_dir, repo, value)
    folder = Path(root) / REPO_FOLDER if value == "repo" else brain_folder(project_dir, repo)
    return folder, value


def _record(project_dir: Path, repo: str, value: str) -> None:
    """Write ``features: <value>`` on *repo*'s binding (backed up, atomic). A repo with
    no binding gets nothing recorded: the folder rule still applies when read."""
    path, doc = _binding_doc(project_dir)
    bindings = doc.get("bindings") or []
    target = next((b for b in bindings if isinstance(b, dict) and b.get("repo") == repo), None)
    if target is None:
        return
    target["features"] = value
    if path.is_file():
        # the one before this write, as core/local_binding keeps it; older ones are in the
        # hourly snapshot (core/store_backup)
        shutil.copy2(path, path.with_name(f"{path.name}.bak"))
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".bindings-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        yaml.safe_dump(doc, fh, sort_keys=False, allow_unicode=True)
    os.replace(tmp, path)

