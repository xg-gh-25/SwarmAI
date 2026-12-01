"""Measure the per-call cost of the Pollinate write-record hooks (core/work_write_record).

Runs the real hooks (pre, the call's effect, post; the hop to the ``work_writes`` pool
included) in a temporary workspace with N registered works, each a deck.html of 120 KB, a
shared.css and 6 assets of 200 KB (files last changed more than RACY_NS before, as between two saves on
a real disk), and prints
p50 / p95 in milliseconds per scenario:

  outside        a Bash call outside every work, nothing registered
  registry-N     the same call with N registered works (the source of each is hashed)
  in-work        a Bash call run in a work that changed nothing (N registered)
  write          ``D=…; sed -i … $D/src/deck.html`` that the record keeps (N registered)
  edit           an Edit of deck.html (N registered: Write/Edit compare only their file)

    python scripts/bench_work_write_record.py [--works 20] [--calls 200] [--extra-files 0]

--works 64 --extra-files 40 is past MAX_REGISTERED_FILES (64 x 48 files): the calls hash at
most that many registered files and stay within the hash cache.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _make_work(d: Path, old: float, extra: int = 0) -> None:
    (d / "src" / "assets").mkdir(parents=True)
    for i in range(extra):
        (d / "src" / "assets" / f"icon{i}.svg").write_text(f"<svg>{i}</svg>")
    (d / "work.json").write_text(json.dumps({"schema": 1, "kind": "deck", "src": "src/deck.html"}))
    (d / "src" / "deck.html").write_text("<section>x</section>\n" * 6000)          # ~120 KB
    (d / "src" / "shared.css").write_text("body{}\n" * 2000)
    for i in range(6):
        (d / "src" / "assets" / f"a{i}.png").write_bytes(os.urandom(200 * 1024))
    for f in d.rglob("*"):
        os.utime(f, (old, old))


def _pct(xs):
    xs = sorted(xs)
    return statistics.median(xs), xs[min(len(xs) - 1, int(len(xs) * 0.95))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--works", type=int, default=20)
    ap.add_argument("--calls", type=int, default=200)
    ap.add_argument("--extra-files", type=int, default=0, help="small files added to each work's assets")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="wwr-bench-"))
    os.environ["SWARM_WORKSPACE"] = str(tmp / "ws")
    from core import work_write_record as wwr
    old = time.time() - 3600
    works = []
    for i in range(a.works):
        d = tmp / f"w{i:02d}"
        _make_work(d, old, a.extra_files)
        works.append(d)
    plain = tmp / "plain"
    plain.mkdir()
    # a file's ctime is now even after utime: the stat cache trusts a file only once its last
    # change is RACY_NS old, as every file of a real work is between two saves
    time.sleep(wwr.RACY_NS / 1e9 + 0.2)
    pre, post = wwr.create_work_write_hooks({"sdk_session_id": "bench"})
    n = [0]

    def timed(tool, tool_input, cwd, do):
        n[0] += 1
        uid = f"t{n[0]}"
        data = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}

        async def go():
            t0 = time.perf_counter()
            await pre(data, uid, None)
            t1 = time.perf_counter()
            do()
            t2 = time.perf_counter()
            await post(data, uid, None)
            t3 = time.perf_counter()
            return (t1 - t0 + t3 - t2) * 1000
        return asyncio.run(go())

    def run(label, tool, tool_input, cwd, do=lambda: None):
        timed(tool, tool_input, cwd, do)                    # warm the caches once
        xs = [timed(tool, tool_input, cwd, do) for _ in range(a.calls)]
        p50, p95 = _pct(xs)
        print(f"{label:14s} p50 {p50:6.2f} ms   p95 {p95:6.2f} ms")

    run("outside", "Bash", {"command": "echo hi > notes.txt"}, plain)
    reg = tmp / "ws" / ".pollinate" / "works.json"
    reg.parent.mkdir(parents=True)
    reg.write_text(json.dumps({"schema": 1, "works": [{"path": str(w), "kind": "deck", "updated": f"2026-12-01T00:{i:02d}"}
                                                      for i, w in enumerate(works)]}))
    run(f"registry-{a.works}", "Bash", {"command": "echo hi > notes.txt"}, plain)
    run("in-work", "Bash", {"command": "true"}, works[0])
    deck = works[1] / "src" / "deck.html"
    flip = [0]

    def sed():
        flip[0] ^= 1
        a_, b_ = ("x", "y") if flip[0] else ("y", "x")
        # BSD sed (macOS) takes the backup suffix as its own argument; GNU sed takes none
        inplace = ["-i", ""] if sys.platform == "darwin" else ["-i"]
        subprocess.run(["sed", *inplace, f"1s/<section>{a_}/<section>{b_}/", str(deck)], check=True)
    run("write", "Bash", {"command": f"D={works[1]}; sed -i 's/x/y/' $D/src/deck.html"}, plain, sed)
    f = works[2] / "src" / "deck.html"
    run("edit", "Edit", {"file_path": str(f)}, works[2], lambda: f.write_text(f.read_text() + " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
