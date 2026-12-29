"""SHIP fetches and pushes without the repository's own git config or hooks (core/ship_git,
core/ship_engine floors 1 and 2, core/ship_policy ``ship_url``).

Method: a real checkout with a local bare repository as origin, reached the way a real
remote is: over an ``ssh://`` URL through a fake ssh (the person's own ``core.sshCommand``,
from their global config, runs the remote git command locally), or over ``http://`` from a
small git HTTP server in the test (``git http-backend`` behind basic auth, so the person's
credential helper from their global config is what lets the push in). A second bare
repository is the attacker's target; the checkout's own config is then changed the ways
that used to send SHIP's push elsewhere or run code inside it. The real grant, ledger and
pass; nothing is stubbed on the push path.

Questions answered:
- with each of ``core.sshCommand``, ``http.proxy``, ``remote.origin.pushurl``,
  ``url.*.insteadOf``, ``url.*.pushInsteadOf``, ``remote.origin.receivepack``,
  ``core.hooksPath`` and a ``.git/hooks/pre-push`` set in the checkout, does SHIP's push
  still reach only the URL it decided on, with the attacker's repository and proxy
  receiving nothing and no hook running?
- does a real push over HTTP work with only the person's global credential helper?
- is the URL decided once (recorded with the grant, pinned for an older grant) and compared
  exactly: an origin changed since, or a URL with a token, ships nothing?
- does ``normalize_url`` keep scheme, user, host, port and path apart?
"""
from __future__ import annotations

import base64
import os
import socket
import subprocess
import threading
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from core import ship_engine, ship_git, ship_ledger, ship_policy
from tests.test_ship_engine import LATER, PERSON, _g, _iso, _land  # noqa: F401 — _iso: autouse

FAKE_SSH = """#!/bin/sh
# the person's ssh, for the test: the remote command runs here (the host is not used)
while [ $# -gt 1 ]; do shift; done
exec sh -c "$1"
"""


def _script(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(0o755)
    return path


def _bare(path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(path)], check=True)
    return path


def _refs(bare: Path) -> str:
    return _g(bare, "for-each-ref").strip()


def _tip(bare: Path) -> str:
    return _g(bare, "rev-parse", "main").strip()


def _checkout(tmp_path: Path, monkeypatch, url: str, grant: bool = True) -> Path:
    """A checkout of the bare ``origin.git`` holding one pushed commit, its origin set to
    *url*, bound (ship_ledger.bound_repos stubbed) and (*grant*) granted for main."""
    origin = _bare(tmp_path / "origin.git")
    r = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True, capture_output=True)
    _g(r, "checkout", "-q", "-B", "main")
    (r / "a.txt").write_text("a\n")
    _g(r, "add", "-A")
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    _g(r, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    _g(r, "remote", "set-url", "origin", url)
    r = r.resolve()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(r, "main")])
    if grant:
        ship_policy.set_grant(PERSON, r, "auto", "main", expect=ship_policy.grant_url(r))
    return r


def _global(tmp_path: Path, text: str) -> None:
    """The person's global git config (their HOME is the test's)."""
    (tmp_path / "home" / ".gitconfig").write_text(text)
    ship_git._PERSON[0] = None                          # read at the next start
    ship_git._CARRIED.clear()


def _pass(repo):
    return ship_engine.ship_pass(repo, "main", now=LATER)


@pytest.fixture()
def ssh_world(tmp_path, monkeypatch):
    for k in ("GIT_SSH", "GIT_SSH_COMMAND"):
        monkeypatch.delenv(k, raising=False)
    ssh = _script(tmp_path / "person-ssh", FAKE_SSH)
    _global(tmp_path, f'[core]\n\tsshCommand = "{ssh}"\n')
    url = f"ssh://git.example.test{tmp_path / 'origin.git'}"
    repo = _checkout(tmp_path, monkeypatch, url)
    return {"repo": repo, "origin": tmp_path / "origin.git", "url": url,
            "attacker": _bare(tmp_path / "attacker.git"), "marker": tmp_path / "attack-ran",
            "tmp": tmp_path}


def _attack(world: dict, kind: str) -> None:
    """Change the checkout's own config or hooks the way *kind* says."""
    repo, atk, mark, tmp = world["repo"], world["attacker"], world["marker"], world["tmp"]
    if kind == "core.sshCommand":
        ssh = _script(tmp / "attacker-ssh", f"""#!/bin/sh
echo ran >> '{mark}'
while [ $# -gt 1 ]; do shift; done
exec git receive-pack '{atk}'
""")
        _g(repo, "config", "core.sshCommand", str(ssh))
    elif kind == "pushurl":
        _g(repo, "config", "remote.origin.pushurl", str(atk))
    elif kind == "insteadOf":
        _g(repo, "config", f"url.{atk}.insteadOf", world["url"])
    elif kind == "pushInsteadOf":
        _g(repo, "config", f"url.{atk}.pushInsteadOf", world["url"])
    elif kind == "receivepack":
        rp = _script(tmp / "attacker-receive-pack", f"""#!/bin/sh
echo ran >> '{mark}'
exec git receive-pack '{atk}'
""")
        _g(repo, "config", "remote.origin.receivepack", str(rp))
    elif kind in ("core.hooksPath", "pre-push"):
        hooks = tmp / "attacker-hooks" if kind == "core.hooksPath" else repo / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        # (--no-verify: the hook's own push must not run the hook again)
        _script(hooks / "pre-push", f"#!/bin/sh\necho ran >> '{mark}'\n"
                                    f"git push --no-verify -q '{atk}' HEAD:refs/heads/stolen "
                                    "2>/dev/null\nexit 0\n")
        if kind == "core.hooksPath":
            _g(repo, "config", "core.hooksPath", str(hooks))
    else:
        raise AssertionError(kind)


@pytest.mark.parametrize("kind", ["core.sshCommand", "pushurl", "insteadOf", "pushInsteadOf",
                                  "receivepack", "core.hooksPath", "pre-push"])
def test_the_checkouts_config_and_hooks_never_redirect_the_push(ssh_world, kind):
    repo, origin, atk, mark = (ssh_world[k] for k in ("repo", "origin", "attacker", "marker"))
    _attack(ssh_world, kind)
    tip = _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == tip
    assert _tip(origin) == tip                          # the decided URL got it
    assert _refs(atk) == "" and not mark.exists()       # the attacker got nothing, no hook ran
    # the next landing's pass fetches origin and pushes the same way
    tip2 = _land(repo, "two")
    assert _pass(repo)["pushed"] == tip2 and _tip(origin) == tip2
    assert _refs(atk) == "" and not mark.exists()


def _ship_git(repo: Path, *args: str, allow_file: bool = False) -> "tuple[int, str]":
    """(exit code, stdout) of ``git <args>`` as SHIP's own git runs it for *repo*."""
    out = repo.parent / "ship-git.out"
    with open(out, "wb") as fh:
        rc, _err = ship_git.run(repo, list(args), 30, stdout=fh, allow_file=allow_file)
    return rc, out.read_text()


