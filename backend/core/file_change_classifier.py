"""file_change_classifier — Bash WRITE/DELETE-target parser for the Canvas surfacing layer.

Originally the unified Canvas file-change decision layer (run_e626e121). As of
run_4de279ca the git-based `needs_human_review` became the sole surfacing authority
and the relevance/bookkeeping copy was retired; run_a18d69f5 then retired the Bash
WRITE-target parser too (the turn-end git sweep discovered writes author-agnostically
from `git status`). run_cce6f4b9 REVERSED that: the per-turn git sweep was the root
cause of the Canvas tab-isolation/trigger/cost regression, so live surfacing went back
to an EVENT-DRIVEN per-tool emit — which needs to know which paths a Bash command
WROTE. So this module owns the parsers again:
  - parse_bash_write_targets: `>`/`>>`, `tee`, `cp/mv DEST`, `sed -i` → the write emit.
  - parse_bash_heredoc_write_candidates: path literals in an interpreter heredoc
    (`python3 - <<'PY' … open(p,'w')`) — CANDIDATES the caller must confirm.
  - parse_bash_delete_targets: `rm`, `mv SRC` → the operation=deleted rail-drop emit.
  - parse_bash_named_paths: every path a command names or cds into, for the folder it works
    in (core/surface_injection gives a file a program wrote to the chat that works there);
    a command that only reads names nothing.
The write and delete parsers are conservative (under-match HARD): a MISSED write/delete
just skips one surface; a FALSE one pops/removes a phantom row — strictly worse.

Pure — no I/O — unit-tested, callable on the hot path.
"""
from __future__ import annotations

import os.path
import re
import shlex

from core.shell_segments import command_tokens, git_subcommand_index, split_segments

__all__ = [
    "parse_bash_write_targets",
    "parse_bash_heredoc_write_candidates",
    "parse_bash_delete_targets",
    "parse_bash_named_paths",
    "bash_only_reads",
]

# run_4de279ca (Gate-2 F7): classify_relevance / _is_bookkeeping / _BOOKKEEPING_DIRS
# / _is_surfaceable_knowledge REMOVED. They were the SECOND copy of the machine-vs-
# human boundary (a hardcoded 3-dir denylist), and the whole-chain root fix collapses
# ALL surfacing decisions onto the ONE git-based authority `needs_human_review`
# (git check-ignore + tree-relative dot-scan + the surfaceable-knowledge allowlist,
# which now lives ONLY in needs_human_review). Both writes (turn-end sweep) and
# deletes (_build_file_delete_events) call that single authority. This module now
# owns ONLY the Bash write/delete-target PARSER (still needed to know which paths a
# Bash command deleted, for the operation=deleted emit). Pure, stdlib-only, hot-path.


# ── Bash target parsing (conservative, under-match) — WRITE + DELETE targets ──
# `>`/`>>` redirection (write, regex); `tee [-a] f` + `cp/mv SRC... DEST` (write dest,
# also del src) + `rm` (delete) handled via token walk. (run_cce6f4b9: _REDIRECT_RE +
# parse_bash_write_targets RESTORED — the event-driven per-tool emit needs the WRITE
# targets, the symmetric twin of the delete parser.)
_REDIRECT_RE = re.compile(r"(?<![\d&])>>?\s*([^\s;|&<>]+)")
_DISCARD_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr"}


# Shell metacharacters that CANNOT appear in an UNQUOTED redirect/copy target —
# bash would word-split or syntax-error on them. Their presence means the token is
# NOT a real filename (e.g. `L4(top-right)` from a mis-parsed prose `>`), so it is
# rejected at the source (Layer 3, run_6ebe2d09). Legal filename chars — letters
# (incl. CJK/unicode), digits, `.`, `-`, `_`, `/`, `~`, `@`, `+`, `:`, `,`, `=`,
# `%`, `!` — are all allowed; only true shell metacharacters are banned. (`!` is
# NOT here: it is a literal in non-interactive shells — the runtime here — and a
# legal filename char; Gate-2 F5 flagged it as an over-rejection.)
_ILLEGAL_TARGET_CHARS = frozenset(" \t()[]{}*?|&;<>`#$'\"\\")


