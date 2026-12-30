"""Built-in exposure rules: text that must never reach a public repository or package.

One source for four readers, so they cannot drift apart:

- ``scripts/ship_range_scan.py terms`` (SHIP's pre-push scan of every commit in a range, and
  its ``--tree`` mode over every tracked file) applies ``term_rules`` to each line;
- ``core/public_posts.py`` applies ``term_rules`` to each line of a text about to be sent to a
  public repository with ``gh`` or by the GitHub Bot;
- ``backend/scripts/shipped_skills.py`` applies ``line_rules`` to every shipped file no push
  scan has read (untracked, edited, or in a commit no remote has) before a build packages it;
- ``core/ddd_packager.py`` builds its internal-string patterns for an external package from
  ``INTERNAL_CODE_HOSTS`` and ``ACCOUNT_NUMBER`` (in that order, unchanged).

The word lists of names to hold back (the person's own, the internal toolkit's) are found and
read here too (``terms_path``, ``TOOLKIT_TERMS``, ``load_terms``: format and places in
``scripts/ship_range_scan.py``), for the first two readers.

The two scripts load this file by its path (neither imports the backend), so it imports
nothing but the standard library. The patterns spell the hosts they look for only in their
escaped regular-expression form, which none of them matches; the scans skip this file
anyway (``SELF_PATHS``).

Rules (the id is what a finding names; the matched text is never printed):

- ``home-directory-path``: a developer's home directory (``/Users/<name>/``,
  ``/home/<name>/``, ``C:\\Users\\<name>\\``), placeholders and service accounts excepted;
- ``internal-hostname``: a host under an internal-only suffix (``*.corp.*`` outside the
  reserved example names, a multi-label ``*.internal`` / ``*.intranet``; a cloud provider's
  own private DNS names, such as ``ip-10-0-0-1.ec2.internal``, excepted);
- ``internal-code-host``: a host of the internal code, review and build services;
- ``account-number``: a 12-digit number standing alone (the shape of a cloud account id),
  also written in three groups of four, except a made-up one (``placeholder_number``), a
  UUID's last group and a short commit id (right after ``@``, ``commit``, ``sha`` or
  ``rev``). The packager uses
  the bare ``ACCOUNT_NUMBER`` pattern for an external package, as it always has: that
  scan is stricter than these rules, never looser.

One more rule, not part of ``line_rules`` (SwarmAI's own repository names itself on every
page): ``harness-identity`` (``HARNESS_RULE``, ``harness_identity``), the identifiers the
product itself writes into what it touches, as literals (``HARNESS_IDENTITY``): the
co-author line, the PR footer, the commit e-mail, the ``Hive-Dispatch:`` and ``Agent-Run:``
trailer keys, the product name, the data-dir marker and the workspace name (a backend test
holds each equal to the constant it mirrors), plus the names a caller gives (a Brain's
own). No word list of concepts. ``core/ship_engine`` applies it to what it delivers from a
repository a Brain binds whose ``bindings.yaml`` says ``attribution: none`` (design
2026-12-15-brain-publication D3).
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

#: repository paths whose text spells the rules (never scanned by them)
SELF_PATHS = frozenset({"backend/core/exposure_rules.py", "scripts/ship_range_scan.py"})

#: a home directory name that is a placeholder or a service account, not a person's
PLACEHOLDER_HOMES = frozenset({
    "user", "username", "name", "you", "your", "yourname", "your-name", "your_name", "me",
    "someone", "someone-else", "example", "runner", "runneradmin", "ubuntu", "ec2-user",
    "swarm", "admin", "root", "foo", "bar", "test", "tester", "dev", "developer", "home",
    "shared", "linuxbrew", "builder", "vscode", "node", "app", "alice", "bob", "carol",
    "dave", "jane", "john", "jdoe", "someuser", "myuser", "person", "default", "public",
    "specific", "author", "library", "circleci", "jenkins", "travis", "buildkite", "vsts",
    "gitpod", "codespace",
})
HOME_DIR = re.compile(r"(?:(?<![\w.~$-])/(?:Users|home)/|(?<![\w])[A-Za-z]:\\+Users\\+)"
                      r"([A-Za-z0-9][A-Za-z0-9._-]{0,63})(?=[/\\])")
#: example and test names (RFC 2606 / 6761): never a real host
_RESERVED = r"(?:example|test|invalid|localhost)"
INTERNAL_SUFFIX_HOST = re.compile(
    r"\b(?:[a-z0-9-]+\.)+corp\.(?!" + _RESERVED + r"\b)(?:[a-z0-9-]+\.)*[a-z]{2,}\b"
    r"|\b[a-z0-9-]+\.(?:[a-z0-9-]+\.)+(?:internal|intranet)\b(?![.\w-])",
    re.IGNORECASE)
#: a cloud provider's own private DNS names (``ip-10-0-0-1.ec2.internal``): the same for
#: every customer, never an organisation's internal host
_CLOUD_PRIVATE_DNS = (".ec2.internal", ".compute.internal")
#: hosts of the internal code, review and build services
INTERNAL_CODE_HOSTS: "tuple[re.Pattern[str], ...]" = (
    re.compile(r"\bcode\.amazon\.com\b"),
    re.compile(r"[a-z0-9.-]+\.a2z\.com\b"),
    re.compile(r"[a-z0-9.-]+\.aws\.dev\b"),
    re.compile(r"[a-z0-9.-]+\.amazon\.dev\b"),
)
#: a 12-digit number standing alone: the shape of a cloud account id
ACCOUNT_NUMBER = re.compile(r"\b\d{12}\b")
#: the same number written in groups of four, as a screen shows it to read back
#: (``1234 5678 9012``, ``1234-5678-9012``); the scan's rule only, never the packager's
GROUPED_ACCOUNT_NUMBER = re.compile(r"(?<![\d-])(?<!\d[ -])\b(\d{4})([ -])(\d{4})\2(\d{4})\b(?![ -]?\d)")
#: the four groups before a UUID's last one: a 12-digit last group is not an account id
_UUID_HEAD = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-$", re.IGNORECASE)
#: what comes right before a short commit id (``swarmai @ <12 hex>``, ``commit <12 hex>``): a
#: 12-character id is all digits about once in 280, and is not an account id
_COMMIT_BEFORE = re.compile(r"(?:@|\b(?:commit|sha|rev))\s*:?\s*$", re.IGNORECASE)


def placeholder_number(digits: str) -> bool:
    """True for a made-up 12-digit number a document or test writes as an example, never a
    real account id: at most two distinct digits (``000000000001``), a repeated unit
    (``123412341234``), a run counting up or down (``123456789012``), or groups of three or
    four repeated digits (``111122223333``, ``555666777888``)."""
    if len(set(digits)) <= 2:
        return True
    if any(digits == digits[:k] * (len(digits) // k) for k in (1, 2, 3, 4, 6)):
        return True
    steps = {(int(b) - int(a)) % 10 for a, b in zip(digits, digits[1:])}
    if steps in ({1}, {9}):
        return True
    return any(all(len(set(digits[i:i + k])) == 1 for i in range(0, len(digits), k))
               for k in (3, 4))


def _account_number(text: str) -> bool:
    """A 12-digit number in *text* that may be a real account id (``ACCOUNT_NUMBER`` or
    ``GROUPED_ACCOUNT_NUMBER``, minus the made-up shapes, a UUID's last group and a short
    commit id). The packager applies ``ACCOUNT_NUMBER`` alone."""
    for m in ACCOUNT_NUMBER.finditer(text):
        before = text[:m.start()]
        if placeholder_number(m.group(0)) or _UUID_HEAD.search(before) \
                or _COMMIT_BEFORE.search(before):
            continue
        return True
    return any(not placeholder_number(m.group(1) + m.group(3) + m.group(4))
               for m in GROUPED_ACCOUNT_NUMBER.finditer(text))


def _internal_suffix_host(text: str) -> bool:
    return any(not m.group(0).lower().endswith(_CLOUD_PRIVATE_DNS)
               for m in INTERNAL_SUFFIX_HOST.finditer(text))

#: the rule id of a harness-identity finding
HARNESS_RULE = "harness-identity"
#: the commit trailer the product signs with (``prompt_builder.SWARM_ATTRIBUTION["commit"]``)
HARNESS_CO_AUTHOR = "Co-Authored-By: Swarm <swarm@swarmai.dev>"
#: the PR description footer (``prompt_builder.SWARM_ATTRIBUTION["pr"]``)
HARNESS_PR_FOOTER = "\U0001f41d Generated with SwarmAI"
#: the product's commit e-mail (``repo_pipeline_config.SWARM_IDENTITY``)
HARNESS_EMAIL = "swarm@swarmai.dev"
#: the trailer keys of a Hive landing and a pipeline landing (``hive_return.dispatch_trailer``,
#: ``run_protocol.landing.run_trailer``)
HARNESS_DISPATCH_KEY = "Hive-Dispatch:"
HARNESS_RUN_KEY = "Agent-Run:"
#: the product name
HARNESS_PRODUCT = "SwarmAI"
#: the data directory's marker (``config.default_app_data_dir``) and the workspace's name
#: (``config.get_swarmws``)
HARNESS_DATA_DIR = ".swarm-ai/"
HARNESS_WORKSPACE = "SwarmWS"
#: every literal, matched case-insensitively anywhere in a line
HARNESS_IDENTITY: "tuple[str, ...]" = (
    HARNESS_CO_AUTHOR, HARNESS_PR_FOOTER, HARNESS_EMAIL, HARNESS_DISPATCH_KEY,
    HARNESS_RUN_KEY, HARNESS_PRODUCT, HARNESS_DATA_DIR, HARNESS_WORKSPACE)
_HARNESS_FOLDED = tuple(x.casefold() for x in HARNESS_IDENTITY)


def harness_identity(text: str, names: "tuple[str, ...] | list[str]" = ()) -> bool:
    """True when *text* (one line) carries a ``HARNESS_IDENTITY`` literal (any case,
    anywhere) or one of *names* (a Brain's name: as written, standing alone, never inside
    a longer word or number: ``Lib`` is not in ``Library``)."""
    folded = str(text).casefold()
    if any(x in folded for x in _HARNESS_FOLDED):
        return True
    for name in names:
        name = str(name or "")
        if name and re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", text):
            return True
    return False


#: git's own test for a binary file: a NUL byte in its first 8000 bytes
BINARY_PROBE = 8000


def line_rules(text: str) -> "list[str]":
    """The ids of the built-in rules *text* (one line) breaks, each at most once."""
    hit = []
    for m in HOME_DIR.finditer(text):
        name = m.group(1).lower()
        if len(name) > 1 and name not in PLACEHOLDER_HOMES:
            hit.append("home-directory-path")
            break
    if _internal_suffix_host(text):
        hit.append("internal-hostname")
    if any(p.search(text) for p in INTERNAL_CODE_HOSTS):
        hit.append("internal-code-host")
    if _account_number(text):
        hit.append("account-number")
    return hit


# ── the word lists ───────────────────────────────────────────────────────────

TERMS_ENV = "SWARM_INTERNAL_TERMS_FILE"
TERMS_NAME = "internal-terms.txt"
#: the internal toolkit's, in its directory (``core.internal_toolkit``)
TOOLKIT_TERMS = "terms.txt"


class TermsError(Exception):
    """A word list that is required and missing, unreadable or invalid (the message names the
    file and the line, never a term)."""


def terms_path(data_dir: Path) -> Path:
    """Where the person's word list is read from (*data_dir*: SwarmAI's data directory)."""
    explicit = os.environ.get(TERMS_ENV)
    return Path(explicit).expanduser() if explicit else data_dir / TERMS_NAME


def load_terms(path: Path, required: bool, label: str = "terms-file"
               ) -> "list[tuple[str, re.Pattern[str]]]":
    """(``<label>-line-<n>``, pattern) of each term; [] for a missing file that is not
    *required*. Raises ``TermsError``."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if required:
            raise TermsError(f"the internal-terms file {path} does not exist: create it (one "
                             "term per line; an empty file checks the generic patterns only)") from None
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise TermsError(f"the internal-terms file {path} is not readable ({type(e).__name__})") from None
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("re:"):
            try:
                out.append((f"{label}-line-{i}", re.compile(line[3:].strip(), re.IGNORECASE)))
            except re.error:
                raise TermsError(f"line {i} of the internal-terms file {path} is not a valid "
                                 "regular expression") from None
        else:
            out.append((f"{label}-line-{i}",
                        re.compile(r"(?<!\w)" + re.escape(line) + r"(?!\w)", re.IGNORECASE)))
    return out


