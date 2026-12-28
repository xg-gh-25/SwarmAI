"""``swarm_out exec`` from the command line to the command on a Hive and back (tests/_exec_pair:
the real CLI process, Host routes, Hive process, git and login; only the SSH tunnel is a relay).

Questions: (1) does the command see the checkout as it is, and is everything of it gone on the
Hive afterwards; (2) does its output come while it runs, whole, and its exit code as this
command's; (3) do the cap and ``--stop`` end everything it started; (4) does it go on through a
lost connection, a Host restart and an interrupted CLI, without a lost or repeated byte;
(5) do the arguments and fetched files arrive unchanged; (6) who may start one, where does it
go, what is recorded, and what is refused before anything is sent?
"""
from __future__ import annotations

import base64
import json
import os
import signal
import sys
import time

import httpx
import pytest

from core import caller_identity, exec_wire as wire, swarm_exec, swarm_out
from tests import _ssh_machine_store as store
from tests._exec_pair import BACKEND, URL, WORD, Cli, Hive, Host, Wire, git, make_checkout

PY = sys.executable


@pytest.fixture
def pair(tmp_path, monkeypatch):
    from core.carriers import ssh, ssh_tunnel
    repo, conf = make_checkout(tmp_path)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(conf))
    hives, hosts, wires = [], [], []

    class Pair:
        def hive(self, **env):
            hives.append(Hive(tmp_path, conf, **env))
            wires.append(Wire(hives[-1].port))
            self.the_hive, self.wire = hives[-1], wires[-1]
            self.db = store.make(tmp_path, monkeypatch)
            store.add(self.db, "s1", "desk", carrier="ssh", auth_password=WORD,
                      carrier_config=store.ssh_config(self.wire.port))
            hosts.append(Host())
            self.host = hosts[-1]
            self.env = {**os.environ, "SWARM_BACKEND_PORT": str(self.host.port), "PYTHONPATH": str(BACKEND),
                        caller_identity.ENV: caller_identity.agent_key("sess-1"), "SWARM_APP_SESSION_ID": "sess-1"}
            return self

        def run(self, *args, cwd=None, **env):
            return Cli(cwd or self.repo, *args, env={**self.env, **env})

        def rows(self):
            f = swarm_out._state_dir() / "execs.jsonl"
            return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

        def log(self, exec_id):
            return (swarm_out._state_dir() / "exec" / exec_id / "output.log").read_bytes()
    p = Pair()
    p.repo = repo

    async def up(*a, **k):
        return f"http://127.0.0.1:{p.wire.port}"
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})
    monkeypatch.setattr(ssh_tunnel, "ensure", up)
    monkeypatch.setattr(ssh_tunnel, "alive", lambda *a: True)
    monkeypatch.setattr(ssh, "look_soon", lambda *a, **k: None)
    from core import hive_idle
    woken = []

    async def wake(ref):                                                   # never a real machine
        woken.append(ref)
        raise hive_idle.WakeError("not in a test")
    monkeypatch.setattr(hive_idle, "wake", wake)
    yield p
    assert woken == []                                                     # one command starts no machine
    for h in hosts:
        h.stop()
    for w in wires:
        w.close()
    for h in hives:
        h.stop()
    for d in (swarm_exec._RUNNING, swarm_exec._NAMES, swarm_exec._ROWS):
        d.clear()


def _gone(pid: int, seconds: float = 6) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        except OSError:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
        time.sleep(0.05)
    return False


