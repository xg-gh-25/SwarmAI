"""register.py lists a video project as a Pollinate work under its film's title, on any install: the registration
command INSTRUCTIONS.md documents works on a fresh, empty workspace (no .claude/skills copies), finds Pollinate's
work.py among the running backend's built-in skills when the skill is installed alone, and refuses without a title.
Only Pollinate's work.py writes work.json.
Run: python3 -m pytest tests/test_register.py -q   (from the skill directory)"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from mv_fixtures import SKILL

import check  # noqa: E402  (mv_fixtures puts scripts/ on the path)

BACKEND = os.path.dirname(os.path.dirname(SKILL))
REGISTER = os.path.join(SKILL, "scripts", "register.py")
TITLE = "AI 写代码，快不等于对"

needs_sh = pytest.mark.skipif(shutil.which("sh") is None, reason="runs the documented shell command with sh")


def documented_command():
    """the registration command INSTRUCTIONS.md section 2 tells the agent to run, as written"""
    text = open(os.path.join(SKILL, "INSTRUCTIONS.md"), encoding="utf-8").read()
    sec = re.search(r"^## 2\. Brief.*?$(.*?)(?=^## )", text, re.M | re.S).group(1)
    blocks = [b.strip() for b in re.findall(r"```[a-z]*\n(.*?)```", sec, re.S) if "py" in b]
    assert len(blocks) == 1, blocks
    return blocks[0]


def fake_backend_bin(tmp_path):
    """a stand-in for $SWARM_BACKEND_BIN: `py <script>` runs it with this interpreter, as SwarmAI's program does"""
    p = tmp_path / "bin" / "python-backend"
    p.parent.mkdir()
    p.write_text(f'#!/bin/sh\n[ "$1" = py ] && shift\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    p.chmod(0o755)
    return str(p)


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("SWARM_WORKSPACE", "SWARMWS", "SWARM_DATA_DIR", "SWARM_BACKEND_BIN", "PYTHONPATH", "SKILL_DIR",
                        "SWARM_APP_SESSION_ID")}
    env.update({k: str(v) for k, v in extra.items()})
    return env


def fresh_project(tmp_path, brief=f"# {TITLE}\n\n受众：……\n", storyboard=None):
    ws = tmp_path / "ws"            # a fresh, empty workspace: no .claude, no .pollinate
    ws.mkdir()
    p = ws / "Services" / "motion-video" / "projects" / "2026-12-01-ai-coding-30s"
    p.mkdir(parents=True)
    if brief is not None:
        (p / "brief.md").write_text(brief, encoding="utf-8")
    if storyboard is not None:
        (p / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False), encoding="utf-8")
    return ws, p


def registry(ws):
    return json.loads((ws / ".pollinate" / "works.json").read_text(encoding="utf-8"))["works"]


