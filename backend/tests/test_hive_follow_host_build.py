"""Every Hive follows the Host's own build, by one rule, with nobody doing it by hand.

No AWS, docker or network: every boundary is a fake (S3 bucket, ECR, GitHub release, the
container tool, hive/release.sh and build_image.sh as small scripts that record what they got).

Questions:
- is an SSH machine at the Host's version on another build updated by the carrier's follow,
  one on the Host's build left alone, and each target tried once (one rule with EC2);
- does an SSH machine's update fetch the package of the Host's build, strict at its version;
- does a Host with a source checkout at its build, when nobody published the package, build it
  with hive/release.sh --no-upload (no AWS variables, never --with-live-ddd) and upload it
  through the session it was given (the Settings account's);
- does a Host on a released build build nothing (package or image) and create no repository;
- is the checkout of a desktop bundle found from its BUILD_SOURCE.json, and only a real one;
- does a Host that cannot build (no checkout, a checkout at another build, Windows, no bash,
  a failed release.sh) say why in BuildPackageMissing (final), once: no second build of that
  target, and the idle loop leaves a Hive at its version alone for it;
- does a Hive at an older version still follow the version's published package, its card
  saying it runs another build than the Host's and why;
- does Elastic Workers get the image of the Host's build pushed to the account's private ECR
  repository (created, logged in with a token on stdin, pushed by the package's own
  build_image.sh), the setting pointed at it, and the runtime moved to it; and keep its image,
  saying why once, when it cannot (no container tool, a China region, ECR refused, no package);
- is a repository the person chose never replaced, and a setting SwarmAI made given back to
  the released image once that holds the build;
- does update-hive report success only when the Hive reports the Host's build, the Hive's
  error otherwise, and does the fleet say whether each Hive is on the Host's build.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tarfile
import types
from pathlib import Path

import httpx
import pytest

import config
from core import build_identity as bi
from hive import agentcore_provisioner as _ep  # noqa: F401 — imported before a test patches httpx.AsyncClient
from hive import host_artifacts as ha
from hive import provisioner as prov

#: the real one (conftest pins it to None for every test)
_REAL_SOURCE_ROOT = bi.source_root
_REAL_ASYNC_CLIENT = httpx.AsyncClient
_REAL_TOOL = bi._tool()

VERSION = "9.9.9"
ACCOUNT = "123456789012"
REGION = "us-east-1"
BUCKET = f"swarmai-hive-{ACCOUNT}-{REGION}"
PKG_NAME = f"swarmai-hive-v{VERSION}-linux-arm64.tar.gz"
PKG_KEY = f"v{VERSION}/{PKG_NAME}"


def _ident(c: str) -> dict:
    d = {"commit": c * 40, "digest": c * 64}
    d["id"] = _REAL_TOOL.make_id(d["commit"], d["digest"])
    return d


HOST, OTHER, NEWER = _ident("a"), _ident("b"), _ident("c")


@pytest.fixture
def host_build():
    """This Host runs build HOST of VERSION (core/build_identity)."""
    bi._CACHE[:] = [True, HOST]
    return HOST


# ── fakes at the boundary ────────────────────────────────────────────────────

class _Bucket:
    def __init__(self, objs: dict):
        self.objects, self.puts = dict(objs), []

    def get_object(self, Bucket, Key, **kw):
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body, **kw):
        self.objects[Key] = Body
        self.puts.append(Key)

    def head_object(self, Bucket, Key, **kw):
        if Key not in self.objects:
            raise KeyError(Key)
        return {}


def _bucket_of(pkg: bytes, ident: dict) -> _Bucket:
    sha = hashlib.sha256(pkg).hexdigest()
    return _Bucket({PKG_KEY: pkg, f"v{VERSION}/checksums.txt": f"{sha}  {PKG_NAME}\n".encode(),
                    f"v{VERSION}/build.json": json.dumps({**ident, "package_sha256": sha}).encode()})


class _Session:
    """The Settings account's session: every client it gives is recorded."""

    def __init__(self, s3=None, ecr=None):
        self.s3, self.ecr, self.clients = s3, ecr, []

    def client(self, name, region_name=None, **kw):
        self.clients.append(name)
        return {"s3": self.s3, "ecr": self.ecr}[name]


def _github(monkeypatch, served: dict | None = None):
    """The GitHub release answers *served* ({path suffix: (status, body)}), else 404."""
    def handler(request: httpx.Request):
        for suffix, (status, body) in (served or {}).items():
            if request.url.path.endswith(suffix):
                return httpx.Response(status, content=body)
        return httpx.Response(404)
    monkeypatch.setattr(prov.httpx, "AsyncClient",
                        lambda **kw: _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kw))


def _sync(bucket: _Bucket, strict: bool, session=None):
    p = prov.HiveProvisioner.__new__(prov.HiveProvisioner)
    return asyncio.run(p._sync_release_to_s3(session or _Session(s3=bucket), BUCKET, VERSION, REGION, ACCOUNT,
                                             build=HOST, strict=strict))


def _syncs(bucket: _Bucket, strict: bool, times: int = 2, session=None) -> list:
    """*times* syncs in one event loop, each after the builds the one before started ended:
    what each returned, or the BuildPackageMissing it raised."""
    p = prov.HiveProvisioner.__new__(prov.HiveProvisioner)

    async def go():
        out = []
        for _ in range(times):
            try:
                out.append(await p._sync_release_to_s3(session or _Session(s3=bucket), BUCKET, VERSION, REGION,
                                                       ACCOUNT, build=HOST, strict=strict))
            except prov.BuildPackageMissing as e:
                out.append(e)
            await ha.settle()
        return out
    return asyncio.run(go())