def test_dirty_checkout_runs_on_the_hive(pair):
    p = pair.hive()
    (p.repo / "tracked.txt").write_text("edited\n")
    (p.repo / "sub" / "new.txt").write_text("untracked\n")
    (p.repo / "ignored.txt").write_text("never\n")
    status = git(p.repo, "status", "--porcelain")
    code, out, err = p.run("--", "sh", "-c", "pwd; cat ../tracked.txt new.txt; ls ..; exit 7", cwd=p.repo / "sub").end()
    lines = out.decode().splitlines()
    assert code == 7, err
    assert lines[0].endswith("/sub") and str(p.the_hive.data) in lines[0]        # there, in the same directory
    assert lines[1:] == ["edited", "untracked", "sub", "tracked.txt"]
    assert "exit 7" in err[-1] and "desk" in err[-1] and "output.log" in err[-1] and " s " in err[-1]
    assert git(p.repo, "status", "--porcelain") == status
    assert p.the_hive.worktrees() == []                                          # nothing of it is left
    assert os.listdir(p.the_hive.data / "hive" / "exec") == []


def test_output_arrives_while_the_command_runs(pair):
    p = pair.hive()
    c = p.run("--", PY, "-uc", "import time; print('first'); time.sleep(4); print('last')")
    assert c.line() == "first\n" and c.p.poll() is None
    began = time.monotonic()
    assert c.line() == "last\n" and time.monotonic() - began > 2
    assert c.end()[0] == 0


def test_argv_reaches_the_program_unchanged(pair):
    p = pair.hive()
    args = ["$HOME", "a b", "; exit 3", "`id`", "*", "x\ny", "'\"", "--", "-n", "", "ü€", "\\", "&& false", "#"]
    code, out, err = p.run("--", PY, "-c", "import sys, json; print(json.dumps(sys.argv[1:]))", *args).end()
    assert code == 0, err
    assert json.loads(out) == args


def test_long_output_shows_both_ends_and_the_log_is_whole(pair):
    p = pair.hive()
    c = p.run("--", PY, "-c", "for i in range(40000): print('line', i)")
    code, out, err = c.end()
    whole = b"".join(b"line %d\n" % i for i in range(40000))
    assert code == 0 and p.log(c.id()) == whole
    assert out.startswith(b"line 0\nline 1\n") and out.endswith(b"line 39998\nline 39999\n")
    assert len(out) < 30_000 and all(x.startswith(b"line ") for x in out.splitlines())
    left = [x for x in err if "bytes left out" in x]
    assert len(left) == 1 and str(len(whole) - len(out)) in left[0] and "output.log" in left[0]


def test_the_cap_ends_the_whole_group(pair, monkeypatch):
    p = pair.hive()
    monkeypatch.setattr(wire, "check_seconds", lambda s: 2)               # what the Host sends; the Hive holds it
    c = p.run("--minutes", "1", "--", "sh", "-c", "sleep 300 & echo $!; wait")
    child = int(c.line())
    code, _out, err = c.end()
    assert code == 124 and "cap" in err[-1] and _gone(child)
    assert p.rows()[-1]["outcome"] == "timeout" and p.rows()[-1]["exit_code"] is None
    assert p.the_hive.worktrees() == []


def test_stop_ends_the_whole_group(pair):
    p = pair.hive()
    c = p.run("--", "sh", "-c", "trap '' TERM; sleep 300 & echo $!; wait; wait")
    child = int(c.line())
    s = p.run("--stop", c.id())
    assert s.end()[0] == 0
    code, _out, err = c.end()
    assert code == 123 and "stopped" in err[-1] and _gone(child)
    assert "had ended already" in p.run("--stop", c.id()).end()[2][0]


def test_a_lost_connection_neither_ends_the_command_nor_loses_a_byte(pair):
    p = pair.hive()
    c = p.run("--", PY, "-uc", "import time\nfor i in range(60): print(i); time.sleep(0.1)")
    assert c.line() == "0\n"
    for _ in range(3):
        time.sleep(0.5)
        p.wire.cut()
        time.sleep(0.7)
        p.wire.mend()
    code, out, err = c.end()
    assert code == 0, err
    assert (b"0\n" + out).decode().split() == [str(i) for i in range(60)]


