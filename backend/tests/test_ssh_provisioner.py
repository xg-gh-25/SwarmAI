"""Installing, updating and removing the Hive on an SSH machine (hive/ssh_provisioner; design
docs/design/2026-11-24-swarm-out-ssh-machine.md §5.3-§5.4, §13 invariant 11).

The machine and AWS are replaced by recorders: every ssh call's script, arguments and stdin, and
every role call, are kept. Questions: (1) does an install run its steps in order, send the
Dockerfile with a package checked against its checksums.txt, give the machine only the
password's hash (never the password, never on a command line), give the machine its own
identity (hive/ssh_identity: tests/test_ssh_identity.py asks the rest), add one profile,
check the assumed role and end 'running'; (2) is a package that does not match refused; (3) does a
failed step end 'error' with the step's name, and a retry run again to 'running'; (4) does an
update whose new container does not come up start the old one again, keep a fresh heartbeat
while it runs, and does an idle machine behind the Host get updated by itself; (5) does a
removal take the container, images, profile and role away and keep the Hive's data?
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import tarfile

import pytest

from hive import ssh_provisioner as sp
from tests import _ssh_machine_store as store

PACKAGE = b"the hive package"
VERSION = "2.5.5"


def _csr() -> tuple[str, str]:
    """A key made the way the machine makes it, and its certificate request: (key PEM, CSR PEM)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    req = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "swarmai-hive")])).sign(key, hashes.SHA256())
    return pem, req.public_bytes(serialization.Encoding.PEM).decode()


def _hive_of(profile: str) -> str:
    """The machine a Hive profile is of: swarmai-hive-<name>, or swarmai-hive-<name>-ra."""
    return profile[len("swarmai-hive-"):].removesuffix("-ra")


class Machine:
    """The machine: answers each script by what it is, records each call. Its keys are made
    here (as the machine makes them) and kept here: ``keys``; the certificates it is sent:
    ``certs``. ``whoami``: what the running container's identity is (None: its Hive's role)."""

    def __init__(self, fail: str = ""):
        self.calls: list[tuple[str, str, bytes]] = []
        self.fail = fail
        self.keys: list[str] = []
        self.certs: list[str] = []
        self.whoami = None
        self.hive = ""
        self.store = "ok\n"

    async def run(self, host, remote, data=None, timeout=60, step="", tries=3):
        self.calls.append((step, remote, data or b""))
        if step == self.fail or (self.fail and step.startswith(self.fail)):
            raise sp.SshInstallError(f"{step}: it broke")
        if step == "preflight":
            return ("uid=1001\ngid=100\nuser=alice\nhome=/home/alice\narch=x86_64\ncores=4\nmem_gb=15\n"
                    "disk_free_gb=42\ndocker=ok\nport=free\nhive_container=no\n")
        if step == "identity key":
            key, req = _csr()
            self.keys.append(key)
            return "WARNING: docker said something first\n" + req
        if step == "identity certificate":
            self.certs.append((data or b"").decode())
            return "cert=written\n"
        if step in ("identity", "profile check"):
            profile = remote.rsplit(" ", 1)[-1].strip("'")
            if profile.startswith("swarmai-hive-"):
                self.hive = _hive_of(profile)
                return json.dumps(f"arn:aws:sts::123456789012:assumed-role/SwarmAI-Hive-{self.hive}/botocore-session-1") + "\n"
            return json.dumps("arn:aws:sts::123456789012:assumed-role/Admin/alice-Isengard") + "\n"
        if step == "identity check":
            who = self.whoami or f"arn:aws:sts::123456789012:assumed-role/SwarmAI-Hive-{self.hive}/s"
            return json.dumps(who) + "\n"
        if step == "store check":
            return self.store
        return "ok\n"

    def steps(self) -> list[str]:
        return [c[0] for c in self.calls]


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = store.make(tmp_path, monkeypatch)
    monkeypatch.setattr("config.get_app_data_dir", lambda: tmp_path / "app")
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})

    async def ensure_row(path):
        return None
    monkeypatch.setattr("hive.accounts.ensure_swarmai_row", ensure_row)
    monkeypatch.setattr(sp, "_host_version", lambda: VERSION)

    # never AWS from a test: every session is the recorder's, the bucket is the store's
    aws = store.FakeAWS()

    async def session(acct, region):
        return aws.session(region)
    monkeypatch.setattr(sp, "_session", session)

    async def helper(facts):
        return b"the credential helper"
    monkeypatch.setattr(sp, "_helper", helper)

    async def bucket(acct, region):
        return store.BUCKET
    monkeypatch.setattr(sp, "_bucket", bucket)
    roles: list = []

    async def package(acct, region, bucket, version, at_version=False):
        return PACKAGE
    monkeypatch.setattr(sp, "_package", package)

    async def ensure_role(acct, region, name, trust):
        roles.append(("role", name, trust))
        aws.trust[sp.role_name(name)] = trust
        return f"arn:aws:iam::123456789012:role/SwarmAI-Hive-{name}"

    async def delete_role(acct, region, name):
        roles.append(("delete", name))
        aws.trust.pop(sp.role_name(name), None)
    monkeypatch.setattr(sp, "_ensure_role", ensure_role)
    monkeypatch.setattr(sp, "_delete_role", delete_role)
    healthy = {"ok": True}

    async def health(mid, timeout=0, version=None):
        if not healthy["ok"]:
            raise sp.SshInstallError("start: the Hive did not answer /health")
    monkeypatch.setattr(sp, "_health", health)
    monkeypatch.setattr(sp, "_hash", lambda pw: "$2b$14$" + "h" * 53)

    async def no_sleep(*a):
        return None
    monkeypatch.setattr(sp.asyncio, "sleep", no_sleep)
    return {"db": db, "roles": roles, "healthy": healthy, "monkeypatch": monkeypatch, "aws": aws,
            "app": tmp_path / "app"}


