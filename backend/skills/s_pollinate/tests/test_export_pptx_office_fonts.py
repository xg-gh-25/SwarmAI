"""The PPTX export says which fonts it names that Office does not have.

From a clean-room trial: the PPTX named Space Grotesk, Inter, Noto Sans SC and Noto Serif SC;
none ships with Office, so PowerPoint substitutes them on most computers, and nothing said
so. The export now lists the fonts its text boxes name that a typical Office install on
Windows or macOS lacks (Microsoft's Office cloud fonts list, plus the macOS-only system
families), cut passes the list on (``pptx_fonts_office_lacks``), and cards/deliver.md puts it
on the PPTX line of the delivery.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("pptx")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_export_pptx as tx  # noqa: E402
from test_work_common import env, need_browser, run, work  # noqa: E402

__all__ = ["env"]

SKILL = Path(__file__).resolve().parent.parent
ex = tx.ex

TRIAL_FAMILIES = ["'Space Grotesk', 'Noto Sans SC', sans-serif", "'Inter', 'Noto Serif SC', serif"]


def _deck(tmp: Path, families: list) -> Path:
    blocks = [tx.block([tx.run("标题 Title", family=f)], (120, 96 + 120 * i, 1680, 88))
              for i, f in enumerate(families)]
    tx.make_deck(tmp, [blocks])
    return tmp / "slides"


def test_the_export_names_fonts_office_lacks(tmp_path, capsys):
    slides = _deck(tmp_path, TRIAL_FAMILIES + ["'Arial', 'Microsoft YaHei', sans-serif",
                                               "'Helvetica Neue', 'PingFang SC', sans-serif"])
    capsys.readouterr()
    code = ex.main(["--slides", str(slides), "--out", str(tmp_path / "deck.pptx"), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    lacks = {f["font"]: f["missing_on"] for f in result["fonts_office_lacks"]}
    for name in ("Space Grotesk", "Inter", "Noto Sans SC", "Noto Serif SC"):
        assert lacks[name] == ["Windows", "macOS"], lacks
    assert lacks["Helvetica Neue"] == ["Windows"] and lacks["PingFang SC"] == ["Windows"]
    assert "Arial" not in lacks and "Microsoft YaHei" not in lacks
    assert {"Arial", "Microsoft YaHei", "Inter"} <= set(result["fonts"])
    [note] = [n for n in result["notes"] if n.startswith("fonts Office lacks")]
    assert "Noto Sans SC" in note and "on macOS only" in note
    # one note says PowerPoint substitutes, not two
    assert sum("PowerPoint shows" in n for n in result["notes"]) == 1, result["notes"]


def test_an_unreadable_font_list_reports_nothing_missing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ex, "OFFICE_FONTS_FILE", tmp_path / "none.txt")
    assert ex.office_lacks({"Arial", "Inter"}) is None
    slides = _deck(tmp_path, TRIAL_FAMILIES)
    capsys.readouterr()
    assert ex.main(["--slides", str(slides), "--out", str(tmp_path / "deck.pptx"), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["fonts_office_lacks"] is None
    assert any("cannot be read" in n for n in result["notes"])


def test_work_passes_the_list_on_and_the_delivery_names_it(tmp_path):
    slides = _deck(tmp_path, TRIAL_FAMILIES)
    findings, outputs = [], {}
    lacking = work._export_pptx({"kind": "deck", "size": {"w": 1920, "h": 1080}}, slides,
                                tmp_path / "deck.pptx", findings, outputs)
    assert {f["font"] for f in lacking} == {"Space Grotesk", "Inter", "Noto Sans SC", "Noto Serif SC"}
    [warn] = [f for f in findings if f["check"] == "pptx"]
    assert warn["level"] == "warn" and warn["fonts_office_lacks"] == lacking and outputs["pptx"]
    # every font Office has: nothing to say
    plain = _deck(tmp_path / "plain", ["'Arial', 'SimSun', sans-serif"])
    findings = []
    assert work._export_pptx({"kind": "deck", "size": {"w": 1920, "h": 1080}}, plain,
                             tmp_path / "plain.pptx", findings, {}) == []
    assert findings == []
    card = (SKILL / "cards" / "deliver.md").read_text(encoding="utf-8")
    assert "pptx_fonts_office_lacks" in card and "fonts Office lacks:" in card


def test_cut_names_the_fonts_office_lacks(env, capsys):
    need_browser()
    d = env["tmp"] / "deck"
    src = d / "src"
    src.mkdir(parents=True)
    (src / "deck.html").write_text(
        '<!doctype html><html><head><meta charset="utf-8"><title>F</title><style>'
        "body{margin:0}section{width:1920px;height:1080px;font:60px 'Space Grotesk',sans-serif}h2{margin:0}</style>"
        "</head><body><section><h2>Fonts</h2></section></body></html>", encoding="utf-8")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "1920x1080"], capsys)
    assert code == 0, out
    run(["open", "--dir", str(d), "--scope", out["slides"][0]], capsys)
    draft = d / ".pollinate-draft" / "deck.html"
    draft.write_text(draft.read_text(encoding="utf-8").replace("Fonts", "Fonts two"), encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "png,pptx"], capsys)
    assert code == 0, out
    assert [f["font"] for f in out["pptx_fonts_office_lacks"]] == ["Space Grotesk"]