def test_the_host_restarting_goes_on_following(pair):
    p = pair.hive()
    c = p.run("--", PY, "-uc", "import time\nfor i in range(50): print(i); time.sleep(0.1)")
    assert c.line() == "0\n"
    time.sleep(0.5)
    p.host.stop()
    assert swarm_exec._RUNNING == {} and p.rows() == []
    time.sleep(1)
    p.host.start()
    code, out, err = c.end()
    assert code == 0, err
    assert (b"0\n" + out).decode().split() == [str(i) for i in range(50)]
    assert [r["outcome"] for r in p.rows()] == ["exited"]


def test_attach_shows_all_of_it(pair):
    p = pair.hive()
    c = p.run("--", PY, "-uc", "import time\nfor i in range(30): print(i); time.sleep(0.1)\nraise SystemExit(5)")
    assert c.line() == "0\n"
    c.p.send_signal(signal.SIGINT)
    code, _out, err = c.end()
    assert code == 122 and f"--attach {c.id()}" in err[-1]
    whole = "".join(f"{i}\n" for i in range(30)).encode()
    code, out, _err = p.run("--attach", c.id()).end()                      # while it runs
    assert (code, out) == (5, whole)
    code, out, _err = p.run("--attach", c.id()).end()                      # and once it ended
    assert (code, out) == (5, whole)


def test_fetch_brings_the_file_back(pair):
    p = pair.hive()
    body = bytes(range(256)) * 4000
    c = p.run("--fetch", "shots/a b.bin", "--fetch", "../top.txt", "--fetch", "none.txt", "--fetch", "link", "--",
              PY, "-c", "import os; os.mkdir('shots'); open('shots/a b.bin','wb').write(bytes(range(256))*4000);"
              "open('../top.txt','w').write('t'); os.symlink('/etc/hostname','link')", cwd=p.repo / "sub")
    code, _out, err = c.end()
    assert code == 0, err
    files = swarm_out._state_dir() / "exec" / c.id() / "files"
    assert (files / "sub/shots/a b.bin").read_bytes() == body and (files / "top.txt").read_text() == "t"
    assert sorted(x.name for x in files.rglob("*") if x.is_file()) == ["a b.bin", "top.txt"]
    assert any(str(files / "top.txt") in x for x in err)
    assert any("sub/none.txt was not brought back: no such file" in x for x in err)
    assert any("sub/link was not brought back: a link" in x for x in err)
    assert not (p.repo / "sub" / "shots").exists()                         # never into the checkout


def test_codes_of_exec_itself(pair):
    p = pair.hive()
    code, _out, err = p.run("--", "git", "push", "origin", "main").end()
    assert code == 125 and "refuses" in err[-1] and "reserved" in err[-1]
    assert p.rows()[-1]["outcome"] == "refused"
    code, out, err = p.run("--", "no-such-program").end()                  # as a shell says it: the command's own
    assert code == 127 and "exit 127" in err[-1] and b"no-such-program" in out
    assert p.run("--", PY, "-c", "import os; os.kill(os.getpid(), 9)").end()[0] == 137
    for bad in (["--"], ["--minutes", "61", "--", "true"], ["--nope", "--", "true"], ["--attach", "x"]):
        assert p.run(*bad).end()[0] == 125
    assert p.run("--attach", "ex_" + "0" * 12).end()[0] == 125
    assert p.run("--", "true", SWARM_BACKEND_PORT="1").end()[0] == 125     # no daemon


def test_refused_before_anything_runs(pair, monkeypatch, tmp_path):
    p = pair.hive()
    code, _out, err = p.run("--fetch", "../../x", "--", "true", cwd=p.repo / "sub").end()
    assert code == 125 and "not a file inside" in err[-1]
    (p.repo / "big").write_bytes(os.urandom(300_000))
    from core import repo_ship
    monkeypatch.setattr(repo_ship, "MAX_BUNDLE_BYTES", 100_000)
    code, _out, err = p.run("--", "true").end()
    assert code == 125 and "more than a Hive takes" in err[-1]
    (p.repo / "big").unlink()
    store.add(p.db, "a1", "elastic", carrier="agentcore", status="ready", runtime_arn="arn:x")
    store.add(p.db, "e1", "cold", status="stopped")
    for name, why in (("cold", "start-hive --hive cold"), ("nowhere", "nowhere"), ("elastic", "start a new machine")):
        code, _out, err = p.run("--hive", name, "--", "true").end()
        assert code == 125 and why in err[-1], err
    git(p.repo, "remote", "remove", "origin")
    code, _out, err = p.run("--", "true").end()
    assert code == 125 and "no remote" in err[-1]
    assert p.rows() == [] and not (p.the_hive.data / "hive" / "exec").exists()   # the Hive was never asked


