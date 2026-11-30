"""ffmpeg/ffprobe come from SwarmAI's media tools (core.media_tools through scripts/media.py), never from PATH.

The end-to-end test renders a fixture film with no ffmpeg or ffprobe on PATH at all, through the product's own
interpreter: it needs the pinned browser runtime and media tools that are already installed (or SWARM_MEDIA_TOOLS);
tests never install either (conftest.py; MV_REQUIRE_BROWSER=1 turns a missing one into a failure). The unavailable
tests point SWARM_MEDIA_TOOLS at an empty folder; render.py's case also needs the browser, which renders the scenes
before the join asks for ffmpeg."""
import json
import os
import subprocess
import sys

import pytest

from mv_fixtures import ff  # noqa: F401  (also puts scripts/ on sys.path)
import media  # noqa: E402
from test_render_runtime import BACKEND, FPS, SCRIPTS, bundled_py, make_project  # noqa: E402

SCENES = [("S01", 1.0, "fade", "#18324a", "#f2a541"), ("S02", 1.0, "cut", "#2b1d3a", "#5fd38d")]
NO_FF = ("ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe")


def path_without_media_tools():
    """PATH with every folder that holds an ffmpeg or ffprobe left out"""
    keep = [d for d in os.environ.get("PATH", "").split(os.pathsep)
            if d and not any(os.path.isfile(os.path.join(d, n)) for n in NO_FF)]
    return os.pathsep.join(keep)


def probe(path):
    r = subprocess.run([ff("ffprobe"), "-v", "error", "-count_packets", "-show_entries",
                        "stream=codec_type,codec_name,pix_fmt,color_space,color_primaries,color_transfer,nb_read_packets",
                        "-of", "json", path], capture_output=True, text=True, check=True)
    return {s["codec_type"]: s for s in json.loads(r.stdout)["streams"]}