def _package_tar(extra: dict | None = None) -> bytes:
    """A Hive package (tar.gz under its top directory) holding *extra* {relative path: text}."""
    buf = io.BytesIO()
    top = f"swarmai-hive-v{VERSION}-linux-arm64"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, text in {"VERSION": VERSION + "\n", **(extra or {})}.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{top}/{rel}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _fake_checkout(tmp_path: Path, monkeypatch, at: dict = HOST, fail: bool = False) -> tuple[Path, Path]:
    """A source checkout of build *at* whose hive/release.sh records how it was run and writes
    the package of that build into dist/ (or fails); this Host's build comes from it."""
    root = tmp_path / "checkout"
    (root / "hive").mkdir(parents=True)
    log = tmp_path / "release.log"
    body = (f'echo "ERROR: the frontend build failed" >&2; exit 3' if fail else
            f'python3 - "$@" <<\'PY\'\n'
            f'import hashlib, json, os, sys\n'
            f'v = sys.argv[-1]\n'
            f'os.makedirs("dist", exist_ok=True)\n'
            f'name = "swarmai-hive-v" + v + "-linux-arm64"\n'
            f'data = b"the package of the host build"\n'
            f'open("dist/" + name + ".tar.gz", "wb").write(data)\n'
            f'side = dict({json.dumps(at)}, version=v, package_sha256=hashlib.sha256(data).hexdigest())\n'
            f'open("dist/" + name + ".build.json", "w").write(json.dumps(side))\n'
            f'PY')
    script = root / "hive" / "release.sh"
    script.write_text(
        "#!/bin/bash\n"
        f"python3 -c 'import json, os, sys; open(sys.argv[1], \"a\").write(json.dumps({{\"argv\": sys.argv[2:], "
        f"\"aws\": sorted(k for k in os.environ if k.upper().startswith(\"AWS_\")), \"cwd\": os.getcwd()}}) + \"\\n\")' "
        f"{log} \"$@\"\n" + body + "\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    (root / ".gitignore").write_text("dist/\n")
    for cmd in (["init", "-q"], ["add", "-A"],
                ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "checkout"]):
        subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
    monkeypatch.setattr(bi, "source_root", lambda: root)
    monkeypatch.setattr(bi, "_tool", lambda: types.SimpleNamespace(
        compute=lambda r: {"id": at["id"]}, valid=_REAL_TOOL.valid, make_id=_REAL_TOOL.make_id))
    monkeypatch.setattr(prov, "_local_package_dirs", lambda: [root / "dist"])
    return root, log


def _runs(log: Path) -> list[dict]:
    return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []


# ── one rule: the SSH carrier's follow ───────────────────────────────────────

def test_ssh_machine_on_another_build_follows(monkeypatch):
    from core import hive_idle, swarm_out
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    rows = [{"id": "m-other", "name": "other", "status": "running", "version": "2.6.0"},
            {"id": "m-same", "name": "same", "status": "running", "version": "2.6.0"},
            {"id": "m-old", "name": "old", "status": "running", "version": "2.5.9"},
            {"id": "m-quiet", "name": "quiet", "status": "running", "version": "2.6.0"}]

    async def fake_rows():
        return [dict(r) for r in rows]
    monkeypatch.setattr(ssh, "_rows", fake_rows)
    monkeypatch.setattr(hive_idle, "_host_version", lambda: "2.6.0")
    build = {"id": HOST["id"]}

    async def host():
        return build["id"]
    monkeypatch.setattr(hive_idle, "_host_build", host)
    reports = {"m-other": OTHER["id"], "m-same": HOST["id"]}

    async def reported(hid):
        return (True, reports[hid]) if hid in reports else hive_idle._UNREAD   # m-quiet does not answer
    monkeypatch.setattr(hive_idle, "_reported_build", reported)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False: {})
    monkeypatch.setattr(hive_idle, "_lessons_by_hive", lambda: {})
    monkeypatch.setattr(swarm_out, "dispatch_in_flight", lambda *a, **k: False)

    async def idle(self):
        return {}
    monkeypatch.setattr(ssh.SshLocation, "sessions", idle)
    started: list = []

    async def claim(mid):
        pass

    async def update(mid, version):
        started.append(mid)
    monkeypatch.setattr(sp, "claim_update", claim)
    monkeypatch.setattr(sp, "release_update_claim", claim)
    monkeypatch.setattr(sp, "update", update)
    ssh._TRIED.clear()

    async def go():
        first = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        second = await ssh.SshCarrier().follow_host()
        build["id"] = NEWER["id"]                     # the Host is built again: a new target
        third = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        return first, second, third
    first, second, third = asyncio.run(go())
    assert sorted(first) == ["old", "other"]          # another build of the version is behind too
    assert second == []                               # once per target
    assert sorted(third) == ["old", "other", "same"]  # the Host's new build: the same one is behind

    # an update that asks to be tried again (the package was still being made) is not counted,
    # and no machine is updated while this Host makes its build's package
    async def later(mid, version):
        started.append(mid)
        return False
    monkeypatch.setattr(sp, "update", later)
    ssh._TRIED.clear()
    started.clear()
    rows[:] = [rows[0]]                               # only the one on another build

    async def again():
        first = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        ha._TASKS[("package", "2.6.0", build["id"])] = asyncio.ensure_future(asyncio.sleep(10))
        held = await ssh.SshCarrier().follow_host()
        ha._TASKS.pop(("package", "2.6.0", build["id"])).cancel()
        second = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        return first, held, second
    assert asyncio.run(again()) == (["other"], [], ["other"])
    ssh._TRIED.clear()


def test_ssh_follow_holds_an_expiring_refusal_until_it_runs_out(monkeypatch):
    """A machine refused for a reason that runs out (untracked files) is not tried while the
    reason lasts, and is tried again once it has run out."""
    from core import hive_idle, swarm_out
    from core.carriers import ssh
    from hive import ssh_provisioner as sp

    async def fake_rows():
        return [{"id": "m-other", "name": "other", "status": "running", "version": "2.6.0"}]
    monkeypatch.setattr(ssh, "_rows", fake_rows)
    monkeypatch.setattr(hive_idle, "_host_version", lambda: "2.6.0")

    async def host():
        return HOST["id"]
    monkeypatch.setattr(hive_idle, "_host_build", host)

    async def reported(hid):
        return (True, OTHER["id"])
    monkeypatch.setattr(hive_idle, "_reported_build", reported)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False: {})
    monkeypatch.setattr(hive_idle, "_lessons_by_hive", lambda: {})
    monkeypatch.setattr(swarm_out, "dispatch_in_flight", lambda *a, **k: False)

    async def idle(self):
        return {}
    monkeypatch.setattr(ssh.SshLocation, "sessions", idle)
    started: list = []

    async def claim(mid):
        pass

    async def update(mid, version):
        started.append(mid)
        return True
    monkeypatch.setattr(sp, "claim_update", claim)
    monkeypatch.setattr(sp, "release_update_claim", claim)
    monkeypatch.setattr(sp, "update", update)
    ssh._TRIED.clear()
    clock = {"t": 0.0}
    monkeypatch.setattr(ha, "_now", lambda: clock["t"])
    ha._FAILED[("package", "2.6.0", HOST["id"])] = ("untracked files in the checkout", 1000.0)

    async def look():
        got = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        return got
    assert asyncio.run(look()) == [] and ("m-other", f"2.6.0+{HOST['id']}") not in ssh._TRIED
    clock["t"] = 999.0
    assert asyncio.run(look()) == []                     # still held
    clock["t"] = 1000.0
    assert asyncio.run(look()) == ["other"] and started == ["m-other"]
    ssh._TRIED.clear()