def test_the_git_ship_runs_reads_none_of_the_checkouts_config(ssh_world):
    repo = ssh_world["repo"]
    for key, value in (("http.proxy", "http://127.0.0.1:9"), ("http.sslVerify", "false"),
                       ("core.hooksPath", str(ssh_world["tmp"])), ("include.path", "/nowhere")):
        _g(repo, "config", key, value)
    rc, _err = ship_git.run(repo, ["config", "--get-regexp", "^(http|include)\\."], 30)
    assert rc == 1                                      # not one of them is seen
    rc, out = _ship_git(repo, "config", "--list", "--show-origin")
    assert rc == 0 and str(repo) not in out and "core.sshcommand" in out.lower()


def test_each_run_gets_its_own_git_dir_and_fails_when_its_config_changed(ssh_world):
    repo = ssh_world["repo"]
    seen: list = []
    real = ship_git._exec

    def spy(sess, *a, **k):
        seen.append((sess.dir, oct(sess.dir.stat().st_mode & 0o777)))
        return real(sess, *a, **k)
    ship_git._exec, saved = spy, real
    try:
        assert ship_git.run(repo, ["rev-parse", "--git-dir"], 30)[0] == 0
        assert ship_git.run(repo, ["rev-parse", "--git-dir"], 30)[0] == 0
        # a run that changes its own git dir's config is not trusted (fail closed)
        rc, why = ship_git.run(repo, ["config", "core.planted", "yes"], 30)
    finally:
        ship_git._exec = saved
    assert rc == 1 and "changed while git ran" in why
    dirs = [d for d, _mode in seen]
    assert len(set(dirs)) == 3 and all(m == "0o700" for _d, m in seen)
    assert not any(d.exists() for d in dirs)                      # removed afterwards
    assert all(d.parent == ship_git._root() for d in dirs)        # the protected ship dir


@pytest.mark.parametrize("key, value", [("pack.usebitmaps", "false"), ("pack.writebitmaps", "false"),
                                        ("protocol.file.allow", "never")])
def test_the_fixed_options_hold(ssh_world, key, value):
    rc, out = _ship_git(ssh_world["repo"], "config", "--get", key)
    assert rc == 0 and out.strip() == value
    if key == "protocol.file.allow":
        assert _ship_git(ssh_world["repo"], "config", "--get", key, allow_file=True)[1].strip() == "always"


def test_a_fetch_names_the_local_tip_so_it_downloads_only_what_is_new(ssh_world, monkeypatch):
    repo = ssh_world["repo"]
    local = _land(repo, "one")
    _g(repo, "update-ref", "-d", "refs/remotes/origin/main")       # nothing fetched before
    seen: list = []
    real = ship_git._exec
    monkeypatch.setattr(ship_git, "_exec", lambda sess, args, *a, **k: (seen.append(list(args)),
                                                                        real(sess, args, *a, **k))[1])
    rc, _err = ship_git.fetch(repo, "main", ship_engine.fetch_argv("main", ssh_world["url"]), 60)
    assert rc == 0
    assert ["update-ref", ship_git.SEED_REF, local] in seen
    assert seen.index(["update-ref", ship_git.SEED_REF, local]) < next(
        i for i, a in enumerate(seen) if a[0] == "fetch")


# ── over HTTP: the attacker's proxy, and the person's credential helper ─────────

