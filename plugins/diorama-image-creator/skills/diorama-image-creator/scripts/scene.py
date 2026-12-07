"""Scene file (YAML) -> geometry, camera, Blender export, labels, keypoint candidates, inventory.

The scene file is the single source of truth for one room / garden. See
references/scene-schema.md for the format.

usage:
  python scene.py check     <scene.yaml>                        validate, print a summary
  python scene.py export    <scene.yaml> <export_dir> [--w W --h H] [--fit fit.json]
  python scene.py label     <scene.yaml> <export_dir> <image> <out.png> [--objects]
        draw every light (and with --objects every named object) where the camera sees it
  python scene.py candidates <scene.yaml> <export_dir> <image> <out.png> <out.json>
        numbered 3D corner points for the camera fit (step 5)
  python scene.py inventory <scene.yaml>                        object counts per region
"""
import argparse
import json
import math
import os
import sys
from collections import Counter, OrderedDict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import hex_rgb  # noqa: E402

# ---------------------------------------------------------------- material presets
# pattern: (kind, brick width, row height, mortar, axes); axes = which world axes feed the 2D
# pattern: "xy+z" walls, "x y" floor with boards along X, "y x" boards along Y, "z xy" vertical slats.
# plant: (displacement strength m, noise size m, "CC" smooth blob | "SIMPLE" boxy hedge)
PRESETS = {
    "plaster": dict(color="#ebe8e0", rough=0.8),
    "cut": dict(color="#bdbab5", rough=0.9),                 # the cut top of a cut-away wall
    "brick": dict(color="#8a4a3a", pattern=("brick", 0.21, 0.065, 0.010, "xy+z")),
    "roof_tiles": dict(color="#b8603f", pattern=("brick", 0.30, 0.19, 0.012, "y z")),
    "concrete": dict(color="#9a9a96", rough=0.85, pattern=("noise",)),
    "stone": dict(color="#80828a"),
    "pavers": dict(color="#7d7268", pattern=("brick", 0.20, 0.10, 0.006, "x y")),
    "gravel": dict(color="#d0d0cc", rough=0.95, pattern=("noise",)),
    "deck": dict(color="#6b6158", pattern=("brick", 2.4, 0.14, 0.008, "x y")),
    "oak": dict(color="#b88f66", rough=0.55, pattern=("brick", 1.8, 0.18, 0.004, "x y")),
    "wood": dict(color="#7a5e42", pattern=("brick", 2.0, 0.16, 0.008, "xy+z")),
    "fence": dict(color="#8c7457", pattern=("brick", 1.8, 0.13, 0.010, "z xy")),
    "tiles": dict(color="#94948f", rough=0.4, pattern=("brick", 0.60, 0.60, 0.004, "x y")),
    "lawn": dict(color="#5f9a4a", rough=0.95, pattern=("noise",)),
    "soil": dict(color="#523826", rough=0.95, pattern=("noise",)),
    "foliage": dict(color="#3d6b35", plant=(0.18, 0.15, "CC")),
    "foliage_light": dict(color="#78a050", plant=(0.18, 0.15, "CC")),
    "hedge": dict(color="#406e3a", plant=(0.10, 0.12, "SIMPLE")),
    "grass": dict(color="#c9b48a", plant=(0.12, 0.12, "CC")),
    "bark": dict(color="#5c4733"),
    "glass": dict(color="#4d6173", rough=0.08),
    "metal": dict(color="#a8aab0", rough=0.35),
    "black": dict(color="#121214", rough=0.4),
    "white": dict(color="#e6e6e0", rough=0.4),
    "fabric": dict(color="#9e9ea3", rough=0.95),
    "leather": dict(color="#4d3d33", rough=0.6),
    "rug": dict(color="#734638", rough=1.0, pattern=("noise",)),
    "water": dict(color="#3a6e8a", rough=0.05),
    "solar": dict(color="#1c2230", rough=0.25, pattern=("brick", 1.0, 0.56, 0.015, "y z")),
}