def _install(world, machine: Machine) -> str:
    world["monkeypatch"].setattr(sp, "_run", machine.run)

    async def go():
        row = await sp.add("dev-dsk-alice-1a-0123abcd.us-west-2.example.test",
                           mounts=("/apollo:ro", "/workplace"))
        await asyncio.gather(*list(sp._TASKS))
        return row["id"]
    return asyncio.run(go())


def test_add_steps_and_secrets(world):
    m = Machine()
    mid = _install(world, m)
    status, error, version, _ = store.status_of(world["db"], mid)
    assert (status, error, version) == ("running", None, VERSION)
    assert m.steps() == ["preflight", "image", "identity key", "identity certificate", "profile",
                         "profile check", "start"]
    # the image is built from the Dockerfile, the checked package and the checked helper
    image = next(c for c in m.calls if c[0] == "image")
    with tarfile.open(fileobj=io.BytesIO(image[2])) as tar:
        names = tar.getnames()
        assert names == ["Dockerfile", "swarmai-hive.tar.gz", "aws_signing_helper"]
        assert tar.extractfile("swarmai-hive.tar.gz").read() == PACKAGE
        assert tar.getmember("aws_signing_helper").mode == 0o755
    # the Hive's role trusts only its own certificate; the profile is the helper's, with that role
    (_, name, trust), = world["roles"]
    assert name == "dev-dsk-alice-1a-0123abcd" and [st["Principal"] for st in trust["Statement"]] == \
        [{"Service": "rolesanywhere.amazonaws.com"}]
    profile = next(c for c in m.calls if c[0] == "profile")[1]
    assert "SwarmAI-Hive-dev-dsk-alice-1a-0123abcd" in profile and "credential_process" in sp.PROFILE_SH
    # the password never reaches the machine; its hash does, on stdin only
    import sqlite3
    with sqlite3.connect(world["db"]) as c:
        password = c.execute("SELECT auth_password FROM hive_instances WHERE id = ?", (mid,)).fetchone()[0]
    assert password
    for step, remote, data in m.calls:
        assert password not in remote and password.encode() not in data, step
        assert "HIVE_PASS_HASH" not in remote, step
    env = next(c for c in m.calls if c[0] == "start" and c[2])[2].decode()
    assert "HIVE_PASS_HASH=$2b$14$" in env and "SWARMAI_CARRIER=ssh" in env and "AWS_PROFILE=swarmai-hive-dev-dsk-alice-1a-0123abcd\n" in env  # pragma: allowlist secret  (a test value, not a credential)
    start = [c for c in m.calls if c[0] == "start"][-1][1]
    assert "/apollo:ro" in start and "/workplace" in start