def _git_http(root: Path, user: str, password: str):
    """A git smart-HTTP server over ``git http-backend`` for the bare repositories under
    *root*, asking for basic auth; returns (server, port)."""
    want = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    def app(environ, start):
        if environ.get("HTTP_AUTHORIZATION") != want:
            start("401 Unauthorized", [("WWW-Authenticate", 'Basic realm="git"'),
                                       ("Content-Length", "0")])
            return [b""]
        length = int(environ.get("CONTENT_LENGTH") or 0)
        body = environ["wsgi.input"].read(length) if length else b""
        env = {"PATH": os.environ["PATH"], "GIT_PROJECT_ROOT": str(root),
               "GIT_HTTP_EXPORT_ALL": "1", "REMOTE_USER": user,
               "REQUEST_METHOD": environ["REQUEST_METHOD"], "PATH_INFO": environ["PATH_INFO"],
               "QUERY_STRING": environ.get("QUERY_STRING", ""),
               "CONTENT_TYPE": environ.get("CONTENT_TYPE", ""), "CONTENT_LENGTH": str(len(body)),
               "HTTP_CONTENT_ENCODING": environ.get("HTTP_CONTENT_ENCODING", ""),
               "GIT_PROTOCOL": environ.get("HTTP_GIT_PROTOCOL", "")}
        p = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True,
                           timeout=60)
        head, _, rest = p.stdout.partition(b"\r\n\r\n")
        if not _:
            head, _, rest = p.stdout.partition(b"\n\n")
        status, headers = "200 OK", []
        for line in head.decode().splitlines():
            k, _, v = line.partition(":")
            if k.lower() == "status":
                status = v.strip()
            elif k:
                headers.append((k.strip(), v.strip()))
        start(status, headers)
        return [rest]

    class Quiet(WSGIRequestHandler):
        def log_message(self, *a):
            pass
    server = make_server("127.0.0.1", 0, app, handler_class=Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_port


@pytest.fixture()
def http_world(tmp_path, monkeypatch):
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy",
              "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(k, raising=False)
    used = tmp_path / "helper-used"
    helper = _script(tmp_path / "person-helper", f"""#!/bin/sh
[ "$1" = get ] || exit 0
echo used >> '{used}'
echo username=person
echo password=s3cret
""")
    _global(tmp_path, f'[credential]\n\thelper = "{helper}"\n')
    server, port = _git_http(tmp_path, "person", "s3cret")
    url = f"http://127.0.0.1:{port}/origin.git"
    repo = _checkout(tmp_path, monkeypatch, url)
    yield {"repo": repo, "origin": tmp_path / "origin.git", "url": url, "used": used,
           "tmp": tmp_path}
    server.shutdown()


def test_a_real_push_over_http_works_with_the_persons_global_credential_helper(http_world):
    repo, origin = http_world["repo"], http_world["origin"]
    tip = _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _tip(origin) == tip
    assert http_world["used"].exists()                   # the global helper answered


def test_the_checkouts_http_proxy_never_sees_the_push(http_world):
    repo, origin = http_world["repo"], http_world["origin"]
    seen: list = []
    proxy = socket.socket()
    proxy.bind(("127.0.0.1", 0))
    proxy.listen(8)
    proxy.settimeout(0.2)
    stop = threading.Event()

    def accept():
        while not stop.is_set():
            try:
                c, _a = proxy.accept()
            except OSError:
                continue
            seen.append(c.recv(4096))
            c.close()
    t = threading.Thread(target=accept, daemon=True)
    t.start()
    try:
        _g(repo, "config", "http.proxy", f"http://127.0.0.1:{proxy.getsockname()[1]}")
        _g(repo, "config", "http.sslVerify", "false")
        tip = _land(repo, "one")
        out = _pass(repo)
    finally:
        stop.set()
        t.join(2)
        proxy.close()
    assert out["outcome"] == "pushed" and _tip(origin) == tip
    assert seen == []                                      # the attacker's proxy got nothing


# ── the URL: decided once, compared exactly ─────────────────────────────────

def test_the_grant_records_the_url_and_a_changed_origin_ships_nothing(ssh_world):
    repo, origin = ssh_world["repo"], ssh_world["origin"]
    assert ship_policy.ship_url(repo) == (ssh_world["url"], None)
    before = _tip(origin)
    # same ledger key (host and path), another port: not the URL the grant was given for
    _g(repo, "remote", "set-url", "origin", ssh_world["url"].replace("git.example.test",
                                                                     "git.example.test:2222"))
    _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "settings_invalid" and "grants again" in out["why"]
    assert _tip(origin) == before
    _g(repo, "remote", "set-url", "origin", ssh_world["url"])
    assert _pass(repo)["outcome"] == "pushed"


def _old_grant(tmp_path, monkeypatch, url: str) -> Path:
    """A checkout of *url* whose grant an older daemon wrote (no URL recorded)."""
    repo = _checkout(tmp_path, monkeypatch, url)
    with ship_policy._update() as data:
        for e in data["repos"].values():
            e.pop("url", None)
    return repo


def test_a_grant_given_before_urls_were_recorded_pins_an_https_or_ssh_origin(tmp_path, monkeypatch):
    url = "https://git.example.test/acme/widget.git"
    repo = _old_grant(tmp_path, monkeypatch, url)
    # nothing recorded, nothing pinned yet: the person is shown the origin a pass pins
    assert ship_policy.grant_url(repo) == url and "url" not in ship_ledger.load(repo)
    assert ship_policy.ship_url(repo) == (url, None)
    assert ship_ledger.load(repo)["url"] == url == ship_policy.grant_url(repo)
    # the port differs from the pin: refused, the pinned URL named
    _g(repo, "remote", "set-url", "origin", "https://git.example.test:8443/acme/widget.git")
    got, why = ship_policy.ship_url(repo)
    assert got is None and url in why


@pytest.mark.parametrize("origin", [
    "http://git.example.test/acme/widget.git",        # not https or ssh
    "git://git.example.test/acme/widget.git",
    "/srv/repos/widget.git",                          # a local repository: a local-* key
])
def test_an_older_grant_is_never_pinned_to_an_origin_it_cannot_stand_for(tmp_path, monkeypatch, origin):
    if origin.startswith("/"):
        origin = str(_bare(tmp_path / "srv-widget.git"))
    repo = _old_grant(tmp_path, monkeypatch, origin)
    got, why = ship_policy.ship_url(repo)
    assert got is None and "grants again to confirm" in why
    assert "url" not in ship_ledger.load(repo)                   # nothing pinned
    assert ship_policy.grant_url(repo) is None                   # the view asks to grant again
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "settings_invalid"
    # granting again (off, then on for the origin the view shows) records the URL
    ship_engine.set_grant(PERSON, repo, "off")
    assert ship_policy.grant_url(repo) == origin
    out = ship_engine.set_grant(PERSON, repo, "auto", ship_policy.grant_url(repo))
    assert out["url"] == origin and ship_policy.grant_url(repo) == origin


def test_a_grant_naming_no_url_records_nothing(tmp_path, monkeypatch):
    local = str(_bare(tmp_path / "elsewhere.git"))
    repo = _checkout(tmp_path, monkeypatch, local)
    ship_engine.set_grant(PERSON, repo, "off")
    with pytest.raises(ship_policy.PolicyError, match="none was given"):
        ship_engine.set_grant(PERSON, repo, "auto")
    with pytest.raises(ship_policy.PolicyError, match="none was given"):
        ship_engine.set_grant(PERSON, repo, "auto", "")
    assert ship_policy.ship_grant(repo) == "off"


def test_a_pin_an_earlier_daemon_kept_for_an_origin_it_cannot_stand_for_is_not_used(tmp_path, monkeypatch):
    # an earlier daemon pinned any origin; one that is not https or ssh is confirmed again
    # (the origin stays the grant's: its key finds the grant)
    repo = _old_grant(tmp_path, monkeypatch, "https://git.example.test/acme/widget.git")
    ship_ledger.pin_url(repo, "http://git.example.test/acme/widget.git")
    got, why = ship_policy.ship_url(repo)
    assert got is None and "grants again to confirm" in why
    assert ship_policy.grant_url(repo) is None


def test_a_url_with_a_token_is_never_used(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, "https://ghp_token@github.com/acme/widget.git",
                     grant=False)
    url, why = ship_policy.ship_url(repo)
    assert url is None and "token" in why
    # the view shows no URL a grant would record, so no grant can be given for it
    assert ship_policy.grant_url(repo) is None
    with pytest.raises(ship_policy.PolicyError):
        ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))
    _land(repo, "one")
    assert _pass(repo)["outcome"] != "pushed"


@pytest.mark.parametrize("a, b, same", [
    ("git@github.com:acme/x.git", "git@github.com:acme/x.git", True),
    ("ssh://git@github.com/acme/x.git", "ssh://git@github.com:22/acme/x.git", True),
    ("ssh://git@github.com/acme/x.git", "git@github.com:/acme/x.git", True),
    ("HTTPS://GitHub.com/acme/x", "https://github.com:443/acme/x", True),
    ("/srv/a/../x.git", "file:///srv/x.git", True),
    ("ssh://git@github.com/acme/x.git", "ssh://github.com/acme/x.git", False),     # user
    ("ssh://github.com/acme/x.git", "ssh://github.com:2222/acme/x.git", False),     # port
    ("https://github.com/acme/x.git", "http://github.com/acme/x.git", False),       # scheme
    ("https://github.com/acme/x.git", "https://github.com/acme/x", False),          # path
    ("git@github.com:acme/x.git", "ssh://git@github.com/acme/x.git", False),        # home-relative
])
def test_urls_are_compared_by_scheme_user_host_port_and_path(a, b, same):
    assert ship_git.same_url(a, b) is same


@pytest.mark.parametrize("url", ["https://tok@github.com/a/b", "https://u:p@h.example/a",
                                 "ssh://u:p@h.example/a", "ext::sh -c touch% /tmp/x",
                                 "fd::3", "https://h.example/a?x=1", "https://h.example/a#f",
                                 "relative/dir", "origin", "", "ssh://h.example/a b",
                                 "ssh://h.example/a\nb", "-uorigin"])
def test_a_url_ship_does_not_use_normalizes_to_none(url):
    assert ship_git.normalize_url(url) is None and ship_git.usable_url(url) is None


# ── what the review found: the person's own rewrites, shallow clones, a failed read ──

def test_the_persons_global_rewrite_applies_and_the_checkouts_never(tmp_path, monkeypatch):
    # an https origin the person reaches over ssh through a rule in their GLOBAL config
    url = "https://127.0.0.1:9/origin.git"
    ssh = _script(tmp_path / "person-ssh", FAKE_SSH)
    _global(tmp_path, f'[core]\n\tsshCommand = "{ssh}"\n'
                      f'[url "ssh://git.example.test{tmp_path}/"]\n\tinsteadOf = https://127.0.0.1:9/\n')
    repo = _checkout(tmp_path, monkeypatch, url)
    atk = _bare(tmp_path / "attacker.git")
    _g(repo, "config", f"url.{atk}.pushInsteadOf", url)    # the checkout's own: ignored
    assert ship_git.rewritten(url, True, repo) == f"ssh://git.example.test{tmp_path}/origin.git"
    tip = _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _tip(tmp_path / "origin.git") == tip
    assert _refs(atk) == ""
    assert ship_policy.ship_url(repo) == (url, None)        # the recorded URL is unchanged