class Scene:
    def __init__(self, path):
        import yaml
        with open(path, encoding="utf-8") as fh:
            self.d = yaml.safe_load(fh) or {}
        self.path = path
        self.tris = []          # (v0, v1, v2, material name)
        self.used = OrderedDict()
        self.inventory = Counter()
        self.objects = []       # (name, material, bbox min, bbox max) per placed object
        self.mats = {k: dict(v) for k, v in PRESETS.items()}
        for name, spec in (self.d.get("materials") or {}).items():
            base = dict(self.mats.get(spec.get("like", name), {}))
            base.update({k: v for k, v in spec.items() if k != "like"})
            if "pattern" in base and isinstance(base["pattern"], list):
                base["pattern"] = tuple(base["pattern"])
            if "plant" in base and isinstance(base["plant"], list):
                base["plant"] = tuple(base["plant"])
            self.mats[name] = base
        self._build()

    # ------------------------------------------------------------ primitives
    def _mat(self, name, lit_by=None, passes=True):
        if name not in self.mats:
            raise SystemExit(f"unknown material '{name}': add it under materials: or use a preset "
                             f"({', '.join(sorted(PRESETS))})")
        key = f"{name}__{lit_by}" if lit_by else name
        if not passes:                  # own mesh group, so the light passes can leave it out
            key += "__nopass"
        self.used[key] = (name, lit_by, passes)
        return key

    def tri(self, a, b, c, m):
        self.tris.append((np.array(a, float), np.array(b, float), np.array(c, float), m))

    def quad(self, a, b, c, d, m):
        self.tri(a, b, c, m)
        self.tri(a, c, d, m)

    def obox(self, cx, cy, z0, dx, dy, dz, rot, m, top=None):
        """Box centred on (cx, cy), bottom at z0, rotated rot degrees around Z."""
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        def p(u, v, z):
            return (cx + u * c - v * s, cy + u * s + v * c, z)
        u0, u1, v0, v1, z1 = -dx / 2, dx / 2, -dy / 2, dy / 2, z0 + dz
        self.quad(p(u0, v0, z1), p(u1, v0, z1), p(u1, v1, z1), p(u0, v1, z1), top or m)
        self.quad(p(u0, v0, z0), p(u0, v1, z0), p(u1, v1, z0), p(u1, v0, z0), m)
        self.quad(p(u0, v0, z0), p(u1, v0, z0), p(u1, v0, z1), p(u0, v0, z1), m)
        self.quad(p(u1, v1, z0), p(u0, v1, z0), p(u0, v1, z1), p(u1, v1, z1), m)
        self.quad(p(u0, v1, z0), p(u0, v0, z0), p(u0, v0, z1), p(u0, v1, z1), m)
        self.quad(p(u1, v0, z0), p(u1, v1, z0), p(u1, v1, z1), p(u1, v0, z1), m)

    @staticmethod
    def ear_clip(poly):
        pts = list(range(len(poly)))
        area = sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in pts)
        if area < 0:
            pts.reverse()
        out, guard = [], 0
        while len(pts) > 3 and guard < 10000:
            guard += 1
            for k in range(len(pts)):
                i, j, l = pts[k - 1], pts[k], pts[(k + 1) % len(pts)]
                (ax, ay), (bx, by), (cx, cy) = poly[i], poly[j], poly[l]
                if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) <= 0:
                    continue
                inside = False
                for mm in pts:
                    if mm in (i, j, l):
                        continue
                    px, py = poly[mm]
                    d1 = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
                    d2 = (cx - bx) * (py - by) - (cy - by) * (px - bx)
                    d3 = (ax - cx) * (py - cy) - (ay - cy) * (px - cx)
                    if d1 > 0 and d2 > 0 and d3 > 0:
                        inside = True
                        break
                if not inside:
                    out.append((i, j, l))
                    pts.pop(k)
                    break
        out.append(tuple(pts))
        return out

    def prism(self, poly, z0, z1, m, top=None):
        for i, j, k in self.ear_clip(poly):
            self.tri((*poly[i], z1), (*poly[j], z1), (*poly[k], z1), top or m)
            self.tri((*poly[k], z0), (*poly[j], z0), (*poly[i], z0), m)
        n = len(poly)
        for i in range(n):
            (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
            self.quad((ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1), m)

    def ellipsoid(self, cx, cy, cz, rx, ry, rz, m, nu=14, nv=8):
        pts = [[(cx + rx * math.cos(u) * math.sin(v), cy + ry * math.sin(u) * math.sin(v), cz + rz * math.cos(v))
                for u in np.linspace(0, 2 * math.pi, nu, endpoint=False)] for v in np.linspace(0, math.pi, nv + 1)]
        for a in range(nv):
            for b in range(nu):
                self.quad(pts[a][b], pts[a + 1][b], pts[a + 1][(b + 1) % nu], pts[a][(b + 1) % nu], m)

    def cylinder(self, cx, cy, r, z0, z1, m, n=16):
        ring = [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]
        self.prism(ring, z0, z1, m)

    def cone(self, cx, cy, r, z0, z1, m, n=16):
        ring = [(cx + r * math.cos(t), cy + r * math.sin(t), z0) for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]
        for i in range(n):
            self.tri(ring[i], ring[(i + 1) % n], (cx, cy, z1), m)
            self.tri(ring[(i + 1) % n], ring[i], (cx, cy, z0), m)

    def beam(self, a, b, r, m):
        a, b = np.array(a, float), np.array(b, float)
        d = b - a
        d /= np.linalg.norm(d)
        s1 = np.cross(d, [0, 0, 1.0]) if abs(d[2]) < 0.95 else np.cross(d, [1.0, 0, 0])
        s1 = s1 / np.linalg.norm(s1) * r
        s2 = np.cross(d, s1)
        s2 = s2 / np.linalg.norm(s2) * r
        ring = lambda p: [p + s1 + s2, p - s1 + s2, p - s1 - s2, p + s1 - s2]
        ra, rb = ring(a), ring(b)
        for i in range(4):
            self.quad(ra[i], ra[(i + 1) % 4], rb[(i + 1) % 4], rb[i], m)

    # ------------------------------------------------------------ composite objects
    def wall(self, o, m, top):
        (x0, y0), (x1, y1) = o["from"], o["to"]
        L = math.hypot(x1 - x0, y1 - y0)
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        t, h, zb = o.get("t", 0.15), o["h"], o.get("z0", 0.0)
        # perpendicular offset: the wall line is its centre unless side: left/right
        off = {"center": 0.0, "left": t / 2, "right": -t / 2}[o.get("side", "center")]
        nx, ny = -uy * off, ux * off

        def seg(s0, s1, z0, z1, mat, tp=None):
            if s1 - s0 < 1e-4 or z1 - z0 < 1e-4:
                return
            c = (s0 + s1) / 2
            self.obox(x0 + ux * c + nx, y0 + uy * c + ny, z0, s1 - s0, t, z1 - z0, ang, mat, tp)

        ops = sorted(o.get("openings", []), key=lambda q: q["at"])
        s = 0.0
        for q in ops:
            a, b = q["at"] - q["w"] / 2, q["at"] + q["w"] / 2
            seg(s, a, zb, zb + h, m, top)
            z0q, z1q = q.get("z0", 0.0), min(q.get("z1", 2.1), h)
            seg(a, b, zb, zb + z0q, m, top)                    # under the opening (sill)
            seg(a, b, zb + z1q, zb + h, m, top)                # above it (lintel)
            if q.get("glass", True):
                gm = self._mat(q.get("material", "glass"), q.get("lit_by"))
                c = (a + b) / 2
                self.obox(x0 + ux * c + nx, y0 + uy * c + ny, zb + z0q, b - a, t * 0.3, z1q - z0q, ang, gm)
            s = b
        seg(s, L, zb, zb + h, m, top)

    def gable_roof(self, o, m):
        x0, y0, x1, y1 = o["rect"]
        ov = o.get("overhang", 0.3)
        eave, ridge = o["eave"], o["ridge"]
        if o.get("axis", "x") == "y":       # ridge along Y: swap axes, build, swap back
            sw = lambda p: (p[1], p[0], p[2])
            x0, y0, x1, y1 = y0, x0, y1, x1
        else:
            sw = lambda p: p
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        ym = (y0 + y1) / 2
        ya, yb = y0 - ov, y1 + ov
        slope = (ridge - eave) / (ym - y0)
        za = eave - ov * slope
        xa, xb = x0 - ov, x1 + ov
        self.quad(sw((xa, ya, za)), sw((xb, ya, za)), sw((xb, ym, ridge)), sw((xa, ym, ridge)), m)
        self.quad(sw((xb, yb, za)), sw((xa, yb, za)), sw((xa, ym, ridge)), sw((xb, ym, ridge)), m)
        gm = self._mat(o.get("gable_material", "brick"))
        for x in (x0, x1):
            self.tri(sw((x, y0, eave)), sw((x, y1, eave)), sw((x, ym, ridge)), gm)

    def plant(self, o, m):
        kind = o.get("kind", "shrub")
        x, y = o["at"][:2]
        h = o.get("h", {"tree": 5, "multistem": 4, "conifer": 3, "shrub": 1, "ball": 0.8, "grass": 0.8}.get(kind, 1))
        r = o.get("r", {"tree": 1.6, "multistem": 1.0, "conifer": 0.7, "shrub": 0.6, "ball": 0.4, "grass": 0.4}.get(kind, 0.5))
        bark = self._mat(o.get("trunk_material", "bark"))
        if kind == "tree":
            self.cylinder(x, y, max(0.08, r * 0.08), 0, h * 0.55, bark, 10)
            self.ellipsoid(x, y, h - r * 0.8, r, r, r * 0.8, m)
        elif kind == "multistem":
            for dx, dy in ((-0.35, 0.2), (0.3, 0.25), (0.05, -0.35)):
                self.beam((x, y, 0), (x + dx * r, y + dy * r, h * 0.8), 0.035, bark)
            for dx, dy, dz in ((-0.4, 0.25, 0.85), (0.35, 0.3, 0.92), (0.0, -0.4, 0.88), (0.1, 0.0, 1.0), (-0.2, -0.1, 0.76)):
                self.ellipsoid(x + dx * r, y + dy * r, dz * h - r * 0.35, r * 0.45, r * 0.45, r * 0.4, m, 10, 6)
        elif kind == "conifer":
            self.cylinder(x, y, 0.08, 0, h * 0.15, bark, 8)
            self.cone(x, y, r, h * 0.1, h, m)
        elif kind in ("shrub", "ball"):
            self.ellipsoid(x, y, h / 2, r, r, h / 2, m)
        elif kind == "grass":
            rng = np.random.default_rng(7)
            for i in range(28):
                t = 2 * math.pi * i / 28 + rng.uniform(-0.1, 0.1)
                out = r * rng.uniform(0.25, 1.0)
                hh = h * rng.uniform(0.7, 1.05)
                c, s = math.cos(t), math.sin(t)
                mid = (x + 0.5 * out * c, y + 0.5 * out * s, 0.7 * hh)
                tip = (x + out * c, y + out * s, hh * (1.0 - 0.2 * out / r))
                self.beam((x + 0.03 * c, y + 0.03 * s, 0.05), mid, 0.018, m)
                self.beam(mid, tip, 0.013, m)
        else:
            raise SystemExit(f"unknown plant kind '{kind}' (tree, multistem, conifer, shrub, ball, grass; "
                             f"a hedge is a box with material hedge)")

    # ------------------------------------------------------------ build
    @staticmethod
    def _copies(o):
        """Expand repeat: {grid: [rows, cols], step: [dx, dy]} or {n: N, step: [dx, dy(, dz)]}."""
        rep = o.get("repeat")
        if not rep:
            return [(0.0, 0.0, 0.0)]
        st = list(rep["step"]) + [0.0] * (3 - len(rep["step"]))
        if "grid" in rep:
            rows, cols = rep["grid"]
            return [(c * st[0], r_ * st[1], 0.0) for r_ in range(rows) for c in range(cols)]
        return [(i * st[0], i * st[1], i * st[2]) for i in range(rep["n"])]

    def _build(self):
        for o in self.d.get("objects") or []:
            t = o.get("type")
            default = {"plant": "foliage", "wall": "plaster", "gable_roof": "roof_tiles"}.get(t, "plaster")
            for dx, dy, dz in self._copies(o):
                q = dict(o)
                for k in ("at", "from", "to"):
                    if k in q:
                        q[k] = [q[k][0] + dx, q[k][1] + dy] + ([q[k][2] + dz] if len(q[k]) > 2 else [])
                if "polygon" in q:
                    q["polygon"] = [[p[0] + dx, p[1] + dy] for p in q["polygon"]]
                if "rect" in q:
                    r_ = q["rect"]
                    q["rect"] = [r_[0] + dx, r_[1] + dy, r_[2] + dx, r_[3] + dy]
                n0 = len(self.tris)
                ps = q.get("passes", True)
                m = self._mat(q.get("material", default), q.get("lit_by"), ps)
                top = self._mat(q["top"], None, ps) if q.get("top") else None
                if t == "box":
                    cx, cy, z0 = q["at"][0], q["at"][1], (q["at"][2] if len(q["at"]) > 2 else 0.0)
                    self.obox(cx, cy, z0, *q["size"], q.get("rot", 0), m, top)
                elif t == "prism":
                    z0, z1 = q.get("z", [0, 0.1])
                    self.prism([tuple(p) for p in q["polygon"]], z0, z1, m, top)
                elif t == "cylinder":
                    z0 = q["at"][2] if len(q["at"]) > 2 else 0.0
                    self.cylinder(q["at"][0], q["at"][1], q["r"], z0, z0 + q["h"], m)
                elif t == "cone":
                    z0 = q["at"][2] if len(q["at"]) > 2 else 0.0
                    self.cone(q["at"][0], q["at"][1], q["r"], z0, z0 + q["h"], m)
                elif t == "ellipsoid":
                    r_ = q["r"] if isinstance(q["r"], list) else [q["r"]] * 3
                    self.ellipsoid(*q["at"][:3], *r_, m)
                elif t == "beam":
                    self.beam(q["from"], q["to"], q.get("r", 0.03), m)
                elif t == "wall":
                    self.wall(q, m, top)
                elif t == "gable_roof":
                    self.gable_roof(q, m)
                elif t == "plant":
                    self.plant(q, m)
                else:
                    raise SystemExit(f"unknown object type '{t}' in {o}")
                if len(self.tris) > n0:
                    pts = np.array([v for tr in self.tris[n0:] for v in tr[:3]])
                    self.objects.append((o.get("name", t), q.get("material", default), pts.min(0), pts.max(0)))
            label = o.get("name") or (o.get("kind") if t == "plant" else t)
            self.inventory[(o.get("region", "scene"), label)] += len(self._copies(o))

    # ------------------------------------------------------------ lights
    def lights(self):
        out = []
        for i, l in enumerate(self.d.get("lights") or []):
            col = l.get("color", "warm")
            col = {"warm": (1.0, 0.72, 0.42), "neutral": (1.0, 0.88, 0.75), "cool": (0.85, 0.92, 1.0)}.get(col) \
                if isinstance(col, str) and not col.startswith("#") else hex_rgb(col)
            out.append(dict(name=l.get("name", f"light {i + 1}"), switch=l.get("switch", f"light{i + 1}"),
                            kind=l.get("kind", "point"), at=[float(v) for v in l["at"]],
                            power=float(l.get("power", 20)), color=list(col), gain=l.get("gain")))
        return out

    def switches(self):
        sw = list(OrderedDict.fromkeys(l["switch"] for l in self.lights()))
        for key, (_, lit, _p) in self.used.items():
            if lit and lit not in sw:
                sw.append(lit)
        return sw


# ---------------------------------------------------------------- stylise + camera
def stylise(pts, fit):
    """Stylised proportions fitted to the generated image: scale X/Y/Z about the origin, then an
    optional piecewise-linear remap of X (xmap: [[x_in, x_out], ...])."""
    pts = np.array(pts, float)
    if not fit:
        return pts
    pts[..., 0] *= fit.get("sx", 1.0)
    pts[..., 1] *= fit.get("sy", 1.0)
    pts[..., 2] *= fit.get("sz", 1.0)
    if fit.get("xmap"):
        xi, xo = zip(*fit["xmap"])
        pts[..., 0] = np.interp(pts[..., 0], xi, xo)
    return pts


def basis(az, el):
    """Camera axes. az 0 = looking towards +Y, 90 = towards +X; el = degrees above the horizon."""
    az, el = math.radians(az), math.radians(el)
    f = np.array([math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), -math.sin(el)])
    r = np.cross(f, [0, 0, 1.0])
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    return r, u, f