def _clean_target(tok: str) -> str | None:
    """A redirect/copy target is a real file iff it is not a discard sink AND does
    not contain shell metacharacters that can't appear in an unquoted filename."""
    if not tok or tok in _DISCARD_TARGETS:
        return None
    if tok.startswith("&"):          # fd dup, e.g. &1 in 2>&1
        return None
    # Layer 3: a bare word carrying a shell metacharacter is not a real unquoted
    # filename — drop it (kills `L4(top-right)`, globs, subshells, etc.).
    if any(ch in _ILLEGAL_TARGET_CHARS for ch in tok):
        return None
    return tok


_SEGMENT_SEPS = frozenset({"&&", "||", "|", ";", "&", ";;", "|&", "(", ")"})
_REDIR_OPS = frozenset({">", ">>", "<", "<<", "<<<", ">&", "<&", "&>", "&>>", ">|"})


def _drop_redirections(tokens: "list[str]") -> "list[str]":
    """Remove redirections (`2>&1`, `> f`, `< f`) from a punctuation-split token list:
    the operator, its operand and a numeric fd right before it. Their targets are found
    by the redirect regex; left in, the sed/cp walks below read them as file arguments."""
    out: list[str] = []
    skip = False
    for i, t in enumerate(tokens):
        if skip:
            skip = False
            continue
        if t in _REDIR_OPS:
            if out and out[-1].isdigit():
                out.pop()
            skip = True
            continue
        out.append(t)
    return out


def parse_bash_write_targets(command: str) -> list[str]:
    """Return the files a Bash command writes — conservatively (run_cce6f4b9 restore).

    Catches: `>`/`>>` redirection (incl. no-space `x>y`), `tee [-a] f`, `cp/mv dest`.
    Returns [] (not a guess) for anything it cannot parse confidently — a missed
    deliverable is preferable to a false Canvas pop (directive). /dev/null and fd
    dups (`2>&1`) never count as writes.
    """
    if not command or not command.strip():
        return []

    targets: list[str] = []

    # 1) Redirection operators (regex on the raw string — robust to spacing).
    #    Blank heredoc BODIES first (so a `>` inside <<EOF..EOF is not a redirect —
    #    Layer 2, run_6ebe2d09), then blank single/double-quoted spans (so
    #    `echo 'a > b'` does not register a redirect either).
    unquoted = _blank_quoted(_blank_heredocs(command))
    for m in _REDIRECT_RE.finditer(unquoted):
        t = _clean_target(m.group(1))
        if t:
            targets.append(t)

    # 2) tee / cp / mv via a best-effort token walk (shlex; bail on parse error).
    #    punctuation_chars splits `;` `&&` `|` off their neighbours: plain shlex.split
    #    glues them to the word (`f.py;`), so the segment walk in 3) never saw the
    #    separator and read the NEXT command's name (`sed`) as a file argument.
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = _drop_redirections(list(lex))
    except ValueError:
        tokens = []  # unbalanced quotes etc → rely on the redirect regex only
    for i, tok in enumerate(tokens):
        if tok == "tee":
            # tee [-a] FILE... → every following non-flag token is a write target
            for nxt in tokens[i + 1:]:
                if nxt.startswith("-"):
                    continue
                t = _clean_target(nxt)
                if t and t not in targets:
                    targets.append(t)
                break  # first file target is enough for surfacing
        elif tok in ("cp", "mv"):
            # dest is the LAST non-flag argument OF THIS SEGMENT: without the cut at
            # the next separator, `cp a b; grep x f | sed -n 1,80p` named sed's
            # script `1,80p` as the destination (2026-10-21 worktree-gate false deny)
            rest: list[str] = []
            for a in tokens[i + 1:]:
                if a in _SEGMENT_SEPS:
                    break
                rest.append(a)
            args = [a for a in rest if not a.startswith("-")]
            if len(args) >= 2:
                t = _clean_target(args[-1])
                if t and t not in targets:
                    targets.append(t)

    # 3) `sed -i` rewrites its file arguments in place — exact targets, per segment
    #    so a later `&& cat x` is never mistaken for an edited file.
    seg: list[str] = []
    for tok in tokens + [";"]:
        if tok in _SEGMENT_SEPS:
            for t in _sed_in_place_targets(seg):
                if t not in targets:
                    targets.append(t)
            seg = []
        else:
            seg.append(tok)

    return targets