def test_package_must_match_its_checksums(monkeypatch):
    class S3:
        def __init__(self, sums):
            self.sums = sums

        def get_object(self, Bucket, Key, **kw):
            body = PACKAGE if Key.endswith(".tar.gz") else self.sums.encode()
            return {"Body": io.BytesIO(body)}

    class Session:
        def __init__(self, sums):
            self._s3 = S3(sums)

        def client(self, name, region_name=None):
            return self._s3

    async def no_sync(self, *a, **k):
        return None
    monkeypatch.setattr("hive.provisioner.HiveProvisioner._sync_release_to_s3", no_sync)
    name = f"swarmai-hive-v{VERSION}-linux-arm64.tar.gz"
    good = f"{hashlib.sha256(PACKAGE).hexdigest()}  {name}\n"
    for sums, ok in ((good, True), (f"{'0' * 64}  {name}\n", False), ("", False)):
        async def session(acct, region, _s=sums):
            return Session(_s)
        monkeypatch.setattr(sp, "_session", session)
        if ok:
            assert asyncio.run(sp._package({"account_id": store.ACCOUNT}, "us-east-1", store.BUCKET, VERSION)) == PACKAGE
        else:
            with pytest.raises(sp.SshInstallError, match="does not match its checksums"):
                asyncio.run(sp._package({"account_id": store.ACCOUNT}, "us-east-1", store.BUCKET, VERSION))


def test_failed_step_marks_error_and_retry_resumes(world):
    m = Machine(fail="image")
    mid = _install(world, m)
    status, error, _, _ = store.status_of(world["db"], mid)
    assert status == "error" and error.startswith("image:")
    # a retry runs the install again, and reaches 'running'
    m.fail = ""

    async def again():
        await sp.retry(mid)
        await asyncio.gather(*list(sp._TASKS))
    asyncio.run(again())
    assert store.status_of(world["db"], mid)[0] == "running"
    # only a machine in error is retried
    with pytest.raises(RuntimeError):
        asyncio.run(sp.retry(mid))


def test_update_rolls_back_on_failed_health(world, monkeypatch):
    m = Machine()
    mid = _install(world, m)
    asyncio.run(sp.claim_update(mid))
    world["healthy"]["ok"] = False
    asyncio.run(sp.update(mid, "2.5.6"))
    status, error, version, _ = store.status_of(world["db"], mid)
    assert status == "running" and version == VERSION and "started again" in error
    assert m.steps()[-5:] == ["preflight", "image", "update", "rollback", "store check"]
    assert "cannot open" not in error, "the old version can open its store: nothing more to say"
    # the image of the new version carries the helper's version in its tag
    assert f"2.5.6-h{sp.ssh_identity.HELPER_VERSION}" in [c for c in m.calls if c[0] == "image"][-1][1]
    # the swap got the environment from the Host, on stdin
    env = next(c for c in reversed(m.calls) if c[0] == "update" and c[2])[2].decode()
    assert "HIVE_PASS_HASH=$2b$14$" in env and "SWARM_DATA_DIR=/home/alice/.swarmai-hive/data" in env  # pragma: allowlist secret  (a test value, not a credential)
    # an update that works: the new version runs, the old container and images are dropped
    world["healthy"]["ok"] = True
    asyncio.run(sp.claim_update(mid))
    asyncio.run(sp.update(mid, "2.5.6"))
    assert store.status_of(world["db"], mid)[:3] == ("running", None, "2.5.6")
    assert m.steps()[-3:] == ["update", "identity check", "update"] and "swarmai-hive-old" in m.calls[-1][1]
    # each update() is its own attempt: the second swap is never taken for a repeat of the first
    swaps = [c[1] for c in m.calls if c[0] == "update" and c[2]]
    ids = [s.split(f" bash {sp._tag('2.5.6', PACKAGE)} ", 1)[1].split()[0] for s in swaps]
    assert len(ids) == 2 and ids[0] != ids[1], ids

    # an idle machine behind the Host's version is updated by itself, once per version
    from core import hive_idle, swarm_out
    from core.carriers import ssh
    monkeypatch.setattr(hive_idle, "_host_version", lambda: "2.5.7")
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False, executing=False: {})
    monkeypatch.setattr(hive_idle, "_lessons_by_hive", lambda: {})

    async def idle(self):
        return {}
    monkeypatch.setattr(ssh.SshLocation, "sessions", idle)
    started: list = []

    async def update(machine_id, version):
        started.append((machine_id, version))
        await sp.release_update_claim(machine_id)
    monkeypatch.setattr(sp, "update", update)

    async def follow_twice():
        first = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        second = await ssh.SshCarrier().follow_host()
        return first, second
    first, second = asyncio.run(follow_twice())
    assert first == ["dev-dsk-alice-1a-0123abcd"] and second == [] and started == [(mid, "2.5.7")]


