"""file_change_classifier — Bash WRITE/DELETE-target parser for the Canvas surfacing layer.

Originally the unified Canvas file-change decision layer (run_e626e121). As of
run_4de279ca the git-based `needs_human_review` became the sole surfacing authority
and the relevance/bookkeeping copy was retired; run_a18d69f5 then retired the Bash
WRITE-target parser too (the turn-end git sweep discovered writes author-agnostically
from `git status`). run_cce6f4b9 REVERSED that: the per-turn git sweep was the root
cause of the Canvas tab-isolation/trigger/cost regression, so live surfacing went back
to an EVENT-DRIVEN per-tool emit — which needs to know which paths a Bash command
WROTE. So this module owns BOTH parsers again:
  - parse_bash_write_targets: `>`/`>>`, `tee`, `cp/mv DEST`, `sed -i` → the write emit.
  - parse_bash_heredoc_write_candidates: path literals in an interpreter heredoc
    (`python3 - <<'PY' … open(p,'w')`) — CANDIDATES the caller must confirm.
  - parse_bash_inline_script_write_candidates: the same for an inline `-c`/`-e` script.
  - parse_bash_link_targets: the paths an `ln` creates or replaces (governance gate only).
  - parse_bash_delete_targets: `rm`, `mv SRC` → the operation=deleted rail-drop emit.
Both conservative (under-match HARD): a MISSED write/delete just skips one surface;
a FALSE one pops/removes a phantom row — strictly worse.

Pure — no I/O, no imports beyond stdlib — unit-tested, callable on the hot path.
"""
from __future__ import annotations

import re
import shlex

__all__ = [
    "parse_bash_write_targets",
    "parse_bash_heredoc_write_candidates",
    "parse_bash_inline_script_write_candidates",
    "parse_bash_link_targets",
    "parse_bash_delete_targets",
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
# moved). The governance gate denies a candidate that is a protected context file
# without staging it, so a script that only reads one is refused too: read it with
# Read or cat instead.
_INTERP_HEREDOC_RE = re.compile(
    r"(?:^|[\s;&|(/])(?:python[\d.]*|node|ruby|perl)\b[^\n|;&]*?(?<!<)<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1"
)
_BODY_WRITE_OP_RE = re.compile(
    r"\.write_text\(|\.write_bytes\(|\bopen\([^)\n]*['\"][wax]b?\+?['\"]"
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
    while i < len(lines):
        m = _INTERP_HEREDOC_RE.search(lines[i])
        if not m:
            i += 1
            continue
        delim = m.group(2)
        dash = "<<-" in lines[i][m.start():m.end()]
        cds = _CD_RE.findall("\n".join(lines[: i + 1]))
        base = cds[-1] if cds and (cds[-1].startswith("/") or cds[-1].startswith("~")) else ""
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


# An inline script (`python3 -c "…"`, `node -e "…"`, `perl -e`, `ruby -e`, SwarmAI's
# `py -c`) hides its write target in a string argument exactly like a heredoc body.
_INLINE_INTERP_RE = re.compile(r"^(?:.*/)?(?:python[\d.]*|py|node|ruby|perl)$")


def parse_bash_inline_script_write_candidates(command: str) -> list[str]:
    """Path literals of an inline interpreter script (``-c`` / ``-e`` argument) that
    contains a write call: CANDIDATES like the heredoc ones (a literal the script only
    reads counts too). Relative literals are returned as written. Pure; never raises
    (an unparsable command gives [])."""
    if not command or not any(flag in command for flag in ("-c", "-e")):
        return []
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return []
    out: list[str] = []
    for i, tok in enumerate(tokens):
        if not _INLINE_INTERP_RE.match(tok):
            continue
        for j in range(i + 1, len(tokens) - 1):
            flag = tokens[j]
            if flag in _SEGMENT_SEPS:
                break
            if not (flag.startswith("-") and not flag.startswith("--")
                    and flag[-1:] in ("c", "e")):
                continue
            body = tokens[j + 1]
            if not _BODY_WRITE_OP_RE.search(body):
                break
            for lit in _PATH_LITERAL_RE.findall(body):
                if lit not in out:
                    out.append(lit)
                if len(out) >= _MAX_HEREDOC_CANDIDATES:
                    return out
            break
    return out


def parse_bash_link_targets(command: str) -> list[str]:
    """Paths an ``ln`` command creates or replaces (``ln [-sf] SRC LINK``, ``ln SRC...
    DIR``, ``ln -t DIR SRC...``): the last argument, and ``DIR/<basename of SRC>`` for
    each source in case it is a directory (no I/O here, so both are CANDIDATES). Not
    used for Canvas surfacing; the governance gate reads them because ``ln -sf`` over a
    file replaces it. Pure; never raises."""
    if not command or "ln" not in command:
        return []
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = _drop_redirections(list(lex))
    except ValueError:
        return []
    out: list[str] = []
    seg: list[str] = []
    for tok in tokens + [";"]:
        if tok not in _SEGMENT_SEPS:
            seg.append(tok)
            continue
        if seg and seg[0] == "ln":
            args, target_dir, skip = [], "", False
            for i, a in enumerate(seg[1:], start=1):
                if skip:
                    skip = False
                    continue
                if a in ("-t", "--target-directory"):
                    target_dir = seg[i + 1] if i + 1 < len(seg) else ""
                    skip = True
                elif a.startswith("--target-directory="):
                    target_dir = a.split("=", 1)[1]
                elif not a.startswith("-"):
                    args.append(a)
            srcs, dest = (args, target_dir) if target_dir else (args[:-1], args[-1] if len(args) >= 2 else "")
            found = ([dest] if dest and not target_dir else []) + [
                dest.rstrip("/") + "/" + s.rstrip("/").rsplit("/", 1)[-1] for s in srcs if dest]
            for t in found:
                c = _clean_target(t)
                if c and c not in out:
                    out.append(c)
        seg = []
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
