"""The build cache the Hive's own image builds leave on an SSH machine (hive/ssh_provisioner,
module docstring "Build cache"). A Cloud Desktop's disk filled with 13 GB of BuildKit cache from
the Hive's updates and the Hive crash-looped on ENOSPC.

The scripts are run here for real, by bash, against a recording ``docker`` on PATH that answers
as a machine with the Hive's images, BuildKit records of the Hive's earlier builds and of the
person's own builds, and the person's own images. Questions: (1) is the image built with the
classic builder (it keeps no build cache), after the cache earlier builds left is removed, and
does a failed build remove what it left and still fail; (2) do an install's start, an update's
commit and a removal remove the Hive's old images and its BuildKit records, and only those (no
other image, no record of the person's, no container, volume or whole-cache prune)? That an
install and an update send these scripts at their steps: tests/test_ssh_provisioner.py.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile

import pytest

from hive import ssh_image
from hive import ssh_provisioner as sp

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("awk") is None,
                                reason="needs bash and awk")

# what `docker buildx du --verbose` prints: three records of the Hive's earlier BuildKit builds,
# and records of the person's own builds and shared sources, which must stay
DU = """ID:\t\thiveaaa111
Parents:
 - base777
Created at:\t2026-12-01 10:00:00 +0000 UTC
Mutable:\tfalse
Reclaimable:\ttrue
Shared:\t\tfalse
Size:\t\t1.2GB
Description:\tmount / from exec /bin/sh -c bash /opt/swarmai/hive/install-backend.sh install /opt/swarmai/backend python3.12
Usage count:\t1
Last used:\t2 days ago
Type:\t\tregular

ID:\t\tdnf222
Description:\tmount / from exec /bin/sh -c dnf install -y python3.12 python3.12-pip python3.12-devel nodejs22 npm git gcc make tar gzip shadow-utils procps-ng util-linux iproute findutils which hostname openssh-clients libxcrypt-compat && dnf clean all && rm -rf /var/cache/dnf
Type:\t\tregular

ID:\t\tcopy333
Description:\t[stage-0 6/9] COPY swarmai-hive.tar.gz /tmp/hive.tar.gz
Type:\t\tregular

ID:\t\tuser888
Description:\tmount / from exec /bin/sh -c (getent group "${HIVE_GID}" >/dev/null || groupadd -g "${HIVE_GID}" hive)
Type:\t\tregular

ID:\t\tmine444
Description:\tmount / from exec /bin/sh -c npm ci
Type:\t\tregular

ID:\t\tmydnf555
Description:\tmount / from exec /bin/sh -c dnf install -y python3.12 gcc
Type:\t\tregular

ID:\t\tctx666
Description:\tlocal source for context
Type:\t\tsource.local

ID:\t\tbase777
Description:\tpulled from public.ecr.aws/amazonlinux/amazonlinux:2023@sha256:abc
Type:\t\tregular

ID:\t\tnodesc999
Type:\t\tregular
"""
HIVE_RECORDS = {"hiveaaa111", "dnf222", "copy333", "user888"}

FAKE_DOCKER = r"""#!/usr/bin/env bash
printf '%s|%s\n' "${DOCKER_BUILDKIT-}" "$*" >> "$DOCKER_LOG"
case "$1 $2" in
  "buildx version") exit 0 ;;
  "buildx du") cat "$DOCKER_DU"; exit 0 ;;
  "image inspect") exit 1 ;;
  "images --format") printf 'swarmai-hive-ssh:2.5.5-h1\nswarmai-hive-ssh:2.5.6-h1\n'; exit 0 ;;