def _fail_update(world, m: Machine, why: str = "") -> tuple:
    mid = _install(world, m)
    asyncio.run(sp.claim_update(mid))

    async def health(mid, timeout=0, version=None):
        raise sp.SshInstallError(why or "start: the Hive did not answer /health within 120s")
    world["monkeypatch"].setattr(sp, "_health", health)
    asyncio.run(sp.update(mid, "2.5.6"))
    return store.status_of(world["db"], mid)


@pytest.mark.parametrize("why", ["", "start: " + "x" * 900], ids=["short", "long"])
def test_a_rollback_onto_a_store_too_new_says_to_update_again(world, why):
    """The version put back cannot open what the new one migrated: the error says so, and that
    updating again is the way on, however long the failure's own text is. The machine stays
    'running', the state an update can be claimed from."""
    m = Machine()
    m.store = "a warning of docker's\nstore=13\nopens=12\n"
    status, error, version, _ = _fail_update(world, m, why)
    assert (status, version) == ("running", VERSION)
    assert error.startswith("update to v2.5.6 failed: start: ") and len(error) <= 500
    assert "cannot open the store v2.5.6 already migrated (schema 13, it opens up to 12)" in error
    assert error.endswith("update the machine again (Swarm Out settings) to go on")


@pytest.mark.parametrize("store_says", ["store=12\nopens=12\n", "ok\n"], ids=["current", "no-store"])
def test_a_rollback_onto_a_store_it_can_open_says_what_it_said(world, store_says):
    m = Machine()
    m.store = store_says
    status, error, _, _ = _fail_update(world, m)
    assert status == "running" and error.endswith("; the previous version was started again")


def test_a_rollback_whose_store_was_not_read_says_so(world):
    status, error, _, _ = _fail_update(world, Machine(fail="store check"))
    assert status == "running" and "previous version was started again" in error
    assert "if this Hive does not answer, update the machine again in Swarm Out settings" in error


def test_the_store_check_asks_the_version_put_back(tmp_path):
    """STORE_SH, run by a real bash with a docker that runs the image's Python here: the store's
    version, and the newest one that image's own code opens. No store: nothing."""
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path

    from core.ingestion.api_v2 import SCHEMA_V2_VERSION
    bin_dir, home = tmp_path / "bin", tmp_path / "home"
    data = home / ".swarmai-hive" / "data"
    bin_dir.mkdir()
    data.mkdir(parents=True)
    (bin_dir / "docker").write_text(
        '#!/bin/bash\nif [ "$1" = inspect ]; then echo sha256:0ld; exit 0; fi\nshift\n'
        'while [ $# -gt 0 ]; do case "$1" in -e) export "$2"; shift 2;; -u|-v|--network) shift 2;;\n'
        '  --rm) shift;; *) break;; esac; done\n'
        '[ "$1" = sha256:0ld ] || exit 7\nshift 2\nexec "$HOST_PYTHON" "$@"\n')
    (bin_dir / "docker").chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(home), HOST_PYTHON=sys.executable)

    def check() -> dict:
        out = subprocess.run(["bash", "-c", sp.STORE_SH], env=env, capture_output=True, text=True, timeout=60,
                             cwd=Path(sp.__file__).resolve().parents[1])
        assert out.returncode == 0, out.stderr
        return sp._parse_kv(out.stdout)
    assert check() == {}
    conn = sqlite3.connect(data / "ingestion.db")
    conn.execute("PRAGMA user_version=77")
    conn.close()
    assert check() == {"store": "77", "opens": str(SCHEMA_V2_VERSION)}


