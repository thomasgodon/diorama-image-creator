"""Generate the prompt pack for the image model from the scene file.

usage: python prompts.py <scene.yaml> <out.md> [--photos "front: photo1.jpg; window wall: photo2.jpg"]
Writes system instructions (style paragraph + rules), the day prompt (step 4), an optional night prompt (step 6 makes
the night in Blender by default) and the
fix-prompt template. The object inventory with counts comes from the scene file, so nothing
is forgotten and the counts stay stable.
"""
import argparse
import os
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scene as scn  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("scene")
ap.add_argument("out")
ap.add_argument("--photos", default="")
a = ap.parse_args()

sc = scn.Scene(a.scene)
d = sc.d
meta = d.get("meta") or {}
outp = d.get("output") or {}
kind = meta.get("kind", "indoor")
name = meta.get("name", "the room")
STYLE = """Style: polished stylised 3D video game art, like a high-end city-builder or
life-sim game, seen from above at an angle (keep the render's camera exactly). A tabletop miniature diorama on a
thin {base}, cut clean at the edges, floating in the dark. Clean, slightly
simplified shapes with crisp straight edges and softly bevelled corners. Real
materials as game-engine textures: brick with visible joints, clay roof tiles,
wood grain, fabric, gravel. Detailed but tidy: no grime, no wear, no clutter.
Plants full and lush, foliage as clear leaf clusters, grasses as soft tufts.
Soft global illumination, gentle ambient occlusion, a warm low key light with a
subtle golden rim light on edges, soft short shadows. Rich natural colours with a
slightly warm grade. No depth of field, lens flare, film grain or photo noise.
Not a photograph and not a cartoon: real-time game graphics."""
# style: the full style paragraph (system instructions); style_words: the short line in the day prompt
style = (d.get("style") or STYLE.format(base="floor slab" if kind == "indoor" else "slab of soil")).strip()
if not style.lower().startswith("style:"):
    style = "Style: " + style
style_words = (d.get("style_words") or "polished stylised 3D video game art, a tabletop miniature diorama "
               "with crisp clean shapes, real materials, lush plants and soft warm light").strip()
bg_words = outp.get("background_words", "a plain, even, very dark plum-black background with no texture, "
                    "no gradient, no glow, no floor shadow plane, no vignette objects")
W, H = scn.output_size(sc)
cut = (" The walls on the camera side are cut low like an architectural cut-away model; keep them "
       "exactly that low, with a clean flat cut top." if kind == "indoor" else "")

inv = OrderedDict()
for (reg, lab), n in sc.inventory.items():
    inv.setdefault(reg, []).append(f"{n} x {lab}" if n > 1 else lab)
mat_words = OrderedDict()
for o in d.get("objects") or []:
    if o.get("describe"):
        mat_words[o.get("name") or o.get("type")] = o["describe"]
lines = []
for reg, items in inv.items():
    head = "" if reg == "scene" else f"{reg}: "
    lines.append(f"- {head}{'; '.join(items)}. No other objects here than these.")
desc = [f"- {k}: {v}" for k, v in mat_words.items()]
photos = [p.strip() for p in a.photos.split(";") if p.strip()]

md = f"""# Prompt pack: {name}

Attach in this order: **1. the Blender render** (`render_day_view.png`){''.join(f', **{i + 2}. photo** {p}' for i, p in enumerate(photos))}.
Before attaching photos: crop each one to the part the render shows (cut away cars, bins,
neighbours, clutter) and crop or blur faces, number plates, house numbers and anything private.
Output size: ask for the widest landscape format the model offers; the skill fits it to {W}x{H}.

## System instructions

Paste these into the model's system-instructions field. If it has none, paste them at the top
of the day prompt.

```
{style}

You finish images. The first attached image is an exact 3D render of a real {'room' if kind == 'indoor' else 'place'}
and it is the truth: keep the camera, the framing, the perspective and the position, size, shape
and count of every object exactly as in the render. Never add, remove, move or resize anything.
Your only job is the finish: materials, textures, lighting quality and style. Other attached
images are photos of the real place: use them only for colours, materials and textures of
objects that are already in the render. The photos show more than the render: anything in a
photo that is not in the render does not exist here. Never draw it, and where a photo and the
render disagree on layout, the render wins. {bg_words.capitalize()}. No text, labels, logos or watermarks.
```

## Step 4: day prompt

```
Turn the first image into the style described in the system instructions: {style_words}.{cut}
Keep every object exactly where it is in the render, same size and shape. Inventory, all of it
must stay, with these exact counts:
{chr(10).join(lines)}
{('Materials (from the photos):' + chr(10) + chr(10).join(desc)) if desc else 'Take the materials and colours from the photos where they show the object.'}
The photos are only for materials and colours. Do not add anything from the photos that is not
in the render: no extra objects, plants, vehicles, bins, decoration or clutter.
Daylight, every lamp and light fixture switched off, no glowing windows or screens.
Background: {bg_words}. Landscape image, the whole {'room' if kind == 'indoor' else 'scene'} visible with a small margin.
```

If the result is close but one thing is off, do not regenerate: use a fix prompt (below) on the
result, one fix at a time.

## Optional: image-model night (step 6 normally makes the night in Blender from the day image)

Use this only if the night must be fully repainted. Edit the approved day image; attach only
that image.

```
Edit this image: make it night. Keep everything else identical: camera, framing, every object,
every material and colour. {'Night outside the windows, the room lit only by faint cool moonlight from the windows' if kind == 'indoor' else 'A clear night with faint cool moonlight'}.
Every lamp and light fixture stays switched OFF: no glowing bulbs, no lit windows, no light pools,
no candles, no screens. Same plain dark background. Do not add or remove anything.
```

## Fix prompt template (any time an image deviates from the render)

```
Edit this image. Keep everything else exactly identical. Only change this: <one fix, with where,
how big, how many, e.g. "the low cabinet under the window is 3 doors wide, not 2">.
```

Attach the image to fix first and, when the fix is about geometry, the Blender render second
("make it match the second image in <region>").
"""
with open(a.out, "w", encoding="utf-8") as fh:
    fh.write(md)
print("wrote", a.out)
