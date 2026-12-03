"""Align the Blender render to a generated image: global fit + smooth local warp.

The result maps every pixel of the generated image to a position in the Blender frame, so the
light passes rendered in Blender land exactly on the generated image (light_passes.py).

usage: python align.py <render_day.png> <generated.png> <align.npz> [overlay.png] [--same-frame]
  render_day.png  the RGBA day render (transparent background), same camera export as the passes
  generated.png   the image from the image model (day, or night for step 7)
  overlay.png     edge overlay after alignment: green = render, red = generated, yellow = both
  --same-frame    the render was made with the camera fitted to this image (fit_camera.py):
                  start from identity instead of matching silhouettes. Use when the diorama
                  runs off the image edges.
Prints the edge correlation before/after the local warp and the largest local shift. Rough
guide: after >= 0.45 and max shift < 25 px is a good match; lower means the image model moved
things -> fit the camera (fit_camera.py) or fix the scene.
"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import target_mask  # noqa: E402

WW = 1376                      # working width
GRID, PATCH, SEARCH = 16, 56, 18


def structure(img, mask=None):
    """Edge-strength image: robust to the different materials/colours of the two images."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.createCLAHE(3.0, (8, 8)).apply(g)
    g = cv2.GaussianBlur(g, (0, 0), 1.2).astype(np.float32)
    mag = np.log1p(cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)))
    if mask is not None:   # outline edges count extra (both images agree on the silhouette)
        mag += 2.0 * cv2.morphologyEx(mask, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype(np.float32) / 255
    mag = cv2.GaussianBlur(mag, (0, 0), 1.5)
    return (mag - mag.mean()) / (mag.std() + 1e-6)


def main():
    same_frame = "--same-frame" in sys.argv
    args = [x for x in sys.argv[1:] if x != "--same-frame"]
    ref_rgba = cv2.imread(args[0], cv2.IMREAD_UNCHANGED)
    if ref_rgba is None or ref_rgba.ndim < 3 or ref_rgba.shape[2] != 4:
        raise SystemExit("the render must be the RGBA render_day.png (transparent background), not the _view.png")
    tgt = cv2.imread(args[1])
    th, tw = tgt.shape[:2]
    WH = round(WW * th / tw)
    tgt = cv2.resize(tgt, (WW, WH), interpolation=cv2.INTER_AREA)
    rs = WW / ref_rgba.shape[1]
    ref_rgba = cv2.resize(ref_rgba, (WW, round(ref_rgba.shape[0] * rs)), interpolation=cv2.INTER_AREA)
    RH = ref_rgba.shape[0]
    ref_mask = (ref_rgba[..., 3] > 127).astype(np.uint8) * 255
    ref = ref_rgba[..., :3].copy()
    ref[ref_mask == 0] = (27, 18, 18)
    tmask = target_mask(tgt)

    def bbox(m):
        ys, xs = np.nonzero(m)
        return xs.min(), ys.min(), xs.max(), ys.max()
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    sm = lambda m: cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 6)
    if same_frame:
        Hinv = np.float32([[1, 0, 0], [0, RH / WH, 0], [0, 0, 1]])
    else:
        b, g = bbox(ref_mask), bbox(tmask)
        s = ((g[2] - g[0]) / (b[2] - b[0]) + (g[3] - g[1]) / (b[3] - b[1])) / 2
        A = np.float32([[s, 0, g[0] - s * b[0]], [0, s, g[1] - s * b[1]], [0, 0, 1]])
        try:
            _, W2 = cv2.findTransformECC(sm(tmask), sm(ref_mask), np.linalg.inv(A)[:2].astype(np.float32),
                                         cv2.MOTION_AFFINE, crit, None, 5)
        except cv2.error:
            W2 = np.linalg.inv(A)[:2].astype(np.float32)
            print("silhouette ECC did not converge, using the bounding boxes")
        Hinv = np.vstack([W2, [0, 0, 1]]).astype(np.float32)   # target -> ref
    sref, stgt = structure(ref, ref_mask), structure(tgt, tmask)
    try:
        _, Hinv = cv2.findTransformECC(stgt, sref, Hinv, cv2.MOTION_HOMOGRAPHY, crit, None, 5)
    except cv2.error as e:
        print("ECC homography did not converge, keeping affine:", str(e).splitlines()[0][:80])

    # local: per grid patch, the shift that best matches the edge structure (NCC)
    warped = cv2.warpPerspective(sref, Hinv, (WW, WH), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    wmask = cv2.warpPerspective(ref_mask, Hinv, (WW, WH), flags=cv2.WARP_INVERSE_MAP)
    ys, xs = np.arange(PATCH // 2, WH - PATCH // 2, GRID), np.arange(PATCH // 2, WW - PATCH // 2, GRID)
    dx = np.zeros((len(ys), len(xs)), np.float32)
    dy = np.zeros_like(dx)
    conf = np.zeros_like(dx)
    h = PATCH // 2
    for i, y in enumerate(ys):
        for j, x in enumerate(xs):
            if tmask[y, x] == 0 and wmask[y, x] == 0:
                continue
            tp = stgt[y - h:y + h, x - h:x + h]
            if tp.std() < 0.35:
                continue
            y0, y1 = max(y - h - SEARCH, 0), min(y + h + SEARCH, WH)
            x0, x1 = max(x - h - SEARCH, 0), min(x + h + SEARCH, WW)
            r = cv2.matchTemplate(warped[y0:y1, x0:x1], tp, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mx < 0.45:
                continue
            dx[i, j], dy[i, j] = loc[0] + x0 + h - x, loc[1] + y0 + h - y
            conf[i, j] = (mx - 0.45) / 0.55
    good = conf > 0
    print("local: patches used", int(good.sum()), "of", good.size)
    for arr in (dx, dy):
        med = arr.copy()
        for i in range(arr.shape[0]):
            for j in range(arr.shape[1]):
                if good[i, j]:
                    sl = (slice(max(i - 2, 0), i + 3), slice(max(j - 2, 0), j + 3))
                    med[i, j] = np.median(arr[sl][good[sl]])
        arr[good] = np.where(np.abs(arr[good] - med[good]) > 4, med[good], arr[good])
    sig = 2.2
    wsum = cv2.GaussianBlur(conf, (0, 0), sig) + 1e-6
    fade = np.clip(cv2.GaussianBlur(conf, (0, 0), sig) / 0.15, 0, 1)
    fdx = cv2.GaussianBlur(dx * conf, (0, 0), sig) / wsum * fade
    fdy = cv2.GaussianBlur(dy * conf, (0, 0), sig) / wsum * fade
    full = lambda a_: cv2.resize(a_, (len(xs) * GRID, len(ys) * GRID), interpolation=cv2.INTER_CUBIC)
    Fdx = np.zeros((WH, WW), np.float32)
    Fdy = np.zeros((WH, WW), np.float32)
    oy0, ox0 = ys[0] - GRID // 2, xs[0] - GRID // 2
    a1, b1 = full(fdx), full(fdy)
    Fdx[oy0:oy0 + a1.shape[0], ox0:ox0 + a1.shape[1]] = a1[:WH - oy0, :WW - ox0]
    Fdy[oy0:oy0 + b1.shape[0], ox0:ox0 + b1.shape[1]] = b1[:WH - oy0, :WW - ox0]
    Fdx = cv2.GaussianBlur(Fdx, (0, 0), GRID)
    Fdy = cv2.GaussianBlur(Fdy, (0, 0), GRID)

    # target pixel -> (local shift) -> warped-ref pixel -> (Hinv) -> ref working pixel
    gx, gy = np.meshgrid(np.arange(WW, dtype=np.float32), np.arange(WH, dtype=np.float32))
    px, py = gx + Fdx, gy + Fdy
    den = Hinv[2, 0] * px + Hinv[2, 1] * py + Hinv[2, 2]
    mapx = (Hinv[0, 0] * px + Hinv[0, 1] * py + Hinv[0, 2]) / den
    mapy = (Hinv[1, 0] * px + Hinv[1, 1] * py + Hinv[1, 2]) / den
    np.savez_compressed(args[2], mapx=mapx / rs, mapy=mapy / rs, target_size=(tw, th),
                        work_size=(WW, WH), ref_size=(round(WW / rs), round(RH / rs)))

    def score(mx_, my_):
        w_ = cv2.remap(sref, mx_, my_, cv2.INTER_LINEAR)
        m = tmask > 0
        return float(np.corrcoef(w_[m], stgt[m])[0, 1])
    den0 = Hinv[2, 0] * gx + Hinv[2, 1] * gy + Hinv[2, 2]
    mx0 = (Hinv[0, 0] * gx + Hinv[0, 1] * gy + Hinv[0, 2]) / den0
    my0 = (Hinv[1, 0] * gx + Hinv[1, 1] * gy + Hinv[1, 2]) / den0
    shift = float(np.hypot(Fdx, Fdy).max()) * tw / WW
    print("edge correlation: global", round(score(mx0, my0), 3), "-> local", round(score(mapx, mapy), 3))
    print(f"largest local shift: {shift:.0f} px (at the generated image's size)")
    if len(args) > 3:
        refw = cv2.remap(ref, mapx, mapy, cv2.INTER_LINEAR)
        e1 = cv2.Canny(cv2.cvtColor(refw, cv2.COLOR_BGR2GRAY), 60, 140)
        e2 = cv2.Canny(cv2.cvtColor(tgt, cv2.COLOR_BGR2GRAY), 60, 140)
        dim = (cv2.cvtColor(tgt, cv2.COLOR_BGR2GRAY) * 0.35).astype(np.uint8)
        cv2.imwrite(args[3], np.dstack([dim, np.maximum(dim, e1), np.maximum(dim, e2)]))
        print("overlay", args[3])


if __name__ == "__main__":
    main()
