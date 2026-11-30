"""check_specs.py takes ffprobe from SwarmAI's media tools (core.media_tools through its CLI), never from PATH."""
import os
import subprocess
import sys

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import check_specs  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_ffprobe_cache(monkeypatch):
    """check_specs keeps a resolved ffprobe for the process; each test starts without one"""
    monkeypatch.setattr(check_specs, "_FFPROBE", {})

FAKE_FFPROBE = """#!/bin/sh
case "$*" in
  *-version*) echo "ffprobe version 9.9-fixture"; exit 0 ;;
esac
echo '{"streams": [{"codec_type": "video", "codec_name": "h264", "width": 3840, "height": 2160}], "format": {"duration": "200.0", "bit_rate": "20000000"}}'
"""


def test_unavailable_media_tools_are_one_error_line(tmp_path, monkeypatch):
    clip = tmp_path / "v.mp4"
    clip.write_bytes(b"\0")
    monkeypatch.setenv("SWARM_MEDIA_TOOLS", str(tmp_path / "missing"))
    out = check_specs.probe_video(str(clip))
    assert "SwarmAI installs it on first use" in out["error"] and "SWARM_MEDIA_TOOLS" in out["error"]
    assert "\n" not in out["error"] and "install ffmpeg" not in out["error"]


@pytest.mark.skipif(sys.platform == "win32", reason="the fixture ffprobe is a POSIX shell script")
def test_probe_runs_the_resolved_ffprobe(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        (tools / name).write_text(FAKE_FFPROBE)
        (tools / name).chmod(0o755)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("SWARM_MEDIA_TOOLS", str(tools))
    monkeypatch.setenv("PATH", str(empty) + os.pathsep + os.path.dirname(sys.executable))
    monkeypatch.delenv("SWARM_BACKEND_BIN", raising=False)    # the script's own backend answers, not an installed one
    assert check_specs.ffprobe_path() == (str(tools / "ffprobe"), None)
    clip = tmp_path / "v.mp4"
    clip.write_bytes(b"\0")
    out = check_specs.probe_video(str(clip))
    assert out["streams"][0]["codec_name"] == "h264"
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_specs.py"), str(clip), "--platforms", "youtube"],
                       capture_output=True, text=True, timeout=60)
    assert "not available" not in r.stdout and "h264" in r.stdout, r.stdout + r.stderr


def test_the_resolved_ffprobe_is_kept_for_the_process(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        (tools / name).write_text(FAKE_FFPROBE)
        (tools / name).chmod(0o755)
    monkeypatch.setenv("SWARM_MEDIA_TOOLS", str(tools))
    monkeypatch.setattr(check_specs, "_FFPROBE", {})
    runs = []
    real_run = subprocess.run

    def counting(*a, **kw):
        runs.append(a[0])
        return real_run(*a, **kw)
    monkeypatch.setattr(check_specs.subprocess, "run", counting)
    assert check_specs.ffprobe_path()[0] == check_specs.ffprobe_path()[0] == str(tools / "ffprobe")
    assert sum("core.media_tools" in argv for argv in runs) == 1


def test_a_missing_swarm_backend_bin_is_unavailable_not_a_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(check_specs.sys, "path", [check_specs.sys.path[0]])   # no backend on the import path
    monkeypatch.setenv("SWARM_BACKEND_BIN", str(tmp_path / "gone"))
    assert check_specs._resolver_command() is None
    monkeypatch.delenv("SWARM_BACKEND_BIN")
    argv, cwd = check_specs._resolver_command()                               # a source checkout: the shipped backend
    assert argv[-2:] == ["-m", "core.media_tools"] and os.path.isfile(os.path.join(cwd, "core", "media_tools.py"))
