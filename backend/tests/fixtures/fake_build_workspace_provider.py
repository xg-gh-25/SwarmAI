"""A fake build workspace provider for tests (design
docs/design/2026-12-14-build-workspace-provider.md §6): the three commands of the
contract, ``prepare`` / ``list`` / ``remove --owner <owner>``.

State lives under ``$FAKE_WS_ROOT``: one workspace per owner, ``<root>/<owner>/src/<repo
name>`` a symlink to the worktree it was given. Every call appends one JSON line to
``<root>/.log`` (its argv and stdin) so a test can see what was called with what. A test
steers it with ``<root>/.mode`` (read at each call, so it can change between calls):

- ``ok`` (default): link each repo, print the build dirs.
- ``fail``: exit 3 with a message on stderr.        - ``nonjson``: print text.
- ``notlink``: a real directory as build dir.        - ``elsewhere``: a link to another folder.
- ``subdir``: a link inside the worktree to it.      - ``self``: the worktree itself.
- ``same``: every repo gets the first repo's link.   - ``longreason``: a reason with a
  newline and 500 characters.
- ``slow``: write ``<root>/.started``, then wait (at most 60 s) until ``<root>/.release``
  exists, then act as ``ok``.
- ``lockprobe``: before acting as ``ok``, try the run's operation lock
  (``$FAKE_WS_AUDIT/runs/<run id>/operation.lock``) without waiting and log whether it was
  free.

``<root>/.remove-fail`` present: ``remove`` exits 4 with a message. ``<root>/.extra-owners``
(a JSON list) is added to what ``list`` prints. ``remove`` refuses
(exit 5) when ``src/`` holds anything that is not a link, as the contract says.
"""
import json
import os
import shutil
import sys
import time

ROOT = os.environ["FAKE_WS_ROOT"]


def _mode() -> str:
    try:
        with open(os.path.join(ROOT, ".mode"), encoding="utf-8") as f:
            return f.read().strip() or "ok"
    except OSError:
        return "ok"


def _log(entry: dict) -> None:
    os.makedirs(ROOT, exist_ok=True)
    with open(os.path.join(ROOT, ".log"), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _lock_free(owner: str) -> bool:
    import fcntl
    path = os.path.join(os.environ["FAKE_WS_AUDIT"], "runs", owner[2:], "operation.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        fcntl.flock(handle, fcntl.LOCK_UN)
        return True


def prepare(stdin: str) -> int:
    req = json.loads(stdin)
    mode = _mode()
    entry = {"argv": sys.argv[1:], "stdin": req, "mode": mode}
    if mode == "lockprobe":
        entry["lock_free"] = _lock_free(req["owner"])
    if mode == "slow":
        open(os.path.join(ROOT, ".started"), "w").close()
        deadline = time.monotonic() + 60
        while not os.path.exists(os.path.join(ROOT, ".release")) and time.monotonic() < deadline:
            time.sleep(0.05)
    _log(entry)
    if mode == "fail":
        print("the provider broke", file=sys.stderr)
        return 3
    if mode == "nonjson":
        print("this is not JSON")
        return 0
    src = os.path.join(ROOT, req["owner"], "src")
    os.makedirs(src, exist_ok=True)
    out = []
    for i, repo in enumerate(req["repos"]):
        link = os.path.join(src, repo["name"])
        wt = repo["worktree"]
        if mode == "notlink":
            os.makedirs(link, exist_ok=True)
        elif mode == "elsewhere":
            other = os.path.join(ROOT, "elsewhere")
            os.makedirs(other, exist_ok=True)
            if not os.path.lexists(link):
                os.symlink(other, link)
        elif mode == "subdir":
            link = os.path.join(wt, "build-link")
            if not os.path.lexists(link):
                os.symlink(wt, link)
        elif mode == "self":
            link = wt
        elif mode == "same" and i > 0:
            link = os.path.join(src, req["repos"][0]["name"])
        elif mode == "longreason":
            out.append({"name": repo["name"], "reason": "line one\nline two " + "x" * 500})
            continue
        elif not os.path.lexists(link):
            os.symlink(wt, link)
        out.append({"name": repo["name"], "build_dir": link})
    print(json.dumps({"repos": out, "roots": [os.path.join(ROOT, req["owner"])]}))
    return 0


def list_owners() -> int:
    _log({"argv": sys.argv[1:]})
    owners = sorted(d for d in os.listdir(ROOT) if not d.startswith(".")
                    and d != "elsewhere" and os.path.isdir(os.path.join(ROOT, d))) \
        if os.path.isdir(ROOT) else []
    extra = os.path.join(ROOT, ".extra-owners")      # owners a test adds to the answer
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            owners += json.load(f)
    print(json.dumps({"owners": owners}))
    return 0


def remove(owner: str) -> int:
    _log({"argv": sys.argv[1:]})
    if os.path.exists(os.path.join(ROOT, ".remove-fail")):
        print(f"cannot remove {owner}: the disk is read-only", file=sys.stderr)
        return 4
    ws = os.path.join(ROOT, owner)
    src = os.path.join(ws, "src")
    if os.path.isdir(src) and any(not os.path.islink(os.path.join(src, n)) for n in os.listdir(src)):
        print(f"{src} holds something that is not a link", file=sys.stderr)
        return 5
    shutil.rmtree(ws, ignore_errors=True)
    return 0


def main() -> int:
    cmd = sys.argv[1]
    if cmd == "prepare":
        return prepare(sys.stdin.read())
    if cmd == "list":
        return list_owners()
    if cmd == "remove" and sys.argv[2:3] == ["--owner"]:
        return remove(sys.argv[3])
    print(f"bad use: {sys.argv[1:]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
