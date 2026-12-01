"""The Feature Map sandbox's caller key reaches only the sandbox's own loopback services.

A SwarmAI backend in a replay refuses a write without a caller key, and a target's setup
lines are plain ``curl`` argvs (``.swarmai/features/targets/app.yaml``). The sandbox adds
its key to such a line itself, from a header file (``-H @file``: the key is never on a
command line), and only when every URL of the line is http(s) to 127.0.0.1, localhost or
[::1] on a port this sandbox chose, with no redirect following, no proxy and no option
the sandbox does not know. Anything else runs exactly as written, without the key.
"""
from __future__ import annotations

import http.server
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from core.feature_map.sandbox import CALLER_KEY_HEADER, Sandbox, curl_with_key, header_file

HDR = "/sb/caller-key.header"


def _with(argv, ports=(41001,)):
    return curl_with_key(argv, HDR, set(ports))


def test_a_loopback_setup_line_gets_the_key_from_a_file():
    for argv in (
        ["curl", "-sf", "-X", "PUT", "http://127.0.0.1:41001/api/system/onboarding-complete"],
        ["curl", "-sf", "-X", "POST", "-H", "content-type: application/json", "-d",
         '{"method": "bedrock_api_key"}', "http://127.0.0.1:41001/api/system/auth-method"],
        ["curl", "--silent", "--request=POST", "http://localhost:41001/api/x"],
        ["/usr/bin/curl", "-sSfXPOST", "http://[::1]:41001/api/x"],
        ["curl", "--url", "http://127.0.0.1:41001/api/x", "-o", "/dev/null", "-w", "%{http_code}"],
        ["curl", "-sfG", "-b", "c=1", "-F", "f=@x.txt", "http://127.0.0.1:41001/api/upload"],
    ):
        out = _with(argv)
        # -q first: curl reads no config file that could turn on redirects or add a URL
        assert out[0] == argv[0] and out[1:6] == ["-q", "--noproxy", "*", "-H", "@" + HDR], argv
        assert out[6:] == argv[1:], argv


@pytest.mark.parametrize("argv", [
    ["curl", "-sf", "-X", "POST", "https://example.com/api/x"],             # another host
    ["curl", "-sf", "http://169.254.169.254/latest/meta-data/"],
    ["curl", "-sf", "http://127.0.0.1:41002/api/x"],                         # not a sandbox port
    ["curl", "-sf", "http://127.0.0.1/api/x"],                               # no port named
    ["curl", "-sf", "http://127.0.0.1:41001/a", "https://example.com/b"],    # one URL elsewhere
    ["curl", "-sfL", "http://127.0.0.1:41001/redirects"],                    # follows redirects
    ["curl", "--location", "http://127.0.0.1:41001/redirects"],
    ["curl", "-x", "http://proxy:3128", "http://127.0.0.1:41001/api/x"],     # through a proxy
    ["curl", "-K", "other.cfg", "http://127.0.0.1:41001/api/x"],             # another config
    ["curl", "--next", "http://127.0.0.1:41001/a"],                          # unknown option
    ["curl", "example.com"],                                                 # no scheme
    ["curl", "-sf"],                                                         # no URL at all
    ["curl", "-H", f"{CALLER_KEY_HEADER}: chosen", "http://127.0.0.1:41001/x"],  # its own key
    ["wget", "http://127.0.0.1:41001/api/x"],                                # not curl
    ["sh", "-c", "curl -X POST http://127.0.0.1:41001/api/x"],
])
def test_no_key_for_another_host_or_a_redirect(argv):
    assert _with(argv) == argv


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: list = []
    redirect_to: int | None = None          # /redirect answers 302 to this port

    def _answer(self):
        type(self).seen.append((self.server.server_address[1], self.headers.get(CALLER_KEY_HEADER)))
        if self.path == "/redirect" and type(self).redirect_to:
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{type(self).redirect_to}/landed")
        else:
            self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_PUT = do_POST = _answer

    def log_message(self, *_a):
        pass