def test_a_start_that_exits_is_started_again_until_the_rollback():
    """A failed start's exit (tests/test_failed_start_exits.py) is docker's to repeat while the
    Host waits for /health; the rollback removes the container, restarting or not."""
    assert "docker run -d --name swarmai-hive --restart unless-stopped " in sp.SWAP_SH
    assert "docker rm -f swarmai-hive " in sp.ROLLBACK_SH.split("docker rename")[0]


def test_remove_keeps_data(world):
    m = Machine()
    mid = _install(world, m)
    out = asyncio.run(sp.remove(mid))
    assert out["deleted"] and out["left"] == [] and ".swarmai-hive/data" in out["data_kept"]
    # its profile block and the one a move writes
    assert m.steps()[-3:] == ["remove", "remove profile", "remove profile"]
    assert [c[1].rsplit(" ", 1)[-1] for c in m.calls[-2:]] == ["dev-dsk-alice-1a-0123abcd", "dev-dsk-alice-1a-0123abcd-ra"]
    script = m.calls[-3][1]
    assert "docker rm -f swarmai-hive" in script and "/data" not in script
    assert ("delete", "dev-dsk-alice-1a-0123abcd") in world["roles"]
    import sqlite3
    with sqlite3.connect(world["db"]) as c:
        assert c.execute("SELECT COUNT(*) FROM hive_instances WHERE id = ?", (mid,)).fetchone()[0] == 0


def test_remove_says_what_it_could_not_clear(world, monkeypatch):
    """A machine that does not answer and an AWS that refuses: the row goes all the same, and
    each part left behind is named with why (the Swarm Out settings say it in words)."""
    mid = _install(world, Machine())

    async def refused(*_a, **_k):
        raise RuntimeError("refused")
    for name in ("_run", "_session", "_delete_role"):
        monkeypatch.setattr(sp, name, refused)
    out = asyncio.run(sp.remove(mid))
    assert out["deleted"] is True
    assert out["left"] == [
        {"part": "machine", "name": "swarmai-hive-dev-dsk-alice-1a-0123abcd", "why": "refused"},
        {"part": "aws_profile", "name": "swarmai-hive-dev-dsk-alice-1a-0123abcd", "why": "refused"},
        {"part": "aws_role", "name": "SwarmAI-Hive-dev-dsk-alice-1a-0123abcd", "why": "refused"},
    ]


def test_remove_names_what_is_really_left(world, monkeypatch):
    """The profile named is the one the machine's container uses (a machine moved to its own
    identity has another), settings that cannot be read leave the Roles Anywhere profile unknown
    and said, and a machine that never had one is not told it left one."""
    import sqlite3
    name = "dev-dsk-alice-1a-0123abcd"

    async def refused(*_a, **_k):
        raise RuntimeError("refused")

    def left(change: dict | None) -> dict[str, str]:
        mid = _install(world, Machine())
        with sqlite3.connect(world["db"]) as c:
            raw = c.execute("SELECT carrier_config FROM hive_instances WHERE id = ?", (mid,)).fetchone()[0]
            new = "not json" if change is None else json.dumps({**json.loads(raw), **change})
            c.execute("UPDATE hive_instances SET carrier_config = ? WHERE id = ?", (new, mid))
        with monkeypatch.context() as m:
            for f in ("_run", "_account"):
                m.setattr(sp, f, refused)
            return {x["part"]: x["name"] for x in asyncio.run(sp.remove(mid))["left"]}

    assert left({"aws_profile": f"swarmai-hive-{name}-ra"})["machine"] == f"swarmai-hive-{name}-ra"
    assert set(left({"profile_arn": None})) == {"machine", "aws_role"}
    assert set(left(None)) == {"machine", "aws_profile", "aws_role"}