def test_ssh_update_fetches_the_host_build_package(monkeypatch, host_build):
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    seen: list = []

    async def sync(self, session, bucket, version, region, account_id="", build=None, strict=False):
        seen.append((build, strict))
    monkeypatch.setattr(prov.HiveProvisioner, "_sync_release_to_s3", sync)
    pkg = b"pkg"
    bucket = _Bucket({PKG_KEY: pkg, f"v{VERSION}/checksums.txt":
                      f"{hashlib.sha256(pkg).hexdigest()}  {PKG_NAME}\n".encode()})

    async def session(acct, region):
        return _Session(s3=bucket)
    monkeypatch.setattr(sp, "_session", session)
    for at_version in (True, False):
        assert asyncio.run(sp._package({"account_id": ACCOUNT}, REGION, BUCKET, VERSION, at_version=at_version)) == pkg
    assert seen == [(HOST, True), (HOST, False)]

    # the machine's update asks strictly exactly when the machine already runs the version
    asked: list = []

    async def package(acct, region, bkt, version, at_version=False):
        asked.append(at_version)
        raise sp.SshInstallError("stop here")
    monkeypatch.setattr(sp, "_package", package)
    row = {"id": "m1", "name": "m1", "s3_bucket": BUCKET, "account_ref": "a"}

    async def run(*a, **k):
        # the preflight says there is room (an update checks it before it fetches anything)
        return "disk_free_gb=100\n" if k.get("step") == "preflight" else ""

    async def account(ref):
        return {}
    written: list = []

    async def put(mid, **fields):
        written.append(fields)
    monkeypatch.setattr(ssh, "config", lambda r: {"ssh_host": "h", "remote_port": 18321, "mounts_auto": False,
                                                  "mounts": [], "identity": sp.IDENTITY})
    monkeypatch.setattr(sp, "_run", run)
    monkeypatch.setattr(sp, "_who", lambda facts: (1, 1, "u", "/home/u"))
    monkeypatch.setattr(sp, "_account", account)
    monkeypatch.setattr(sp, "_region", lambda acct: REGION)
    monkeypatch.setattr(sp, "_set", put)
    for current in (VERSION, "9.9.8"):
        async def row_of(mid, _v=current):
            return {**row, "version": _v}
        monkeypatch.setattr(sp, "_row", row_of)
        asyncio.run(sp.update("m1", VERSION))
    assert asked == [True, False]
    assert all("stop here" in w["error_message"] for w in written)

    # a refusal the SSH follow must try again: still being built, or for a reason that runs
    # out; one that stays (no checkout) is counted
    for final, memo, again in ((False, None, True), (True, ("untracked files", 1e18), True),
                               (True, ("no source checkout", None), False)):
        ha._FAILED.clear()
        if memo:
            ha._FAILED[("package", VERSION, HOST["id"])] = memo

        async def refused(acct, region, bkt, version, at_version=False, _f=final):
            raise prov.BuildPackageMissing("no package of the Host's build", final=_f)
        monkeypatch.setattr(sp, "_package", refused)
        assert asyncio.run(sp.update("m1", VERSION)) is (not again), (final, memo)
    ha._FAILED.clear()


# ── the package of the Host's build ──────────────────────────────────────────

def test_ssh_package_is_taken_from_beside_the_checkout_before_the_bucket(monkeypatch, tmp_path, host_build):
    """The package reaches an SSH machine over ssh from this Host: one of the Host's build beside
    its checkout is taken as it is, and the bucket is never asked (fetching the same bytes back
    took longer than the update on a slow link). One of another build, or whose bytes are not
    the ones its build.json names, is not taken: the bucket's is."""
    from hive import ssh_provisioner as sp
    dist = tmp_path / "dist"
    dist.mkdir()
    base = f"swarmai-hive-v{VERSION}-linux-arm64"
    local = b"local-pkg"
    (dist / f"{base}.tar.gz").write_bytes(local)
    monkeypatch.setattr(prov, "_local_package_dirs", lambda: [dist])

    def side(ident: dict, sha: str) -> None:
        (dist / f"{base}.build.json").write_text(json.dumps({**ident, "package_sha256": sha}))

    async def no_bucket(acct, region):
        raise AssertionError("the bucket was asked for a package this Host has beside its checkout")
    monkeypatch.setattr(sp, "_session", no_bucket)
    side(HOST, hashlib.sha256(local).hexdigest())
    for at_version in (True, False):
        assert asyncio.run(sp._package({"account_id": ACCOUNT}, REGION, BUCKET, VERSION, at_version=at_version)) == local

    async def sync(self, session, bucket, version, region, account_id="", build=None, strict=False):
        return None
    monkeypatch.setattr(prov.HiveProvisioner, "_sync_release_to_s3", sync)
    remote = b"bucket-pkg"
    bucket = _Bucket({PKG_KEY: remote, f"v{VERSION}/checksums.txt":
                      f"{hashlib.sha256(remote).hexdigest()}  {PKG_NAME}\n".encode()})

    async def session(acct, region):
        return _Session(s3=bucket)
    monkeypatch.setattr(sp, "_session", session)
    for ident, sha in ((OTHER, hashlib.sha256(local).hexdigest()), (HOST, "0" * 64)):
        side(ident, sha)
        assert asyncio.run(sp._package({"account_id": ACCOUNT}, REGION, BUCKET, VERSION)) == remote