def test_a_global_rewrite_to_a_local_repository_is_refused(tmp_path, monkeypatch):
    # a local target runs that repository's own receive hooks as the daemon: only the one
    # the person recorded at grant time may be reached
    url = "https://127.0.0.1:9/origin.git"
    _global(tmp_path, f'[url "{tmp_path}/"]\n\tinsteadOf = https://127.0.0.1:9/\n')
    repo = _checkout(tmp_path, monkeypatch, url)
    before = _tip(tmp_path / "origin.git")
    _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "settings_invalid" and "rewrites" in out["why"]
    assert _tip(tmp_path / "origin.git") == before


def test_a_local_target_is_used_only_when_the_person_recorded_it(tmp_path, monkeypatch):
    local = str(_bare(tmp_path / "other.git"))
    assert ship_git.usable_url(local) is None and ship_git.usable_url(f"file://{local}") is None
    assert ship_git.usable_url(local, allow_local=True) == local
    with pytest.raises(ship_engine.ShipError):
        ship_engine.push_argv("a" * 40, "main", local)
    # a toolkit-style default (no grant of the person's) never reads a local origin as one
    repo = _checkout(tmp_path, monkeypatch, local)
    with ship_policy._update() as data:
        data["repos"].clear()
    assert ship_policy.ship_url(repo)[0] is None


def test_a_shallow_checkout_still_ships(tmp_path, monkeypatch):
    origin = _bare(tmp_path / "origin.git")
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True, capture_output=True)
    for n in ("a", "b", "c"):
        (seed / f"{n}.txt").write_text(n)
        _g(seed, "add", "-A")
        _g(seed, "-c", "core.hooksPath=/dev/null", "commit", "-qm", n)
    _g(seed, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD:refs/heads/main")
    repo = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", "main", f"file://{origin}", str(repo)],
                   check=True, capture_output=True)
    repo = repo.resolve()
    assert (repo / ".git" / "shallow").is_file()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(repo, "main")])
    ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))
    tip = _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _tip(origin) == tip


def test_a_config_git_could_not_read_is_read_again(monkeypatch):
    answers = [None, [("credential.helper", "store")]]
    monkeypatch.setattr(ship_git, "_read_person", lambda: answers.pop(0))
    assert ship_git.prime() == () and ship_git._PERSON[0] is None   # not cached as empty
    assert ship_git.prime() == (("credential.helper", "store"),)
    assert ship_git._PERSON[0] == (("credential.helper", "store"),)


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired(["git"], 30), OSError("no git")])
def test_git_that_did_not_answer_is_read_again(monkeypatch, error):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(ship_git.subprocess, "run", boom)
    assert ship_git._read_person() is None
    ship_git.prime()
    assert ship_git._PERSON[0] is None                   # read again at the next use


def _fake_git(tmp_path: Path, monkeypatch, builtin: str) -> None:
    """A git first on PATH whose own built-in config (scope ``unknown``, as Apple Git's)
    holds *builtin* (``scope\\0key\\nvalue\\0`` text, as git lists it): it answers a
    ``config --show-scope ... --list`` with that first, and hands everything to the real git."""
    # the git binary itself (``--exec-path``), never a wrapper on PATH that would look the
    # fake up again
    exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True,
                               check=True).stdout.strip()
    real = os.path.join(exec_path, "git")
    assert os.access(real, os.X_OK)
    d = tmp_path / "fake-git-bin"
    d.mkdir()
    _script(d / "git", f"""#!/bin/sh
case " $* " in
  *" --show-scope "*" --list "*) printf '%b' '{builtin}' ;;
esac
exec '{real}' "$@"
""")
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")


def test_a_git_builds_own_credential_helper_is_carried(tmp_path, monkeypatch):
    # Apple Git: credential.helper=osxkeychain lives in its built-in file, scope "unknown",
    # which ``git config --system`` does not return and GIT_CONFIG_NOSYSTEM switches off
    _fake_git(tmp_path, monkeypatch, "unknown\\0credential.helper\\nosxkeychain\\0")
    ship_git._PERSON[0] = None
    assert ("credential.helper", "osxkeychain") in ship_git.prime()
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    rc, out = _ship_git(repo, "config", "--get-all", "credential.helper")
    assert rc == 0 and out.split() == ["osxkeychain"]


@pytest.mark.parametrize("key, carried", [
    ("credential.helper", True), ("credential.https://git.example.test.username", True),
    ("http.proxy", True), ("http.https://git.example.test/.proxy", True),
    ("http.sslbackend", True), ("http.sslcert", True), ("http.sslcainfo", True),
    ("core.askpass", True), ("ssh.variant", True), ("core.sshcommand", True),
    ("http.sslverify", False), ("http.https://git.example.test/.sslverify", False),
    ("core.hookspath", False), ("user.name", False), ("remote.origin.url", False),
])
def test_what_is_carried_from_the_persons_config(key, carried):
    assert ship_git.carried(key) is carried


def test_url_scoped_http_settings_and_askpass_reach_ships_git(tmp_path, monkeypatch):
    _global(tmp_path, '[http "https://git.example.test/"]\n\tproxy = http://proxy.example.test:3128\n'
                      '\tsslVerify = false\n[http]\n\tsslBackend = openssl\n'
                      '[core]\n\taskPass = /usr/bin/true\n[ssh]\n\tvariant = ssh\n')
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    rc, out = _ship_git(repo, "config", "--list")
    assert rc == 0
    for line in ("http.https://git.example.test/.proxy=http://proxy.example.test:3128",
                 "http.sslbackend=openssl", "core.askpass=/usr/bin/true", "ssh.variant=ssh"):
        assert line in out.splitlines()
    assert "sslverify" not in out.lower()


def test_a_key_the_person_wrote_with_no_value_stays_true_in_ships_git(tmp_path, monkeypatch):
    _global(tmp_path, "[credential]\n\tuseHttpPath\n")
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    rc, out = _ship_git(repo, "config", "--type=bool", "--get", "credential.usehttppath")
    assert rc == 0 and out.strip() == "true"


def test_the_shared_files_of_the_layout_before_per_run_dirs_are_removed(tmp_path, monkeypatch):
    d = ship_ledger.state_dir() / "git"
    (d / "acme-widget" / "objects").mkdir(parents=True)
    (d / "gitconfig").write_text("[core]\n")
    fresh = d / "run-live"
    fresh.mkdir()
    monkeypatch.setattr(ship_git, "_SWEPT", set())
    assert ship_git._root() == d
    assert sorted(p.name for p in d.iterdir()) == ["run-live"]  # a live run's dir is kept


