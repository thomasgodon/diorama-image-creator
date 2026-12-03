"""Fit the scene camera (and stylised proportions) to a generated image, from keypoints.

Use when align.py alone is not enough (the image model drew the room from a slightly other
angle, taller, wider ...). Writes <scene>.fit.json; every later export/render uses it, so the
Blender frame then matches the generated image and align.py --same-frame only has to fix
small local differences.

usage: python fit_camera.py <scene.yaml> <delivered.png> <keypoints.json> <overlay.png>
                            [--free az,el,fov,sx,sy,sz]
  delivered.png   the generated image already brought to the output frame (deliver.py)
  keypoints.json  [{"name": "...", "p": [x, y, z], "px": [u, v]}, ...]  p = scene metres (as in
                  the scene file), px = pixel in delivered.png. 8-16 points, spread over the
                  image and at different heights (floor corners, wall tops, table corners ...).
                  scene.py candidates gives numbered 3D points to pick from.
  --free          which parameters to fit (default all six). With < 8 points use az,el,fov.
"""
import argparse
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scene as scn  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("scene")
ap.add_argument("target")
ap.add_argument("keypoints")
ap.add_argument("overlay")
ap.add_argument("--free", default="az,el,fov,sx,sy,sz")
a = ap.parse_args()

sc = scn.Scene(a.scene)
W, H = Image.open(a.target).size
KP = json.load(open(a.keypoints, encoding="utf-8"))
P3 = np.array([k["p"] for k in KP], float)
P2 = np.array([k["px"] for k in KP], float)
cam0 = dict(az=35, el=40, fov=35)
cam0.update({k: v for k, v in (sc.d.get("camera") or {}).items() if k in cam0})
frame = (sc.d.get("camera") or {}).get("frame")
ALL = np.array([t[:3] for t in sc.tris]).reshape(-1, 3)
FR = ALL
if frame:
    x0, y0, x1, y1 = frame
    k = (ALL[:, 0] >= min(x0, x1)) & (ALL[:, 0] <= max(x0, x1)) & (ALL[:, 1] >= min(y0, y1)) & (ALL[:, 1] <= max(y0, y1))
    FR = ALL[k] if k.any() else ALL
MEAN, PTP = FR.mean(0), np.ptp(FR, 0)

names = ["az", "el", "fov", "sx", "sy", "sz"]
x0_ = np.array([cam0["az"], cam0["el"], cam0["fov"], 1.0, 1.0, 1.0])
FREE = [i for i, n in enumerate(names) if n in a.free.split(",")]


def full(v):
    p = x0_.copy()
    p[FREE] = v
    return p


def proj(pts, p):
    az, el, fov, sx, sy, sz = p
    k = np.array([sx, sy, sz])
    r, u, f = scn.basis(az, el)
    loc = MEAN * k - f * ((PTP * k).max() / (2 * math.tan(math.radians(fov) / 2)))
    rel = pts * k - loc
    d = rel @ f
    return np.stack([(rel @ r) / d, -(rel @ u) / d], -1)


def ls(q, t):
    qm, tm = q.mean(0), t.mean(0)
    qc, tc = q - qm, t - tm
    s = (qc * tc).sum() / (qc * qc).sum()
    return s, tm - s * qm


def cost(v):
    p = full(v)
    if not (5 < p[2] < 90 and all(0.5 < x < 2.0 for x in p[3:])):
        return 1e12
    q = proj(P3, p)
    s, sh = ls(q, P2)
    return float(((s * q + sh - P2) ** 2).sum(1).mean())


def nelder_mead(f, x, step, iters=2500):
    n = len(x)
    pts = [np.array(x, float)] + [np.array(x, float) + np.eye(n)[i] * step[i] for i in range(n)]
    vals = [f(p) for p in pts]
    for _ in range(iters):
        o = np.argsort(vals)
        pts, vals = [pts[i] for i in o], [vals[i] for i in o]
        c = np.mean(pts[:-1], 0)
        xr = c + (c - pts[-1]); fr = f(xr)
        if fr < vals[0]:
            xe = c + 2 * (c - pts[-1]); fe = f(xe)
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = c + 0.5 * (pts[-1] - c); fc = f(xc)
            if fc < vals[-1]:
                pts[-1], vals[-1] = xc, fc
            else:
                pts = [pts[0] + 0.5 * (q - pts[0]) for q in pts]
                vals = [f(q) for q in pts]
    i = int(np.argmin(vals))
    return pts[i], vals[i]


STEP = {"az": 5, "el": 5, "fov": 8, "sx": 0.1, "sy": 0.1, "sz": 0.1}
v = x0_[FREE]
print("start rms px:", round(math.sqrt(cost(v)), 1))
for _ in range(4):
    v, c = nelder_mead(cost, v, [STEP[names[i]] for i in FREE])
p = full(v)
rms = math.sqrt(c)
print("fit rms px:", round(rms, 1), " ", dict(zip(names, np.round(p, 3).tolist())))

# framing: the scene Camera at zoom 1 / no shift, then the scale + shift that matches the keypoints
fit = dict(zip(names, [float(x) for x in p]))
fit_cam = dict(fit)
cam, _ = scn.camera_for(sc, W, H, {**fit_cam, "zoom": 1.0, "shift_x": 0.0, "shift_y": 0.0})
q = cam.project(scn.stylise(P3, fit))
s, sh = ls(q, P2)
fit.update(zoom=float(s), shift_x=float((s * W / 2 + sh[0] - W / 2) / W),
           shift_y=float((s * 0.52 * H + sh[1] - 0.5 * H) / H - 0.02), rms_px=round(rms, 1), width=W, height=H)
out = os.path.splitext(a.scene)[0] + ".fit.json"
with open(out, "w", encoding="utf-8") as fh:
    json.dump(fit, fh, indent=1)
print("wrote", out)

cam, P = scn.camera_for(sc, W, H, fit)
im = Image.open(a.target).convert("RGB")
d = ImageDraw.Draw(im)
Q = cam.project(P.reshape(-1, 3)).reshape(-1, 3, 2)
for tri in Q[::3]:
    d.polygon([tuple(x) for x in tri], outline=(0, 230, 255))
E = cam.project(scn.stylise(P3, fit))
for k, e in zip(KP, E):
    t = k["px"]
    d.ellipse((t[0] - 5, t[1] - 5, t[0] + 5, t[1] + 5), outline=(255, 0, 255), width=2)
    d.line((t[0], t[1], e[0], e[1]), fill=(255, 255, 0), width=2)
    print(f"  {k.get('name', k['p'])}: {float(np.hypot(*(e - t))):.1f} px")
im.save(a.overlay)
print("overlay", a.overlay)
