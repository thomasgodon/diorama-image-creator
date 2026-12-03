"""Light the generated image: per-switch light layers + the baked "lights on" image.

light = surface colour (from the generated day image) x light falling on it (Blender pass)
        x lamp colour  +  the lamp / lit window itself  +  a soft bloom around it

usage: python light_passes.py <work_dir> <base.png> <align.npz> <out_dir> --name day|night
                              [--day day.png] [--strength F] [--gain <switch|lamp|window>=F ...]
  work_dir    the render work dir (export/scene.json and passes/ from render.py ... passes)
  base.png    the delivered generated image the light lands on (deliver.py output)
  align.npz   align.py result for base.png
  --name      day -> <out>/day.webp + day_on.webp; night -> night.webp + night_on.webp
  --day       (night only) the delivered day image: surface colours come from it, the detail
              from the night image (the night image is too dark to read colours from)
  --strength  how strong the lights are in the baked _on image (default day 0.35, night 0.7)
  --gain      per switch, or for all lamps / all lit windows: multiply the light (try 0.5-2)
Writes:
  <out>/<name>.webp, <out>/<name>_on.webp
  <out>/passes/<name>/light_<switch>.webp    additive layer per switch (black = no light)
  <out>/passes/<name>/preview_<switch>.png   base + only that switch
  <out>/lights.json                          switches, lamp names, dot position in %, coverage
"""
import argparse
import json
import math
import os
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import lin_to_srgb, srgb_to_lin, target_mask  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("work")
ap.add_argument("base")
ap.add_argument("align")
ap.add_argument("out")
ap.add_argument("--name", required=True, choices=["day", "night"])
ap.add_argument("--day")
ap.add_argument("--strength", type=float)
ap.add_argument("--gain", action="append", default=[])
a = ap.parse_args()
strength = a.strength if a.strength is not None else (0.35 if a.name == "day" else 0.7)
GAIN = {k: float(v) for k, v in (g.split("=") for g in a.gain)}

with open(os.path.join(a.work, "export", "scene.json")) as fh:
    S = json.load(fh)
pdir = os.path.join(a.work, "passes")
AL = np.load(a.align)
pout = os.path.join(a.out, "passes", a.name)
os.makedirs(pout, exist_ok=True)

base_im = Image.open(a.base).convert("RGB")
W, H = base_im.size
base = np.asarray(base_im, np.float32) / 255
if a.name == "night" and a.day:
    # surface detail from the night image, colour/brightness from the (blurred) day image: small
    # differences between the two drawings do not show as a ghost copy
    day = np.asarray(Image.open(a.day).convert("RGB").resize((W, H), Image.LANCZOS), np.float32) / 255
    s_ = 6.0 * W / 1376
    ld, ln = srgb_to_lin(day), srgb_to_lin(base)
    albedo = np.clip(ln * cv2.GaussianBlur(ld, (0, 0), s_) / np.maximum(cv2.GaussianBlur(ln, (0, 0), s_), 1e-3), 0, 1)
    albedo_src = day
else:
    albedo = srgb_to_lin(base)
    albedo_src = base
albedo = albedo.astype(np.float32)
# light only falls on the room of the generated image, not on its background (soft edge)
DIORAMA = cv2.GaussianBlur((target_mask((albedo_src * 255).astype(np.uint8)[..., ::-1].copy()) > 0)
                           .astype(np.float32), (0, 0), 2.0 * W / 1376)

# output pixel -> alignment working pixel -> Blender pixel
WW, WH = (int(v) for v in AL["work_size"])
REF_W = float(AL["ref_size"][0])
ox, oy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
wx = (ox + 0.5) * WW / W - 0.5
wy = (oy + 0.5) * WH / H - 0.5
MAPX = cv2.remap(AL["mapx"].astype(np.float32), wx, wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e5)
MAPY = cv2.remap(AL["mapy"].astype(np.float32), wx, wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e5)


