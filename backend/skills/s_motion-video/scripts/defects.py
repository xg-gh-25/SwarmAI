#!/usr/bin/env python3
"""Frame-level defects of the rendered picture (port of Slate's flash.py: its flash and jump thresholds).

  defects.py --project P [--video build/picture.mp4]   -> review/defects.json

Decodes the video once to 192x108 grayscale and reports, per scene (scene boundaries from storyboard durations):
  flashes      a frame that differs from both neighbours while the neighbours match each other   -> FAIL (exit 1)
  jumps        a region that snaps into place in one frame (no in-between frames); whole-frame
               changes (> 50 % of blocks) are hard cuts and do not count; >= 4 in a scene -> note
  still        nothing in the frame moves as fast as a viewer sees for >= 2.5 s (rule: never fully still > 2 s) -> note.
               Measured as perceived motion, not as a per-frame difference (a slow camera push changes each frame by
               less than the encoder's noise, yet a viewer sees it move): per 24x18 block of the 192x108 frame
               (slightly blurred), the optical flow (Lucas-Kanade) to the frame 1 s and 0.7 s later says how far its
               edges moved, independent of contrast, as a share of the frame width per second, independent of
               resolution; the median over 0.5 s of pairs decides. A stretch moves when its fastest textured block
               moves at least PERCEIVED_SPEED, 0.15 % of the frame width per second (motion against a still frame
               edge is seen from about 2 arcmin/s; a frame 25 degrees wide, a phone held sideways, makes that about
               3 px/s at 1920 px), or a flat block changes by FLAT_CHANGE grey levels (a fade, a colour change).
               Accuracy: exact on smooth texture; rendered text reads 10-25 % fast, so a motion within that of the
               threshold may go either way. A static render measures under 0.06 %/s.
  motion       mean frame difference; curve = 12-bin motion curve; seam = 3 diffs either side of each scene start
When storyboard captions are on, the caption band (bottom 16 %) is masked for jumps / still, because
caption lines swap in one frame by design. Flashes are measured on the full frame.
Move length (every move >= 0.25 s) is not measured here: an eased move spends most of its time in a tail too small
to see in a pixel diff, and a shot-long camera push keeps every frame moving. check.py reads it exactly from the
registered timeline instead.
Exit codes: 0 no flash, 1 flash found, 2 usage/env error.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import media as MEDIA  # noqa: E402  (ffmpeg/ffprobe: SwarmAI's media tools, core.media_tools)

try:
    import numpy as np
except ImportError:
    print("error: numpy is required (python3 -m pip install numpy)", file=sys.stderr)
    sys.exit(2)

W, H = 192, 108
BW, BH = 24, 18
JUMP_DIFF, JUMP_SHARE, CUT_FRACTION, STILL_S = 6.0, 0.55, 0.5, 2.5
JUMPS_MAX = 4              # jumps per scene before it becomes a note
PERCEIVED_SPEED = 0.15     # % of the frame width per second: the slowest motion a viewer sees (see the docstring)
MOTION_LAGS_S = (1.0, 0.7)  # frames this far apart are compared (two lags: a motion that comes back within one is seen by the other)
TEXTURED = 0.5             # rms gradient (grey levels per pixel, after the blur) from which a block has edges to measure
FLAT_CHANGE = 1.5          # grey levels a flat block must change by over one lag to count as visible change
SMOOTH_S = 0.5             # the speed is the median over this long a stretch of pairs: one noisy pair decides nothing
QUIET_RUN_S = 0.5          # a run of quiet frame pairs this long is a still stretch (shorter: a moment of a motion)
CHUNK = 240                # frames per chunk when measuring motion (bounds memory on long films)
MIN_MOVE_S = 0.25          # every move lasts at least this long
CURVE_BINS = 12
CAPTION_BAND = 0.16


def ffmpeg():
    """ffmpeg from SwarmAI's media tools (media.py: pinned, installed on first use); exit 2 with one line when it
    cannot be had"""
    try:
        return MEDIA.tool("ffmpeg")
    except MEDIA.MediaToolsError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


def frames(path):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", path, "-vf", f"scale={W}:{H}:flags=area,format=gray",  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
                        "-f", "rawvideo", "-"], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"cannot decode {path}: {r.stderr.decode('utf-8', 'replace')[-300:]}")
    raw = r.stdout
    n = len(raw) // (W * H)
    return np.frombuffer(raw[: n * W * H], np.uint8).reshape(n, H, W).astype(np.int16)


def mean_diff(f):
    return np.abs(np.diff(f, axis=0)).mean(axis=(1, 2)) if len(f) > 1 else np.zeros(0)


def flashes(f, fps):
    d = lambda i, j: float(np.abs(f[i] - f[j]).mean())  # noqa: E731
    out = []
    for i in range(1, len(f) - 1):
        a, b = d(i, i - 1), d(i + 1, i)
        if min(a, b) > 3 and d(i + 1, i - 1) < min(a, b) / 3:
            out.append({"frame": i, "t": round(i / fps, 2), "in": round(a, 1), "out": round(b, 1)})
    return out


def jumps(f, fps):
    if len(f) < 5:
        return []
    diff = np.abs(np.diff(f, axis=0)).astype(np.float32)
    rows, cols = H // BH, W // BW
    db = diff.reshape(len(diff), rows, BH, cols, BW).mean(axis=(2, 4))
    pad = np.pad(db, ((0, 0), (1, 1), (1, 1)))
    nb = sum(pad[:, 1 + dy:1 + dy + rows, 1 + dx:1 + dx + cols] for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    out = []
    for k in range(2, len(db) - 2):
        hot = (db[k] > JUMP_DIFF) & (nb[k] > JUMP_SHARE * nb[k - 2:k + 3].sum(axis=0))
        n = int(hot.sum())
        if n and n < rows * cols * CUT_FRACTION:
            out.append({"frame": k + 1, "t": round((k + 1) / fps, 2), "blocks": n})
    return out


def _blocks(x):
    """(n, H, W) -> (n, rows, cols) block means"""
    rows, cols = H // BH, W // BW
    return x.reshape(len(x), rows, BH, cols, BW).mean(axis=(2, 4))


def _smooth(x):
    """a [1 4 6 4 1] / 16 blur in both directions (about one pixel): the 192x108 frames alias thin strokes, and an
    aliased edge reads a sub-pixel move as a larger one; blurred, the optical flow measures the true displacement"""
    x = x.astype(np.float32)
    k = (1 / 16, 4 / 16, 6 / 16, 4 / 16, 1 / 16)
    for axis in (-1, -2):
        p = np.pad(x, [(0, 0)] * (x.ndim - 1) + [(2, 2)] if axis == -1 else [(0, 0)] * (x.ndim - 2) + [(2, 2), (0, 0)],
                   mode="edge")
        n = x.shape[axis]
        x = sum(w * (p[..., i:i + n] if axis == -1 else p[..., i:i + n, :]) for i, w in enumerate(k))
    return x


def _grad(x):
    """central-difference horizontal and vertical gradients (grey levels per pixel), float32"""
    x = x.astype(np.float32)
    gx, gy = np.zeros_like(x), np.zeros_like(x)
    gx[..., 1:-1] = (x[..., 2:] - x[..., :-2]) / 2
    gy[..., 1:-1, :] = (x[..., 2:, :] - x[..., :-2, :]) / 2
    return gx, gy


def perceived_motion(f, fps, lag_s):
    """per frame i (< n - k, k = the lag in frames): (fastest textured block's speed in % of the frame width per
    second, largest flat block's change in grey levels) between frame i and frame i + k. A block's displacement is
    its least-squares optical flow (Lucas-Kanade: the gradients of both frames against their difference), which
    does not depend on the picture's contrast; a block whose rms gradient is below TEXTURED has no edges to measure
    and counts by its mean change instead."""
    n = len(f)
    k = max(1, min(n - 1, int(round(lag_s * fps))))
    speed, flat = np.zeros(max(0, n - k)), np.zeros(max(0, n - k))
    for a in range(0, n - k, CHUNK):
        b = min(n - k, a + CHUNK)
        f0, f1 = _smooth(_smooth(f[a:b])), _smooth(_smooth(f[a + k:b + k]))
        gx0, gy0 = _grad(f0)
        gx1, gy1 = _grad(f1)
        gx, gy, gt = (gx0 + gx1) / 2, (gy0 + gy1) / 2, f1 - f0
        sxx, syy, sxy = _blocks(gx * gx), _blocks(gy * gy), _blocks(gx * gy)
        sxt, syt = _blocks(gx * gt), _blocks(gy * gt)
        eps = 0.01 * (sxx + syy) + 1e-6           # keeps a one-direction edge from dividing by zero
        a11, a22 = sxx + eps, syy + eps
        det = a11 * a22 - sxy * sxy
        vx = -(a22 * sxt - sxy * syt) / det
        vy = -(a11 * syt - sxy * sxt) / det
        tex = (sxx + syy) >= TEXTURED * TEXTURED
        sp = np.where(tex, np.hypot(vx, vy), 0.0) * 100.0 / W / (k / fps)
        speed[a:b] = sp.reshape(b - a, -1).max(axis=1)
        flat[a:b] = np.where(tex, 0.0, _blocks(np.abs(gt))).reshape(b - a, -1).max(axis=1)
    return speed, flat, k


def running_median(x, width):
    """x smoothed by the median of a centred window of `width` samples (an odd count, at least 1)"""
    w = max(1, int(round(width)) // 2 * 2 + 1)
    if len(x) == 0 or w == 1:
        return x
    p = np.pad(x, w // 2, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(p, w), axis=1)


def still(f, fps):
    """stretches of at least STILL_S in which nothing moves as fast as a viewer sees: [{"from", "to"}] in seconds.
    At each lag, a run of consecutive frame pairs (i, i + lag) that show no visible motion, at least QUIET_RUN_S long,
    makes every frame from its first pair's start to its last pair's end still (so a frozen stretch is found at its
    own edges, not shortened by the lag); a frame is still when every lag says so. A motion that comes back within
    one lag (a breathing drift) matches itself only at isolated moments of the other lag, too short to be a run."""
    n = len(f)
    if n < 2:
        return []
    still_frame = np.ones(n, dtype=bool)
    min_run = max(1, int(round(QUIET_RUN_S * fps)))
    for lag in MOTION_LAGS_S:
        speed, flat, k = perceived_motion(f, fps, lag)
        speed, flat = running_median(speed, SMOOTH_S * fps), running_median(flat, SMOOTH_S * fps)
        quiet = (speed < PERCEIVED_SPEED) & (flat < FLAT_CHANGE)
        covered = np.zeros(n, dtype=bool)
        i = 0
        while i < len(quiet):
            if not quiet[i]:
                i += 1
                continue
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if j - i >= min(min_run, len(quiet)):
                covered[i:j - 1 + k + 1] = True
            i = j
        still_frame &= covered
    out, s = [], None
    for i, x in enumerate(list(still_frame) + [False]):
        if x:
            s = i if s is None else s
        elif s is not None:
            if (i - s) / fps >= STILL_S:
                out.append({"from": round(s / fps, 2), "to": round(i / fps, 2)})
            s = None
    return out



def curve(f, bins=CURVE_BINS):
    if len(f) < 2:
        return [0.0] * bins
    d = mean_diff(f)
    parts = np.array_split(d, min(bins, len(d)))
    out = [round(float(p.mean()), 3) for p in parts]
    return out + [out[-1]] * (bins - len(out))



def analyze(path, fps, scenes, mask_captions=False):
    """scenes = [(id, start_frame, n_frames)]. Times in the per-scene results are seconds from the scene start."""
    full = frames(path)
    n = len(full)
    f = full.copy()
    if mask_captions:
        f[:, int(round(H * (1 - CAPTION_BAND))):, :] = 0
    d_full = mean_diff(full)
    film = {"frames": int(n), "fps": fps, "flashes": flashes(full, fps), "jumps": jumps(f, fps), "still": still(f, fps),
            "motion": round(float(d_full.mean()), 3) if len(d_full) else 0.0,
            "curve": curve(full)}
    out = {}
    for sid, start, cnt in scenes:
        a, b = max(0, start), min(n, start + cnt)
        if b <= a:
            out[sid] = {"flashes": [], "jumps": [], "still": [], "motion": 0.0,
                        "curve": [0.0] * CURVE_BINS, "seam": None, "notes": ["scene missing from the video"]}
            continue
        sub = f[a:b]
        dt = a / fps
        loc = lambda x: {**x, "frame": x["frame"] - a, "t": round(x["t"] - dt, 2)}  # noqa: E731
        sc = {
            "flashes": [loc(x) for x in film["flashes"] if a <= x["frame"] < b],
            "jumps": [loc(x) for x in film["jumps"] if a < x["frame"] < b],     # a jump AT the scene start is the cut
            "still": still(sub, fps),
            "motion": round(float(mean_diff(full[a:b]).mean()), 3) if b - a > 1 else 0.0,
            "curve": curve(full[a:b]),
            "seam": [round(float(x), 2) for x in d_full[max(0, a - 3):a + 3]] if a > 0 else None,
        }
        notes = []
        if sc["flashes"]:
            notes.append("single-frame flash at t=" + ", ".join(str(x["t"]) for x in sc["flashes"]) +
                         ": check whether an element disappears or jumps at those frames")
        if len(sc["jumps"]) >= JUMPS_MAX:
            notes.append(f"{len(sc['jumps'])} one-frame jumps: every move lasts at least {MIN_MOVE_S} s "
                         f"({int(round(MIN_MOVE_S * fps))} frames at {fps:g} fps), with easing")
        if sc["still"]:
            notes.append("frozen " + ", ".join(f"{x['from']}-{x['to']}s" for x in sc["still"]) +
                         f": nothing moves as fast as a viewer sees ({PERCEIVED_SPEED:g} % of the frame width per second); "
                         "keep something moving: the film layer's default push (film.json \"push\": true; an end scale "
                         "such as 1.03 is slower on a long scene), plate drift, a counter, a breathing drift")
        sc["notes"] = notes
        out[sid] = sc
    return {"film": film, "scenes": out}


def probe_fps(path):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", path], capture_output=True, text=True)  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
    m = re.search(r"([\d.]+) fps", r.stderr)
    return float(m.group(1)) if m else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Detect flashes, jumps and frozen stretches in the rendered picture.")
    ap.add_argument("--project", required=True)
    ap.add_argument("--video", help="video to analyse (default build/picture.mp4)")
    a = ap.parse_args(argv)
    proj = os.path.abspath(a.project)
    sbp = os.path.join(proj, "storyboard.json")
    if not os.path.isfile(sbp):
        print(f"error: no storyboard.json in {proj}", file=sys.stderr)
        return 2
    try:
        sb = json.load(open(sbp, encoding="utf-8"))
        fps = float(sb["fps"])
        scenes, acc = [], 0
        for s in sb["scenes"]:
            if not isinstance(s.get("duration"), (int, float)):
                raise ValueError(f"{s.get('id')}: duration not set")
            cnt = max(1, int(round(float(s["duration"]) * fps)))
            scenes.append((s["id"], acc, cnt))
            acc += cnt
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
        print(f"error: storyboard.json: {e}", file=sys.stderr)
        return 2
    video = os.path.abspath(a.video) if a.video else os.path.join(proj, "build", "picture.mp4")
    if not os.path.isfile(video):
        print(f"error: {video} not found (run render.py --join)", file=sys.stderr)
        return 2
    vf = probe_fps(video)
    if vf and abs(vf - fps) > 0.01:
        print(f"warning: video is {vf} fps, storyboard says {fps}", file=sys.stderr)
    try:
        res = analyze(video, fps, scenes, mask_captions=sb.get("captions", True) is not False)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    film = res["film"]
    if film["frames"] != acc:
        film["frame_mismatch"] = f"video has {film['frames']} frames, storyboard {acc}"
    res["video"] = os.path.relpath(video, proj) if video.startswith(proj) else video
    res["ok"] = not film["flashes"]
    os.makedirs(os.path.join(proj, "review"), exist_ok=True)
    out = os.path.join(proj, "review", "defects.json")
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{res['video']}: {film['frames']} frames, motion {film['motion']}, flashes {len(film['flashes'])}"
          + (f", {film['frame_mismatch']}" if "frame_mismatch" in film else ""))
    for sid, sc in res["scenes"].items():
        print(f"  {sid}: motion {sc['motion']}, jumps {len(sc['jumps'])}, "
              f"still {len(sc['still'])}, flashes {len(sc['flashes'])}")
        for note in sc["notes"]:
            print(f"    note: {note}")
    print(f"wrote {os.path.relpath(out, proj)}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
