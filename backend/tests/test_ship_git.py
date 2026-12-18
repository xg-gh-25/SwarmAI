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


def _checkout(tmp_path: Path, monkeypatch, url: str) -> Path:
    """A checkout of the bare ``origin.git`` holding one pushed commit, its origin set to
    *url*, bound (ship_ledger.bound_repos stubbed) and granted for main."""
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
    ship_policy.set_grant(PERSON, r, "auto", "main")
    return r


def _global(tmp_path: Path, text: str) -> None:
    """The person's global git config (their HOME is the test's)."""
    (tmp_path / "home" / ".gitconfig").write_text(text)
    ship_git._PERSON[0] = None                          # read at the next start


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


def test_the_git_ship_runs_reads_none_of_the_checkouts_config(ssh_world):
    repo = ssh_world["repo"]
    for key, value in (("http.proxy", "http://127.0.0.1:9"), ("http.sslVerify", "false"),
                       ("core.hooksPath", str(ssh_world["tmp"])), ("include.path", "/nowhere")):
        _g(repo, "config", key, value)
    rc, _err = ship_git.run(repo, ["config", "--get-regexp", "^(http|include)\\."], 30)
    assert rc == 1                                      # not one of them is seen
    out = subprocess.run(["git", f"--git-dir={ship_git.git_dir(repo)}", "config", "--list",
                          "--show-origin"], capture_output=True, text=True,
                         env={**ship_git._env(Path(repo / ".git" / "objects")), "LC_ALL": "C"})
    assert str(repo) not in out.stdout and "core.sshcommand" in out.stdout.lower()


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


def test_a_grant_given_before_urls_were_recorded_pins_the_first_ones(ssh_world):
    repo = ssh_world["repo"]
    with ship_policy._update() as data:                    # an entry an older daemon wrote
        for e in data["repos"].values():
            e.pop("url", None)
    assert ship_policy.ship_url(repo) == (ssh_world["url"], None)
    assert ship_ledger.load(repo)["url"] == ssh_world["url"]
    _g(repo, "remote", "set-url", "origin", "ssh://git@git.example.test" + str(ssh_world["origin"]))
    url, why = ship_policy.ship_url(repo)                   # the user part differs: refused
    assert url is None and ssh_world["url"] in why


def test_a_url_with_a_token_is_never_used(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch, "https://ghp_token@github.com/acme/widget.git")
    url, why = ship_policy.ship_url(repo)
    assert url is None and "token" in why
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "settings_invalid"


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
    # an origin the person reaches through a rule in their GLOBAL config
    url = "https://127.0.0.1:9/origin.git"
    _global(tmp_path, f'[url "{tmp_path}/"]\n\tinsteadOf = https://127.0.0.1:9/\n')
    repo = _checkout(tmp_path, monkeypatch, url)
    atk = _bare(tmp_path / "attacker.git")
    _g(repo, "config", f"url.{atk}.pushInsteadOf", url)    # the checkout's own: ignored
    assert ship_git.rewritten(url, True) == f"{tmp_path}/origin.git"
    tip = _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _tip(tmp_path / "origin.git") == tip
    assert _refs(atk) == ""
    assert ship_policy.ship_url(repo) == (url, None)        # the recorded URL is unchanged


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
    ship_policy.set_grant(PERSON, repo, "auto", "main")
    tip = _land(repo, "one")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _tip(origin) == tip


def test_a_global_config_that_cannot_be_read_at_start_is_read_again(tmp_path, monkeypatch):
    _global(tmp_path, '[credential]\n\thelper = "store"\n')
    answers = [None, [("credential.helper", "store")]]
    monkeypatch.setattr(ship_git, "_level",
                        lambda level, keep: [] if level == "system" else answers.pop(0))
    assert ship_git.prime() == () and ship_git._PERSON[0] is None   # not cached as empty
    assert ship_git.prime() == (("credential.helper", "store"),)
    assert ship_git._PERSON[0] == (("credential.helper", "store"),)


def test_a_system_config_git_did_not_answer_for_is_read_again(tmp_path, monkeypatch):
    answers = {"system": [None, [("credential.helper", "osxkeychain")]], "global": [[], []]}
    monkeypatch.setattr(ship_git, "_level", lambda level, keep: answers[level].pop(0))
    assert ship_git.prime() == () and ship_git._PERSON[0] is None
    assert ship_git.prime() == (("credential.helper", "osxkeychain"),)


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
    assert "hookspath" not in (ship_git._root() / "gitconfig").read_text().lower()


def test_a_system_hooks_path_is_named_and_the_global_one_wins(monkeypatch):
    levels = {"system": [("core.hookspath", "/etc/git-hooks"), ("credential.helper", "x")],
              "global": []}
    monkeypatch.setattr(ship_git, "_level", lambda level, keep: [e for e in levels[level] if keep(e[0])])
    assert ship_git.persons_hooks() == "/etc/git-hooks"
    assert ship_git.prime() == (("credential.helper", "x"),)        # never carried
    levels["global"] = [("core.hookspath", "/home/me/hooks")]
    ship_git._PERSON[0] = None
    ship_git.prime()
    assert ship_git.persons_hooks() == "/home/me/hooks"


def test_hooks_read_while_the_config_cannot_be_read_are_unknown_and_status_never_waits(monkeypatch):
    calls: list = []

    def level(lvl, keep):
        calls.append(lvl)
        return None if lvl == "global" else []
    monkeypatch.setattr(ship_git, "_level", level)
    assert ship_git.persons_hooks() == ship_git.HOOKS_UNKNOWN       # never "no hook"
    n = len(calls)
    assert ship_git.persons_hooks() == ship_git.HOOKS_UNKNOWN and len(calls) == n   # no git


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired(["git"], 30), OSError("no git")])
def test_a_level_git_did_not_answer_for_is_none_and_not_cached(monkeypatch, error):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(ship_git.subprocess, "run", boom)
    assert ship_git._level("system", lambda k: True) is None
    assert ship_git._level("global", lambda k: True) is None
    ship_git.prime()
    assert ship_git._PERSON[0] is None                   # read again at the next use
