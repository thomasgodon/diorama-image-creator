"""Step 1: check everything the pipeline needs. Prints one line per check and an install hint
for anything missing. Exit code 0 = ready, 1 = something required is missing.

usage: python check_prereqs.py [--gpu]
  --gpu  also ask Blender which render devices it sees (takes ~10 s)
"""
import importlib
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import find_blender  # noqa: E402

MIN_BLENDER = (4, 2)
PY_MODULES = [("numpy", "numpy"), ("PIL", "pillow"), ("cv2", "opencv-python-headless"), ("yaml", "pyyaml")]

ok = True
print(f"python      {sys.version.split()[0]}  {'OK' if sys.version_info >= (3, 9) else 'TOO OLD (need 3.9+)'}")
if sys.version_info < (3, 9):
    ok = False

missing = []
for mod, pkg in PY_MODULES:
    try:
        m = importlib.import_module(mod)
        print(f"{pkg:<11} {getattr(m, '__version__', '?')}  OK")
    except ImportError:
        print(f"{pkg:<11} MISSING")
        missing.append(pkg)
if missing:
    ok = False
    print(f"  install: {sys.executable} -m pip install {' '.join(missing)}")

blender = find_blender()
if not blender:
    ok = False
    print("blender     MISSING")
    print("  install Blender 4.2 or newer from https://www.blender.org/download/ (free),")
    print("  or set the BLENDER environment variable to the blender executable.")
else:
    try:
        out = subprocess.run([blender, "--version"], capture_output=True, text=True, timeout=120).stdout
        m = re.search(r"Blender (\d+)\.(\d+)", out)
        ver = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        good = ver >= MIN_BLENDER
        ok &= good
        print(f"blender     {ver[0]}.{ver[1]}  {'OK' if good else 'TOO OLD (need 4.2+)'}  {blender}")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"blender     found at {blender} but does not run: {e}")

if blender and "--gpu" in sys.argv:
    expr = ("import bpy\n"
            "p=bpy.context.preferences.addons['cycles'].preferences\n"
            "found=[]\n"
            "for t in ('OPTIX','CUDA','HIP','ONEAPI','METAL'):\n"
            "  try:\n"
            "    p.compute_device_type=t; p.get_devices()\n"
            "    found+=[t+': '+d.name for d in p.devices if d.type==t]\n"
            "  except Exception: pass\n"
            "print('GPUS', found)\n")
    out = subprocess.run([blender, "-b", "--factory-startup", "--python-expr", expr],
                         capture_output=True, text=True, timeout=180).stdout
    line = next((l for l in out.splitlines() if l.startswith("GPUS")), "GPUS []")
    print(f"gpu         {line[5:]}  (none = CPU rendering: works, just slower)")

print("image model  not checked: you need access to an image-editing model that accepts")
print("             images + text (e.g. Gemini). The skill never calls it; you paste the prompts.")
print("READY" if ok else "NOT READY")
sys.exit(0 if ok else 1)