def test_checkout_host_builds_the_missing_package(monkeypatch, tmp_path, host_build):
    root, log = _fake_checkout(tmp_path, monkeypatch)
    monkeypatch.setenv("AWS_PROFILE", "someone-elses")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE")
    _github(monkeypatch)                                   # nothing of this build is published
    bucket = _bucket_of(b"the released package", OTHER)
    session = _Session(s3=bucket)
    first, second = _syncs(bucket, strict=True, session=session)
    # the first try starts the build in the background and sends nothing (not a final refusal)
    assert isinstance(first, prov.BuildPackageMissing) and first.final is False and "is building" in str(first)
    assert second == HOST["id"]
    (run,) = _runs(log)
    assert run["argv"] == ["--no-upload", "--fresh-frontend", VERSION] and "--with-live-ddd" not in run["argv"]
    assert run["aws"] == [] and Path(run["cwd"]).resolve() == root.resolve()
    # uploaded through the session the caller holds (the Settings account), never by release.sh
    assert bucket.objects[PKG_KEY] == b"the package of the host build"
    assert bucket.puts == [PKG_KEY, f"v{VERSION}/checksums.txt", f"v{VERSION}/build.json"]
    assert set(session.clients) == {"s3"}
    # built once: the next sync finds it in dist/
    bucket2 = _bucket_of(b"the released package", OTHER)
    assert _sync(bucket2, strict=True) == HOST["id"] and len(_runs(log)) == 1


def test_release_sh_no_upload_skips_its_own_s3_upload():
    """The Host's own build of a package passes --no-upload: release.sh then never reaches the
    local aws CLI (its default credentials are not the account from Settings)."""
    text = (Path(__file__).resolve().parents[2] / "hive" / "release.sh").read_text()
    skip = text.index('if [ "${NO_UPLOAD}" = "1" ]; then')
    assert skip < text.index("elif command -v aws >/dev/null 2>&1; then") < text.index("aws sts get-caller-identity")
    assert "--no-upload) NO_UPLOAD=1 ;;" in text
    # an ignored desktop/dist (the build id does not cover it) is built again on --fresh-frontend
    assert "--fresh-frontend) FRESH_FRONTEND=1 ;;" in text
    fresh = text.index('if [ "${FRESH_FRONTEND}" = "1" ] || [ ! -f "${PROJECT_ROOT}/desktop/dist/index.html" ]; then')
    assert fresh < text.index("    npm run build\n") < text.index('rsync -a "${PROJECT_ROOT}/desktop/dist/"')


def test_released_build_builds_nothing(monkeypatch, tmp_path, host_build):
    pkg = b"released package of the host build"
    sha = hashlib.sha256(pkg).hexdigest()
    _github(monkeypatch, {".build.json": (200, json.dumps({**HOST, "package_sha256": sha}).encode()),
                          ".tar.gz.sha256": (200, f"{sha}  {PKG_NAME}\n".encode()), ".tar.gz": (200, pkg)})

    def never(*a, **k):
        raise AssertionError("a released Host builds nothing")
    monkeypatch.setattr(ha, "_checkout_for", never)
    monkeypatch.setattr(ha, "_run_release", never)
    bucket = _bucket_of(b"older package", OTHER)
    assert _sync(bucket, strict=True) == HOST["id"] and bucket.objects[PKG_KEY] == pkg
    # already in the bucket: nothing is fetched or built either
    assert _sync(bucket, strict=True) == HOST["id"]

    # Elastic Workers: the released repository holds the Host's build, so no image is made
    ep, row, w = _elastic(monkeypatch, published={_tag()})
    monkeypatch.setattr(ha, "image", never)
    assert asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False)) == "updated"
    assert w.updates == [_tag()] and w.config == {}


def test_bundle_finds_its_source_checkout(monkeypatch, tmp_path):
    checkout = tmp_path / "src"
    (checkout / "hive").mkdir(parents=True)
    (checkout / ".git").mkdir()
    (checkout / "hive" / "release.sh").write_text("#!/bin/bash\n")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setattr(bi, "_ROOT", tmp_path / "installed")       # a bundle: no checkout of its own
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    note = bundle / bi.SOURCE_FILE
    for named, found in ((str(checkout), checkout), ({}, None), ("relative/path", None),
                         (str(tmp_path / "gone"), None)):
        note.write_text(json.dumps({"root": named} if isinstance(named, str) else named))
        assert _REAL_SOURCE_ROOT() == found, named
    note.write_text(json.dumps({"root": str(checkout)}))
    (checkout / "hive" / "release.sh").unlink()                    # not a SwarmAI checkout
    assert _REAL_SOURCE_ROOT() is None
    # a Host run from its own checkout uses that one
    monkeypatch.setattr(bi, "_ROOT", checkout)
    (checkout / "hive" / "release.sh").write_text("#!/bin/bash\n")
    assert _REAL_SOURCE_ROOT() == checkout
    # the desktop backend build writes the note (none under CI) and bundles it
    script = (Path(__file__).resolve().parents[2] / "desktop" / "scripts" / "build-backend.sh").read_text()
    assert "datas += [('BUILD_SOURCE.json', '.')]" in script
    assert "printf '{}\\n' > \"$BUILD_DIR/BUILD_SOURCE.json\"" in script and '"${CI:-}"' in script


@pytest.mark.parametrize("case", ["no checkout", "moved", "windows", "no bash", "untracked", "release fails"])
def test_cannot_build_records_the_reason(monkeypatch, tmp_path, host_build, case):
    expect = {"no checkout": "no source checkout", "moved": f"is at build {OTHER['id']} now",
              "windows": "runs on Windows", "no bash": "no bash",
              "untracked": "untracked: backend/planted.py",
              "release fails": "hive/release.sh failed (exit 3): ERROR: the frontend build failed"}[case]
    root, log = _fake_checkout(tmp_path, monkeypatch, at=OTHER if case == "moved" else HOST,
                               fail=case == "release fails")
    if case == "untracked":                   # not part of the build: it would ride in the package
        (root / "backend").mkdir()
        (root / "backend" / "planted.py").write_text("print('not reviewed')\n")
    if case == "no checkout":
        monkeypatch.setattr(bi, "source_root", lambda: None)
    if case == "windows":
        monkeypatch.setattr(ha, "os", types.SimpleNamespace(name="nt", environ=os.environ))
    if case == "no bash":
        real = ha.shutil.which
        monkeypatch.setattr(ha.shutil, "which", lambda name, *a, **k: None if name == "bash" else real(name))
    _github(monkeypatch)
    bucket = _bucket_of(b"the released package", OTHER)
    got = _syncs(bucket, strict=True, times=3)
    if case == "release fails":                                    # it fails in the background
        assert got[0].final is False and "is building" in str(got[0])
        got = got[1:]
    for refusal in got:
        assert isinstance(refusal, prov.BuildPackageMissing) and refusal.final is True
        assert expect in str(refusal) and HOST["id"] in str(refusal)
    assert bucket.puts == []                                       # nothing reached the Hive
    assert expect in ha.package_reason(VERSION, HOST["id"])
    assert len(_runs(log)) == (1 if case == "release fails" else 0)   # once: never built again
    # a fact of this Host stays the answer; one a retry may change runs out after RETRY_AFTER_S
    monkeypatch.setattr(ha, "_now", lambda: __import__("time").time() + ha.RETRY_AFTER_S + 1)
    stays = case in ("no checkout", "moved", "windows", "no bash")
    assert (ha.package_reason(VERSION, HOST["id"]) is not None) is stays