def term_rules(text: str, terms, skills: "list[str] | tuple[str, ...]" = ()) -> "list[str]":
    """The rules *text* (one line) breaks: ``line_rules``, a private skill name (*skills*: the
    prefixes) and each of *terms* (``load_terms``)."""
    hit = line_rules(text)
    if any(re.search(r"(?<![\w-])" + re.escape(p) + r"[A-Za-z0-9_-]", text) for p in skills):
        hit.append("private-skill-name")
    return hit + [f"internal-term({where})" for where, rx in terms if rx.search(text)]


def text_lines(path: "Path | str") -> "list[str] | None":
    """The lines of the file at *path* as git counts them (split at ``\n`` only, so a form
    feed or a Unicode line separator inside a line keeps the line numbers and the text a
    fingerprint is made from the same as the range scan's), or None when it is binary (a
    NUL byte where git looks for one). Undecodable bytes are replaced, never a reason to
    skip the file; a file that cannot be read raises ``OSError``."""
    data = Path(path).read_bytes()
    if b"\0" in data[:BINARY_PROBE]:
        return None
    lines = data.decode("utf-8", "replace").split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


#: the repository's list of findings the person let through (``ship_range_scan.py``)
ALLOWLIST = ".swarmai/range-scan-allowlist.txt"


def fingerprint(rule: str, path: str, line: str) -> str:
    """The fingerprint ``ship_range_scan.py terms`` gives a finding of *rule* on *line* of
    *path* (repository-relative): the one an allowlist entry names."""
    value = line.strip()
    return hashlib.sha256("\0".join(("terms", rule, path, value)).encode("utf-8")).hexdigest()[:16]


def allowlist(root: "Path | str") -> "set[str]":
    """The fingerprints in *root*'s ``ALLOWLIST`` ({} when it has none); a line that is not
    a fingerprint raises ``ValueError``."""
    path = Path(root) / ALLOWLIST
    if not path.exists():
        return set()
    out = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        word = raw.split("#", 1)[0].strip()
        if word:
            if not re.fullmatch(r"[0-9a-f]{16}", word):
                raise ValueError(f"{ALLOWLIST} holds a line that is not a 16-hex fingerprint")
            out.add(word)
    return out