def place(arr):
    f = arr.shape[1] / REF_W
    return cv2.remap(arr.astype(np.float32), MAPX * f, MAPY * f, cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def blur(arr, sigma):
    return cv2.GaussianBlur(arr, (0, 0), max(sigma, 0.1))


def to_output(bx, by):
    """Blender pixel -> output pixel, by nearest lookup in the alignment map."""
    d = (AL["mapx"] - bx) ** 2 + (AL["mapy"] - by) ** 2
    j = int(np.argmin(d))
    y_, x_ = divmod(j, d.shape[1])
    if d.flat[j] > (0.02 * REF_W) ** 2:
        return None
    return (x_ + 0.5) * W / WW, (y_ + 0.5) * H / WH


C = S["camera"]
th = math.tan(C["angle_x"] / 2)
CW, CH = C["width"], C["height"]


def project(p):
    rel = np.array(p) - np.array(C["location"])
    d = rel @ np.array(C["forward"])
    sx, sy = rel @ np.array(C["right"]) / d, rel @ np.array(C["up"]) / d
    k = CW / (2 * th)
    return (sx - C["shift_x"] * 2 * th) * k + CW / 2, CH / 2 - (sy - C["shift_y"] * 2 * th) * k


# kind -> (spill, emitter, bloom). Spill is applied to the auto-exposed pass (see EXPOSURE).
LOOK = {"point": (1.0, 1.6, 0.6), "up": (1.0, 1.2, 0.4), "down": (1.0, 0.8, 0.3), "hidden": (1.0, 0.0, 0.0)}
WIN = (0.5, 0.5, 0.1)
ROOM = np.array([1.0, 0.62, 0.30])

# Auto exposure: watts in a small closed room and in an open garden give wildly different
# amounts of light. One factor for all switches (keeps their relative strength): the median
# over the switches of the 95th percentile of the light on the lit part of the room -> 1.0.
IRR = {}
for key in S["switches"]:
    p_ = os.path.join(pdir, f"{key}_irr.npy")
    if os.path.exists(p_):
        IRR[key] = place(np.load(p_).astype(np.float32))
p95 = [float(np.percentile(v[(v > 1e-3) & (DIORAMA > 0.5)], 95)) for v in IRR.values()
       if ((v > 1e-3) & (DIORAMA > 0.5)).sum() > 100]
EXPOSURE = 0.6 / max(float(np.median(p95)), 1e-6) if p95 else 1.0

manifest = {"how_to_use": "Stack the base image (day.webp or night.webp), then each "
                          "passes/<day|night>/light_<switch>.webp on top with additive blending "
                          "(CSS mix-blend-mode: plus-lighter; screen as a fallback). Opacity = the "
                          "light's brightness 0..1 (x ~0.35 on the day image). Dots are % of the image.",
            "switches": {}}
mpath = os.path.join(a.out, "lights.json")
if os.path.exists(mpath):
    manifest["switches"] = json.load(open(mpath, encoding="utf-8")).get("switches", {})

total = np.zeros((H, W, 3), np.float32)
for key in S["switches"]:
    if key not in IRR:
        print(f"{key}: no pass rendered (render.py ... passes)")
        continue
    irr = IRR[key] * EXPOSURE
    mask = np.clip(place(np.load(os.path.join(pdir, f"{key}_mask.npy")).astype(np.float32)), 0, 1)
    lamps = [l for l in S["lights"] if l["switch"] == key]
    if lamps:
        sg, eg, bg = (np.mean([LOOK.get(l["kind"], LOOK["point"])[i] for l in lamps]) for i in range(3))
        col = np.mean([l["color"] for l in lamps], 0)
        g = np.mean([l.get("gain") or 1.0 for l in lamps]) * GAIN.get("lamp", 1.0)
    else:
        (sg, eg, bg), col, g = WIN, ROOM, GAIN.get("window", 1.0)
    g *= GAIN.get(key, 1.0)
    m_soft = blur(mask, 1.0 * W / 1376)
    spill = blur(np.clip(irr * (1 - m_soft), 0, 4) * DIORAMA, 0.6 * W / 1376)
    light = albedo * spill[..., None] * col * sg * g
    light += m_soft[..., None] * col * eg * g
    light += blur(mask, 10 * W / 1376)[..., None] * col * bg * g * 2.5
    light += blur(mask, 30 * W / 1376)[..., None] * col * bg * g * 1.5
    rgb = lin_to_srgb(light).astype(np.float32)
    Image.fromarray((rgb * 255 + 0.5).astype(np.uint8)).save(os.path.join(pout, f"light_{key}.webp"), quality=90)
    Image.fromarray((np.clip(base + rgb * strength, 0, 1) * 255).astype(np.uint8)).save(
        os.path.join(pout, f"preview_{key}.png"))
    total = np.clip(total + rgb, 0, 1)
    cov = float((rgb.max(-1) > 4 / 255).mean() * 100)
    dots = [to_output(*project(l["at"])) for l in lamps]
    dots = [d_ for d_ in dots if d_]
    if not dots and mask.max() > 0.1:
        ys, xs = np.nonzero(mask > 0.1)
        dots = [(xs.mean(), ys.mean())]
    entry = manifest["switches"].setdefault(key, {})
    entry.update(lamps=[l["name"] for l in lamps] or ["lit window"],
                 dot=[round(float(np.mean([d_[0] for d_ in dots])) / W * 100, 2),
                      round(float(np.mean([d_[1] for d_ in dots])) / H * 100, 2)] if dots else None)
    entry[f"coverage_{a.name}_pct"] = round(cov, 1)
    print(f"{key}: coverage {cov:.1f} %")

Image.fromarray((base * 255 + 0.5).astype(np.uint8)).save(os.path.join(a.out, f"{a.name}.webp"), quality=90)
Image.fromarray((np.clip(base + total * strength, 0, 1) * 255 + 0.5).astype(np.uint8)).save(
    os.path.join(a.out, f"{a.name}_on.webp"), quality=90)
with open(mpath, "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, indent=1)
print(f"wrote {a.out}/{a.name}.webp, {a.name}_on.webp, passes/{a.name}/, lights.json")
