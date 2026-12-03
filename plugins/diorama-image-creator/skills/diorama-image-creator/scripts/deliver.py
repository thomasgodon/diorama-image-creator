"""Bring a generated image to the output frame (the scene's output width x height).

usage: python deliver.py <scene.yaml> <generated image> <out.png> [--crop]
  Image models return their own aspect (often 16:9 or 1:1). Wider than the output is padded
  top/bottom with the background colour of the edge rows (nothing of the room is cut); with
  --crop the sides are cropped instead (use when the room touches the top/bottom edge).
  Taller is centre-cropped. Everything after this step (fit, align, lights) works on out.png.
"""
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import to_aspect  # noqa: E402
import scene as scn  # noqa: E402

crop = "--crop" in sys.argv
args = [x for x in sys.argv[1:] if x != "--crop"]
sc = scn.Scene(args[0])
W, H = scn.output_size(sc)
src = Image.open(args[1])
to_aspect(src, W, H, crop).save(args[2])
print(f"{src.size[0]}x{src.size[1]} -> {W}x{H} ({'crop' if crop else 'pad'}) -> {args[2]}")