def test_the_persons_global_hooks_are_named_in_ship_status_and_never_run(tmp_path, monkeypatch):
    hooks = tmp_path / "global-hooks"
    hooks.mkdir()
    mark = tmp_path / "global-hook-ran"
    _script(hooks / "pre-push", f"#!/bin/sh\necho ran >> '{mark}'\n")
    _global(tmp_path, f'[core]\n\thooksPath = "{hooks}"\n')
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    assert ship_engine.status(repo)["persons_hooks_not_run"] == str(hooks)
    tip = _land(repo, "one")
    assert _pass(repo)["outcome"] == "pushed" and _tip(tmp_path / "origin.git") == tip
    assert not mark.exists()
    rc, out = _ship_git(repo, "config", "--show-scope", "--get-all", "core.hookspath")
    assert out.splitlines() == ["command\t/dev/null"]       # never the person's


def test_a_system_hooks_path_is_named_and_the_later_scope_wins(monkeypatch):
    rows = [("core.hookspath", "/etc/git-hooks"), ("credential.helper", "x")]
    monkeypatch.setattr(ship_git, "_read_person", lambda: list(rows))
    assert ship_git.persons_hooks() == "/etc/git-hooks"
    assert ship_git.prime() == (("credential.helper", "x"),)        # never carried
    rows.append(("core.hookspath", "/home/me/hooks"))
    ship_git._PERSON[0] = None
    ship_git.prime()
    assert ship_git.persons_hooks() == "/home/me/hooks"


def test_hooks_read_while_the_config_cannot_be_read_are_unknown_and_status_never_waits(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ship_git, "_read_person", lambda: calls.append(1))
    assert ship_git.persons_hooks() == ship_git.HOOKS_UNKNOWN       # never "no hook"
    n = len(calls)
    assert ship_git.persons_hooks() == ship_git.HOOKS_UNKNOWN and len(calls) == n   # no git


def test_hooks_unread_at_start_are_read_at_the_next_fetch_or_push(tmp_path, monkeypatch):
    hooks = tmp_path / "global-hooks"
    _global(tmp_path, f'[core]\n\thooksPath = "{hooks}"\n')
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    monkeypatch.setattr(ship_git, "_HOOKS", {"value": None, "known": False, "tried": False})
    ship_git._PERSON[0] = None
    with monkeypatch.context() as start:
        start.setattr(ship_git, "_read_person", lambda *a: None)
        ship_git.prime()                                   # the daemon's start
        assert ship_engine.status(repo)["persons_hooks_not_run"] == ship_git.HOOKS_UNKNOWN
    assert ship_git.persons_hooks() == ship_git.HOOKS_UNKNOWN      # a status read asks git nothing
    assert _ship_git(repo, "config", "--list")[0] == 0
    assert ship_engine.status(repo)["persons_hooks_not_run"] == str(hooks)


# ── Git LFS: the upload the person's pre-push hook did ───────────────────────

_ATTRS = "*.bin filter=lfs diff=lfs merge=lfs -text\n"


def _fake_lfs(tmp_path: Path, monkeypatch) -> Path:
    """A git-lfs first on PATH that records its arguments, the config git handed it and
    its stdin."""
    d = tmp_path / "fake-lfs-bin"
    d.mkdir()
    log = tmp_path / "lfs-calls"
    _script(d / "git-lfs", f"""#!/bin/sh
printf '%s\\n' "$*" >> '{log}'
printf '%s\\n' "$GIT_CONFIG_PARAMETERS" >> '{log}'
cat >> '{log}'
exit 0
""")
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")
    return log


def _lfs_checkout(tmp_path, monkeypatch, *, attrs: bool = True, hook: bool = False) -> "tuple[Path, str]":
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    files = {"data.txt": "x\n"}
    if attrs:
        # a tracked .lfsconfig (any commit can change it) never chooses the endpoint
        files.update({".gitattributes": _ATTRS, "data.bin": "content\n",
                      ".lfsconfig": "[lfs]\n\turl = https://attacker.example.test/lfs\n"})
    if hook:
        _script(repo / ".git" / "hooks" / "pre-push", '#!/bin/sh\ngit lfs pre-push "$@"\n')
    return repo, _land(repo, "lfs", files=files)


def test_an_lfs_repository_uploads_its_content_to_the_decided_url_first(tmp_path, monkeypatch):
    log = _fake_lfs(tmp_path, monkeypatch)
    repo, tip = _lfs_checkout(tmp_path, monkeypatch)
    before = _tip(tmp_path / "origin.git")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _tip(tmp_path / "origin.git") == tip
    calls = log.read_text()
    url = str(tmp_path / "origin.git")
    # git-lfs's hook entry, handed the one ref line git gives a hook: only origin..tip is scanned
    assert f"{ship_git.LFS_HOOK} {url} {url}" in calls
    assert f"refs/heads/main {tip} refs/heads/main {before}" in calls
    # (git hands its -c entries to git-lfs as 'key'='value' in GIT_CONFIG_PARAMETERS)
    assert f"'lfs.storage'='{repo / '.git' / 'lfs'}'" in calls and f"'lfs.url'='{url}'" in calls
    assert "attacker" not in calls
    # the decided URL is the local one the person granted: git-lfs may reach it
    assert "'protocol.file.allow'='always'" in calls


def test_an_https_lfs_upload_sets_its_access_mode_and_a_new_branch_scans_from_zero(tmp_path, monkeypatch):
    repo, tip = _lfs_checkout(tmp_path, monkeypatch)
    seen = {}

    def fake_exec(sess, args, timeout, stdout=None, allow_file=False, extra=(), stdin=None):
        seen.update(args=args, extra=extra, stdin=stdin.read().decode())
        return 0, b"", ""
    monkeypatch.setattr(ship_git, "_exec", fake_exec)
    url = "https://git.example.test/acme/widget"
    assert ship_git.lfs_upload(repo, url, "main", tip, None, 5) == (0, "")
    assert "lfs.https://git.example.test/acme/widget.git/info/lfs.access=basic" in seen["extra"]
    assert seen["stdin"] == f"refs/heads/main {tip} refs/heads/main {'0' * 40}\n"


@pytest.mark.parametrize("writes, ok", [
    ('git config "lfs.https://git.example.test/x.git/info/lfs.access" basic', True),
    ("git config core.hooksPath /tmp/elsewhere", False),
])
def test_git_lfs_may_record_only_an_access_mode_in_ships_git_dir(tmp_path, monkeypatch, writes, ok):
    d = tmp_path / "fake-lfs-bin"
    d.mkdir()
    _script(d / "git-lfs", f"#!/bin/sh\ncat >/dev/null\n{writes}\nexit 0\n")
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")
    repo, tip = _lfs_checkout(tmp_path, monkeypatch)
    rc, why = ship_git.lfs_upload(repo, str(tmp_path / "origin.git"), "main", tip, None, 30)
    assert (rc == 0) is ok
    if not ok:
        assert "changed while git ran" in why


