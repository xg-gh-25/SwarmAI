"""A stand-in for the publishing Bot's platform, and the person's hands in its window.

The pages have the controls the Bot's page driver works with (bot_plugins/publishing/driver/xiaohongshu.mjs)
and a publish button that nothing but a person may press. What a walk does as the person:

- ``POST /fm/do`` ``{"act": "tab" | "publish"}``: press the tab for picture posts, or publish;
- ``POST /fm/close``: close the window, through the browser's debugging port;
- ``GET /fm/form``: what the form holds, whether publish was pressed, and by whom.

It binds 127.0.0.1 only. Usage: python stand_in.py --port N --profile <the browser's profile>
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FORM = """
<button onclick="field.accept='.jpg,.jpeg,.png,.webp'" id="tab">上传图文</button>
<input id="field" class="upload-input" type="file" multiple accept=".mp4,.mov">
<div id="form" style="display:none">
  <div class="d-input"><input id="title"></div>
  <div class="tiptap" id="text" contenteditable="true" style="white-space:pre-wrap"></div>
  <div onclick="drop.style.display='block'">添加内容类型声明</div>
  <div class="declaration-drop-down" id="drop" style="display:none">
    <div class="d-option-content" onclick="declared=true;drop.style.display='none'">笔记含AI合成内容</div></div>
  <button id="publish">发布</button>
</div>
<script>
  let declared = false, files = 0, published = '';
  field.onchange = () => { files = field.files.length; form.style.display = 'block'; };
  publish.onclick = (e) => { published = e.isTrusted ? 'a program' : 'the person'; };
  setInterval(async () => {
    const held = { files, title: title.value, text: text.innerText, declared, published };
    const act = await (await fetch('/held', { method: 'POST', body: JSON.stringify(held) })).text();
    if (act) document.getElementById(act)?.click();
  }, 60);
</script>"""
DATA = "<script>fetch('/api/galaxy/user/info'); fetch('/api/galaxy/note/list')</script>"


class Platform(BaseHTTPRequestHandler):
    profile = Path(".")
    held: dict = {}
    acts: list[str] = []

    def log_message(self, *_args) -> None:
        pass

    def _send(self, body: str, kind: str = "text/html; charset=utf-8", status: int = 200) -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, body: object) -> None:
        self._send(json.dumps(body), "application/json")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.partition("?")[0]
        if path == "/fm/form":
            self._json(self.held)
        elif path == "/api/galaxy/user/info":
            self._json({"data": {"phone": "13800000000", "real_name": "Somebody"}})
        elif path == "/api/galaxy/note/list":
            title = self.held.get("title")
            self._json({"data": {"total": 1 if title else 0, "note_infos": [{
                "id": "p1", "title": title, "type": 1, "post_time": int(time.time() * 1000), "read_count": 640,
                "like_count": 31, "fav_count": 58, "comment_count": 6, "share_count": 2}] if title else []}})
        else:
            self._send("<!doctype html><meta charset=utf-8>" + {
                "/publish/publish": FORM, "/statistics/data-analysis": DATA}.get(path, "home"))

    def do_POST(self) -> None:  # noqa: N802
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.path == "/held":
            type(self).held = json.loads(body)
            self._send(self.acts.pop(0) if self.acts else "", "text/plain")
        elif self.path == "/fm/do":
            self.acts.append(json.loads(body)["act"])
            self._json({})
        elif self.path == "/fm/close":
            port = (self.profile / "DevToolsActivePort").read_text().split()[0]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as answer:
                tabs = [t["id"] for t in json.load(answer) if t["type"] == "page"]
            for tab in tabs:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{tab}", timeout=5).close()
            self._json({"closed": len(tabs)})
        else:
            self._send("", status=404)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--profile", type=Path, required=True)
    args = ap.parse_args()
    Platform.profile = args.profile
    ThreadingHTTPServer(("127.0.0.1", args.port), Platform).serve_forever()