# ── Interpreter heredoc writes (`python3 - <<'PY' … open(p,'w') … PY`) ──────────
# A script fed to an interpreter on stdin can write any file, and the target only
# appears as a string literal inside the body, so the redirect/token parsers above
# see nothing. These are CANDIDATES, not proof: a script that reads a.py and writes
# b.py names both. Callers must confirm (the live emit checks the file's mtime
# moved).
_INTERP_HEREDOC_RE = re.compile(
    r"(?:^|[\s;&|(/])(?:python[\d.]{0,8}|node|ruby|perl)\b[^\n|;&]{0,1000}?(?<!<)<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1"
)
_BODY_WRITE_OP_RE = re.compile(
    r"\.write_text\(|\.write_bytes\(|\bopen\([^)\n]{0,500}['\"][wax]b?\+?['\"]"
    r"|\bos\.replace\(|\bshutil\.(?:copy\w*|move)\(|writeFileSync\(|\bFile\.write\("
)
_PATH_LITERAL_RE = re.compile(r"['\"]((?:~|\.{1,2})?/?[\w@+~.-]+(?:/[\w@+~.-]+)*\.[A-Za-z0-9]{1,8})['\"]")
_CD_RE = re.compile(r"(?:^|[;&|]\s*)cd\s+([^\s;&|]+)")
_MAX_HEREDOC_CANDIDATES = 20


def parse_bash_heredoc_write_candidates(command: str) -> list[str]:
    """Paths a heredoc-fed interpreter script MAY write (see block comment above).

    Only bodies of heredocs whose opener line runs an interpreter (python/node/
    ruby/perl) AND that contain a write call are scanned; every path-like string
    literal in such a body is a candidate. A relative literal is joined to the
    last absolute/``~`` ``cd`` before the heredoc, so ``cd repo && python3 - <<``
    yields repo-anchored paths. Pure, never raises; capped at 20 candidates.
    """
    if not command or "<<" not in command:
        return []
    out: list[str] = []
    lines = command.split("\n")
    i = 0
    base, cds_to = "", 0      # the last ``cd`` before line ``cds_to``
    while i < len(lines):
        m = _INTERP_HEREDOC_RE.search(lines[i])
        if not m:
            i += 1
            continue
        delim = m.group(2)
        dash = "<<-" in lines[i][m.start():m.end()]
        for ln in lines[cds_to : i + 1]:
            for cd in _CD_RE.findall(ln):
                base = cd if cd.startswith(("/", "~")) else ""
        cds_to = i + 1
        body: list[str] = []
        i += 1
        while i < len(lines):
            ln = lines[i]
            if (ln.lstrip("\t").rstrip() == delim) if dash else (ln == delim):
                break
            body.append(ln)
            i += 1
        text = "\n".join(body)
        if not _BODY_WRITE_OP_RE.search(text):
            i += 1
            continue
        for lit in _PATH_LITERAL_RE.findall(text):
            p = lit
            if base and not (p.startswith("/") or p.startswith("~")):
                p = base.rstrip("/") + "/" + (p[2:] if p.startswith("./") else p)
            if p not in out:
                out.append(p)
            if len(out) >= _MAX_HEREDOC_CANDIDATES:
                return out
        i += 1
    return out