def test_an_older_hive_is_refused_in_one_sentence(pair):
    p = pair.hive(EXEC_PAIR_OLD="1")
    (p.repo / "new.txt").write_text("x")
    code, _out, err = p.run("--", "true").end()
    assert code == 125 and len(err) == 1 and "update-hive --hive desk" in err[0]
    assert not (p.the_hive.ws / "Hive" / "incoming").exists()              # no code was sent


def test_only_the_host_calls_the_hive(pair, monkeypatch):
    p = pair.hive()
    body = {"id": "ex_" + "a" * 12, "repo": {"name": "lib", "url": URL, "ref": "main", "sha": "0" * 40},
            "argv": ["true"], "seconds": 5}
    base = f"http://127.0.0.1:{p.the_hive.port}/api/hive/exec"
    assert httpx.post(base, json=body).status_code == 401
    assert httpx.post(base, json=body, auth=("admin", "wrong")).status_code == 401
    assert httpx.get(base).status_code == 401
    # behind the login, only the Host's key: a person's web login and an agent there are not it
    from core.caller_identity import Caller, CallerRefused
    from core.caller_policy import _decide
    for method, path in (("GET", ""), ("POST", ""), ("GET", "/ex_1"), ("POST", "/ex_1/stop"), ("DELETE", "/ex_1"),
                         ("GET", "/ex_1/files/0")):
        for kind in ("person", "agent", "job", "none"):
            with pytest.raises(CallerRefused):
                _decide(method, "/api/hive/exec" + path, Caller(kind, "x"))
        _decide(method, "/api/hive/exec" + path, Caller("hive", ""))
    # and a daemon that is no Hive has no such route
    from fastapi import HTTPException

    from routers import hive_brains
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    with pytest.raises(HTTPException) as e:
        hive_brains._exec_here()
    assert e.value.status_code == 404


def test_who_may_exec_here(pair, monkeypatch):
    p = pair.hive()
    url = f"http://127.0.0.1:{p.host.port}/api/swarm-out/exec"
    body = {"repo": str(p.repo), "argv": ["true"]}

    def ask(key, method="POST", path=""):
        return httpx.request(method, url + path, json=body if method == "POST" else None,
                             headers={caller_identity.HEADER: key} if key else {}, timeout=60).status_code
    known = "/ex_" + "0" * 12
    assert ask(None) == 401
    for key in (caller_identity.issue_job("j1", script=True), caller_identity.agent_key("other", restricted=True)):
        assert ask(key) == 403 and ask(key, "GET", known) == 403 and ask(key, "POST", known + "/stop") == 403
    assert ask(caller_identity.agent_key("sess-1")) == 200
    code, _out, err = p.run("--", "true", SWARM_KNOWLEDGE_RESTRICTED="1").end()
    assert code == 125 and "owner" in err[0]                                                     # the CLI refuses it too
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert ask(caller_identity.agent_key("sess-1")) == 403                 # never from a Hive


def test_one_row_per_exec(pair):
    p = pair.hive()
    c = p.run("--", "env", "TOKEN=abc123", "sh", "-c", "sleep 1; exit 4")
    assert c.end()[0] == 4
    (row,) = p.rows()
    assert row["id"] == c.id() and row["hive"] == "desk" and row["carrier"] == "ssh" and row["session"] == "sess-1"
    assert row["exit_code"] == 4 and row["outcome"] == "exited" and 1 <= row["seconds"] < 10
    assert row["command"] == "env TOKEN=… sh -c …" and row["repo"] == "checkout"
    assert "abc123" not in (swarm_out._state_dir() / "exec" / row["id"] / "state.json").read_text()