def test_a_github_release_that_does_not_answer_is_not_a_final_refusal(monkeypatch, tmp_path, host_build):
    """A release that could not be read says nothing about what is published: the follow tries
    again later, and nothing is built meanwhile."""
    root, log = _fake_checkout(tmp_path, monkeypatch)
    _github(monkeypatch, {".build.json": (503, b"")})
    bucket = _bucket_of(b"the released package", OTHER)
    with pytest.raises(prov.BuildPackageMissing) as got:
        _sync(bucket, strict=True)
    assert got.value.final is False and _runs(log) == [] and ha.package_reason(VERSION, HOST["id"]) is None


def test_idle_loop_does_not_retry_an_unproducible_target(monkeypatch):
    from core import hive_idle
    monkeypatch.setattr(config.settings, "app_version", "2.6.0")
    hive_idle._TRIES.clear()
    same = {"id": "h-same", "name": "same", "version": "2.6.0"}
    older = {"id": "h-old", "name": "old", "version": "2.5.9"}
    answered = (True, OTHER["id"])
    assert hive_idle._to_try(same, HOST["id"], answered, now=0.0) == "2.6.0"
    hive_idle._TRIES.clear()
    ha._FAILED[("package", "2.6.0", HOST["id"])] = ("this Host has no source checkout of its build", None)
    for t in (0.0, 10 ** 9):                       # never, whatever the backoff
        assert hive_idle._to_try(same, HOST["id"], answered, now=t) is None
    assert hive_idle.follows(same, "2.6.0", HOST["id"], answered) is False
    # another version still follows (to the version's published package)
    assert hive_idle._to_try(older, HOST["id"], hive_idle._UNREAD, now=0.0) == "2.6.0"
    # a new Host build is another target
    assert hive_idle.follows(same, "2.6.0", NEWER["id"], answered) is True
    hive_idle._TRIES.clear()


def test_older_version_follows_the_published_package(monkeypatch, host_build):
    _github(monkeypatch)
    bucket = _bucket_of(b"the released package", OTHER)
    assert _sync(bucket, strict=False) == OTHER["id"] and bucket.puts == []   # the version's package
    assert "no source checkout" in ha.package_reason(VERSION, HOST["id"])

    # the update of a Hive a version behind ends on that package: its card says so, nothing raises
    from unittest.mock import AsyncMock, MagicMock, patch
    p = prov.HiveProvisioner(Path("/tmp/test.db"))
    ssm = MagicMock()
    ssm.send_command.return_value = {"Command": {"CommandId": "c1"}}
    ssm.get_command_invocation.return_value = {"Status": "Success", "StandardOutputContent": ""}
    session = MagicMock()
    session.client.return_value = ssm
    instance = {"id": "inst-1", "name": "h", "account_ref": "acc-1", "version": "9.9.8", "region": REGION,
                "ec2_instance_id": "i-abc", "s3_bucket": BUCKET}
    with patch.object(p, "_get_instance", new_callable=AsyncMock, return_value=instance), \
         patch.object(p, "_get_account", new_callable=AsyncMock, return_value={}), \
         patch.object(p, "_update_instance", new_callable=AsyncMock) as upd, \
         patch.object(p, "_sync_release_to_s3", AsyncMock(return_value=OTHER["id"])), \
         patch.object(p, "_get_session", return_value=session), \
         patch.object(p, "_wait_healthy_via_ssm", AsyncMock(return_value=True)), \
         patch("hive.provisioner._refresh_role_policy"):
        asyncio.run(p.update("inst-1", VERSION, claimed=True))
    final = upd.call_args.kwargs
    assert final["version"] == VERSION and final["status"] == "running"
    assert f"not this Host's build {HOST['id']}" in final["error_message"]
    assert "no source checkout" in final["error_message"]


# ── the Elastic image of the Host's build ────────────────────────────────────

def _tag(ident: dict = HOST) -> str:
    return bi.image_tag(VERSION, ident["id"])


