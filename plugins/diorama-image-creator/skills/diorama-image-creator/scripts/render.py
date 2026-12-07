"""Export the scene and render it in Blender; also writes a version on the chosen background.

usage: python render.py <scene.yaml> <work_dir> <variant> [--samples N] [--no-fit] [--w W --h H]
  variant: day | night | day_on | night_on | passes
Writes:
  <work_dir>/export/            scene.obj/.mtl/.json (camera, materials, lights)
  <work_dir>/render_<variant>.png        RGBA, transparent background (alignment reference)
  <work_dir>/render_<variant>_view.png   on the background colour (show this; feed this to the image model)
  <work_dir>/passes/            for variant passes: <switch>_irr.npy / _mask.npy
Quick previews: --samples 32. Final reference for the image model: 128 (default).
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import find_blender, hex_rgb  # noqa: E402
import scene as scn  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("scene")
ap.add_argument("work")
ap.add_argument("variant", choices=["day", "night", "day_on", "night_on", "passes"])
ap.add_argument("--samples", type=int, default=128)
ap.add_argument("--no-fit", action="store_true", help="plain scene camera, ignore <scene>.fit.json")
ap.add_argument("--w", type=int)
ap.add_argument("--h", type=int)
a = ap.parse_args()

blender = find_blender()
if not blender:
    raise SystemExit("Blender not found: run check_prereqs.py")
sc = scn.Scene(a.scene)
fit = {} if a.no_fit else scn.load_fit(a.scene)
W, H = scn.output_size(sc, a.w, a.h)
exp = os.path.join(a.work, "export")
scn.export(sc, exp, W, H, fit)

out = os.path.join(a.work, "passes" if a.variant == "passes" else f"render_{a.variant}.png")
t0 = time.time()
cmd = [blender, "-b", "--factory-startup", "-P", os.path.join(HERE, "blender_render.py"), "--",
       exp, a.variant, out, str(a.samples)]
res = subprocess.run(cmd, capture_output=True, text=True)
if res.returncode != 0 or ("rendered" not in res.stdout and a.variant != "passes"):
    sys.stdout.write(res.stdout[-3000:])
    sys.stderr.write(res.stderr[-3000:])
    raise SystemExit("Blender failed")
dev = next((l for l in res.stdout.splitlines() if l.startswith("cycles device")), "cycles device: CPU")
print(f"{a.variant} rendered in {time.time() - t0:.0f} s ({dev})")

if a.variant != "passes":
    from PIL import Image
    im = Image.open(out).convert("RGBA")
    bg = tuple(int(v * 255) for v in hex_rgb((sc.d.get("output") or {}).get("background", "#16101a")))
    view = Image.new("RGBA", im.size, bg + (255,))
    view.alpha_composite(im)
    vp = out[:-4] + "_view.png"
    view.convert("RGB").save(vp)
    print("saved", out, "and", vp)
else:
    print("passes in", out)