def test_an_exec_counts_in_the_load(pair):
    p = pair.hive()
    assert swarm_out.in_flight_at("s1", "desk") == 0
    c = p.run("--", "sh", "-c", "echo on; sleep 30")
    assert c.line() == "on\n"
    assert swarm_out.in_flight_at("s1", "desk") == 1 and swarm_out.dispatch_in_flight("s1", "desk")
    assert swarm_out.in_flight_at("other", "elsewhere") == 0
    p.run("--stop", c.id()).end()
    c.end()
    assert swarm_out.in_flight_at("s1", "desk") == 0


def test_too_much_output_ends_the_command(pair):
    p = pair.hive(EXEC_PAIR_LOG="200000")
    code, _out, err = p.run("--", "yes").end()
    assert code == 125 and "it wrote more than" in err[-1] and p.rows()[-1]["outcome"] == "log_limit"


def test_the_hive_dying_reads_as_interrupted(pair):
    p = pair.hive()
    c = p.run("--", "sh", "-c", "echo $$; sleep 300")
    child = int(c.line())
    p.the_hive.kill()
    p.the_hive.start()
    code, _out, err = c.end()
    assert code == 125 and "stopped while the command ran" in err[-1] and _gone(child)
    assert p.the_hive.worktrees() == []


# ── where it goes ────────────────────────────────────────────────────────────────────

def _offer(name, carrier, tier, **k):
    from core.carriers.base import Offer
    return Offer(carrier, name, name, tier, **k)


@pytest.mark.parametrize("offers, chosen", [
    ([("ec2", "ec2", 1, {}), ("ssh", "ssh", 1, {"open_runs": 3, "capacity": 8}), ("el", "agentcore", 2, {})], "ssh"),
    ([("ec2", "ec2", 1, {}), ("ssh", "ssh", 1, {"open_runs": 8, "capacity": 8}), ("el", "agentcore", 2, {})], "ec2"),
    ([("el", "agentcore", 2, {}), ("cold", "ec2", 3, {})], None),
])
def test_placement_order(monkeypatch, offers, chosen):
    import asyncio

    from core.carriers.base import Needs

    async def got(_needs):
        return [_offer(n, c, t, **k) for n, c, t, k in offers], []
    monkeypatch.setattr(swarm_out, "_offers", got)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda *a: {n: k.get("open_runs", 0) for n, _c, _t, k in offers})
    pl = asyncio.run(swarm_out._place(Needs(), swarm_out._Deadline(400), swarm_exec._unfit))
    assert (pl.offer.name if pl.offer else None) == chosen
    why = dict(pl.skipped)
    assert "start a new machine" in why["el"]
    if chosen is None:
        text = str(swarm_exec._refused(pl, None, pl.skipped))
        assert "Elastic Workers start" in text and "start-hive --hive cold" in text