class _Ecr:
    def __init__(self, deny: tuple = (), pushed=None):
        self.deny, self.calls, self.repo = set(deny), [], None
        self.pushed = pushed or (lambda: False)

    def _check(self, op):
        self.calls.append(op)
        if op in self.deny:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, op)

    def describe_repositories(self, repositoryNames):
        self._check("describe_repositories")
        if self.repo is None:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "RepositoryNotFoundException", "Message": "none"}}, "x")
        return {"repositories": [self.repo]}

    def create_repository(self, repositoryName, imageTagMutability, tags):
        self._check("create_repository")
        self.created = {"name": repositoryName, "tags": tags}
        self.repo = {"repositoryUri": f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/{repositoryName}"}
        return {"repository": self.repo}

    def get_authorization_token(self):
        self._check("get_authorization_token")
        return {"authorizationData": [{"authorizationToken": base64.b64encode(b"AWS:the-registry-password").decode(),
                                       "proxyEndpoint": f"https://{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com"}]}

    def describe_images(self, repositoryName, imageIds):
        self._check("describe_images")
        return {"imageDetails": [{"imageDigest": "sha256:" + "ab" * 32}] if self.pushed() else []}


def _tools(tmp_path: Path, monkeypatch, with_tool: bool = True) -> Path:
    """A docker that records how it was run (argv, stdin, DOCKER_CONFIG, AWS variables)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "docker.log"
    if with_tool:
        docker = bin_dir / "docker"
        docker.write_text(
            "#!/bin/bash\n"
            f"python3 -c 'import json, os, sys; open(sys.argv[1], \"a\").write(json.dumps({{\"argv\": sys.argv[2:], "
            f"\"stdin\": sys.stdin.read(), \"config\": os.environ.get(\"DOCKER_CONFIG\"), "
            f"\"aws\": sorted(k for k in os.environ if k.startswith(\"AWS_\"))}}) + \"\\n\")' {log} \"$@\"\n")
        docker.chmod(0o755)
    real = ha.shutil.which
    monkeypatch.setattr(ha.shutil, "which", lambda name, *a, **k: (
        str(bin_dir / name) if name in ("docker", "finch") and (bin_dir / name).exists()
        else None if name in ("docker", "finch") else real(name)))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    return log


def _image_package(tmp_path: Path) -> tuple[bytes, dict, Path]:
    """The package of HOST, carrying its own hive/agentcore build_image.sh, which records how it
    was run and that the package is in DIST_DIR."""
    log = tmp_path / "build_image.log"
    script = ("#!/bin/bash\n"
              f"python3 -c 'import json, os, sys; open(sys.argv[1], \"a\").write(json.dumps({{\"argv\": sys.argv[2:], "
              f"\"dist\": sorted(os.listdir(os.environ[\"DIST_DIR\"])), "
              f"\"aws\": sorted(k for k in os.environ if k.startswith(\"AWS_\"))}}) + \"\\n\")' {log} \"$@\"\n")
    data = _package_tar({"hive/agentcore/build_image.sh": script, "hive/agentcore/Dockerfile": "FROM x\n",
                         "hive/agentcore/supervisor.py": "print()\n"})
    return data, {**HOST, "package_sha256": hashlib.sha256(data).hexdigest()}, log


def test_elastic_builds_and_pushes_to_private_ecr(monkeypatch, tmp_path, host_build):
    docker_log = _tools(tmp_path, monkeypatch)
    data, side, build_log = _image_package(tmp_path)
    monkeypatch.setattr(ha, "_local", lambda v, w: (data, side) if (v, w) == (VERSION, HOST["id"]) else None)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "local-secret")
    ecr = _Ecr(pushed=lambda: build_log.exists())
    session = _Session(ecr=ecr)

    async def ask_twice():
        with pytest.raises(ha.Building):                                 # started in the background
            await ha.image(session, ACCOUNT, REGION, VERSION, HOST["id"])
        await ha.settle()
        return await ha.image(session, ACCOUNT, REGION, VERSION, HOST["id"])
    uri = asyncio.run(ask_twice())
    assert uri == f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/{ha.MANAGED_REPO}"
    assert ecr.created == {"name": ha.MANAGED_REPO, "tags": [{"Key": "swarmai:managed", "Value": "true"}]}
    registry = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com"
    login, logout = [json.loads(ln) for ln in docker_log.read_text().splitlines()]
    assert login["argv"] == ["login", "--username", "AWS", "--password-stdin", registry]
    assert login["stdin"] == "the-registry-password"                     # on stdin, never in argv
    assert login["aws"] == [] and login["config"] is None                # the tool's own context and plugins
    assert logout["argv"] == ["logout", registry]                        # the login is not left behind
    (build,) = [json.loads(ln) for ln in build_log.read_text().splitlines()]
    assert build["argv"] == [VERSION, "--push", uri] and PKG_NAME in build["dist"] and build["aws"] == []
    assert set(session.clients) == {"ecr"}                               # only the session it was given
    # pushed once: a later ask gets it and builds nothing
    assert asyncio.run(ha.image(session, ACCOUNT, REGION, VERSION, HOST["id"])) == uri
    assert len(build_log.read_text().splitlines()) == 1

    # the standby round: it is made, the setting points at it, the runtime moves to the build's tag
    ep, row, w = _elastic(monkeypatch, published={VERSION})
    monkeypatch.setattr(ha, "image", _async_return(uri, w.image_calls))
    assert asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False)) == "updated"
    assert w.updates == [_tag()] and w.image_calls == [(ACCOUNT, REGION, VERSION, HOST["id"])]
    assert w.config == {ep.IMAGE_SETTING: uri, ep.MANAGED_IMAGE_SETTING: uri}
    assert w.sessions == [("acct1", REGION, "manage")]                   # the Settings account's session


def test_an_expired_login_to_the_base_registry_is_retried_soon(monkeypatch, tmp_path, host_build):
    """build_image.sh exit 3 is a stored login the base image's registry refuses: the person
    fixes it with one command, so the image is tried again after EXPIRED_LOGIN_RETRY_S, not
    RETRY_AFTER_S, and the reason carries the script's own words (the fix)."""
    _tools(tmp_path, monkeypatch)
    script = ("#!/bin/bash\necho \"[agentcore-image] ERROR: public.ecr.aws refused finch's stored login "
              "(expired). Run 'finch logout public.ecr.aws'\" >&2\nexit 3\n")
    data = _package_tar({"hive/agentcore/build_image.sh": script, "hive/agentcore/Dockerfile": "FROM x\n",
                         "hive/agentcore/supervisor.py": "print()\n"})
    side = {**HOST, "package_sha256": hashlib.sha256(data).hexdigest()}
    monkeypatch.setattr(ha, "_local", lambda v, w: (data, side))
    ecr = _Ecr()

    async def ask():
        with pytest.raises(ha.Building):
            await ha.image(_Session(ecr=ecr), ACCOUNT, REGION, VERSION, HOST["id"])
        await ha.settle()
        with pytest.raises(ha.Unavailable) as e:
            await ha.image(_Session(ecr=ecr), ACCOUNT, REGION, VERSION, HOST["id"])
        return str(e.value)
    why = asyncio.run(ask())
    assert "finch logout public.ecr.aws" in why
    key = next(k for k in ha._FAILED if k[0] == "image")
    until = ha._FAILED[key][1]
    assert until is not None and until - ha._now() <= ha.EXPIRED_LOGIN_RETRY_S < ha.RETRY_AFTER_S


@pytest.mark.parametrize("case", ["no tool", "china", "ecr denied", "no package"])
def test_elastic_keeps_its_image_when_it_cannot_build(monkeypatch, tmp_path, host_build, case):
    region = "cn-north-1" if case == "china" else REGION
    _tools(tmp_path, monkeypatch, with_tool=case != "no tool")
    data, side, build_log = _image_package(tmp_path)
    if case == "no package":
        monkeypatch.setattr(bi, "source_root", lambda: None)
        monkeypatch.setattr(ha, "_local", lambda v, w: None)
    else:
        monkeypatch.setattr(ha, "_local", lambda v, w: (data, side))
    ecr = _Ecr(deny=("describe_repositories",) if case == "ecr denied" else ())
    expect = {"no tool": "neither docker nor finch", "china": "China region",
              "ecr denied": "may not read its ECR repository", "no package": "no source checkout"}[case]
    async def ask_three_times():
        got = []
        for _ in range(3):
            try:
                got.append(await ha.image(_Session(ecr=ecr), ACCOUNT, region, VERSION, HOST["id"]))
            except (ha.Building, ha.Unavailable) as e:
                got.append(e)
            await ha.settle()
        return got
    got = asyncio.run(ask_three_times())
    if case in ("ecr denied", "no package"):                             # met in the background
        assert isinstance(got[0], ha.Building)
        got = got[1:]
    assert all(isinstance(e, ha.Unavailable) and expect in str(e) for e in got), got
    assert ecr.calls == (["describe_repositories"] if case == "ecr denied" else
                         ["describe_repositories", "create_repository", "describe_images"] if case == "no package"
                         else [])                                        # once: nothing asked twice
    assert not build_log.exists()

    # the standby round: the runtime keeps its image and the row says why, once
    ep, row, w = _elastic(monkeypatch, published={VERSION}, region=region)
    for _ in range(2):
        got = asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False))
        assert got.startswith(f"ready at {VERSION}: no image for {_tag()}: ") and expect in got
    assert w.updates == [] and len(w.writes) == 1 and expect in w.writes[0]["error_message"]
    assert w.config == {}


