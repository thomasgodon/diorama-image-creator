"""Draw a labelled pixel grid on an image, for reading point positions off it (keypoints).

usage: python grid.py <image> <out.png> [--step 100] [--crop x0,y0,x1,y1]
  --crop  zoom into a region (pixel box of the full image); labels stay full-image pixels
"""
import argparse

from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("image")
ap.add_argument("out")
ap.add_argument("--step", type=int, default=100)
ap.add_argument("--crop")
a = ap.parse_args()

im = Image.open(a.image).convert("RGB")
x0 = y0 = 0
if a.crop:
    x0, y0, x1, y1 = (int(v) for v in a.crop.split(","))
    im = im.crop((x0, y0, x1, y1))
    k = max(1, round(1400 / im.size[0]))
    im = im.resize((im.size[0] * k, im.size[1] * k), Image.LANCZOS)
else:
    k = 1
d = ImageDraw.Draw(im)
step = a.step
gx = (x0 // step + 1) * step
while gx < x0 + im.size[0] / k:
    X = (gx - x0) * k
    d.line((X, 0, X, im.size[1]), fill=(255, 255, 0) if gx % (step * 5) == 0 else (0, 255, 255), width=1)
    d.text((X + 2, 2), str(gx), fill=(255, 255, 0))
    gx += step
gy = (y0 // step + 1) * step
while gy < y0 + im.size[1] / k:
    Y = (gy - y0) * k
    d.line((0, Y, im.size[0], Y), fill=(255, 255, 0) if gy % (step * 5) == 0 else (0, 255, 255), width=1)
    d.text((2, Y + 2), str(gy), fill=(255, 255, 0))
    gy += step
im.save(a.out)
print("saved", a.out)
