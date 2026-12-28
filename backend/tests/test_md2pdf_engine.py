"""s_pdf's md2pdf.sh needs only the engine it was asked for.

It stopped with "tectonic not found" for `--engine weasyprint` too, and `--batch` dropped
the engine, so every file went to the default one.

Questions answered (the real script, with stand-in pandoc and engines on PATH):
- each engine converts with the other one missing, one file or a batch;
- the engine that was asked for and is missing is named, and nothing is converted;
- an engine the script does not have is refused, not run as the default.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "s_pdf" / "scripts" / "md2pdf.sh"
#: writes its output file and names the engine in it (pandoc runs tectonic itself)
_PANDOC = '''#!/bin/bash
engine=html
echo "$*" >> pandoc.log
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; --pdf-engine=*) engine="${1#*=}" ;; esac
  shift
done
echo "$engine" > "$out"
'''
_ENGINE = {"tectonic": "#!/bin/bash\n", "weasyprint": '#!/bin/bash\necho weasyprint > "$2"\n'}


def _run(tmp_path: Path, installed: "list[str]", *args: str) -> subprocess.CompletedProcess:
    fakes = tmp_path / "bin"
    fakes.mkdir()
    programs = {"pandoc": _PANDOC, "python3": f'#!/bin/bash\nexec "{sys.executable}" "$@"\n',
                **{name: _ENGINE[name] for name in installed}}
    for name, text in programs.items():
        (fakes / name).write_text(text)
        (fakes / name).chmod(0o755)
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text("# Title\n\nText.\n")
    return subprocess.run(["/bin/bash", str(SCRIPT), *args], cwd=tmp_path, capture_output=True,
                          text=True, timeout=60,
                          env={"PATH": f"{fakes}:/usr/bin:/bin", "HOME": str(tmp_path),
                               "TMPDIR": str(tmp_path)})


@pytest.mark.parametrize("engine,args", [("weasyprint", ["--engine", "weasyprint"]), ("tectonic", [])])
def test_an_engine_works_without_the_other(tmp_path, engine, args):
    out = _run(tmp_path, [engine], "a.md", *args)
    assert out.returncode == 0, out.stdout + out.stderr
    assert (tmp_path / "a.pdf").read_text().strip() == engine


def test_a_batch_keeps_the_engine(tmp_path):
    out = _run(tmp_path, ["weasyprint"], "--batch", "--engine", "weasyprint", "a.md", "b.md")
    assert out.returncode == 0, out.stdout + out.stderr
    assert [(tmp_path / f).read_text().strip() for f in ("a.pdf", "b.pdf")] == ["weasyprint"] * 2


def test_a_batch_keeps_the_document_options(tmp_path):
    out = _run(tmp_path, ["tectonic"], "--batch", "--preset", "memo", "--toc", "--title", "My title",
               "--author", "Jane Doe", "--date", "2026-01-02", "a.md")
    assert out.returncode == 0, out.stdout + out.stderr
    ran = (tmp_path / "pandoc.log").read_text()
    assert all(o in ran for o in ("--toc", "title=My title", "author=Jane Doe", "date=2026-01-02")), ran


@pytest.mark.parametrize("args,missing,other", [
    ([], "tectonic", "weasyprint"), (["--engine", "weasyprint"], "weasyprint", "tectonic")])
def test_the_missing_engine_is_named(tmp_path, args, missing, other):
    out = _run(tmp_path, [other], "a.md", *args)
    assert out.returncode == 1 and f"{missing} not found" in out.stderr, out.stderr
    assert not (tmp_path / "a.pdf").exists()


def test_an_unknown_engine_is_refused(tmp_path):
    out = _run(tmp_path, ["tectonic"], "a.md", "--engine", "latex")
    assert out.returncode == 1 and "Unknown engine 'latex'" in out.stderr
    assert not (tmp_path / "a.pdf").exists()