def _docker_args(tmp_path, script: str, env: bytes, *args: str) -> tuple[list[str], str, bool]:
    """Run *script* (the text sent to the machine) with real bash, *env* on stdin, and a docker
    that records its arguments and the env file it was given. The arguments of its ``run``,
    that file's text, and whether the file is gone once the script ended."""
    import os
    import subprocess
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log, seen = tmp_path / "docker.log", tmp_path / "env.seen"
    stub = bin_dir / "docker"
    stub.write_text('#!/bin/bash\nif [ "$1" = run ]; then printf "%s\\n" "$@" > "$DOCKER_LOG"\n'
                    '  while [ $# -gt 0 ]; do [ "$1" = --env-file ] && cp "$2" "$ENV_SEEN"; shift; done; fi\n'
                    '[ "$1" = inspect ] && exit 1\nexit 0\n')
    stub.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    run_env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(home), DOCKER_LOG=str(log),
                   ENV_SEEN=str(seen))
    subprocess.run(["bash", "-c", script, "bash", *args], env=run_env, input=env, check=True, timeout=30)
    argv = log.read_text().splitlines()
    used = argv[argv.index("--env-file") + 1]
    return argv, seen.read_text(), not os.path.exists(used)


def test_container_mounts_and_env_from_stdin(tmp_path):
    """A mount 'path:ro' is mounted read-only at the same path; the environment file is the
    Host's (stdin), kept outside the home only while docker reads it, and nothing of it
    stays on the machine: on an install and on an update alike."""
    home = str(tmp_path / "home")
    apollo, work = tmp_path / "apollo", tmp_path / "workplace"     # paths the machine has
    apollo.mkdir()
    work.mkdir()
    for script, attempt in ((sp.START_SH, ()), (sp.SWAP_SH, ("a1b2c3",))):
        argv, seen, gone = _docker_args(tmp_path, script, b"SWARMAI_MODE=hive\n", VERSION, *attempt,
                                        f"{apollo}:ro", str(work))
        labels = [argv[i + 1] for i, a in enumerate(argv) if a == "--label"]
        assert labels == [f"swarmai.attempt={a}" for a in attempt], labels
        vols = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
        assert vols == [f"{home}:{home}", f"{apollo}:{apollo}:ro", f"{work}:{work}"], vols
        used = argv[argv.index("--env-file") + 1]
        assert used.startswith("/tmp/swarmai-hive-env.") and not used.startswith(home)
        assert seen == "SWARMAI_MODE=hive\n" and gone
        assert not (tmp_path / "home" / ".swarmai-hive" / "hive.env").exists()
        assert (tmp_path / "home" / ".swarmai-hive" / "data").is_dir()


def test_a_home_reached_through_a_link_is_mounted_at_its_real_path_too(tmp_path):
    """On a machine whose home is a link (/home/<user> -> /local/home/<user>), links inside the
    home that name the real path (a command installed in the home) resolve in the container: the
    real path is mounted as well, on an install and on an update."""
    real = tmp_path / "local" / "home"
    real.mkdir(parents=True)
    (tmp_path / "home").symlink_to(real)
    home = str(tmp_path / "home")
    apollo = tmp_path / "apollo"
    apollo.mkdir()
    for script, attempt in ((sp.START_SH, ()), (sp.SWAP_SH, ("a1b2c3",))):
        argv, _, _ = _docker_args(tmp_path, script, b"SWARMAI_MODE=hive\n", VERSION, *attempt, f"{apollo}:ro")
        vols = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
        real_path = os.path.realpath(real)
        assert vols == [f"{home}:{home}", f"{apollo}:{apollo}:ro", f"{real_path}:{real_path}"], vols