def test_elastic_waits_for_its_image_without_calling_it_an_error(monkeypatch, host_build):
    ep, row, w = _elastic(monkeypatch, published={VERSION})

    async def building(session, account, region, version, want):
        raise ha.Building("this Host is building the Elastic image")
    monkeypatch.setattr(ha, "image", building)
    assert asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False)) == \
        f"ready at {VERSION}: this Host is building the Elastic image"
    assert w.updates == [] and w.writes == []
    # a runtime on another version moves to the version's image meanwhile, as before
    row["version"] = "9.9.8"
    assert asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False)) == "updated"
    assert w.updates == [VERSION]


def test_elastic_person_repository_is_never_replaced(monkeypatch, host_build):
    mine = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/my-own-images"
    ep, row, w = _elastic(monkeypatch, published={VERSION}, configured=mine)

    def never(*a, **k):
        raise AssertionError("nothing is built into the person's repository")
    monkeypatch.setattr(ha, "image", never)
    assert asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False)) == \
        f"ready at {VERSION}: no image for {_tag()}"                       # what it said before
    assert w.config == {ep.IMAGE_SETTING: mine} and w.updates == [] and w.writes == []


def test_elastic_managed_setting_returns_to_released(monkeypatch, host_build):
    ours = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/{ha.MANAGED_REPO}"
    ep, row, w = _elastic(monkeypatch, published={VERSION}, configured=ours, managed=ours, released={_tag()})

    def never(*a, **k):
        raise AssertionError("the released image holds the build: nothing is built")
    monkeypatch.setattr(ha, "image", never)
    assert asyncio.run(ep.ElasticHive._keep(w.elastic, row, _tag(), False)) == "updated"
    assert w.config == {ep.IMAGE_SETTING: "", ep.MANAGED_IMAGE_SETTING: ""}
    assert ep.configured_image() == ep.RELEASED_IMAGE and w.updates == [_tag()]


def _async_return(value, calls: list):
    async def fn(session, account, region, version, want):
        calls.append((account, region, version, want))
        return value
    return fn


def _elastic(monkeypatch, published: set, region: str = REGION, configured: str | None = None,
             managed: str | None = None, released: set | None = None):
    """An Elastic Workers row READY at VERSION's image, the images *published* in the configured
    repository, the setting *configured* (None: unset, the released image) and *managed*; the
    released repository holds *released*. update and the row write are recorded."""
    from core import app_config_manager
    from hive import accounts as hive_accounts
    from hive import agentcore_provisioner as ep
    w = types.SimpleNamespace(config={}, updates=[], writes=[], sessions=[], image_calls=[])
    if configured is not None:
        w.config[ep.IMAGE_SETTING] = configured
    if managed is not None:
        w.config[ep.MANAGED_IMAGE_SETTING] = managed

    class Config:
        def get(self, key, default=None):
            return w.config.get(key, default)

        def update(self, updates):
            w.config.update(updates)
    monkeypatch.setattr(app_config_manager.AppConfigManager, "instance", lambda: Config())
    monkeypatch.setattr(ep, "standby_on", lambda: True)

    async def target(account, rgn, tag, session=None):
        return tag if tag in published else (bi.display_version(tag) if bi.display_version(tag) in published else None)
    monkeypatch.setattr(ep, "_target", target)

    async def read_session(acct, rgn):
        return None
    monkeypatch.setattr(ep, "_read_session", read_session)
    monkeypatch.setattr(ep, "_public_manifest_digest",
                        lambda path, tag: "sha256:" + "cd" * 32 if tag in (released or set()) else None)

    def session_for(acct, rgn, purpose):
        w.sessions.append((acct["id"], rgn, purpose))
        return _Session(ecr=_Ecr())
    monkeypatch.setattr(hive_accounts, "session_for", session_for)
    elastic = ep.ElasticHive.__new__(ep.ElasticHive)

    async def account(ref):
        return {"id": "acct1", "account_id": ACCOUNT}

    async def update(location_id, version=None):
        w.updates.append(version)
        return {}

    async def put(location_id, **fields):
        w.writes.append(fields)
        row.update(fields)
    elastic._account, elastic.update, elastic._set = account, update, put
    w.elastic = elastic
    row = {"id": "row1", "account_ref": "acct1", "status": ep.READY, "version": VERSION, "error_message": None,
           "runtime_arn": f"arn:aws:bedrock-agentcore:{region}:{ACCOUNT}:runtime/swarmai_elastic_hive-AbC123",
           "region": region}
    return ep, row, w


# ── a truthful outcome ───────────────────────────────────────────────────────