#: programs that write no file themselves. A chat that only looks into a folder has made
#: nothing there, so its command is no claim to what appears in it meanwhile. A program left
#: out of this list only claims as before; one added wrongly would lose a chat its files.
_READERS = frozenset({
    "ls", "stat", "cat", "head", "tail", "wc", "file", "du", "less", "grep", "egrep", "fgrep",
    "rg", "jq", "cut", "tr", "diff", "cmp", "md5", "md5sum", "shasum", "sha1sum", "sha256sum",
    "basename", "dirname", "realpath", "readlink", "pwd", "echo", "printf", "test", "[", "[[",
    "true", "sleep", "ffprobe", "open", "xdg-open", "for", "done", "fi",
})
_GIT_READERS = frozenset({"status", "diff", "log", "show", "blame", "grep", "ls-files", "rev-parse"})
#: shell words in front of a program
_KEYWORDS = frozenset({"do", "then", "else", "if", "elif", "while", "until", "!", "{"})
#: a ``sed`` script that only prints lines
_SED_PRINTS = re.compile(r"[\d,$;~+pq=! ]+")
#: a program run inside a word, whose name is not looked at here
_RUNS_INSIDE = ("$(", "`", "<(", ">(")
#: a redirection into a file: any ``>`` but a copied descriptor and /dev/null
_INTO_FILE_RE = re.compile(r">(?!\(|[>|]?\s*/dev/(?:null|stdout|stderr)(?:\s|$)|&\s*[\d-])")
_COMMENT_RE = re.compile(r"(?m)(?:^|(?<=\s))#.*$")
_HOME_WORD_RE = re.compile(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)")
_ASSIGN_RE = re.compile(r"([A-Za-z_]\w*)=(.*)", re.S)
_VAR_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
_GLOB_RE = re.compile(r"[*?\[]")
_SHELLS = frozenset({"bash", "sh", "zsh"})
_MAX_NAMED_PATHS = 200


def _only_reads(tokens: "list[str]") -> bool:
    """The program *tokens* run only reads: a reader, a ``find`` that runs nothing, a ``sed``
    that prints, a git query; with no program run inside its words and no output into a file.
    An assignment alone writes nothing. Unsure is False."""
    if any(mark in t for t in tokens for mark in _RUNS_INSIDE):
        return False
    if _INTO_FILE_RE.search(" ".join(tokens).replace(">>", ">")):
        return False
    tokens = command_tokens(tokens)
    if not tokens:
        return True
    name = os.path.basename(tokens[0])
    if name == "find":
        return not any(t.startswith(("-exec", "-ok", "-delete", "-fprint", "-fls")) for t in tokens)
    if name == "sed":
        script = [t for t in tokens[1:] if not t.startswith("-")][:1]
        return (not any(t.startswith(("-i", "--in-place", "-e", "-f", "--")) for t in tokens)
                and bool(script) and _SED_PRINTS.fullmatch(script[0]) is not None)
    if any(t.startswith("--output") for t in tokens):
        return False
    if name == "git":
        k = git_subcommand_index(tokens)
        return k < len(tokens) and tokens[k] in _GIT_READERS
    return name in _READERS


def _program_segments(command: str) -> "list[list[str]] | None":
    """*command*'s segments without heredoc text and grouping brackets; None: unreadable."""
    text = _blank_heredocs(command)
    segments = split_segments(text)
    if segments is None:      # an apostrophe in a comment: read it without the comments
        segments = split_segments(_COMMENT_RE.sub("", text))
    if segments is None:
        return None
    out = []
    for tokens in segments:
        # brackets that group (``(cd x && y)``), not the end of a ``$(…)``
        words = [t for t in (tok.lstrip("(") if any(m in tok for m in _RUNS_INSIDE)
                             else tok.lstrip("(").rstrip(")") for tok in tokens) if t]
        first = next((k for k, w in enumerate(words) if w not in _KEYWORDS), len(words))
        out.append(words[first:])
    return out