def test_machine_facts_and_region_are_checked(world):
    """What the machine reports about its user, and the account's region, are checked
    before they reach a script or a file: on an install and on an update."""
    import sqlite3

    class Odd(Machine):
        def __init__(self, facts):
            super().__init__()
            self.facts = facts

        async def run(self, host, remote, data=None, timeout=60, step="", tries=3):
            if step == "preflight" and self.facts is not None:
                self.calls.append((step, remote, data or b""))
                return self.facts
            return await super().run(host, remote, data, timeout, step)
    good = Odd(None)
    mid = _install(world, good)
    asyncio.run(sp.claim_update(mid))
    bad = Odd("uid=1001\ngid=100\nuser=alice\nhome=/home/alice\nx\nyy\nzz\ndocker=ok\n"
              .replace("home=/home/alice", "home=/home/alice;id"))
    world["monkeypatch"].setattr(sp, "_run", bad.run)
    asyncio.run(sp.update(mid, "2.5.6"))
    assert bad.steps() == ["preflight"] and "unexpected user name or home" in store.status_of(world["db"], mid)[1]
    # a region that is not of a region's shape never reaches the machine's AWS config
    with sqlite3.connect(world["db"]) as c:
        c.execute("UPDATE hive_accounts SET default_region = ? WHERE id = 'swarmai'", ("us-east-1\ncredential_process = x",))
    m = Machine()
    mid2 = _install_named(world, m, "other-box")
    assert "profile" not in m.steps() and "region" in store.status_of(world["db"], mid2)[1]


def _install_named(world, machine: Machine, name: str) -> str:
    world["monkeypatch"].setattr(sp, "_run", machine.run)

    async def go():
        row = await sp.add("other-box.example.com", name=name)
        await asyncio.gather(*list(sp._TASKS))
        return row["id"]
    return asyncio.run(go())


def test_interrupted_update_claim_is_released(world):
    """A claim the Host left (it stopped in the middle of the update) is released at the next
    start: the claim records the boot that made it."""
    from hive import claims
    mid = _install(world, Machine())
    asyncio.run(sp.claim_update(mid))
    asyncio.run(claims.release_other_boots(world["db"]))
    assert store.status_of(world["db"], mid)[0] == "updating", "this boot's claim is kept"
    asyncio.run(claims.release_other_boots(world["db"], boot="the-next-boot"))
    assert store.status_of(world["db"], mid)[0] == "running"


def test_follow_host_tries_again_after_a_lost_claim(world, monkeypatch):
    """A claim refused because the machine's status changed is tried again next round."""
    from core import hive_idle, swarm_out
    from core.carriers import ssh
    mid = _install(world, Machine())
    monkeypatch.setattr(hive_idle, "_host_version", lambda: "2.5.7")
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False, executing=False: {})
    monkeypatch.setattr(hive_idle, "_lessons_by_hive", lambda: {})

    async def idle(self):
        return {}
    monkeypatch.setattr(ssh.SshLocation, "sessions", idle)
    lost = {"once": True}
    real_claim = sp.claim_update

    async def claim(machine_id):
        if lost.pop("once", False):
            raise RuntimeError("the SSH machine is not running")
        await real_claim(machine_id)

    async def update(machine_id, version):
        await sp.release_update_claim(machine_id)
    monkeypatch.setattr(sp, "claim_update", claim)
    monkeypatch.setattr(sp, "update", update)
    ssh._TRIED.clear()

    async def twice():
        first = await ssh.SshCarrier().follow_host()
        second = await ssh.SshCarrier().follow_host()
        await asyncio.gather(*list(ssh._UPDATES))
        return first, second
    assert asyncio.run(twice()) == ([], ["dev-dsk-alice-1a-0123abcd"])
    assert mid


