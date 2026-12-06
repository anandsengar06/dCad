#!/usr/bin/env python3
"""Renders the trailer from real captures. Usage: render.py <workDir> <outDir> [--draft]

Reads scenes.json, the captured shots (<work>/shots/*.png, 3840x1800) and the caption bars / cards (<work>/overlays/*.png).
Every frame is a sub-pixel crop of a real capture (smooth ease-in/out zoom and pan, no flicker), cross-faded between clips, with
the caption bar under it so no UI is ever covered. Frames go to ffmpeg through a pipe. Writes dronecad-trailer.mp4 / .webm,
dronecad-trailer.vtt (the same captions, for the <track>) and dronecad-trailer-poster.jpg. No audio is produced on purpose.
"""
import json, subprocess, sys, os, math
from pathlib import Path
import numpy as np
from PIL import Image

here = Path(__file__).parent
work, out = Path(sys.argv[1]), Path(sys.argv[2])
draft = "--draft" in sys.argv
cfg = json.loads((here / "scenes.json").read_text())
FPS, (W, H), BAR, FADE = cfg["fps"], cfg["size"], cfg["bar"], cfg["fade"]
VIEW_H = H - BAR
out.mkdir(parents=True, exist_ok=True)

def ease(t):                       # smootherstep: zero velocity at both ends
    t = min(1.0, max(0.0, t))
    return t * t * t * (t * (t * 6 - 15) + 10)

# ---- timeline: flat list of clips; each starts FADE before the previous one ends
clips, t0 = [], 0.0
cues = []
for s in cfg["scenes"]:
    items = s["clips"] if "clips" in s else [{"card": s["card"], "dur": s["dur"]}]
    first = t0
    for c in items:
        clips.append(dict(c, scene=s["id"], start=t0, end=t0 + c["dur"], overlay=work / "overlays" / f'{s["id"]}.png'))
        t0 += c["dur"] - FADE
    last_end = clips[-1]["end"]
    if "caption" in s:
        cues.append((first + 0.5, last_end - 0.4, s["caption"]))
total = clips[-1]["end"]
n_frames = int(round(total * FPS))
print(f"{len(clips)} clips, {total:.1f} s, {n_frames} frames")

def vtt_time(x):
    h, m = int(x // 3600), int(x % 3600 // 60); s = x % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"
(out / "dronecad-trailer.vtt").write_text("WEBVTT\n\n" + "\n".join(f"{i+1}\n{vtt_time(a)} --> {vtt_time(b)}\n{text}\n" for i, (a, b, text) in enumerate(cues)))

# ---- sources
cache = {}
def load(path):
    if path not in cache:
        cache[path] = Image.open(path).convert("RGB")
        if len(cache) > 6: cache.pop(next(iter(cache)))
    return cache[path]

def clip_frame(c, t):
    """RGB uint8 array (H, W, 3) of this clip at absolute time t."""
    u = (t - c["start"]) / c["dur"]
    if "card" in c:
        return np.asarray(load(c["overlay"]))
    src = load(work / "shots" / (c["shot"] + ".png"))
    sw, sh = src.size
    f, to = c["cam"]["from"], c["cam"]["to"]
    e = ease(u)
    z = f["z"] + (to["z"] - f["z"]) * e
    cx = f["x"] + (to["x"] - f["x"]) * e
    cy = f["y"] + (to["y"] - f["y"]) * e
    cw, ch = sw / z, sh / z
    x0 = min(max(cx * sw - cw / 2, 0), sw - cw); y0 = min(max(cy * sh - ch / 2, 0), sh - ch)
    view = src.resize((W, VIEW_H), Image.LANCZOS, box=(x0, y0, x0 + cw, y0 + ch))
    bar = Image.open(c["overlay"]).convert("RGB")
    canvas = Image.new("RGB", (W, H)); canvas.paste(view, (0, 0)); canvas.paste(bar, (0, VIEW_H))
    return np.asarray(canvas)

def frame_at(t):
    active = [c for c in clips if c["start"] <= t < c["end"] + 1e-9]
    if not active: active = [clips[-1]]
    if len(active) == 1:
        a = active[0]
        # first and last clip fade from / to black
        fade_in = ease((t - a["start"]) / FADE) if a is clips[0] else 1.0
        fade_out = ease((a["end"] - t) / FADE) if a is clips[-1] else 1.0
        img = clip_frame(a, t)
        k = fade_in * fade_out
        return img if k >= 0.999 else (img * k).astype(np.uint8)
    a, b = active[0], active[1]
    k = ease((t - b["start"]) / FADE)
    A, B = clip_frame(a, t).astype(np.float32), clip_frame(b, t).astype(np.float32)
    return (A * (1 - k) + B * k).astype(np.uint8)

crf, preset = ("30", "veryfast") if draft else ("33", "slow")
mp4 = out / "dronecad-trailer.mp4"
cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
       "-an", "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.0",
       "-movflags", "+faststart", "-g", "60", "-metadata", "title=DroneCAD trailer", str(mp4)]
ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
poster_t = None
for i in range(n_frames):
    t = i / FPS
    ff.stdin.write(frame_at(t).tobytes())
    if i % 300 == 0: print(f"frame {i}/{n_frames}", flush=True)
ff.stdin.close(); ff.wait()
if ff.returncode: sys.exit("ffmpeg failed")
# poster: a frame from the balance scene when present (a real capture with a readable result), else from the middle
pt = next((c["start"] + 2.5 for c in clips if c["scene"] == "balance"), total / 2)
Image.fromarray(frame_at(pt)).convert("RGB").resize((1280, 720), Image.LANCZOS).save(out / "dronecad-trailer-poster.jpg", quality=84, optimize=True)
if not draft:
    subprocess.check_call(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-an", "-c:v", "libvpx-vp9", "-vf", "scale=1280:720:flags=lanczos", "-crf", "53", "-b:v", "0",
                           "-row-mt", "1", "-deadline", "good", "-cpu-used", "3", "-pix_fmt", "yuv420p", str(out / "dronecad-trailer.webm")])
for f in sorted(out.glob("dronecad-trailer*")):
    print(f.name, f"{f.stat().st_size/1e6:.2f} MB")
