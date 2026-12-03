"""Night image (lights off) from the approved day image, without the image model.

night = day x blur(Blender night) / blur(Blender day)
Both Blender renders are warped onto the day image with the day alignment and blurred, so only
the light changes, never the drawing. Then one exposure (the room's median brightness ->
--target) and a night grade (less saturation, cooler). The background is the day background,
darker and cooler. Pixel-identical to the day image, so the night light layers reuse the day
alignment (no second align).

usage: python night.py <work_dir> <day.png> <align_day.npz> <out.png>
                       [--target 0.035] [--blur 14] [--sat 0.7]
  work_dir    holds render_day.png and render_night.png (render.py ... day / night, same camera)
  day.png     the delivered day image (deliver.py output)
  --target    room brightness, linear median (0.02 dark .. 0.06 light)
  --blur      softness of the light ratio in px at 1376 wide; higher hides Blender's own shadow
              shapes, lower keeps more of the night render's light fall-off
  --sat       saturation at night (1 = as by day)
"""
import argparse
import os
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import lin_to_srgb, srgb_to_lin, target_mask  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("work")
ap.add_argument("day")
ap.add_argument("align")
ap.add_argument("out")
ap.add_argument("--target", type=float, default=0.035)
ap.add_argument("--blur", type=float, default=14)
ap.add_argument("--sat", type=float, default=0.7)
a = ap.parse_args()

LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)
for v in ("day", "night"):
    if not os.path.exists(os.path.join(a.work, f"render_{v}.png")):
        raise SystemExit(f"missing {a.work}/render_{v}.png: run render.py <scene> {a.work} {v}")

day_im = Image.open(a.day).convert("RGB")
W, H = day_im.size
day = np.asarray(day_im, np.float32) / 255
AL = np.load(a.align)
WW, WH = (int(v) for v in AL["work_size"])
REF_W = float(AL["ref_size"][0])
ox, oy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
wx, wy = (ox + 0.5) * WW / W - 0.5, (oy + 0.5) * WH / H - 0.5
MX = cv2.remap(AL["mapx"].astype(np.float32), wx, wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e5)
MY = cv2.remap(AL["mapy"].astype(np.float32), wx, wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e5)


def place(name):
    im = np.asarray(Image.open(os.path.join(a.work, f"render_{name}.png")).convert("RGBA"), np.float32) / 255
    f = im.shape[1] / REF_W
    return cv2.remap(im, MX * f, MY * f, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


rd, rn = place("day"), place("night")
alpha = rd[..., 3]
k = W / 1376
# light ratio by normalised convolution (only pixels the render covers count); where the image
# model drew something the render does not have, fall back to the room's median ratio
s = a.blur * k
wsum = cv2.GaussianBlur(alpha, (0, 0), s)
num = cv2.GaussianBlur(srgb_to_lin(rn[..., :3]) * alpha[..., None], (0, 0), s)
den = cv2.GaussianBlur(srgb_to_lin(rd[..., :3]) * alpha[..., None], (0, 0), s)
ratio = num / np.maximum(den, 1e-4)
cover = np.clip(wsum * 4, 0, 1)[..., None]
inside = alpha > 0.5
fallback = np.median(ratio[inside], axis=0) if inside.any() else np.full(3, 0.1, np.float32)
ratio = ratio * cover + fallback * (1 - cover)

# the room = the generated image's silhouette (it may reach past the render), plus the render
room = (target_mask((day * 255).astype(np.uint8)[..., ::-1].copy()) > 0) | inside
room_soft = cv2.GaussianBlur(room.astype(np.float32), (0, 0), 3 * k)[..., None]

dl = srgb_to_lin(day).astype(np.float32)
night = dl * ratio
night *= a.target / max(float(np.median((night @ LUM)[room])), 1e-6)
g = (night @ LUM)[..., None]
night = g + (night - g) * a.sat
night *= np.array([0.92, 0.97, 1.12], np.float32)
bg = dl * np.array([0.55, 0.55, 0.75], np.float32)
out = night * room_soft + bg * (1 - room_soft)
os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
Image.fromarray((lin_to_srgb(out) * 255 + 0.5).astype(np.uint8)).save(a.out)
print(f"saved {a.out} (room median {float(np.median((night @ LUM)[room])):.3f}, target {a.target})")