esac
if [ "$1" = build ]; then [ -n "${FAIL_BUILD-}" ] && { echo "step 7 failed: no space left on device" >&2; exit 3; }; exit 0; fi
exit 0
"""


@pytest.fixture
def machine(tmp_path):
    """A machine: its home, a recording docker on PATH, and a runner of one script."""
    home, bin_ = tmp_path / "home", tmp_path / "bin"
    home.mkdir()
    bin_.mkdir()
    (bin_ / "docker").write_text(FAKE_DOCKER)
    (bin_ / "docker").chmod(0o755)
    (tmp_path / "du.txt").write_text(DU)
    log = tmp_path / "docker.log"

    def run(script: str, *args: str, data: bytes = b"", fail_build: bool = False) -> subprocess.CompletedProcess:
        env = {"PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "HOME": str(home), "DOCKER_LOG": str(log),
               "DOCKER_DU": str(tmp_path / "du.txt")}
        if fail_build:
            env["FAIL_BUILD"] = "1"
        return subprocess.run(["bash", "-c", script, "bash", *args], input=data, env=env,
                              capture_output=True, timeout=60)

    def calls() -> list[tuple[str, str]]:
        if not log.exists():
            return []
        return [tuple(ln.split("|", 1)) for ln in log.read_text().splitlines()]  # type: ignore[misc]
    return {"run": run, "calls": calls, "home": home}


def _context() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        body = ssh_image.DOCKERFILE.encode()
        info = tarfile.TarInfo("Dockerfile")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def _pruned(calls) -> set[str]:
    return {c[1].split("--filter id=", 1)[1] for c in calls if c[1].startswith("buildx prune")}


def _only_the_hives(calls, keep: str) -> None:
    """Every docker call is one that touches nothing of the person's: reads, the Hive's own
    container and images, the labelled dangling-image prune, a BuildKit record of the Hive's
    by its id, and a build."""
    for _, argv in calls:
        if argv.startswith(("buildx version", "buildx du --verbose", "images --format", "image inspect", "inspect",
                            "info", "version -f ", "build ", "run ", "stop swarmai-hive", "rename swarmai-hive", "start swarmai-hive")):
            continue
        if argv == "image prune -f --filter label=swarmai.hive-image":
            continue
        if argv.startswith("buildx prune -f --filter id="):
            assert argv.split("id=", 1)[1] in HIVE_RECORDS and "--all" not in argv and " -a" not in argv, argv
            continue
        if argv.startswith("rmi "):
            img = argv.split(" ", 1)[1]
            assert img.startswith("swarmai-hive-ssh:") and img != f"swarmai-hive-ssh:{keep}", argv
            continue
        if argv == "volume rm swarmai-hive-replay":        # the Hive's own tools and caches
            continue
        if argv.startswith("rm -f "):
            assert set(argv.split()[2:]) <= {"swarmai-hive", "swarmai-hive-old"}, argv
            continue
        raise AssertionError(f"a docker call that may touch the person's own: {argv}")


def test_the_image_is_built_with_no_cache_kept_after_the_old_cache_goes(machine):
    out = machine["run"](sp.BUILD_SH, "2.5.6-h1", "1001", "100", "alice", "/home/alice", data=_context())
    assert out.returncode == 0, out.stderr
    assert b"image=built" in out.stdout
    calls = machine["calls"]()
    builds = [c for c in calls if c[1].startswith("build ")]
    # the classic builder (DOCKER_BUILDKIT=0) keeps no BuildKit cache; --force-rm drops a failed step's container
    assert len(builds) == 1 and builds[0][0] == "0" and "--force-rm" in builds[0][1].split()
    # the cache earlier builds left goes before the build: a full disk has room for this one
    first_build = calls.index(builds[0])
    assert _pruned(calls[:first_build]) == HIVE_RECORDS
    assert ("", "image prune -f --filter label=swarmai.hive-image") in calls[:first_build]
    _only_the_hives(calls, keep="2.5.6-h1")
    assert not (machine["home"] / ".swarmai-hive" / "ctx").exists()


def test_a_failed_build_removes_what_it_left_and_still_fails(machine):
    out = machine["run"](sp.BUILD_SH, "2.5.6-h1", "1001", "100", "alice", "/home/alice", data=_context(),
                         fail_build=True)
    assert out.returncode == 3 and b"no space left on device" in out.stderr and b"image=built" not in out.stdout
    calls = machine["calls"]()
    after = calls[[c[1].startswith("build ") for c in calls].index(True) + 1:]
    # the failed build's finished steps (untagged, the Hive's label) go; its context too
    assert ("", "image prune -f --filter label=swarmai.hive-image") in after
    assert not (machine["home"] / ".swarmai-hive" / "ctx").exists()
    _only_the_hives(calls, keep="2.5.6-h1")


@pytest.mark.parametrize("name,script,args,keep", [
    ("update commit", sp.COMMIT_SH, ("2.5.6-h1",), "2.5.6-h1"),
    ("install start", sp.START_SH, ("2.5.6-h1", "/workplace"), "2.5.6-h1"),
    ("removal", sp.REMOVE_SH, (), ""),
])
def test_install_update_and_removal_leave_none_of_the_hives_cache(machine, name, script, args, keep):
    out = machine["run"](script, *args, data=b"SWARMAI_MODE=hive\n")
    assert out.returncode == 0, (name, out.stderr)
    calls = machine["calls"]()
    assert _pruned(calls) == HIVE_RECORDS, name
    assert ("", "image prune -f --filter label=swarmai.hive-image") in calls, name
    rmis = {c[1].split(" ", 1)[1] for c in calls if c[1].startswith("rmi ")}
    assert rmis == ({"swarmai-hive-ssh:2.5.5-h1"} if keep else {"swarmai-hive-ssh:2.5.5-h1", "swarmai-hive-ssh:2.5.6-h1"}), name
    _only_the_hives(calls, keep=keep)


def test_every_step_of_the_hives_image_carries_its_label():
    """The label the cleanup filters by is on the image (right after FROM, so every step of the
    classic builder has it) and is the one _CACHE_SH filters by."""
    lines = [ln for ln in ssh_image.DOCKERFILE.splitlines() if ln and not ln.startswith("#")]
    assert lines[0].startswith("FROM ") and lines[1] == f"LABEL {sp.IMAGE_LABEL}=1"
    assert f'--filter "label={sp.IMAGE_LABEL}"' in sp._CACHE_SH
    # the Dockerfile builds on the classic builder: no BuildKit-only syntax
    assert "--mount=" not in ssh_image.DOCKERFILE and "<<" not in ssh_image.DOCKERFILE


def test_nothing_runs_on_a_machine_without_buildx(machine, tmp_path):
    """Without buildx (an old docker: the classic builder was its only one) no BuildKit record
    is looked for, and the cleanup still succeeds."""
    fake = (tmp_path / "bin" / "docker")
    fake.write_text(FAKE_DOCKER.replace('"buildx version") exit 0', '"buildx version") exit 1'))
    out = machine["run"](sp.COMMIT_SH, "2.5.6-h1")
    assert out.returncode == 0, out.stderr
    calls = machine["calls"]()
    assert not [c for c in calls if c[1].startswith(("buildx du", "buildx prune"))]
    _only_the_hives(calls, keep="2.5.6-h1")


def test_the_scripts_parse(tmp_path):
    for name in ("BUILD_SH", "START_SH", "COMMIT_SH", "REMOVE_SH", "HEALTH_SH", "PREFLIGHT_SH"):
        out = subprocess.run(["bash", "-n", "-c", getattr(sp, name)], capture_output=True, timeout=30)
        assert out.returncode == 0, (name, out.stderr)

