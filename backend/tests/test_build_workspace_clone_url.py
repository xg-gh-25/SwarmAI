"""A checkout's binding found by its clone URL when no binding names its path
(core/build_workspace ``_contract_in`` / ``_contract_anywhere``).

On a Hive a clone lives under the run's work folder, never at the path a binding names
(that is the person's machine), so a session worktree made there got no contract and its
provider no ``version_set``.

What is tested, one question per test:
- is a binding still found by its path, and does the path win over a URL match, in one
  Brain and across Brains (the person's machine keeps its behaviour)?
- is a binding found by its ``clone`` URL when its path is elsewhere (a Hive clone)?
- which URL forms are one repository (scheme, host case, a default or ``:2222`` port, a
  trailing ``.git`` or ``/``), and which are not (another package, another host)?
- does a binding with no usable ``clone`` (none at all, a checkout command) give nothing?
- of two Brains binding one URL, does the first by name give the contract?
- does ``ensure_session`` on a Hive-like layout pass the binding's contract, with its
  ``version_set``, to the provider; and does a pipeline run's lookup keep path first?
Methodology: real git repositories and bindings.yaml files under tmp_path, the fake
provider of tests/test_build_workspace.py, the in-process functions.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.pipeline_v1_rig import _git
from tests.test_build_workspace import CONTRACT, HOST, calls, install_provider

OTHER = {**CONTRACT, "version_set": "VS/other-1"}
PERSON_PATH = "/Users/someone/src/pkg"          # where the person's machine has it


def _repo(path: Path, origin: "str | None") -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "f").write_text("x\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "init")
    if origin:
        _git(path, "remote", "add", "origin", origin)
    return path


def _brain(ws: Path, name: str, bindings: list[dict]) -> Path:
    d = ws / "Projects" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "bindings.yaml").write_text(yaml.safe_dump({"bindings": bindings}), encoding="utf-8")
    return d


def _binding(clone: "str | None", contract: dict = CONTRACT, worktree: str = PERSON_PATH,
             repo: str = "pkg") -> dict:
    b = {"repo": repo, "kind": "internal", "worktree": worktree, "delivery_contract": contract}
    if clone is not None:
        b["clone"] = clone
    return b


@pytest.fixture
def ws(tmp_path, monkeypatch) -> Path:
    w = tmp_path / "ws"
    (w / "Projects").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(w))
    return w


def test_a_binding_is_found_by_its_path_and_the_path_wins(tmp_path, ws):
    from core import build_workspace as bw
    main = _repo(tmp_path / "mains" / "pkg", f"https://{HOST}/team/pkg.git")
    # one Brain: a URL match listed first, the path match second -> the path's
    d = _brain(ws, "A", [_binding(f"https://{HOST}/team/pkg.git", OTHER, repo="byurl"),
                         _binding("fake-clone pkg", CONTRACT, worktree=str(main))])
    assert bw._contract_in(d, main) == CONTRACT
    # across Brains: "A" (first by name) binds the URL only, "B" the path -> B's
    _brain(ws, "A", [_binding(f"https://{HOST}/team/pkg.git", OTHER)])
    _brain(ws, "B", [_binding("fake-clone pkg", CONTRACT, worktree=str(main))])
    assert bw._contract_anywhere(main) == CONTRACT


def test_a_run_on_the_persons_machine_keeps_its_path_match(tmp_path, ws):
    from core import build_workspace as bw
    main = _repo(tmp_path / "mains" / "pkg", f"https://{HOST}/team/pkg.git")
    d = _brain(ws, "P", [_binding(f"https://{HOST}/team/pkg.git", OTHER, repo="first"),
                         _binding("fake-clone pkg", CONTRACT, worktree=str(main))])
    assert bw._run_contract(d, main) == CONTRACT       # no work order here: the binding's


def test_a_hive_clone_finds_its_binding_by_url(tmp_path, ws):
    from core import build_workspace as bw
    clone = _repo(ws / "Hive" / "repos" / HOST / "team" / "pkg", f"ssh://{HOST}:2222/team/pkg")
    d = _brain(ws, "P", [_binding(f"https://{HOST}/team/pkg.git")])
    assert bw._contract_in(d, clone) == CONTRACT
    assert bw._contract_anywhere(clone) == CONTRACT


SAME = [f"https://{HOST}/team/pkg", f"https://{HOST}/team/pkg.git", f"https://{HOST}/team/pkg/",
        f"https://{HOST}/team/pkg.git/", f"https://{HOST}:443/team/pkg.git",
        f"https://{HOST.upper()}/team/pkg", f"HTTPS://{HOST}/team/pkg.git",
        f"https://x-token-user@{HOST}/team/pkg.git", f"ssh://{HOST}/team/pkg",
        f"ssh://{HOST}:2222/team/pkg", f"ssh://{HOST}:2222/team/pkg.git/",
        f"ssh://git@{HOST}:22/team/pkg.git", f"git@{HOST}:team/pkg.git", f"git@{HOST}:team/pkg/"]
DIFFERENT = [f"https://{HOST}/team/other.git", f"https://{HOST}/other/pkg.git",
             f"https://{HOST}/team/pkg-extra", f"ssh://{HOST}:2222/team/pkgx",
             "https://another.example/team/pkg.git", "fake-clone pkg", "/srv/git/pkg", ""]


@pytest.mark.parametrize("origin", SAME)
def test_these_url_forms_are_one_repository(tmp_path, ws, origin):
    from core import build_workspace as bw
    clone = _repo(tmp_path / "hive" / "pkg", origin)
    d = _brain(ws, "P", [_binding(f"ssh://{HOST}:2222/team/pkg.git")])
    assert bw._contract_in(d, clone) == CONTRACT, origin


@pytest.mark.parametrize("clone_url", DIFFERENT)
def test_another_package_or_host_never_matches(tmp_path, ws, clone_url):
    from core import build_workspace as bw
    clone = _repo(tmp_path / "hive" / "pkg", f"ssh://{HOST}:2222/team/pkg")
    d = _brain(ws, "P", [_binding(clone_url)])
    assert bw._contract_in(d, clone) is None, clone_url
    assert bw._contract_anywhere(clone) is None


def test_no_clone_or_no_origin_gives_nothing(tmp_path, ws):
    from core import build_workspace as bw
    clone = _repo(tmp_path / "hive" / "pkg", f"https://{HOST}/team/pkg.git")
    d = _brain(ws, "P", [_binding(None)])              # no clone: the file reads as no binding
    assert bw._contract_in(d, clone) is None
    no_origin = _repo(tmp_path / "hive" / "bare", None)
    d = _brain(ws, "P", [_binding(f"https://{HOST}/team/pkg.git")])
    assert bw._contract_in(d, no_origin) is None
    assert bw._contract_anywhere(no_origin) is None


def test_two_brains_binding_one_url_give_the_first_by_name(tmp_path, ws):
    from core import build_workspace as bw
    clone = _repo(tmp_path / "hive" / "pkg", f"git@{HOST}:team/pkg.git")
    _brain(ws, "Zeta", [_binding(f"https://{HOST}/team/pkg.git", OTHER)])
    _brain(ws, "Alpha", [_binding(f"https://{HOST}/team/pkg", CONTRACT)])
    assert bw._contract_anywhere(clone) == CONTRACT


def test_ensure_session_on_a_hive_passes_the_bindings_contract(tmp_path, ws, monkeypatch):
    """The reported case: a session worktree opened from a Hive clone (its main checkout
    under the Hive's folders, the binding naming the person's path) gets the contract."""
    from config import get_app_data_dir
    from core import build_workspace as bw
    ws_root = tmp_path / "provider"
    install_provider(Path(get_app_data_dir()), ws_root)
    monkeypatch.setenv("FAKE_WS_ROOT", str(ws_root))
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    clone = _repo(ws / "Hive" / "repos" / HOST / "team" / "pkg", f"ssh://{HOST}:2222/team/pkg")
    _brain(ws, "P", [_binding(f"https://{HOST}/team/pkg.git")])
    wt = tmp_path / "sessions" / "n1" / "pkg"
    wt.parent.mkdir(parents=True)
    _git(clone, "worktree", "add", "-q", "-b", "s-n1", str(wt))
    out = bw.ensure_session(wt)
    assert out.get("ok") is True, out
    (call,) = calls(ws_root)
    assert call["stdin"]["repos"][0]["contract"] == CONTRACT
    assert call["stdin"]["repos"][0]["contract"]["version_set"] == "VS/secret-7"


@pytest.mark.parametrize("raises", [False, True])
def test_a_clone_in_an_orders_place_never_takes_a_binding_by_url(tmp_path, ws, monkeypatch, raises):
    """A clone where a work order's clone sits (here a hive-work root whose order link is
    gone) takes the order's contract alone, none here, even when reading the order fails;
    a clone anywhere else still finds its binding by URL."""
    from core import build_workspace as bw
    from core import hive_workspace
    if raises:
        def broken(*a, **k):
            raise OSError("unreadable order")
        monkeypatch.setattr(hive_workspace, "clone_contract", broken)
    url = f"https://{HOST}/team/pkg.git"
    d = _brain(ws, "P", [_binding(url)])
    placed = _repo(tmp_path / "base" / "hive-work" / ("so_" + "a" * 12) / "repos" / "pkg", url)
    assert hive_workspace.is_order_clone_place(placed)
    assert bw._run_contract(d, placed) is None
    assert bw._session_contract(placed, url) is None
    elsewhere = _repo(tmp_path / "hive" / "pkg", url)
    assert not hive_workspace.is_order_clone_place(elsewhere)
    assert bw._run_contract(d, elsewhere) == CONTRACT
    assert bw._session_contract(elsewhere, url) == CONTRACT