def test_settings_refuse_what_may_not_reach_the_machine():
    """The settings an SSH machine is added with: a mount is one normal absolute path
    (optionally ':ro'), never the root or a docker socket."""
    ok = dict(ssh_host="dev-dsk.example.com", mounts=["/apollo:ro", "/workplace"])
    sp.check_settings(**ok)
    for fine in ("/var/lib/thing", "/runner", "/tmpfs", "/tmp/cache", "/home/alice/tmp"):
        sp.check_settings(**dict(ok, mounts=[fine]))
    for bad in ("/x -v /var/run/docker.sock:/var/run/docker.sock", "/a;id", "/a$HOME", "/a:/b", "/a:rw",
                "/a/../etc", "/.", "/", "//", "/a/", "/var/run/docker.sock", "/run/docker.sock:ro", "relative",
                "/var/run", "/run", "/var", "/tmp", "/tmp:ro"):
        with pytest.raises(ValueError):
            sp.check_settings(**dict(ok, mounts=[bad]))


def test_install_and_update_clean_the_hives_build_cache(world):
    """Against the commands the provisioner sends (tests/test_ssh_hive_build_cache.py runs the
    scripts themselves): an install builds with the classic builder after the old cache goes
    and its start removes the other images and the cache; an update does the same at its image
    step and in the commit after its new container is kept, on every update, also one whose
    image is already on the machine."""
    m = Machine()
    mid = _install(world, m)
    by_step = lambda step: [c[1] for c in m.calls if c[0] == step]  # noqa: E731
    clean = sp._CACHE_SH.strip()
    image, start = by_step("image")[-1], by_step("start")[-1]
    for sent in (image, start):
        assert clean in _script(sent)
    assert "DOCKER_BUILDKIT=0 docker build --force-rm" in _script(image)
    assert sp._OLD_IMAGES_SH.strip() in _script(start)
    for version in ("2.5.6", "2.5.6"):                     # the second finds its image kept: still cleaned
        asyncio.run(sp.claim_update(mid))
        asyncio.run(sp.update(mid, version))
        assert store.status_of(world["db"], mid)[:3] == ("running", None, "2.5.6")
        commit = by_step("update")[-1]
        assert "swarmai-hive-old" in commit and clean in _script(commit)
        assert sp._OLD_IMAGES_SH.strip() in _script(commit)
        assert clean in _script(by_step("image")[-1])


def _script(remote: str) -> str:
    """The script of a ``bash -c <script> bash <args>`` command line _run sent."""
    import shlex
    return shlex.split(remote)[2]


def test_install_update_and_removal_forget_the_machines_last_health_look(world):
    """A look that found the disk full describes a machine an update just cleaned: it is dropped,
    so the machine is offered again at the next look instead of after the old one ages out."""
    import time

    from core.carriers import ssh
    m = Machine()
    ssh._HEALTH["placeholder"] = (time.time(), {})
    mid = _install(world, m)
    full = (time.time(), {"home_free_gb": 1, "docker_free_gb": 1})
    ssh._HEALTH[mid] = full
    assert ssh.health_reason(mid) == ssh.DISK_FULL
    asyncio.run(sp.claim_update(mid))
    asyncio.run(sp.update(mid, "2.5.6"))
    assert ssh.last_health(mid) is None and ssh.health_reason(mid) is None
    # an update that did not go through leaves the look: the disk may still be full
    ssh._HEALTH[mid] = full
    world["healthy"]["ok"] = False
    asyncio.run(sp.claim_update(mid))
    asyncio.run(sp.update(mid, "2.5.7"))
    assert ssh.last_health(mid) == full
    asyncio.run(sp.remove(mid))
    assert ssh.last_health(mid) is None and ssh.last_health("placeholder") is not None
    ssh._HEALTH.pop("placeholder", None)


def test_a_machine_is_never_added_under_another_machines_alias(world):
    """A new SSH machine's name is never another machine's alias (regardless of case): --hive
    would then mean two machines (core/hive_alias.name_taken). Nothing is written."""
    import sqlite3
    with sqlite3.connect(world["db"]) as c:
        c.execute("ALTER TABLE hive_instances ADD COLUMN alias TEXT")
    store.add(world["db"], "e1", "hive-one", alias="Other-Box")
    with pytest.raises(FileExistsError, match="alias"):
        asyncio.run(sp.add("other-box.example.com", name="other-box"))
    with sqlite3.connect(world["db"]) as c:
        assert c.execute("SELECT COUNT(*) FROM hive_instances WHERE name = 'other-box'").fetchone()[0] == 0