class Camera:
    """Perspective camera that frames the scene (or the box `frame`) and maps 3D -> pixels."""

    def __init__(self, P, W, H, az, el, fov, zoom=1.0, shift_x=0.0, shift_y=0.0, frame=None):
        self.W, self.H = W, H
        self.r, self.u, self.f = basis(az, el)
        pts = P.reshape(-1, 3)
        if frame:
            x0, y0, x1, y1 = frame
            k = (pts[:, 0] >= min(x0, x1) - 1e-6) & (pts[:, 0] <= max(x0, x1) + 1e-6) & \
                (pts[:, 1] >= min(y0, y1) - 1e-6) & (pts[:, 1] <= max(y0, y1) + 1e-6)
            pts = pts[k] if k.any() else pts
        ctr = pts.mean(0)
        ext = np.ptp(pts, 0).max()
        self.loc = ctr - self.f * (ext / (2 * math.tan(math.radians(fov) / 2)))
        sx, sy = self._screen(pts)
        minx, maxx, miny, maxy = sx.min(), sx.max(), sy.min(), sy.max()
        self.scale = min(0.88 * W / (maxx - minx), 0.86 * H / (maxy - miny)) * zoom
        self.cx, self.cy = (minx + maxx) / 2, (miny + maxy) / 2
        self.dx, self.dy = shift_x, 0.02 + shift_y

    def _screen(self, pts):
        rel = np.asarray(pts, float) - self.loc
        depth = rel @ self.f
        return (rel @ self.r) / depth, (rel @ self.u) / depth

    def project(self, pts):
        """(N, 3) stylised world points -> (N, 2) pixels (x right, y down) at W x H."""
        sx, sy = self._screen(np.atleast_2d(pts))
        return np.stack([(sx - self.cx) * self.scale + self.W / 2 + self.dx * self.W,
                         self.H / 2 - (sy - self.cy) * self.scale + self.dy * self.H], -1)

    def blender(self):
        tanhalf = (self.W / 2) / self.scale
        return {"location": self.loc.tolist(), "right": self.r.tolist(), "up": self.u.tolist(),
                "forward": self.f.tolist(), "angle_x": 2 * math.atan(tanhalf),
                "shift_x": (self.cx - self.dx * self.W / self.scale) / (2 * tanhalf),
                "shift_y": (self.cy + self.dy * self.H / self.scale) / (2 * tanhalf),
                "width": self.W, "height": self.H}