def bash_only_reads(command: str) -> bool:
    """Every program *command* runs only reads. False for what cannot be read."""
    segments = _program_segments(command)
    return segments is not None and all(
        t[:1] in (["cd"], ["pushd"], ["popd"]) or _only_reads(t) for t in segments)


def parse_bash_named_paths(command: str, base: str, home: str, _nested: bool = False) -> list[str]:
    """The paths *command* names where it may write, absolute: for each program it runs, the
    folder it works in and each of its words, read from there (*base*, where the command
    starts, until the first ``cd``; ``~`` / ``$HOME`` is *home*). A word is not known to be a path: the caller
    asks the disk. ``NAME=path`` and ``--opt=path`` give the path, a glob the folder before it,
    ``bash -c '…'`` its own words, an interpreter's heredoc the paths its writes name
    (``parse_bash_heredoc_write_candidates``); any other heredoc is text. A program that only
    reads (``_only_reads``) names nothing. A variable the command itself set to plain text
    (``D=~/film; cd $D``) is read as that text; after a ``cd`` to a folder that cannot be told
    (any other variable), a relative word says nothing. Pure, never raises; at most
    ``_MAX_NAMED_PATHS`` paths."""
    out: list[str] = []
    cur: "str | None" = base
    looped: list[str] = []      # what a ``for`` goes over: named once a program works on it
    known: dict[str, str] = {}  # the variables set so far whose value can be told

    def plain(word: str) -> str:
        word = _VAR_RE.sub(lambda m: known.get(m[1] or m[2], m[0]), word)
        return _HOME_WORD_RE.sub(lambda _m: home, word)

    def full(word: str) -> "str | None":
        word = plain(word)
        g = _GLOB_RE.search(word)
        if g:
            word = word[:g.start()].rpartition("/")[0]
        if not word or len(word) > 1024 or "$" in word or "`" in word or "\x00" in word:
            return None
        if not word.startswith("/"):
            if cur is None:
                return None
            word = os.path.join(cur, word)
        return os.path.normpath(word)

    def add(path: "str | None") -> None:
        if path and path.startswith("/") and path not in out and len(out) < _MAX_NAMED_PATHS:
            out.append(path)

    for tokens in _program_segments(command) or []:
        if tokens and tokens[0] in ("cd", "pushd"):
            where = [t for t in tokens[1:] if not t.startswith("-")]
            cur = full(where[0]) if where else None
            continue
        sets = [_ASSIGN_RE.fullmatch(t) for t in (tokens[1:] if tokens[:1] == ["export"] else tokens)]
        if sets and all(sets):
            for m in sets:
                value = plain(m[2])
                if value and len(value) <= 1024 and "$" not in value and "`" not in value:
                    known[m[1]] = value
                else:
                    known.pop(m[1], None)
        if _only_reads(tokens):
            if tokens[:1] == ["for"]:
                known.pop(tokens[1] if len(tokens) > 1 else "", None)
                looped += [p for p in map(full, tokens[3:]) if p]
            continue
        program = command_tokens(tokens)
        for path in looped:
            add(path)
        script = None
        if not _nested and program and os.path.basename(program[0]) in _SHELLS:
            flag = next((k for k, t in enumerate(program) if re.fullmatch(r"-[a-z]*c", t)), None)
            script = program[flag + 1] if flag is not None and flag + 1 < len(program) else None
        if script is not None:
            if not bash_only_reads(script):
                add(cur)
            for path in parse_bash_named_paths(script, cur or "", home, True):
                add(path)
            continue
        add(cur)
        for tok in tokens:
            if tok.startswith("-") or re.match(r"[A-Za-z_]\w*=", tok):
                tok = tok.partition("=")[2]
            add(full(tok))
    cur = base
    for lit in parse_bash_heredoc_write_candidates(command):
        add(full(lit))
    return out