def test_an_internal_repository_goes_only_to_the_private_network(tmp_path, monkeypatch):
    import asyncio

    from core import code_host_profiles
    from core.carriers.base import Needs
    repo, _conf = make_checkout(tmp_path)
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "topic", str(wt))
    brain = tmp_path / "ws" / "Projects" / "B"
    brain.mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "ws"))
    assert swarm_exec._private(repo, URL) == ()

    def bind(kind, clone, worktree):
        class B:
            pass
        b = B()
        b.kind, b.clone, b.worktree, b.repo = kind, clone, worktree, "lib"
        (brain / "bindings.yaml").write_text("x")
        monkeypatch.setattr("core.ddd_bindings.load_bindings", lambda f: type("D", (), {"bindings": [b]}))
    bind("internal", "git@github.com:acme/lib.git", None)                  # the same repository by address
    assert swarm_exec._private(repo, URL) and not swarm_exec._private(repo, "https://github.com/acme/other.git")
    bind("internal", "brazil ws use -p Lib", str(repo))                    # by the checkout, a worktree of it too
    assert swarm_exec._private(repo, "https://x.example/a/b") and swarm_exec._private(wt, "https://x.example/a/b")
    from core import ddd_bindings
    monkeypatch.setattr(ddd_bindings, "_default_bindings_root", lambda: tmp_path / "bound")
    (tmp_path / "bound").mkdir()
    git(tmp_path, "clone", "-q", str(tmp_path / "remote.git"), str(tmp_path / "bound" / "lib"))
    bind("internal", "a checkout command", None)                           # the clone the product keeps of it
    assert swarm_exec._private(tmp_path / "bound" / "lib", "https://x.example/a/b")
    bind("external", URL, str(repo))
    assert swarm_exec._private(repo, URL) == ()
    monkeypatch.setattr(code_host_profiles, "for_origin", lambda url: object())
    assert swarm_exec._private(repo, URL)

    async def got(_needs):
        return [_offer("ec2", "ec2", 1)], []
    monkeypatch.setattr(swarm_out, "_offers", got)
    needs = Needs(private=("it is an internal repository",))
    pl = asyncio.run(swarm_out._place(needs, swarm_out._Deadline(400), swarm_exec._unfit))
    assert pl.offer is None and "private network" in str(swarm_exec._refused(pl, None, pl.skipped, needs.private))


def test_what_cannot_be_read_is_not_taken_for_public(tmp_path, monkeypatch):
    from core import code_host_profiles
    repo, _conf = make_checkout(tmp_path)
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "ws"))
    assert swarm_exec._private(repo, URL) == ()
    f = tmp_path / "ws" / "Projects" / "Broken" / "bindings.yaml"
    f.parent.mkdir(parents=True)
    f.write_text("bindings: [ {repo: lib, kind: intern")
    (why,) = swarm_exec._private(repo, URL)
    assert "Projects/Broken/bindings.yaml" in why
    f.unlink()

    def broken(url):
        raise code_host_profiles.ProfileError("bad")
    monkeypatch.setattr(code_host_profiles, "for_origin", broken)
    assert "cannot be read" in swarm_exec._private(repo, URL)[0]


def _with(user, rest, scheme="https"):
    """An address that carries a password, never written out in this file."""
    return f"{scheme}://" + ":".join((user, "hunter2")) + "@" + rest


def test_no_credential_in_the_record_or_the_address():
    for argv, words in ((["curl", "--token=abc", "go"], "curl --token=… go"),
                        (["tool", "--password", "hunter", "go"], "tool --password …"),
                        (["tool", "-p", "--hunter-pw"], "tool -p …"),
                        (["A=secret", "make", "test"], "… make test"),
                        (["env", "A=secret", "make"], "env A=… make"),
                        (["tool", "login", "me", "hunter"], "tool login …"),
                        (["tool", "set-password", "hunter"], "tool set-password …"),
                        (["tool", "api-key", "hunter"], "tool api-key …"),
                        (["tool", "use", "eyJh.eyJz.4f-x9"], "tool use …"),
                        (["curl", "-uhunter", "go"], "curl -u …"),
                        (["curl", _with("me", "h/x")], "curl …"),
                        (["git", "clone", "https://hunter@h/a/b.git"], "git clone …"),
                        (["sh", "-c", "echo secret"], "sh -c …"),
                        (["/usr/bin/npx", "vitest", "run", "src/a.test.ts", "x"], "npx vitest run src/a.test.ts"),
                        (["npm", "run", "lint:contract"], "npm run lint:contract")):
        assert swarm_exec.first_words(argv) == words, argv
    for url, kept in ((_with("me", "github.com/a/b.git"), "https://github.com/a/b.git"),
                      ("https://tok@github.com/a/b.git", "https://github.com/a/b.git"),
                      (_with("me", "h.example/a/b.git", "http"), "http://h.example/a/b.git"),
                      (_with("git", "h.example:22/a/b.git", "ssh"), "ssh://git@h.example:22/a/b.git"),
                      ("ssh://git@h.example/a/b.git", "ssh://git@h.example/a/b.git"),
                      ("git@github.com:a/b.git", "git@github.com:a/b.git"), (URL, URL)):
        assert swarm_exec._without_credential(url) == kept