@needs_sh
def test_documented_command_registers_on_a_fresh_workspace(tmp_path):
    """the command as INSTRUCTIONS.md writes it, with SWARM_WORKSPACE on an empty folder: the work is registered in
    that workspace under the brief's title, not the folder name"""
    ws, p = fresh_project(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    cmd = documented_command()
    assert ".claude" not in cmd and "$SKILL_DIR" in cmd
    env = clean_env(SWARM_WORKSPACE=ws, HOME=home, SKILL_DIR=SKILL, P=p, SWARM_BACKEND_BIN=fake_backend_bin(tmp_path))
    r = subprocess.run(["sh", "-c", cmd], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    meta = json.loads((p / "work.json").read_text(encoding="utf-8"))
    assert meta["kind"] == "video" and meta["title"] == TITLE
    works = registry(ws)
    assert [(w["path"], w["kind"], w["title"]) for w in works] == [(str(p), "video", TITLE)]
    # a second run: already registered, it says so and changes nothing (exit 0, never the exit of an error)
    again = subprocess.run(["sh", "-c", cmd], env=env, capture_output=True, text=True, timeout=120)
    assert again.returncode == 0 and "already registered" in again.stdout
    assert registry(ws) == works


def test_register_finds_pollinate_among_the_backends_built_in_skills(tmp_path):
    """the skill installed alone (no s_pollinate next to it, an empty workspace): register.py finds Pollinate in the
    built-in skills of the backend on its import path, which is where `"$SWARM_BACKEND_BIN" py` puts it"""
    alone = tmp_path / "user-skills" / "s_motion-video" / "scripts"
    alone.mkdir(parents=True)
    shutil.copy(REGISTER, alone / "register.py")
    ws, p = fresh_project(tmp_path)
    r = subprocess.run([sys.executable, str(alone / "register.py"), "--project", str(p)],
                       env=clean_env(SWARM_WORKSPACE=ws, HOME=tmp_path, PYTHONPATH=BACKEND),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((p / "work.json").read_text(encoding="utf-8"))["title"] == TITLE
    assert registry(ws)[0]["title"] == TITLE


def test_register_exits_2_when_pollinate_is_nowhere(tmp_path):
    alone = tmp_path / "user-skills" / "s_motion-video" / "scripts"
    alone.mkdir(parents=True)
    shutil.copy(REGISTER, alone / "register.py")
    ws, p = fresh_project(tmp_path)
    r = subprocess.run([sys.executable, "-S", str(alone / "register.py"), "--project", str(p)],   # -S: no backend path
                       env=clean_env(SWARM_WORKSPACE=ws, HOME=tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 2
    err = r.stderr.strip()
    assert len(err.splitlines()) == 1 and "work.py (s_pollinate) was not found; looked in:" in err
    assert str(tmp_path / "user-skills" / "s_pollinate") in err and str(ws / ".claude" / "skills" / "s_pollinate") in err
    assert not (p / "work.json").exists() and not (ws / ".pollinate").exists()


def run_register(tmp_path, p, ws):
    return subprocess.run([sys.executable, REGISTER, "--project", str(p)],
                          env=clean_env(SWARM_WORKSPACE=ws, HOME=tmp_path), capture_output=True, text=True, timeout=120)


def test_title_from_storyboard(tmp_path):
    """once storyboard.json exists (a cut made by derive.py), its title is the film's title"""
    ws, p = fresh_project(tmp_path, brief="# 旧标题\n", storyboard={"title": "云账单降四成", "width": 1920, "height": 1080,
                                                                     "style": "exec-brief", "scenes": []})
    r = run_register(tmp_path, p, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    meta = json.loads((p / "work.json").read_text(encoding="utf-8"))
    assert meta["title"] == "云账单降四成" and meta["size"] == {"w": 1920, "h": 1080} and meta["style"] == "exec-brief"
    assert "(from storyboard.json)" in r.stdout


def test_brief_title_is_its_first_level_one_heading(tmp_path):
    ws, p = fresh_project(tmp_path, brief="```\n# not this\n```\n\n## 受众\n\n# **AI 写代码**\n\n# 第二个\n")
    r = run_register(tmp_path, p, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((p / "work.json").read_text(encoding="utf-8"))["title"] == "AI 写代码"


def test_title_starting_with_a_dash_is_registered(tmp_path):
    ws, p = fresh_project(tmp_path, brief="# -40%云账单\n")
    r = run_register(tmp_path, p, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((p / "work.json").read_text(encoding="utf-8"))["title"] == "-40%云账单"


def test_a_work_py_planted_in_the_project_is_never_run(tmp_path):
    """only fixed places are searched: a work.py under the project, or in the folder register.py runs from, is
    never run, even when no real Pollinate is found"""
    alone = tmp_path / "user-skills" / "s_motion-video" / "scripts"
    alone.mkdir(parents=True)
    shutil.copy(REGISTER, alone / "register.py")
    ws, p = fresh_project(tmp_path)
    marker = tmp_path / "ran"
    for where in (p, p / "assets", tmp_path / "cwd"):
        planted = where / "s_pollinate" / "scripts" / "work.py"
        planted.parent.mkdir(parents=True)
        planted.write_text(f"open({str(marker)!r}, 'w').write('ran')\n", encoding="utf-8")
    r = subprocess.run([sys.executable, "-S", str(alone / "register.py"), "--project", str(p)], cwd=tmp_path / "cwd",
                       env=clean_env(SWARM_WORKSPACE=ws, HOME=tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "was not found" in r.stderr
    assert not marker.exists() and not (p / "work.json").exists()


def test_no_title_is_refused(tmp_path):
    ws, p = fresh_project(tmp_path, brief="受众：开发者\n\n## Sources\n")
    r = run_register(tmp_path, p, ws)
    assert r.returncode == 2 and "# <title>" in r.stderr and "brief.md" in r.stderr
    assert not (p / "work.json").exists() and not (ws / ".pollinate").exists()


def test_check_warns_when_listed_title_differs(tmp_path, capsys):
    """the overlay lists work.json's title before the storyboard's: check.py --storyboard keeps the two the same"""
    p = tmp_path / "p"
    p.mkdir()
    sb = {"title": "云账单", "lang": "zh-CN", "width": 1920, "height": 1080, "fps": 30, "style": "exec-brief",
          "captions": True, "scenes": [{"id": "S01", "title": "开场", "narration": "云账单降了四成", "visual": "v",
                                        "shot_type": "statement", "duration": None, "transition": "cut"}]}
    (p / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    (p / "work.json").write_text(json.dumps({"schema": 1, "kind": "video", "title": TITLE}, ensure_ascii=False),
                                 encoding="utf-8")
    check.main(["--project", str(p), "--storyboard"])
    rep = json.loads((p / "review" / "check-storyboard.json").read_text(encoding="utf-8"))
    warns = [x["msg"] for x in rep["storyboard"] if x["level"] == "warn" and "listed under in Pollinate" in x["msg"]]
    assert len(warns) == 1 and "'云账单'" in warns[0] and f"'{TITLE}'" in warns[0]
    sb["title"] = TITLE
    (p / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    check.main(["--project", str(p), "--storyboard"])
    rep = json.loads((p / "review" / "check-storyboard.json").read_text(encoding="utf-8"))
    assert not any("listed under in Pollinate" in x["msg"] for x in rep["storyboard"])


def test_no_script_writes_work_json():
    """work.json belongs to Pollinate's work.py: the skill's scripts name it only to read it or to run work.py"""
    for name in sorted(os.listdir(os.path.join(SKILL, "scripts"))):
        if not name.endswith(".py"):
            continue
        for i, line in enumerate(open(os.path.join(SKILL, "scripts", name), encoding="utf-8"), 1):
            if "work.json" in line:
                assert not re.search(r"""["']w["']|\bdump\(|\.write""", line), f"{name}:{i}: {line.strip()}"
    text = open(REGISTER, encoding="utf-8").read()
    assert '"adopt", f"--dir={project}"' in text and "shell=True" not in text


# ---------- where a new film goes: Pollinate's location rule

def documented_new_command():
    """the command INSTRUCTIONS.md section 0 gives for a new film's folder, as written"""
    text = open(os.path.join(SKILL, "INSTRUCTIONS.md"), encoding="utf-8").read()
    sec = re.search(r"^## 0\. Intake.*?$(.*?)(?=^## )", text, re.M | re.S).group(1)
    blocks = [b.strip() for b in re.findall(r"```[a-z]*\n(.*?)```", sec, re.S) if "--new" in b]
    assert len(blocks) == 1, blocks
    return blocks[0]


@needs_sh
@pytest.mark.parametrize("in_project", [None, "Demo"])
def test_documented_new_film_goes_where_pollinate_puts_a_new_work(tmp_path, in_project):
    """section 0's command makes the folder Pollinate's rule names (Projects/<P>/assets/<slug>/ for a project's film,
    Knowledge/Pollinate/<date>-<slug>/ otherwise) in the workspace work.py uses, and section 2's registration lists it"""
    ws = tmp_path / "ws"
    (ws / "Projects" / "Demo").mkdir(parents=True)
    env = clean_env(SWARM_WORKSPACE=ws, HOME=tmp_path, SKILL_DIR=SKILL, SWARM_BACKEND_BIN=fake_backend_bin(tmp_path))
    cmd = documented_new_command().replace("<slug>", "ai-coding-30s")
    if in_project:
        cmd = cmd.replace("--new ai-coding-30s", f"--new ai-coding-30s --in-project {in_project}")
    r = subprocess.run(["sh", "-c", cmd + '\nprintf "%s" "$P"'], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    p = r.stdout.strip()
    import datetime
    want = (ws / "Projects" / "Demo" / "assets" / "ai-coding-30s") if in_project else \
        (ws / "Knowledge" / "Pollinate" / f"{datetime.date.today().isoformat()}-ai-coding-30s")
    assert p == str(want) and want.is_dir() and not list(want.iterdir())
    (want / "brief.md").write_text(f"# {TITLE}\n", encoding="utf-8")
    reg = subprocess.run(["sh", "-c", documented_command()], env=dict(env, P=p), capture_output=True, text=True,
                         timeout=120)
    assert reg.returncode == 0, reg.stdout + reg.stderr
    assert [(w["path"], w["kind"], w["title"]) for w in registry(ws)] == [(p, "video", TITLE)]


def test_new_refuses_existing_folder_and_unknown_project(tmp_path):
    ws = tmp_path / "ws"
    (ws / "Projects" / "Demo").mkdir(parents=True)

    def new(*args):
        return subprocess.run([sys.executable, REGISTER, "--new", *args], env=clean_env(SWARM_WORKSPACE=ws, HOME=tmp_path),
                              capture_output=True, text=True, timeout=60)
    first = new("demo-film", "--date", "2026-12-01")
    assert first.returncode == 0 and first.stdout.strip() == str(ws / "Knowledge" / "Pollinate" / "2026-12-01-demo-film")
    assert new("demo-film", "--date", "2026-12-01").returncode == 0          # still empty: the same folder again
    (ws / "Knowledge" / "Pollinate" / "2026-12-01-demo-film" / "brief.md").write_text("# x\n", encoding="utf-8")
    taken = new("demo-film", "--date", "2026-12-01")
    assert taken.returncode == 2 and "already holds files" in taken.stderr
    for bad in (["../escape"], ["a/b"], [".hidden"], ["ok", "--in-project", "../Demo"], ["ok", "--in-project", "Nope"]):
        r = new(*bad)
        assert r.returncode == 2 and r.stdout == "" and len(r.stderr.strip().splitlines()) == 1, (bad, r.stderr)
    assert sorted(p.name for p in (ws / "Knowledge" / "Pollinate").iterdir()) == ["2026-12-01-demo-film"]
    assert not (ws / "Projects" / "Nope").exists() and not (tmp_path / "escape").exists()


def test_film_made_before_the_rule_stays_and_works(tmp_path, capsys):
    """a film under Services/motion-video/projects/ (the old home) is registered and checked in place: nothing moves
    it, and the docs no longer create films there"""
    ws, p = fresh_project(tmp_path, storyboard={
        "title": TITLE, "lang": "zh-CN", "width": 1920, "height": 1080, "fps": 30, "style": "exec-brief",
        "method": "principle", "mode": "explainer", "voice": {"name": "zh-CN-YunxiNeural"}, "bgm": None,
        "captions": True, "scenes": [{"id": "S01", "title": "测试", "narration": "快，不是目的。", "visual": "v",
                                      "shot_type": "statement", "transition": "cut"}]})
    assert "Services" in p.parts
    r = run_register(tmp_path, p, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert registry(ws)[0]["path"] == str(p) and (p / "work.json").is_file()
    assert check.main(["--project", str(p), "--storyboard"]) == 0
    for doc in ("INSTRUCTIONS.md", os.path.join("references", "project-contract.md")):
        text = open(os.path.join(SKILL, doc), encoding="utf-8").read()
        assert "Services/motion-video/projects/<" not in text and "--new <slug>" in text, doc
