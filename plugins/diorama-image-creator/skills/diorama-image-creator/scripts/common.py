"""Shared helpers: finding Blender, image framing, colour transforms, the diorama silhouette."""
import glob
import os
import shutil
import sys

import numpy as np


# ---------------------------------------------------------------- Blender
def find_blender():
    """Path to the Blender executable, or None. Order: $BLENDER, PATH, common install folders."""
    env = os.environ.get("BLENDER")
    if env and os.path.isfile(env):
        return env
    exe = shutil.which("blender")
    if exe:
        return exe
    pats = []
    if sys.platform.startswith("win"):
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            if root:
                pats.append(os.path.join(root, "Blender Foundation", "Blender*", "blender.exe"))
        pats.append(os.path.expanduser(r"~\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Steam\steamapps\common\Blender\blender.exe"))
        pats.append(r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe")
    elif sys.platform == "darwin":
        pats += ["/Applications/Blender.app/Contents/MacOS/Blender",
                 os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender")]
    else:
        pats += ["/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender",
                 os.path.expanduser("~/blender*/blender"), "/opt/blender*/blender"]
    found = sorted({p for pat in pats for p in glob.glob(pat)}, reverse=True)   # newest version first
    return found[0] if found else None


# ---------------------------------------------------------------- framing
def frame(w, h, W, H, crop=False):
    """The delivered W:H window in source pixels: (x0, y0, width, height).

    Wider than W:H is padded top/bottom (y0 < 0), or with crop=True the sides are cropped.
    Taller than W:H is centre-cropped top/bottom."""
    th = round(w * H / W)
    if th > h and crop:
        fw = round(h * W / H)
        return (w - fw) // 2, 0, fw, h
    if th >= h:
        return 0, -((th - h) // 2), w, th
    return 0, (h - th) // 2, w, th


def to_aspect(im, W, H, crop=False):
    """PIL image -> the delivered frame at W x H. Padding repeats the mean of the edge rows, so a
    plain background just continues."""
    from PIL import Image
    w, h = im.size
    x0, y0, fw, fh = frame(w, h, W, H, crop)
    a = np.asarray(im.convert("RGB"))
    if y0 < 0:
        top, bot = -y0, fh - h + y0
        band_t = a[:8].mean(0, keepdims=True).astype(np.uint8).repeat(top, 0)
        band_b = a[-8:].mean(0, keepdims=True).astype(np.uint8).repeat(bot, 0)
        a = np.concatenate([band_t, a, band_b])
        out = Image.fromarray(a)
    else:
        out = im.convert("RGB").crop((x0, y0, x0 + fw, y0 + fh))
    return out.resize((W, H), Image.LANCZOS)


# ---------------------------------------------------------------- colour
def srgb_to_lin(a):
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(a):
    a = np.clip(a, 0, 1)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - 0.055)


# ---------------------------------------------------------------- silhouette
def target_mask(img_bgr):
    """Silhouette of the diorama on a plain background (background colour taken from the left
    and right borders). uint8 0/255, holes filled."""
    import cv2
    a = img_bgr.astype(np.float32)
    bg = np.median(np.concatenate([a[:, :15].reshape(-1, 3), a[:, -15:].reshape(-1, 3)]), 0)
    d = np.abs(a - bg).sum(-1)
    L = a.mean(-1)
    sd = np.sqrt(np.maximum(cv2.blur(L * L, (7, 7)) - cv2.blur(L, (7, 7)) ** 2, 0))
    m = ((d > 45) & ((sd > 2.5) | (d > 110))).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return np.full(m.shape, 255, np.uint8)
    keep = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    m = (lab == keep).astype(np.uint8) * 255
    ff = m.copy()
    cv2.floodFill(ff, None, (0, 0), 128)
    return np.where(ff == 128, 0, 255).astype(np.uint8)


def hex_rgb(c):
    """'#rrggbb' or [r, g, b] (0..1 or 0..255) -> (r, g, b) floats 0..1."""
    if isinstance(c, str):
        c = c.lstrip("#")
        return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    c = [float(x) for x in c]
    return tuple(x / 255 for x in c) if max(c) > 1 else tuple(c)