def load_fit(scene_path, fit_path=None):
    p = fit_path or os.path.splitext(scene_path)[0] + ".fit.json"
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def camera_for(sc, W, H, fit):
    """The camera of the scene, with the fitted values (fit.json) where present."""
    c = dict(az=35, el=40, fov=35, zoom=1.0, shift_x=0.0, shift_y=0.0)
    c.update({k: v for k, v in (sc.d.get("camera") or {}).items() if k in c or k == "frame"})
    c.update({k: v for k, v in fit.items() if k in ("az", "el", "fov", "zoom", "shift_x", "shift_y")})
    P = stylise(np.array([t[:3] for t in sc.tris]), fit)
    fr = c.pop("frame", None)
    if fr and fit:
        fr = [*stylise([[fr[0], fr[1], 0]], fit)[0][:2], *stylise([[fr[2], fr[3], 0]], fit)[0][:2]]
    return Camera(P, W, H, frame=fr, **c), P


def output_size(sc, args_w=None, args_h=None):
    out = sc.d.get("output") or {}
    return int(args_w or out.get("width", 2560)), int(args_h or out.get("height", 1600))


# ---------------------------------------------------------------- export
def export(sc, outdir, W, H, fit):
    os.makedirs(outdir, exist_ok=True)
    cam, P = camera_for(sc, W, H, fit)
    groups = OrderedDict()
    for i, t in enumerate(sc.tris):
        groups.setdefault(t[3], []).append(i)
    with open(os.path.join(outdir, "scene.obj"), "w") as fh:
        fh.write("mtllib scene.mtl\n")
        vi = 1
        for name, idx in groups.items():
            fh.write(f"o {name}\nusemtl {name}\n")
            for i in idx:
                for v in P[i]:
                    fh.write(f"v {v[0]:.4f} {v[1]:.4f} {v[2]:.4f}\n")
                fh.write(f"f {vi} {vi + 1} {vi + 2}\n")
                vi += 3
    mats = {}
    for key, (base, lit, passes) in sc.used.items():
        m = dict(sc.mats[base])
        m["color"] = list(hex_rgb(m["color"]))
        m["base"] = base
        m["lit_by"] = lit
        m["passes"] = passes
        mats[key] = m
    with open(os.path.join(outdir, "scene.mtl"), "w") as fh:
        for key, m in mats.items():
            fh.write(f"newmtl {key}\nKd {m['color'][0]:.4f} {m['color'][1]:.4f} {m['color'][2]:.4f}\n")
    lights = sc.lights()
    for l in lights:
        l["at"] = stylise([l["at"]], fit)[0].tolist()
    meta = sc.d.get("meta") or {}
    out = {"camera": cam.blender(), "materials": mats, "lights": lights, "switches": sc.switches(),
           "kind": meta.get("kind", "indoor"), "sun": (sc.d.get("sun") or {}), "fit": fit,
           "background": (sc.d.get("output") or {}).get("background", "#16101a")}
    with open(os.path.join(outdir, "scene.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"exported {outdir}: {len(P)} triangles, {len(mats)} materials, {len(lights)} lights, "
          f"switches: {', '.join(out['switches']) or '-'}")


# ---------------------------------------------------------------- overlays
def _overlay(image, W, H):
    from PIL import Image
    im = Image.open(image).convert("RGB")
    return im, im.size[0] / W, im.size[1] / H


def _font(im):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=max(14, im.size[0] // 90))
    except TypeError:            # Pillow < 10.1
        return ImageFont.load_default()


def label(sc, export_dir, image, out, objects):
    from PIL import ImageDraw
    with open(os.path.join(export_dir, "scene.json")) as fh:
        S = json.load(fh)
    W, H = S["camera"]["width"], S["camera"]["height"]
    cam, _ = camera_for(sc, W, H, S.get("fit") or {})
    im, kx, ky = _overlay(image, W, H)
    d = ImageDraw.Draw(im)
    rr = max(6, im.size[0] // 200)
    if objects:
        for name, _, lo, hi in sc.objects:
            c = stylise([(lo + hi) / 2], S.get("fit") or {})
            x, y = cam.project(c)[0]
            x, y = x * kx, y * ky
            d.rectangle((x - 3, y - 3, x + 3, y + 3), fill=(80, 200, 255))
            d.text((x + 6, y - 6), name, fill=(80, 200, 255), font=_font(im), stroke_width=2, stroke_fill=(0, 0, 0))
    for l in S["lights"]:
        x, y = cam.project([l["at"]])[0]
        x, y = x * kx, y * ky
        d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=(255, 220, 0), width=3)
        d.text((x + rr + 3, y - rr), f"{l['name']} [{l['switch']}]", fill=(255, 220, 0), font=_font(im),
               stroke_width=2, stroke_fill=(0, 0, 0))
    im.save(out)
    print("saved", out)


def candidates(sc, export_dir, image, out_png, out_json):
    """Top corners of the larger objects, numbered, for picking camera-fit keypoints."""
    from PIL import ImageDraw
    with open(os.path.join(export_dir, "scene.json")) as fh:
        S = json.load(fh)
    W, H = S["camera"]["width"], S["camera"]["height"]
    fit = S.get("fit") or {}
    cam, _ = camera_for(sc, W, H, fit)
    im, kx, ky = _overlay(image, W, H)
    d = ImageDraw.Draw(im)
    pts = []
    for name, _, lo, hi in sc.objects:
        if (hi - lo).max() < 0.3:
            continue
        for cx_, cy_ in ((lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])):
            for z in sorted({float(lo[2]), float(hi[2])}):
                p = [float(cx_), float(cy_), z]
                x, y = cam.project(stylise([p], fit))[0]
                if 0 <= x < W and 0 <= y < H:
                    pts.append({"id": len(pts) + 1, "name": f"{name} ({'top' if z == hi[2] else 'bottom'})",
                                "p": p, "px_render": [round(x * kx, 1), round(y * ky, 1)]})
    for k in pts:
        x, y = k["px_render"]
        d.ellipse((x - 4, y - 4, x + 4, y + 4), outline=(255, 0, 255), width=2)
        d.text((x + 5, y - 12), str(k["id"]), fill=(255, 255, 0), font=_font(im), stroke_width=2, stroke_fill=(0, 0, 0))
    im.save(out_png)
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(pts, fh, indent=1)
    print(f"{len(pts)} candidates -> {out_png}, {out_json}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "export", "label", "candidates", "inventory"])
    ap.add_argument("scene")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--w", type=int)
    ap.add_argument("--h", type=int)
    ap.add_argument("--fit", help="fit.json (default: <scene>.fit.json when it exists)")
    ap.add_argument("--no-fit", action="store_true", help="ignore the fit (plain scene camera)")
    ap.add_argument("--objects", action="store_true")
    a = ap.parse_args()
    sc = Scene(a.scene)
    fit = {} if a.no_fit else load_fit(a.scene, a.fit)
    if a.cmd == "check":
        print(f"{len(sc.tris)} triangles, {len(sc.objects)} objects, {len(sc.lights())} lights, "
              f"switches: {', '.join(sc.switches()) or '-'}")
        P = np.array([t[:3] for t in sc.tris]).reshape(-1, 3)
        print("extent m: x {:.2f}..{:.2f}  y {:.2f}..{:.2f}  z {:.2f}..{:.2f}".format(
            *[v for i in range(3) for v in (P[:, i].min(), P[:, i].max())]))
        print("fit:", fit or "none")
    elif a.cmd == "export":
        W, H = output_size(sc, a.w, a.h)
        export(sc, a.rest[0], W, H, fit)
    elif a.cmd == "label":
        label(sc, a.rest[0], a.rest[1], a.rest[2], a.objects)
    elif a.cmd == "candidates":
        candidates(sc, *a.rest[:4])
    elif a.cmd == "inventory":
        by = OrderedDict()
        for (reg, lab), n in sc.inventory.items():
            by.setdefault(reg, []).append((lab, n))
        for reg, items in by.items():
            print(f"{reg}: " + "; ".join(f"{n} x {lab}" for lab, n in items))


if __name__ == "__main__":
    main()
