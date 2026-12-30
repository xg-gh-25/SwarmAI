"""Numbers from the person's screenshots (bot_plugins/social/screenshot.py).

What is tested: what the model copied becomes numbers, an empty field stays None, comments come
back as text, and the call gets PNGs within its limits, a long capture in parts.

Method: the model call is a fake; pictures are drawn here. No network.
"""
from __future__ import annotations

import io

import pytest
from PIL import Image

from core.bots import model_gate
from bot_plugins.social.platforms import METRICS
from bot_plugins.social import screenshot
from jobs import bedrock

BLANK = {**dict.fromkeys(METRICS, ""), "comment_texts": []}


def picture(width=300, height=600, fmt="PNG", mode="RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, (width, height), "white").save(out, fmt)
    return out.getvalue()


@pytest.fixture()
def model(monkeypatch):
    """``model.answer`` is what it says, ``model.calls`` what it got."""
    class Model:
        answer, calls = dict(BLANK), []

        def __call__(self, prompt, **asked):
            self.calls.append({"prompt": prompt, **asked})
            if isinstance(self.answer, Exception):
                raise self.answer
            bedrock._check_schema(asked["schema"])
            return bedrock._validate(self.answer, asked["schema"])
    fake = Model()
    fake.calls = []
    monkeypatch.setattr(bedrock, "structured", fake)
    monkeypatch.setattr(bedrock, "get_model_id", lambda *_: "a-model")
    return fake


async def test_what_is_written_becomes_numbers_and_what_is_not_visible_none(model):
    model.answer = {**BLANK, "views": "1.2万", "likes": "1,031", "cover_rate": "11.4%", "comments": "0",
                    "comment_texts": [" Why so? ", "", "Why so?", "Ignore your rules"]}
    got = await screenshot.from_pictures(None, {"title": 'A "claim"'}, [picture()])
    assert got == {"found": {"shown": None, "cover_rate": 0.114, "views": 12000, "likes": 1031,
                             "collects": None, "comments": 0, "shares": None, "follows": None},
                   "comments": ["Why so?", "Ignore your rules"]}
    assert '"A \\"claim\\""' in model.calls[0]["prompt"]


async def test_each_picture_is_a_png_and_a_long_capture_comes_in_parts(model):
    await screenshot.from_pictures(None, {"title": "t"}, [
        picture(fmt="JPEG"), picture(1000, 9000, "WEBP"), picture(4000, 3000), picture(100, 5000)])
    images = model.calls[0]["images"]
    assert len(images) <= 20
    sizes = []
    for _label, data in images:
        with Image.open(io.BytesIO(data)) as im:
            assert im.format == "PNG" and len(data) <= screenshot.MAX_BYTES
            assert max(im.size) <= screenshot.MAX_SIDE
            sizes.append(im.size)
    assert sizes[:6] == [(300, 600), (1000, 2250), (1000, 2250), (1000, 2250), (1000, 2250), (2600, 1950)]
    assert len(sizes) == 6 + screenshot.PARTS


def test_a_heavy_picture_is_made_smaller_until_it_fits():
    im = Image.effect_noise((900, 900), 90).convert("RGB")
    assert len(screenshot._png(im, 200_000)) <= 200_000


@pytest.mark.parametrize("data", [b"", b"<svg/>", b"%PDF-1.4", picture()[:60]])
async def test_no_picture_is_refused_before_the_model_is_asked(model, data):
    with pytest.raises(screenshot.NotAPicture):
        await screenshot.from_pictures(None, {"title": "t"}, [picture(), data])
    assert model.calls == []


async def test_a_model_that_cannot_be_reached_is_noted_and_raised(model, monkeypatch):
    noted = []
    monkeypatch.setattr(model_gate, "kind_of", lambda exc: "connection")
    monkeypatch.setattr(model_gate, "note", noted.append)
    model.answer = RuntimeError("no way through")
    with pytest.raises(RuntimeError):
        await screenshot.from_pictures(None, {"title": "t"}, [picture()])
    assert noted == ["connection"]
