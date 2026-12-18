"""The pinned on-device model install (core.stt_models), following core.media_tools' pin pattern.

Questions: is a file kept only when its SHA-256 matches the pin; is ready.json written last and
the folder renamed into place in one step (a half-done folder is never used); does install=False
never download; is a URL outside the model hosts refused before any request; is the product pin
a fixed revision with a checksum per file.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from core import stt_models


def _pin(contents: dict[str, bytes], pin_id: str = "test-pin") -> stt_models.ModelPin:
    return stt_models.ModelPin(
        id=pin_id, engine="sensevoice",
        files=tuple(stt_models.ModelFile(n, f"https://huggingface.co/x/resolve/abc/{n}",
                                         hashlib.sha256(b).hexdigest(), len(b)) for n, b in contents.items()),
        licence="test", source="https://huggingface.co/x")


@pytest.fixture
def models(tmp_path, monkeypatch):
    monkeypatch.setattr(stt_models, "models_dir", lambda: tmp_path / "stt_models")
    return tmp_path / "stt_models"


def _serving(contents: dict[str, bytes], log: list):
    def download(url: str, dest: Path) -> None:
        log.append(url)
        dest.write_bytes(contents[url.rsplit("/", 1)[1]])
    return download


def test_install_checks_every_file_and_writes_ready_last(models):
    contents = {"model.int8.onnx": b"weights", "tokens.txt": b"a 0\nb 1\n"}
    pin = _pin(contents)
    log: list = []
    folder = stt_models.ensure(pin, install=True, download=_serving(contents, log))
    assert folder == models / pin.id
    assert (folder / "model.int8.onnx").read_bytes() == b"weights"
    ready = json.loads((folder / "ready.json").read_text())
    assert ready["pin"] == pin.id and set(ready["files"]) == set(contents)
    assert stt_models.ready_folder(pin) == folder
    assert not list(models.glob(".install-*"))                    # the staged folder is gone
    # a second call uses the installed folder and downloads nothing
    assert stt_models.ensure(pin, install=True, download=_serving(contents, log)) == folder
    assert len(log) == 2


def test_a_checksum_mismatch_keeps_nothing(models):
    pin = _pin({"model.int8.onnx": b"weights", "tokens.txt": b"t"})
    with pytest.raises(stt_models.SttModelUnavailable, match="does not match its pinned checksum"):
        stt_models.ensure(pin, install=True, download=_serving({"model.int8.onnx": b"REPLACED", "tokens.txt": b"t"}, []))
    assert not (models / pin.id).exists()
    assert stt_models.ready_folder(pin) is None


def test_a_folder_without_ready_json_is_not_used(models):
    contents = {"tokens.txt": b"t"}
    pin = _pin(contents)
    (models / pin.id).mkdir(parents=True)
    (models / pin.id / "tokens.txt").write_bytes(b"t")             # files there, but the install never finished
    assert stt_models.ready_folder(pin) is None
    with pytest.raises(stt_models.SttModelUnavailable, match="not installed yet"):
        stt_models.ensure(pin, install=False)


def test_install_false_never_downloads(models):
    pin = _pin({"tokens.txt": b"t"})

    def boom(url, dest):
        raise AssertionError("downloaded")
    with pytest.raises(stt_models.SttModelUnavailable):
        stt_models.ensure(pin, install=False, download=boom)


def test_a_failed_download_is_one_line_and_keeps_nothing(models):
    pin = _pin({"tokens.txt": b"t"})

    def offline(url, dest):
        raise OSError("network is unreachable")
    with pytest.raises(stt_models.SttModelUnavailable, match="download failed"):
        stt_models.ensure(pin, install=True, download=offline)
    assert not (models / pin.id).exists()


@pytest.mark.parametrize("url", ["http://huggingface.co/x", "https://evil.example/x",
                                 "https://huggingface.co.evil.example/x", "file:///etc/passwd"])
def test_downloads_only_from_the_model_hosts(url, tmp_path):
    with pytest.raises(stt_models.SttModelUnavailable, match="refusing"):
        stt_models._download(url, tmp_path / "f")


def test_the_product_pin_is_a_fixed_revision_with_checksums():
    pin = stt_models.SENSEVOICE
    assert {f.name for f in pin.files} == {"model.int8.onnx", "tokens.txt"}
    for f in pin.files:
        assert "/resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/" in f.url   # a commit, never "main"
        assert len(f.sha256) == 64 and f.size > 0
        assert stt_models._allowed(f.url)


def test_a_redirect_off_the_model_hosts_is_refused():
    import urllib.request

    class Fp:
        closed = False

        def close(self):
            self.closed = True
    fp = Fp()
    req = urllib.request.Request(stt_models.SENSEVOICE.files[1].url)
    with pytest.raises(stt_models.SttModelUnavailable, match="redirected"):
        stt_models._HostRedirects().redirect_request(req, fp, 302, "Found", {}, "https://evil.example/tokens.txt")
    assert fp.closed
    # the CDN the pinned host redirects to is followed
    ok = stt_models._HostRedirects().redirect_request(req, Fp(), 302, "Found", {}, "https://us.aws.cdn.hf.co/x")
    assert ok is not None and ok.full_url == "https://us.aws.cdn.hf.co/x"


def test_a_body_larger_than_the_pin_is_cut_off(tmp_path, monkeypatch):
    f = stt_models.SENSEVOICE.files[1]

    class Resp:
        headers = {"Content-Length": ""}

        def __init__(self):
            self.left = f.size + (1 << 20) * 2

        def read(self, n):
            if self.left <= 0:
                return b""
            k = min(n, self.left)
            self.left -= k
            return b"x" * k

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(stt_models._OPENER, "open", lambda url, timeout=60: Resp())
    with pytest.raises(stt_models.SttModelUnavailable, match="larger than its pinned"):
        stt_models._download(f.url, tmp_path / "tokens.txt")


def test_only_pinned_urls_are_downloaded(tmp_path):
    with pytest.raises(stt_models.SttModelUnavailable, match="refusing"):
        stt_models._download("https://huggingface.co/someone/else/resolve/main/model.onnx", tmp_path / "m")
