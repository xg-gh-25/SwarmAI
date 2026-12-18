#!/usr/bin/env python3
"""frame.py: one still from a video, with SwarmAI's ffmpeg, as PNG, JPEG or BMP.

  frame.py --video build/picture.mp4 --at 12.4 --out review/f-12.4.png
  frame.py --video build/S03.mp4 --frame 90 --out review/S03-f90.jpg

SwarmAI's ffmpeg is FFmpeg + x264 only: it has no PNG encoder ("Encoder not found" for a .png). It writes BMP (and
JPEG, PPM) itself, so this script asks it for one BMP on a pipe and lets PIL write the format the file name asks for:
.png, .jpg / .jpeg or .bmp. --at is seconds from the video's start: the first frame that starts at or after it
(ffmpeg's fast seek); --frame is the frame number, counted from 0, decoded exactly (slower on a long video). Run it like every script of this skill:
"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/frame.py" ... (ffmpeg comes from scripts/media.py, never from PATH).

Exit codes: 0 written, 1 ffmpeg could not give that frame (the video is unreadable, or the time or frame is past its
end), 2 usage or environment error (unknown output format, no PIL, no ffmpeg).
"""
import argparse
import io
import os
import subprocess
import sys

sys.dont_write_bytecode = True     # do not leave __pycache__ in the skill
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import media as MEDIA  # noqa: E402  (ffmpeg: SwarmAI's media tools, core.media_tools)

FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".bmp": "BMP"}
JPEG_QUALITY = 92
FFMPEG_TIMEOUT_S = 300      # one frame of a long film: a fast seek, then one decoded frame


class FrameError(Exception):
    """ffmpeg gave no frame -> exit 1"""


def grab(video, out, at=None, frame=None):
    """write the frame of `video` at `at` seconds (or frame number `frame`) to `out`; returns (width, height)"""
    fmt = FORMATS.get(os.path.splitext(out)[1].lower())
    if fmt is None:
        raise ValueError(f"--out {out!r}: the file name ends in one of {', '.join(FORMATS)}")
    from PIL import Image
    if frame is not None:
        pick = ["-i", video, "-vf", f"select=eq(n\\,{int(frame)})", "-fps_mode", "passthrough"]
    else:
        pick = ["-ss", f"{float(at):.6f}", "-i", video]
    cmd = [MEDIA.tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin"] + pick + \
        ["-frames:v", "1", "-f", "image2pipe", "-c:v", "bmp", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=FFMPEG_TIMEOUT_S)  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
    except subprocess.TimeoutExpired:
        raise FrameError(f"ffmpeg did not give the frame within {FFMPEG_TIMEOUT_S} s") from None
    if r.returncode != 0 or not r.stdout:
        why = r.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no frame there (past the end?)"]
        raise FrameError(f"ffmpeg gave no frame of {video} at {'frame ' + str(frame) if frame is not None else str(at) + ' s'}: "
                         f"{why[0]}")
    im = Image.open(io.BytesIO(r.stdout))
    im.load()
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = out + ".part"
    if fmt == "JPEG":
        im.convert("RGB").save(tmp, fmt, quality=JPEG_QUALITY)
    else:
        im.save(tmp, fmt)
    os.replace(tmp, out)
    return im.size


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write one frame of a video as PNG, JPEG or BMP with SwarmAI's ffmpeg "
                                             "(it has no PNG encoder: it writes BMP, PIL writes the rest).")
    ap.add_argument("--video", required=True, help="the video file")
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--at", type=float, help="seconds from the start")
    which.add_argument("--frame", type=int, help="frame number, from 0")
    ap.add_argument("--out", required=True, help="output image: .png, .jpg, .jpeg or .bmp")
    a = ap.parse_args(argv)
    if (a.at is not None and a.at < 0) or (a.frame is not None and a.frame < 0):
        ap.error("--at and --frame are not negative")
    if not os.path.isfile(a.video):
        print(f"error: no video at {a.video}", file=sys.stderr)
        return 2
    try:
        w, h = grab(a.video, a.out, at=a.at, frame=a.frame)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except ImportError:
        print("error: Pillow is required (SwarmAI's Python bundles it: run with \"$SWARM_BACKEND_BIN\" py)", file=sys.stderr)
        return 2
    except MEDIA.MediaToolsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except FrameError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {a.out} ({w}x{h})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