def test_update_hive_reports_the_host_build(monkeypatch, capsys):
    from scripts import swarm_out as cli
    monkeypatch.setattr(cli, "UPDATE_EVERY_S", 0)
    monkeypatch.setattr(cli, "_call", lambda *a, **k: 0)
    monkeypatch.setattr(cli, "_host_version", lambda: "2.6.0")
    monkeypatch.setattr(cli, "_hive_id", lambda name: "i1")
    monkeypatch.setattr(cli, "_status_of", lambda name: "running")
    why = ("Hive release v2.6.0: the bucket's package is build x, not this Host's build y; this Host "
           "could not make it: this Host has no source checkout of its build")
    monkeypatch.setattr(cli, "_fetch", lambda path: {"hives": [{"id": "i1", "name": "h1", "status": "running",
                                                                "error_message": why}]} if path == "/hives" else None)
    for after, version_arg, rc in (({"on_host_build": False, "version": "2.6.0"}, None, 1),
                                   ({"on_host_build": True, "version": "2.6.0"}, None, 0),
                                   ({"on_host_build": None, "version": "2.6.0"}, None, 0),   # no build identity
                                   ({"on_host_build": None, "version": "2.5.9"}, None, 1),
                                   ({"on_host_build": False, "version": "2.5.0"}, "2.5.0", 0)):
        rows = iter([{"name": "h1", "open_runs": 0, "capable": True, "version": "2.5.9"},
                     {"name": "h1", "open_runs": 0, "capable": True, **after}])
        monkeypatch.setattr(cli, "_fleet_row", lambda name: next(rows))
        argv = ["update-hive", "--hive", "h1"] + (["--version", version_arg] if version_arg else [])
        assert cli.main(argv) == rc, after
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert out["ok"] is (rc == 0)
        if rc:
            assert out.get("updated") is None and (out["detail"] == why or after["version"] == "2.5.9")


def test_fleet_reports_on_host_build(monkeypatch, tmp_path):
    from core import swarm_out
    from core.carriers import registry
    db = tmp_path / "fleet.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE hive_instances (id TEXT, name TEXT, status TEXT, version TEXT, region TEXT, "
                  "instance_type TEXT, carrier TEXT)")
        for i, (name, status) in enumerate((("on", "running"), ("other", "running"), ("silent", "running"),
                                            ("none", "running"), ("off", "stopped"))):
            c.execute("INSERT INTO hive_instances VALUES (?, ?, ?, '2.6.0', ?, 'm7g.large', 'ec2')",
                      (f"id-{name}", name, status, REGION))
    monkeypatch.setattr(swarm_out, "_db_path", lambda: str(db))
    monkeypatch.setattr(registry, "with_duty", lambda duty: [types.SimpleNamespace(kind="ec2")])
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False: {})
    probe = {"streaming": 0, "saturated": False, "memory_percent": None, "capable": True}
    answers = {"id-on": {**probe, "build_id": HOST["id"]}, "id-other": {**probe, "build_id": OTHER["id"]},
               "id-none": {**probe, "build_id": None}}

    async def admission(hid):
        return answers.get(hid)
    monkeypatch.setattr(swarm_out, "_admission", admission)
    bi._CACHE[:] = [True, HOST]
    got = {h["name"]: h["on_host_build"] for h in asyncio.run(swarm_out.fleet())["hives"]}
    assert got == {"on": True, "other": False, "silent": None, "none": False, "off": None}
    bi._CACHE[:] = [True, None]                    # a Host without a build identity: not known
    got = {h["name"]: h["on_host_build"] for h in asyncio.run(swarm_out.fleet())["hives"]}
    assert set(got.values()) == {None}


def test_ssh_image_is_tagged_by_its_package_and_renewed_in_it(ssh_world):
    """Another build of the same version is another image on the machine (BUILD_SH keeps a tag
    it has), and the certificate renewal runs in the image the container runs."""
    from hive import ssh_provisioner as sp
    from tests.test_ssh_provisioner import PACKAGE, VERSION as SSH_VERSION, Machine, _install
    m = Machine()
    mid = _install(ssh_world, m)
    tag = sp._tag(SSH_VERSION, PACKAGE)
    assert tag != sp._tag(SSH_VERSION, PACKAGE + b" of another build") and tag.startswith(f"{SSH_VERSION}-h")
    assert f" bash {tag} " in [c for c in m.calls if c[0] == "image"][-1][1]
    with sqlite3.connect(ssh_world["db"]) as c:
        cfg = json.loads(c.execute("SELECT carrier_config FROM hive_instances WHERE id = ?", (mid,)).fetchone()[0])
    assert cfg["image_tag"] == tag
    ssh_world["monkeypatch"].setattr(sp, "_run", m.run)
    before = len(m.calls)
    asyncio.run(sp.renew(mid))
    renewal = [c for c in m.calls[before:] if c[0] == "identity key"]
    assert renewal and all(c[1].rsplit(" bash ", 1)[1].split()[0] == tag for c in renewal)


@pytest.fixture
def ssh_world(world):
    return world


from tests.test_ssh_provisioner import world  # noqa: E402,F401 — the SSH machine fixture


def test_what_the_follow_trusts_is_checked():
    """The settings SwarmAI writes for the image are the Host's alone; a recorded image tag that
    is not a docker tag never reaches a remote command; a package's hive/agentcore files are
    taken by name only."""
    from core.app_config_manager import DEFAULT_CONFIG
    from core.carriers import ssh
    from routers.settings import writable_keys
    from hive import agentcore_provisioner as ep
    assert {ep.IMAGE_SETTING, ep.MANAGED_IMAGE_SETTING} <= set(DEFAULT_CONFIG)
    assert not {ep.IMAGE_SETTING, ep.MANAGED_IMAGE_SETTING} & writable_keys(DEFAULT_CONFIG)
    base = {"ssh_host": "dev-dsk-alice.example.com", "local_port": 20001, "remote_port": 18321}
    for tag, kept in (("2.6.0-h1.8.6-p0123456789ab", True), ("x;rm -rf /", False), ("$(id)", False),
                      ("-rm", False), ("a" * 129, False)):
        got = ssh.config({"carrier_config": json.dumps({**base, "image_tag": tag})})["image_tag"]
        assert (got == tag) is kept and (got is None) is (not kept), tag
    buf = io.BytesIO()
    top = f"swarmai-hive-v{VERSION}-linux-arm64"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in ("../hive/agentcore/build_image.sh", f"{top}/hive/agentcore/../../../escape.sh"):
            info = tarfile.TarInfo(name)
            info.size = 3
            tar.addfile(info, io.BytesIO(b"bad"))
        link = tarfile.TarInfo(f"{top}/hive/agentcore/Dockerfile")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(link)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "agentcore"
        why = ha._unpack_agentcore(buf.getvalue(), dest)
        assert why and "build_image.sh" in why and "Dockerfile" in why
        assert sorted(p.name for p in Path(d).rglob("*")) == ["agentcore"]   # nothing written