def test_a_refused_address_shows_no_password(pair):
    p = pair.hive()
    git(p.repo, "remote", "set-url", "origin", _with("me", "h.example/a/b.git", "http"))
    code, _out, err = p.run("--", "true").end()
    assert code == 125 and "h.example" in err[-1] and "hunter2" not in "".join(err)


def test_an_error_of_what_stands_before_the_hive_is_no_refusal(pair, monkeypatch):
    p = pair.hive()
    real = httpx.AsyncClient.post

    async def post(self, url, **k):
        r = await real(self, url, **k)
        return httpx.Response(504, request=r.request) if url == "/api/hive/exec" else r
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    code, out, err = p.run("--", "sh", "-c", "echo ran; exit 3").end()
    assert (code, out) == (3, b"ran\n"), err


def test_a_command_that_may_run_is_always_on_record(pair, monkeypatch):
    p = pair.hive()

    async def lost(*a, **k):
        raise RuntimeError("the request ended after the Hive was asked")
    real = swarm_exec._ask

    async def asked_then_lost(*a, **k):
        await real(*a, **k)
        await lost()
    monkeypatch.setattr(swarm_exec, "_ask", asked_then_lost)
    assert p.run("--", "sh", "-c", "sleep 2; exit 6").end()[0] == 125
    (known,) = os.listdir(swarm_out._state_dir() / "exec")
    assert swarm_out.in_flight_at("s1", "desk") == 1
    assert p.run("--attach", known).end()[0] == 6

    async def refused(*a, **k):
        raise swarm_out.SwarmOutError("the Hive said no")
    monkeypatch.setattr(swarm_exec, "_ask", refused)
    assert p.run("--", "true").end()[0] == 125
    assert os.listdir(swarm_out._state_dir() / "exec") == [known] and swarm_out.in_flight_at("s1", "desk") == 0


def test_the_wait_counts_the_sending(monkeypatch, capsys):
    from scripts import swarm_exec_cli as cli
    asked = []
    row = {"id": "ex_" + "1" * 12, "hive": "h", "log": "/l", "left_out": []}
    monkeypatch.setattr(cli, "FOLLOW_S", 0.2)
    monkeypatch.setattr(cli, "_ask", lambda m, path, *a, **k: asked.append(path) or time.sleep(0.3) or row)
    assert cli.main(["--", "true"]) == 122 and asked == ["/exec"]
    assert "--attach ex_111111111111" in capsys.readouterr().err


def test_the_wire_refuses_what_is_no_command():
    for bad in (None, [], [""], ["-c", "sh"], "ls", ["a", 1], ["a\0b"], ["a"] * 1001, ["a" * 100_001]):
        with pytest.raises(wire.ExecError):
            wire.check_argv(bad)
    for bad in (0, -1, 3601, True, "5", None, 1.5):
        with pytest.raises(wire.ExecError):
            wire.check_seconds(bad)
    for bad in ("/etc", "..", "a/../b", "a//b", "a/", "a\\b", None):
        with pytest.raises(wire.ExecError):
            wire.check_cwd(bad)
    for bad in ([""], ["/etc/passwd"], ["../x"], ["a/../../x"], [".git/config"], [".GIT/config"], ["x"] * 21, "x"):
        with pytest.raises(wire.ExecError):
            wire.check_fetch(bad)
    assert wire.from_dir("sub", "../top.txt") == "top.txt" and wire.from_dir("", "./a") == "a"
    assert base64.b64encode(b"")  == b""