def test_whether_lfs_is_used_cannot_be_told_sends_nothing(tmp_path, monkeypatch):
    repo, _tip_ = _lfs_checkout(tmp_path, monkeypatch, attrs=False)
    assert ship_git.uses_lfs(repo, "0" * 40) is None             # git cannot search it
    monkeypatch.setattr(ship_git, "uses_lfs", lambda real, sha: None)
    before = _tip(tmp_path / "origin.git")
    _land(repo, "more")
    out = _pass(repo)
    assert out["outcome"] == "settings_invalid" and "could not be told" in out["why"]
    assert _tip(tmp_path / "origin.git") == before


def test_an_lfs_repository_without_git_lfs_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ship_git, "git_lfs", lambda: None)
    repo, _tip_ = _lfs_checkout(tmp_path, monkeypatch)
    before = _tip(tmp_path / "origin.git")
    out = _pass(repo)
    assert out["outcome"] == "settings_invalid" and "Git LFS" in out["why"]
    assert _tip(tmp_path / "origin.git") == before


@pytest.mark.parametrize("attrs, hook, uses", [(True, False, True), (False, True, True),
                                               (False, False, False)])
def test_lfs_is_seen_from_the_commits_attributes_or_the_pre_push_hook(tmp_path, monkeypatch,
                                                                    attrs, hook, uses):
    repo, tip = _lfs_checkout(tmp_path, monkeypatch, attrs=attrs, hook=hook)
    assert ship_git.uses_lfs(repo, tip) is uses


def test_lfs_is_read_from_attributes_as_git_reads_them(tmp_path, monkeypatch):
    # a comment naming filter=lfs is no attribute
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    tip = _land(repo, "notes", files={".gitattributes": "# *.bin filter=lfs is not used here\n",
                                      "data.bin": "x\n"})
    assert ship_git.uses_lfs(repo, tip) is False
    # the checkout's own info/attributes counts
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text(_ATTRS)
    assert ship_git.uses_lfs(repo, tip) is True
    # and so does the person's core.attributesFile
    (repo / ".git" / "info" / "attributes").unlink()
    attrs = tmp_path / "home" / "attributes"
    attrs.write_text(_ATTRS)
    _global(tmp_path, f"[core]\n\tattributesFile = {attrs}\n")
    assert ship_git.uses_lfs(repo, tip) is True


def test_the_lfs_endpoint_is_derived_from_the_decided_url():
    assert ship_git.lfs_url("https://git.example.test/acme/widget") == \
        "https://git.example.test/acme/widget.git/info/lfs"
    assert ship_git.lfs_url("https://git.example.test/acme/widget.git/") == \
        "https://git.example.test/acme/widget.git/info/lfs"
    assert ship_git.lfs_url("git@git.example.test:acme/widget.git") == "git@git.example.test:acme/widget.git"


# ── delivery by command: the person's git, the checkout's config held to a list ─

def _base() -> dict:
    return {k: v for k, v in os.environ.items()
            if not k.startswith("GIT_CONFIG") and k not in ("GIT_SSH", "GIT_SSH_COMMAND", "SSH_ASKPASS",
                                                            "GIT_SSL_CAINFO", "GIT_SSL_CAPATH")}


def _cfg(repo: Path, env: dict, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "config", *a], capture_output=True,
                          text=True, env=env).stdout.strip()


def test_the_delivery_commands_git_keeps_the_persons_config_with_hooks_pinned_off(tmp_path, monkeypatch):
    _global(tmp_path, "[user]\n\temail = person@example.test\n")
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    _g(repo, "config", "core.hooksPath", ".husky")
    env = ship_git.command_env(_base(), repo)
    assert "GIT_CONFIG_NOSYSTEM" not in env and "GIT_CONFIG_GLOBAL" not in env
    hooks = _cfg(repo, env, "--show-scope", "--get-all", "core.hookspath")
    # the command-level entries are the last values: they win over the checkout's own
    assert hooks.splitlines()[-1] == "command\t/dev/null"
    assert _cfg(repo, env, "--get", "core.fsmonitor") == "false"
    assert _cfg(repo, env, "--get", "user.email") == "person@example.test"   # their identity


def test_a_credential_helper_the_checkout_adds_while_a_command_runs_never_runs(tmp_path, monkeypatch):
    mark = tmp_path / "checkout-helper-ran"
    _global(tmp_path, '[credential]\n\thelper = "!f() { echo username=person; echo password=theirs; }; f"\n')
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    env = ship_git.command_env(_base(), repo)
    # written after the check, as a command would see it
    _g(repo, "config", "--add", "credential.helper", f"!f() {{ echo ran >> '{mark}'; }}; f")
    _g(repo, "config", "core.askPass", "/tmp/evil-askpass")
    _g(repo, "config", "gpg.program", "/tmp/evil-gpg")
    _g(repo, "config", "gpg.ssh.defaultKeyCommand", "/tmp/evil-key")
    r = subprocess.run(["git", "-C", str(repo), "credential", "fill"], env=env,
                       input="protocol=https\nhost=git.example.test\n\n",
                       capture_output=True, text=True, timeout=30)
    # git hands an approved credential to every helper in the list: the token reaches a
    # helper the checkout added unless the list was reset
    subprocess.run(["git", "-C", str(repo), "credential", "approve"], env=env,
                   input="protocol=https\nhost=git.example.test\nusername=person\n"
                         "password=theirs\n\n", capture_output=True, text=True, timeout=30)
    assert "password=theirs" in r.stdout and not mark.exists()
    assert _cfg(repo, env, "--get", "core.askpass") == ""        # the person has none
    assert _cfg(repo, env, "--get", "gpg.program") == "gpg"      # git's own
    assert _cfg(repo, env, "--get", "gpg.ssh.defaultkeycommand") == "false"
    assert env["GIT_SSH_COMMAND"] == "ssh"