def _sed_in_place_targets(tokens: list[str]) -> list[str]:
    """Files edited by ``sed -i`` in one command segment (the args after the script)."""
    if not tokens or tokens[0] != "sed":
        return []
    rest = tokens[1:]
    if not any(t == "--in-place" or t.startswith("--in-place=") or (t.startswith("-i") and not t.startswith("--")) for t in rest):
        return []
    files: list[str] = []
    script_seen = False
    skip_next = False
    for j, t in enumerate(rest):
        if skip_next:
            skip_next = False
            script_seen = True
            continue
        if t in ("-e", "--expression", "-f", "--file"):
            skip_next = True
            continue
        if t.startswith("-"):
            continue
        if t == "" and j > 0 and rest[j - 1] == "-i":
            continue  # macOS `sed -i '' ...` backup-suffix argument
        if not script_seen:
            script_seen = True  # first positional is the script when no -e
            continue
        c = _clean_target(t)
        if c:
            files.append(c)
    return files


def parse_bash_delete_targets(command: str) -> list[str]:
    """Return the files a Bash command DELETES — conservatively (G1, run_5a7be540).

    Safe-direction, under-match HARD: a MISSED delete only leaves a stale rail row
    (== current behavior, no regression); a FALSE delete REMOVES a file from the
    rail that still exists on disk — strictly worse. So we reject anything we
    cannot resolve to a concrete, existing-file delete:

      - `rm FILE...`      → each plain filename arg (the SRC set)
      - `mv A B`          → A (the SRC of a 2-arg rename; the DEST B is caught as a
                            WRITE by parse_bash_write_targets, so rail shows B added
                            + A removed = the correct rename UI)

    REJECTED (return nothing for that command token):
      - `git rm` / `npm rm` / any `rm` that is NOT the command token (subcommand)
      - `rm -r` / `rm -rf` (recursive DIR delete — can't enumerate the files)
      - globs (`rm *.tmp`) — the real files are unknown at parse time
      - `mv` with >2 non-flag args or a `-t` target-dir flag (multi-source/dir dest)
      - anything inside a quoted span / heredoc body (blanked first, like the write parser)
      - shell-illegal target tokens (subshells, metachars) via _clean_target

    Pure, no I/O. Never raises.
    """
    if not command or not command.strip():
        return []

    # Same defence as the write parser: blank heredoc bodies + quoted spans so a
    # `rm` inside them is never treated as a command.
    unquoted = _blank_quoted(_blank_heredocs(command))
    try:
        # punctuation_chars splits `;` `&&` `|` off their neighbours: plain
        # shlex.split glued them to the word (`a;`), so `rm a; ls b c` was ONE
        # segment and reported `ls`, `b`, `c` as deleted (2026-10-21).
        lex = shlex.shlex(unquoted, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = _drop_redirections(list(lex))
    except ValueError:
        return []  # unbalanced quotes → refuse to guess

    targets: list[str] = []
    # Split into command segments on shell separators, so we only treat a token as
    # `rm`/`mv` when it is the COMMAND (segment head), never a subcommand
    # (`git rm`) or a bare word (`cat rmfile`).
    segments: list[list[str]] = [[]]
    for tok in tokens:
        if tok in _SEGMENT_SEPS:
            segments.append([])
        else:
            segments[-1].append(tok)

    for seg in segments:
        if not seg:
            continue
        cmd0 = seg[0]
        rest = seg[1:]
        if cmd0 == "rm":
            # Reject recursive (dir) deletes — we can't enumerate the files.
            flags = [a for a in rest if a.startswith("-")]
            if any(("r" in f) or ("R" in f) for f in flags):
                continue
            for a in rest:
                if a.startswith("-"):
                    continue
                if "*" in a or "?" in a or "[" in a:  # glob → unknown files, reject
                    continue
                t = _clean_target(a)
                if t and t not in targets:
                    targets.append(t)
        elif cmd0 == "mv":
            # Only a simple 2-arg `mv A B` rename: A is the SRC (deleted). Reject a
            # `-t` flag (target-dir reordering) or a dir dest or >2 args (ambiguous).
            if any(a.startswith("-") for a in rest):
                continue
            args = [a for a in rest if not a.startswith("-")]
            if len(args) != 2:
                continue
            src, dest = args
            if dest.endswith("/"):  # dir dest → not a plain rename we track
                continue
            if any(g in src for g in ("*", "?", "[")):
                continue
            t = _clean_target(src)
            if t and t not in targets:
                targets.append(t)

    return targets


# A heredoc opener: `<<` optionally `-`, optional quote, a delimiter WORD, optional
# closing quote. The leading `(?<!<)` rejects `<<<WORD` (a herestring, NOT a heredoc
# body — Gate-2 F4: without it the regex matched the trailing `<<WORD` inside `<<<`).
_HEREDOC_OPEN_RE = re.compile(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _blank_heredocs(s: str) -> str:
    """Blank the CONTENTS of heredoc bodies (length-preserving), so a `>` inside a
    heredoc body is not mistaken for a shell redirect (Layer 2, run_6ebe2d09).

    Only the BODY is blanked — the opener line (which may carry a REAL trailing
    redirect, e.g. `cat <<EOF > real.html`) is left intact, and the closing
    delimiter line is preserved. Conservative safe-direction (design directive):
    if no closing delimiter is found, blank to end-of-string — over-blanking can
    only MISS a later redirect (a tolerated under-match), never produce a false pop.

    Handles `<<WORD`, `<<-WORD` (leading-tab close), and quoted `<<'WORD'`/`<<"WORD"`.
    The closing line is the delimiter alone (whitespace-trimmed; `<<-` also allows
    leading tabs). Multiple heredocs in one command are handled left-to-right.
    """
    if "<<" not in s:
        return s  # fast path — no heredoc possible
    lines = s.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)  # opener line kept intact (may carry a real redirect)
        m = _HEREDOC_OPEN_RE.search(line)
        # `<<<` is a herestring, not a heredoc — the regex won't match `<<<` because
        # after `<<` it needs an optional `-`/quote then a WORD, and `<` is neither.
        if m:
            delim = m.group(2)
            dash = line[m.start():m.start() + 3].startswith("<<-")
            i += 1
            # Blank body lines until the closing delimiter line (or end-of-string).
            while i < len(lines):
                body = lines[i]
                # Bash close rule: the delimiter must be ALONE on the line. For `<<-`
                # leading TABS are stripped first; for plain `<<` the line must equal
                # the delimiter EXACTLY (an indented `EOF` stays in the body — Gate-2
                # F3: `.strip()` here wrongly closed on an indented delimiter).
                closes = (body.lstrip("\t").rstrip() == delim) if dash else (body == delim)
                if closes:
                    out.append(body)  # closing delimiter line kept
                    break
                out.append(" " * len(body))  # blank the body (length-preserving)
                i += 1
        i += 1
    return "\n".join(out)


def _blank_quoted(s: str) -> str:
    """Replace the CONTENTS of single/double-quoted spans with spaces so quoted
    `>` is not mistaken for a redirect. Length-preserving; unbalanced quotes are
    left as-is (the shlex path already bails safely on those).

    Handles backslash-escaped quotes inside a double-quoted span (`"a\\"b"` — the
    escaped `"` does NOT close the span) so a real `>` after the true closing quote
    is still detected. Single-quoted spans do not process escapes (POSIX shell
    semantics: no escaping inside single quotes)."""
    out = []
    quote = None
    escaped = False
    for ch in s:
        if quote:
            if escaped:
                # inside "..."; previous char was a backslash → this char is literal
                out.append(" ")
                escaped = False
            elif quote == '"' and ch == "\\":
                out.append(" ")   # blank the backslash too (content, not delimiter)
                escaped = True
            elif ch == quote:
                quote = None
                out.append(ch)
            else:
                out.append(" ")
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        else:
            out.append(ch)
    return "".join(out)