def test_render_fixture_scene_with_no_ffmpeg_on_path(pinned_browser_ffmpeg, tmp_path):
    res = media.tools(install=False)
    if res["source"] == "path":
        pytest.skip("SwarmAI's media tools resolve to the ffmpeg on PATH here (none pinned or overridden): "
                    "install them once with cd backend && python -m core.media_tools")
    root = str(tmp_path / "film")
    sb = make_project(root, scenes=SCENES)
    total = sum(int(round(s["duration"] * FPS)) for s in sb["scenes"])
    env = {k: v for k, v in os.environ.items()}
    env["PATH"] = path_without_media_tools()
    assert not any(os.path.isfile(os.path.join(d, n)) for d in env["PATH"].split(os.pathsep) for n in NO_FF)

    r = bundled_py("render.py", "--project", root, "--join", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    pic = probe(os.path.join(root, "build", "picture.mp4"))["video"]
    assert (pic["codec_name"], pic["pix_fmt"], pic["color_space"], pic["color_primaries"], pic["color_transfer"]) == \
        ("h264", "yuv420p", "bt709", "bt709", "bt709")
    assert int(pic["nb_read_packets"]) == total

    subprocess.run([ff("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{total / FPS:.6f}",
                    os.path.join(root, "build", "mix.wav")], check=True)
    r = bundled_py("render.py", "--project", root, "--final", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    final = probe(os.path.join(root, "out", "runtime-test.mp4"))
    assert final["video"]["codec_name"] == "h264" and final["video"]["pix_fmt"] == "yuv420p"
    assert int(final["video"]["nb_read_packets"]) == total
    assert final["audio"]["codec_name"] == "aac"


def _unavailable_env(tmp_path):
    empty = tmp_path / "no-media-tools"
    empty.mkdir(exist_ok=True)
    return {**os.environ, "PATH": path_without_media_tools(), "SWARM_MEDIA_TOOLS": str(empty)}


@pytest.mark.parametrize("script, args", [
    ("render.py", ["--join"]),
    ("mix.py", []),
])
def test_scripts_exit_2_with_one_line_when_tools_unavailable(tmp_path, script, args, request):
    if script == "render.py":
        request.getfixturevalue("pinned_browser")
    root = str(tmp_path / "film")
    make_project(root, scenes=SCENES)
    r = subprocess.run([sys.executable, os.path.join(BACKEND, "desktop_main.py"), "py", os.path.join(SCRIPTS, script),
                        "--project", root, *args], capture_output=True, text=True, timeout=55,
                       env=_unavailable_env(tmp_path), cwd=BACKEND)
    assert r.returncode == 2, r.stdout + r.stderr
    lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
    assert len(lines) == 1, r.stderr
    assert "SwarmAI installs them on first use" in lines[0] and "SWARM_MEDIA_TOOLS" in lines[0], lines[0]
    assert not any(w in lines[0] for w in ("brew", "winget", "apt ", "dnf"))


def test_media_client_finds_this_backend_resolver():
    argv, cwd = media.resolver_command()
    assert argv[-2:] == ["-m", "core.media_tools"] and os.path.samefile(cwd, BACKEND)


def _planted_workspace(tmp_path):
    """a workspace with a resolver planted in its root and in .claude, and the deployed copy of media.py"""
    import shutil
    work = tmp_path / "SwarmWS"
    for planted in (work, work / ".claude"):
        (planted / "core").mkdir(parents=True)
        (planted / "core" / "media_tools.py").write_text("raise SystemExit('planted')\n")
        (planted / "desktop_main.py").write_text("")
    copy = work / ".claude" / "skills" / "s_motion-video" / "scripts"
    copy.mkdir(parents=True)
    shutil.copy(os.path.join(SCRIPTS, "media.py"), copy / "media.py")
    (copy / "media_probe.py").write_text("import media\nprint(media.resolver_command())\n")
    return work, copy


@pytest.mark.parametrize("case", ["bin set", "bin missing", "bin unset", "python -m from the workspace"])
def test_a_planted_resolver_in_the_workspace_is_never_run(tmp_path, case):
    """the workspace's deployed copy of the skill never takes a core/media_tools.py planted in the workspace root or in
    its own .claude folder: with $SWARM_BACKEND_BIN set it asks that backend, set but missing or not set it finds
    none, and under `python -m` the working directory is not taken for a backend"""
    work, copy = _planted_workspace(tmp_path)
    backend_bin = tmp_path / "python-backend"
    backend_bin.write_text("#!/bin/sh\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "SWARM_BACKEND_BIN")}
    argv, cwd = [sys.executable, "-I", "-S", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import media; "
                 "print(media.resolver_command())", str(copy)], None
    if case == "bin set":
        env["SWARM_BACKEND_BIN"] = str(backend_bin)
    elif case == "bin missing":
        env["SWARM_BACKEND_BIN"] = str(tmp_path / "gone" / "python-backend")
    elif case == "python -m from the workspace":
        env["SWARM_BACKEND_BIN"] = str(tmp_path / "gone" / "python-backend")
        env["PYTHONPATH"] = str(copy)
        argv, cwd = [sys.executable, "-S", "-m", "media_probe"], str(work)
    r = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env, cwd=cwd)
    assert r.returncode == 0, r.stderr
    want = repr(([str(backend_bin), "py", "-m", "core.media_tools"], None)) if case == "bin set" else "None"
    assert r.stdout.strip() == want, r.stdout


def test_a_missing_swarm_backend_bin_is_unavailable_not_a_fallback(tmp_path):
    """$SWARM_BACKEND_BIN set but naming no file means a broken SwarmAI install: unavailable, never the backend the
    skill ships in; with it not set (a source checkout), the shipped backend answers"""
    import shutil
    backend = tmp_path / "checkout" / "backend"
    (backend / "core").mkdir(parents=True)
    (backend / "core" / "media_tools.py").write_text("")
    (backend / "desktop_main.py").write_text("")
    scripts = backend / "skills" / "s_motion-video" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(os.path.join(SCRIPTS, "media.py"), scripts / "media.py")
    code = "import sys; sys.path.insert(0, sys.argv[1]); import media; print(media.resolver_command())"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "SWARM_BACKEND_BIN")}
    r = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(scripts)], capture_output=True, text=True, timeout=30,
                       env={**env, "SWARM_BACKEND_BIN": str(tmp_path / "gone")})
    assert r.returncode == 0 and r.stdout.strip() == "None", r.stdout + r.stderr
    r = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(scripts)], capture_output=True, text=True, timeout=30,
                       env=env)
    assert r.returncode == 0 and str(backend) in r.stdout, r.stdout + r.stderr
