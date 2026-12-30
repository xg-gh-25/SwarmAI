"""The app's backend, with the outside of the Social Bot replaced: each platform is the
stand-in beside this file, also at the addresses the person's browser opens and for the folder it shows, and the browser is the walks' own headless one instead of the Google
Chrome of this machine. So no walk opens the real platform, whatever it presses.

Started in place of ``uvicorn main:app`` for every walk. One thing more is made possible: a
structured call of the backend reaches the model's stand-in (fixtures/model). botocore sends a
bearer key over TLS only, which that one, on this machine and with a made-up key, does not speak.
Usage (from backend/): python serve.py --port N --platform http://127.0.0.1:M
"""
from __future__ import annotations

import argparse
import dataclasses
import os
import sys

sys.path[0] = os.getcwd()       # as `python -m uvicorn` has it, in place of this file's folder


def stand_in(at: str) -> None:
    from urllib.parse import urlencode

    from core.feature_map import runtime
    from bot_plugins.social import platforms        # before what reads it when it is loaded
    for name, real in list(platforms.PLATFORMS.items()):
        platforms.PLATFORMS[name] = dataclasses.replace(
            real, hosts=("127.0.0.1",), publish_url=f"{at}/publish/publish", home_url=f"{at}/new/home",
            data_url=f"{at}/statistics/data-analysis")
    from bot_plugins.social import channels, posts, window
    made = channels.address
    channels.address = lambda channel, what, **more: f"{at}/opened/{what}?{urlencode({'of': made(channel, what, **more)})}"
    posts._open_folder = lambda _folder: None
    window._launch = lambda: {
        "executable": str(runtime.headless_shell(runtime.ensure(install=False))), "headless": True,
        "args": ["--remote-debugging-port=0"], "tempo": 0.1}


def answered_structured_calls() -> None:
    from botocore.auth import BearerAuth
    real = BearerAuth.add_auth

    def add_auth(self, request) -> None:
        if request.url.startswith("http://127.0.0.1:") and b'"toolConfig"' in (request.body or b""):
            request.headers["Authorization"] = f"Bearer {self.auth_token.token}"
        else:
            real(self, request)
    BearerAuth.add_auth = add_auth


if __name__ == "__main__":
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--platform", required=True)
    args = ap.parse_args()
    stand_in(args.platform)
    answered_structured_calls()
    uvicorn.run("main:app", host="127.0.0.1", port=args.port)