def _server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")
def test_curl_sends_the_key_only_to_the_sandbox_port(tmp_path):
    """Real curl, run by the sandbox: the sandbox's own service gets the key; another
    loopback service of the machine (a port the sandbox did not choose) gets none."""
    ours, theirs = _server(), _server()
    _Recorder.seen = []
    try:
        root = tmp_path / "repo"
        root.mkdir()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        with Sandbox(root) as sb:
            key = sb.person_key
            assert not (sb.dir / "home" / ".curlrc").exists()      # no key for every curl
            hdr = header_file(sb.dir)
            assert hdr.read_text() == f"{CALLER_KEY_HEADER}: {key}\n"
            sb.ports["api"] = ours.server_address[1]
            env = {"PATH": "/usr/bin:/bin", "HOME": str(sb.dir / "home")}
            for port in (ours.server_address[1], theirs.server_address[1]):
                argv = ["curl", "-sf", "-X", "PUT", f"http://127.0.0.1:{port}/api/x"]
                proc = sb.popen(argv, cwd=sb.dir, env=env)
                assert proc.wait(timeout=20) == 0
                assert not any(key in a for a in proc.args)       # never on the command line
        assert (ours.server_address[1], key) in _Recorder.seen
        assert (theirs.server_address[1], None) in _Recorder.seen
        assert all(k is None for p, k in _Recorder.seen if p == theirs.server_address[1])
    finally:
        ours.shutdown()
        theirs.shutdown()


@pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")
def test_a_curlrc_the_target_planted_cannot_send_the_key_on(tmp_path):
    """A service of the target can write the sandbox HOME (and its env can point CURL_HOME
    anywhere): a .curlrc there with ``location`` would make curl follow the sandbox port's
    redirect to another host and resend every -H header. The key's line reads no config."""
    ours, theirs = _server(), _server()
    _Recorder.seen = []
    _Recorder.redirect_to = theirs.server_address[1]
    try:
        root = tmp_path / "repo"
        root.mkdir()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        with Sandbox(root) as sb:
            home = sb.dir / "home"
            (home / ".curlrc").write_text("location\n")
            sb.ports["api"] = ours.server_address[1]
            env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "CURL_HOME": str(home)}
            proc = sb.popen(["curl", "-s", "-X", "POST", f"http://127.0.0.1:{ours.server_address[1]}/redirect"],
                            cwd=sb.dir, env=env)
            assert proc.wait(timeout=20) == 0
            key = sb.person_key
        assert (ours.server_address[1], key) in _Recorder.seen
        assert all(port != theirs.server_address[1] for port, _ in _Recorder.seen), _Recorder.seen
    finally:
        _Recorder.redirect_to = None
        ours.shutdown()
        theirs.shutdown()


@pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")
def test_a_setup_line_without_the_key_says_why_in_its_log(tmp_path):
    """A curl line the sandbox leaves without its key would fail on the replay backend's
    401 with a bare "exited 22": its step log names why the key was withheld."""
    from core.feature_map.files import Target
    from core.feature_map.sandbox import SandboxError
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    with Sandbox(root) as sb:
        sb.ports["api"] = 1                       # closed: every curl here fails fast
        target = Target(id="app", kind="web")
        for label, argv in (("redirects", ["curl", "-sfL", "http://127.0.0.1:1/x"]),
                            ("keyed", ["curl", "-sf", "-X", "PUT", "http://127.0.0.1:1/x"])):
            with pytest.raises(SandboxError):
                sb._run(argv, target, "launch failed", label)
        sb.close_logs()
        withheld = sb.log_path("app-redirects.log").read_text()
        assert "runs without the sandbox's caller key: the sandbox does not know the option -L" in withheld
        assert "caller key" not in sb.log_path("app-keyed.log").read_text()
        assert sb.person_key not in withheld