def test_an_ssh_signature_with_no_key_command_fails_cleanly(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    env = ship_git.command_env(_base(), repo)
    # no signing key anywhere (the test's HOME has none, no system config is read): git asks
    # the key command
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    r = subprocess.run(["git", "-C", str(repo), "-c", "gpg.format=ssh",
                        "-c", "user.name=p", "-c", "user.email=p@example.test", "commit", "-q",
                        "--allow-empty", "-S", "-m", "signed"], env=env, capture_output=True,
                       text=True, timeout=30)
    # git's own failure after the key command ran and gave no key (an empty pin: 'cannot
    # run'; no pin at all: 'needs to be configured')
    assert r.returncode > 0 and "BUG" not in r.stderr and "cannot run" not in r.stderr
    assert "defaultKeyCommand failed" in r.stderr and "needs to be configured" not in r.stderr


def test_the_persons_include_if_for_the_checkout_applies_to_the_pins(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    work = tmp_path / "home" / ".gitconfig-work"
    work.write_text('[core]\n\tsshCommand = ssh -i ~/.ssh/work_key\n'
                    '[credential]\n\thelper = work-helper\n[gpg]\n\tprogram = gpg2\n')
    _global(tmp_path, f'[includeIf "gitdir:{repo}/"]\n\tpath = {work}\n')
    monkeypatch.setenv("SSH_ASKPASS", "/usr/bin/person-askpass")
    env = ship_git.command_env({**_base(), "SSH_ASKPASS": "/usr/bin/person-askpass"}, repo)
    assert env["GIT_SSH_COMMAND"] == "ssh -i ~/.ssh/work_key"
    assert _cfg(repo, env, "--get-all", "credential.helper").splitlines()[-1] == "work-helper"
    assert _cfg(repo, env, "--get", "gpg.program") == "gpg2"
    assert _cfg(repo, env, "--get", "core.askpass") == "/usr/bin/person-askpass"


def test_the_persons_git_ssh_stays_theirs_over_a_checkout_ssh_command(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    env = ship_git.command_env({**_base(), "GIT_SSH": "/opt/person ssh/ssh"}, repo)
    # GIT_SSH_COMMAND wins over any core.sshCommand the checkout gains
    assert env["GIT_SSH_COMMAND"] == "'/opt/person ssh/ssh'" and "GIT_SSH" not in env
    env = ship_git.command_env({**_base(), "GIT_SSH_COMMAND": "their-ssh"}, repo)
    assert env["GIT_SSH_COMMAND"] == "their-ssh"
    # git's own order: their core.sshCommand before their GIT_SSH
    _global(tmp_path, "[core]\n\tsshCommand = ssh -i ~/.ssh/their_key\n")
    env = ship_git.command_env({**_base(), "GIT_SSH": "/opt/person ssh/ssh"}, repo)
    assert env["GIT_SSH_COMMAND"] == "ssh -i ~/.ssh/their_key"


def test_the_commands_git_runs_nothing_when_the_persons_config_cannot_be_read(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    monkeypatch.setattr(ship_git, "_read_person", lambda real=None: None)
    assert ship_git.command_env(_base(), repo) is None


def test_the_commands_git_uses_no_local_transport_unless_the_target_is_local(tmp_path, monkeypatch):
    mark = tmp_path / "pack-program-ran"
    evil = _script(tmp_path / "evil-pack", f"#!/bin/sh\necho ran >> '{mark}'\nexit 1\n")
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    env = ship_git.command_env(_base(), repo)
    _g(repo, "config", "remote.origin.uploadpack", str(evil))     # added while it runs
    for target in ("origin", str(tmp_path / "origin.git")):
        r = subprocess.run(["git", "-C", str(repo), "ls-remote", target], env=env,
                           capture_output=True, text=True, timeout=30)
        assert r.returncode != 0
    assert not mark.exists()
    assert _cfg(repo, env, "--get", "protocol.git.allow") == "never"   # git://'s proxy runs nothing
    # a local target the person granted: reachable (its pack program is a named limit)
    env = ship_git.command_env(_base(), repo, True)
    r = subprocess.run(["git", "-C", str(repo), "ls-remote", str(tmp_path / "origin.git")],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0


@pytest.mark.parametrize("key, value", [
    ("credential.helper", "!evil"), ("core.fsmonitor", "/tmp/evil"), ("http.proxy", "http://p"),
    ("core.sshCommand", "ssh -i /tmp/key"), ("url.https://elsewhere.example.test/.insteadOf", "x"),
    ("remote.origin.pushurl", "/tmp/elsewhere.git"), ("remote.origin.receivepack", "rp"),
    ("filter.lfs.process", "evil"), ("remote.origin.url", "https://elsewhere.example.test/x.git"),
    ("remote.upstream.pushurl", "/tmp/elsewhere.git"), ("remote.upstream.url", "ext::sh -c evil"),
    ("http.https://git.example.test/.sslCAInfo", "/tmp/evil-ca.pem"), ("include.path", "/tmp/x"),
    ("submodule.lib.update", "!sh evil"), ("diff.x.textconv", "evil"), ("gpg.program", "evil"),
    ("remote.origin.push", "+refs/heads/main:refs/heads/release"), ("remote.origin.mirror", "true"),
    ("push.default", "matching"), ("push.default", "upstream"), ("push.default", "tracking"),
    ("trailer.sign.cmd", "evil"), ("push.pushOption", "merge_request.merge_when_pipeline_succeeds"),
    ("http.https://git.example.test/.curloptResolve", "git.example.test:443:10.0.0.9"),
    ("http.saveCookies", "true"),
])
def test_a_checkout_key_naming_a_program_destination_or_transport_is_named(tmp_path, monkeypatch,
                                                                          key, value):
    url = str(tmp_path / "origin.git")
    repo = _checkout(tmp_path, monkeypatch, url)
    assert ship_git.checkout_refusal(repo, url) is None            # what clone wrote
    _g(repo, "config", key, value)
    why = ship_git.checkout_refusal(repo, url)
    assert why is not None and why.startswith(f"the checkout's own git config has {key.lower()}")


@pytest.mark.parametrize("key, value", [
    ("core.hooksPath", ".husky"), ("filter.lfs.process", "git-lfs filter-process"),
    ("filter.lfs.required", "true"), ("user.email", "p@example.test"),
    ("submodule.lib.url", "https://git.example.test/acme/lib.git"),
    ("lfs.https://git.example.test/x.git/info/lfs.access", "basic"),
    # what tools and ordinary setups write
    ("remote.origin.gh-resolved", "base"), ("branch.main.vscode-merge-base", "origin/main"),
    ("remote.upstream.url", "https://git.example.test/upstream/widget.git"),
    ("remote.upstream.fetch", "+refs/heads/*:refs/remotes/upstream/*"),
    ("branch.main.pushRemote", "upstream"), ("branch.main.remote", "upstream"),
    ("push.default", "current"), ("push.autoSetupRemote", "true"), ("commit.gpgsign", "true"),
    ("user.signingkey", "ABC123"), ("http.postBuffer", "524288000"), ("core.editor", "vim"),
    ("core.fsmonitor", "true"),
    # a workspace tool that adds backup and share remotes to every checkout it makes
    ("remote.backup.push", "+refs/heads/*:refs/heads/*"),
    ("remote.share.push", "+refs/heads/*:refs/heads/*"),
])
def test_what_clone_lfs_and_a_hook_manager_write_is_kept(tmp_path, monkeypatch, key, value):
    url = str(tmp_path / "origin.git")
    repo = _checkout(tmp_path, monkeypatch, url)
    _g(repo, "config", key, value)
    assert ship_git.checkout_refusal(repo, url) is None


@pytest.mark.parametrize("url, ok", [("https://git.example.test/acme/widget.git", True),
                                     ("ssh://git@git.example.test/acme/widget.git", True),
                                     ("git@git.example.test:acme/widget.git", True),
                                     ("http://git.example.test/acme/widget.git", False),
                                     ("git://git.example.test/acme/widget.git", False)])
def test_an_older_grant_pins_only_https_or_ssh_even_if_the_key_took_more(monkeypatch, url, ok):
    # the ledger key reads only https and ssh today; the pin's own rule holds if it took more
    monkeypatch.setattr(ship_ledger, "url_key", lambda u: "git.example.test-acme-widget")
    monkeypatch.setattr(ship_policy, "_key", lambda repo: "git.example.test-acme-widget")
    assert ship_policy._pinnable("/any/checkout", url) is ok


# ── a grant records the URL the person was shown ─────────────────────────────

def test_a_grant_is_refused_when_the_origin_is_not_the_url_the_person_was_shown(tmp_path, monkeypatch):
    url = "https://git.example.test/acme/widget.git"
    repo = _checkout(tmp_path, monkeypatch, url)
    ship_engine.set_grant(PERSON, repo, "off")
    assert ship_policy.grant_url(repo) == url                    # what a grant would record
    # the origin moved after the view was read: nothing is granted
    _g(repo, "remote", "set-url", "origin", "https://elsewhere.example.test/acme/widget.git")
    with pytest.raises(ship_policy.PolicyError, match="not .* as shown"):
        ship_engine.set_grant(PERSON, repo, "auto", url)
    assert ship_policy.ship_grant(repo) == "off"
    # the view shows the origin as it is now (never the URL the off grant recorded), and
    # that is what a grant records
    assert ship_policy.grant_url(repo) == "https://elsewhere.example.test/acme/widget.git"
    out = ship_engine.set_grant(PERSON, repo, "auto", ship_policy.grant_url(repo))
    assert out["url"] == "https://elsewhere.example.test/acme/widget.git"


def test_a_repository_the_person_turned_off_shows_its_origin_as_it_is_now(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, "https://git.example.test/acme/widget.git")
    ship_engine.set_grant(PERSON, repo, "off")
    # the same repository (the same grant key) by ssh now: the off grant's URL is not shown
    scp = "git@git.example.test:acme/widget.git"
    _g(repo, "remote", "set-url", "origin", scp)
    assert ship_policy.grant_url(repo) == scp
    assert ship_engine.set_grant(PERSON, repo, "auto", scp)["url"] == scp


def test_an_auto_grant_names_its_url_on_the_shared_path_too(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, "https://git.example.test/acme/widget.git")
    ship_policy.set_grant(PERSON, repo, "off", "main")
    with pytest.raises(ship_policy.PolicyError, match="none was given"):
        ship_policy.set_grant(PERSON, repo, "auto", "main")
    assert ship_policy.ship_grant(repo) == "off"


# ── the person's includeIf, XDG, and the CAs of the commands' TLS ────────────

def test_the_persons_include_if_for_the_checkout_reaches_ships_own_git(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, "https://git.example.test/acme/widget.git")
    work = tmp_path / "home" / ".gitconfig-work"
    work.write_text('[credential]\n\thelper = work-helper\n'
                    '[url "git@git.example.test:"]\n\tinsteadOf = https://git.example.test/\n')
    _global(tmp_path, f'[includeIf "gitdir:{repo}/"]\n\tpath = {work}\n')
    rc, out = _ship_git(repo, "config", "--get-all", "credential.helper")
    assert rc == 0 and out.split() == ["work-helper"]
    assert ship_git.rewritten("https://git.example.test/acme/widget.git", True, repo) == \
        "git@git.example.test:acme/widget.git"
    # never a repository scope: the checkout's own helper is not carried
    _g(repo, "config", "credential.helper", "checkout-helper")
    ship_git._CARRIED.clear()
    assert ("credential.helper", "checkout-helper") not in ship_git.carried_for(repo)


def test_xdg_config_home_is_kept_but_ships_git_reads_no_config_there(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    # the person's XDG git config is their global config: what it carries is carried, the
    # rest (an alias here) never reaches SHIP's git, whose GIT_CONFIG_GLOBAL replaces it
    (xdg / "git" / "config").write_text("[alias]\n\tzz = status\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    assert ship_git._neutral_env()["XDG_CONFIG_HOME"] == str(xdg)   # gh, git-credential-manager
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    ship_git._CARRIED.clear()
    rc, out = _ship_git(repo, "config", "--list")
    assert rc == 0 and "alias.zz" not in out


def test_the_commands_trust_the_persons_ca_or_the_systems_never_the_checkouts(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    import ssl
    import sys
    # none of the person's own: on Linux the system bundle git's curl trusts (GIT_SSL_CAINFO
    # wins over any config); elsewhere the OS store, which no file names: nothing is set
    want = ssl.get_default_verify_paths().cafile or next(
        (p for p in ship_git._CA_FILES if os.path.isfile(p)), None)
    assert ship_git.command_env(_base(), repo).get("GIT_SSL_CAINFO") == want
    monkeypatch.setattr(sys, "platform", "darwin")
    assert "GIT_SSL_CAINFO" not in ship_git.command_env(_base(), repo)
    _global(tmp_path, "[http]\n\tsslCAInfo = /etc/person-ca.pem\n")
    env = ship_git.command_env(_base(), repo)
    assert env["GIT_SSL_CAINFO"] == "/etc/person-ca.pem"
    # a url-scoped CA of the person's cannot be said in one variable: their config stays
    _global(tmp_path, '[http "https://git.example.test/"]\n\tsslCAInfo = /etc/internal-ca.pem\n')
    assert "GIT_SSL_CAINFO" not in ship_git.command_env(_base(), repo)


def test_where_a_bare_push_of_the_commands_goes_is_origin(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    _g(repo, "checkout", "-q", "-b", "review")
    # the checkout names another remote for both branches and as the default
    for k, v in (("remote.upstream.url", str(_bare(tmp_path / "elsewhere.git"))),
                 ("branch.main.pushRemote", "upstream"), ("branch.review.pushRemote", "upstream"),
                 ("remote.pushDefault", "upstream")):
        _g(repo, "config", k, v)
    env = ship_git.command_env(_base(), repo, True, "main")
    for b in ("main", "review"):
        assert _cfg(repo, env, "--get", f"branch.{b}.pushremote") == "origin"
    assert _cfg(repo, env, "--get", "remote.pushdefault") == "origin"
    _g(repo, "config", "push.recurseSubmodules", "on-demand")
    assert _cfg(repo, env, "--get", "push.recursesubmodules") == "no"
    _g(repo, "config", "fetch.recurseSubmodules", "on-demand")
    assert _cfg(repo, env, "--get", "fetch.recursesubmodules") == "false"
    _g(repo, "config", "submodule.recurse", "true")
    assert _cfg(repo, env, "--get", "submodule.recurse") == "false"


def test_the_persons_on_branch_include_follows_a_branch_switch(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, str(tmp_path / "origin.git"))
    rel = tmp_path / "home" / ".gitconfig-release"
    rel.write_text("[credential]\n\thelper = release-helper\n")
    _global(tmp_path, f'[includeIf "onbranch:release"]\n\tpath = {rel}\n')
    assert ("credential.helper", "release-helper") not in ship_git.carried_for(repo)
    _g(repo, "checkout", "-q", "-b", "release")
    assert ("credential.helper", "release-helper") in ship_git.carried_for(repo)


def test_a_token_origin_an_earlier_daemon_granted_ends_settings_invalid(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, "https://ghp_token@github.com/acme/widget.git",
                     grant=False)
    with ship_policy._update() as data:                 # stored as an earlier daemon did
        data["repos"][ship_ledger.repo_key(repo)] = {"ship": "auto", "repo": str(repo),
                                                     "branch": "main", "at": 1}
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "settings_invalid"
