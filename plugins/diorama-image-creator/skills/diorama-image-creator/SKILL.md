---
name: diorama-image-creator
description: Turn one real room, floor, garden or terrace into a set of matching stylised 3D "miniature diorama" images — day, day with lights on, night, night with lights on — plus one light layer per switch. Geometry comes from a measured Blender block model, the look from an image model the user runs (Gemini or similar), and the lights are rendered in Blender and laid onto the generated images so all four line up pixel for pixel. Use this skill whenever someone wants a 3D/isometric/cut-away/diorama/miniature picture of their own home, room, apartment, office or garden — for a wall panel, tablet dashboard, smart-home app, Home Assistant picture-elements card, portfolio or poster — or wants day/night or lights-on/lights-off versions of such an image, or has an AI-generated image of their room that drifted from the real layout and needs a corrective prompt. Trigger even when they don't say "diorama" (e.g. "make a 3D picture of my living room for my tablet", "isometric render of our garden with the lamps on").
---

# Diorama image creator

Makes four aligned images of **one room** (a close-up of part of it is just another room/run):

| file | what |
|---|---|
| `day.webp` | generated day image, lights off |
| `day_on.webp` | the same with every light on (subtle by day) |
| `night.webp` | the day image relit to night in Blender, lights off |
| `night_on.webp` | the same with every light on |
| `passes/<day\|night>/light_<switch>.webp` + `lights.json` | one additive light layer per switch, for apps that switch lamps individually |

**Why this split.** Image models cannot hold a real layout from text, and they repaint lighting
differently every time, so: Blender owns the geometry and the light, the image model owns
only the look. Every light layer is computed from Blender and warped onto the generated image,
so switching a lamp never makes the picture jump. The night image is the day image relit in
Blender, so day and night are the same drawing.

The scripts live in `scripts/` next to this file. Run them with the Python that passed the
prerequisite check. Keep everything for one room in one **project folder** the user chooses
(default: `./diorama/<room-name>/`): `scene.yaml`, `work/` (renders, alignment), `out/`
(deliverables), `input/` (plans, photos, generated images). The commands below are written
relative to the project folder, and `scripts/` stands for this skill's `scripts/` folder:
expand both to absolute paths when you run them (then the working directory does not matter).
The `references/` files are only needed from step 2 on.

## How to work with the user

- **Show, don't describe.** Every render, overlay or result is shown as an image (read the PNG
  so you can see it, and tell the user its full path). Users judge pictures, not parameters.
- **One question at a time**, with a proposed default where one makes sense.
- **Gates.** Steps 2, 3, 5, 6 and 7 end with "is this right?". Loop until the user approves; never
  move on by assumption. If they give feedback, change the scene and re-render.
- **Never invent geometry.** Anything not measured, drawn on a plan, or visible in a photo is
  asked. A guessed position ends up in every image.
- **The prompt names only what the render shows.** Every object, plant or detail named in a
  prompt must be visible in the Blender render. If a photo shows something worth having
  (a letterbox, a pot, a bench), model it, even as a rough box, so it is in the render; if it is
  not worth modelling, leave it out of the prompt completely. A thing named in the text but
  missing from the render gets placed by guesswork, and the model then starts trusting the
  photos over the render. Photos are material references only, never a source of objects.
- **Privacy.** You never upload anything. When asking for photos (step 1b), and once more at
  step 4, remind the user to crop or blur faces, number plates, house numbers and documents in
  photos that go to the image model.
- **State lives in the files.** `scene.yaml` is the single source of truth; a later session can
  continue from it. Tell the user which step they are at when you stop.

## Step 1 — prerequisites

```
python scripts/check_prereqs.py --gpu
```
Needs Python 3.9+, numpy, pillow, opencv-python-headless, pyyaml, Blender 4.2+ (free). A GPU is
optional (CPU works, renders take minutes instead of seconds). The image model is the user's
own (Gemini, ChatGPT, Midjourney edit, ...): it must accept an input image plus text.
If something is missing, give the install command it prints and stop until it is fixed.

## Step 1b — gather information

Goal: enough to place every visible object with its real size. Skip whatever the request
already answered. Ask the rest one at a time, proposing a default, in this order:

0. **Project folder** (default `./diorama/<room-name>/`); create `input/`, `work/`, `out/`.
1. **Which room**, indoor or outdoor, and what the image is for (screen size → output
   width/height, default 2560x1600 landscape; background colour, default plum-black `#16101a`).
   Defaults can be proposed together in one question ("2560x1600, dark background — OK?").
2. **A floor plan** with dimensions (photo of a drawing, PDF, sketch with numbers). Without
   one, ask for wall lengths and a sketch.
3. **Photos**: one from roughly where the camera should stand, plus one per wall/side. Ask for
   them already cleaned (faces, number plates, house numbers, documents cropped or blurred):
   they may later go to the image model. Save them in `input/`. These are for measuring and
   placing; the ones that go to the image model get cropped further in step 4.
4. **Heights**: ceiling, windows (sill and top), doors, big furniture.
5. **Camera**: which side to look from and how high (propose: from the open side, ~35-40°
   down). For indoor rooms, the walls on the camera side are cut low (a cut-away).
6. **Style** (default: polished stylised 3D video game art, a tabletop miniature diorama
   like a high-end city-builder: crisp clean shapes, real materials as game textures, lush
   plants, soft warm light with a golden rim). The full default paragraph is in
   `scripts/prompts.py` (`STYLE`) and goes into the system instructions; only write `style:`
   (full paragraph) or `style_words:` (the short line in the day prompt) in `scene.yaml` when
   the user wants something else. Style is always in words: never attach an example image,
   its content leaks into the result.

**When is it enough?** You can write every object as a line in `scene.yaml` with a position
and size you can justify from the plan, the photos or the user's answer. List what you still
cannot place and ask about exactly those. For each thing in the photos decide: **model it**
(a rough box or blob is enough) **or drop it** (it will not appear in the images). There is no
third option "leave it to the image model": what is not in the render must not be in the prompt
(see *The prompt names only what the render shows*). Tell the user what you drop. Then
summarise the room in a few lines and confirm.

## Step 2 — the Blender block model (loop)

Write `scene.yaml` (format: `references/scene-schema.md`; example:
`assets/example-living-room.yaml`). Put the origin at a room corner and write the axis
convention in `meta.notes`. Give objects a `region` (used for the prompt inventory) and a
`describe` for anything with a distinctive look. `describe` says only how the modelled shape
looks (material, colour, finish, number of doors): "grey fabric sofa", not "grey sofa with
cushions and a throw". Anything extra it names is not in the render and gets invented.

```
python scripts/scene.py check scene.yaml
python scripts/render.py scene.yaml work day --samples 32     # quick look, ~30 s on a GPU
```
Show `work/render_day_view.png`. For "where is what" questions also show
`python scripts/scene.py label scene.yaml work/export work/render_day_view.png work/labels.png --objects`.
Loop on the user's feedback (missing objects, wrong place, camera angle, cut height) until
they approve. Then render the final references: `render.py scene.yaml work day` (128 samples;
the image model gets this one) and `render.py scene.yaml work night` (used in step 6).

## Step 3 — lights (loop)

Ask where the lights are: per light its position (ideally on the floor plan — invite the user
to mark lights on it), height, kind, and **which switch** it is on (lamps on one switch form
one light layer). Kinds: `point` (visible bulb/lamp head), `up` (uplight), `down` (ceiling
spot; the ceiling is cut away so the bulb is hidden), `hidden` (light without a visible
source, e.g. an LED strip). Windows that should glow from a room behind them get
`lit_by: <switch>` on the opening. A lamp inside a shade or pendant: mark the shade object
`passes: false` and the light `kind: hidden` — otherwise the shade, drawn slightly elsewhere by
the image model, leaves a dark patch beside the lamp once the lights are on. Add them under
`lights:` in `scene.yaml`, then:

```
python scripts/render.py scene.yaml work night_on --samples 32
python scripts/scene.py label scene.yaml work/export work/render_night_on_view.png work/lights.png
```
Show both (the label image names every light and its switch). Loop until approved. Then
render the passes (one per switch; a few minutes):
```
python scripts/render.py scene.yaml work passes --samples 64
```

## Step 4 — the day prompt

```
python scripts/prompts.py scene.yaml out/prompts.md --photos "<label>: <file>; ..."
```
**Pick and crop the photos first.** The image model copies what it sees in photos, so a
photo with a car, bins, a neighbour's house or clutter that is not in the render invites it into
the image. Per photo: crop it to the part the render shows; leave out anything that only shows
things outside the render. One photo per material group (facade, floor, garden, furniture) is
enough; fewer, tighter photos drift less. Propose the crops to the user (or make them with
Pillow into `input/prompt/`) and use those files in `--photos`.

Before giving the prompt pack, read the day prompt against the render: every item in it must be
visible in `work/render_day_view.png`. Remove (or model) whatever is not.

Tell the user briefly what to feed the image model, in this order:
1. **System instructions** — from `prompts.md` (style + rules); if the model has no field for
   them, paste them at the top of the day prompt;
2. **the Blender render** `work/render_day_view.png` as the first image;
3. **the cropped photos** (privacy-cleaned) as the next images;
4. **the day prompt** from `prompts.md`.
Only the day image is made here. Ask the user to bring back the result (a file path).

## Step 5 — align and light the day image

```
python scripts/deliver.py scene.yaml <generated day> work/day.png          # to the output frame
python scripts/align.py work/render_day.png work/day.png work/align_day.npz work/align_day.png
```
Look at `work/align_day.png` (green = render edges, red = generated, yellow = both) and the
printed numbers. Good: edge correlation after the local warp ≥ ~0.45 and the overlay's main
lines (floor edges, wall tops, big furniture) coincide.

If they do not (the image model changed the angle or proportions — common), **adapt the
Blender side to the image**, not the other way round:
1. `python scripts/scene.py candidates scene.yaml work/export work/render_day_view.png work/cand.png work/cand.json`
   numbers 3D corner points on the render;
2. find 8–16 of them in the generated image (spread out, different heights; use
   `python scripts/grid.py work/day.png work/day_grid.png` and `--crop` to read pixels);
   write `work/keypoints.json` as `[{"name", "p": [x, y, z], "px": [u, v]}]`;
3. `python scripts/fit_camera.py scene.yaml work/day.png work/keypoints.json work/fit.png`
   writes `scene.fit.json` (camera + proportions); check `work/fit.png`;
4. re-render `day`, `night` and `passes` (they now use the fit), then `align.py ... --same-frame`.
If the image model really moved or dropped an object, either fix the scene (it was right in
the image) or give the user a fix prompt (it was right in the scene) — ask which.

Then the lights:
```
python scripts/light_passes.py work work/day.png work/align_day.npz out --name day
```
Show `out/day_on.webp` and, when asked, `out/passes/day/preview_<switch>.png`. Tune with
`--gain <switch>=F` (or `lamp=` / `window=` for all), `--strength F` for the baked image.
Loop until approved.

## Step 6 — the night image (Blender)

The night is made from the approved day image, not by the image model: the day image is
relit with the ratio of the Blender night and day renders (warped on with the day alignment,
blurred so only the light changes), then graded darker and cooler. Nothing is repainted, so
day and night line up pixel for pixel and nothing can drift between them.
```
python scripts/night.py work work/day.png work/align_day.npz work/night.png
```
Show `work/night.png`. Loop until approved: `--target` sets the room's brightness (default
0.035; 0.02 dark .. 0.06 light), `--sat` the colour (default 0.7), `--blur` how soft the light
change is (default 14; raise it if shapes of the Blender shadows show).

**Optional: image-model night.** Only if the user wants the night fully repainted (e.g. strong
sun shadows in the day image that must disappear): give the night prompt from
`out/prompts.md`; the user attaches **only the approved day image** (the raw generated file).
Then `deliver.py` the result to `work/night.png` and align it on its own
(`align.py work/render_day.png work/night.png work/align_night.npz work/align_night.png`,
`--same-frame` with a fit); use `align_night.npz` in step 7.

## Step 7 — light the night image

```
python scripts/light_passes.py work work/night.png work/align_day.npz out --name night --day work/day.png
```
The Blender night has the day image's pixels, so it reuses the day alignment (with an
image-model night: `work/align_night.npz`). `--day` takes the surface colours from the day
image (the night one is too dark to read them). Show `out/night_on.webp`; loop on gains until
approved.

**What good looks like** (judge it yourself before showing): warm pools of light around each
lamp that fade out, surfaces keep their texture and colour, nothing burnt to flat white, dark
corners stay dark. Too bright → `--strength 0.5` or `--gain <switch>=0.6` for the loudest
switch; too flat → raise them. By day the lights should be a subtle glow, not a night scene.

**Done.** Show the four images side by side, list the files in `out/`, and explain in one
sentence what `passes/` and `lights.json` are for (an app that lights each switch separately:
stack the light layers additively, opacity = brightness).

## Fix-prompt mode (any time)

When the user brings a generated image that deviates from the render ("the sofa is missing",
"there are 3 windows instead of 2"): deliver + align it **to scratch names** so the approved
files are not overwritten (`work/check.png`, `work/align_check.npz`, `work/align_check.png`),
look at the overlay and both images, name the differences (geometry, counts, and materials
against the scene's `describe:` words), and write **one** fix prompt per difference:

```
Edit this image. Keep everything else exactly identical. Only change this: <one fix: what,
where, how big, how many — e.g. "the low cabinet under the window is 3 doors wide, not 2">.
```
Attach the image to fix first and, for a geometry fix, the Blender render second ("make it
match the second image in <region>").

**Something copied from a photo** (an object that is in a photo but not in the render): fix
prompt "Remove the <thing> at <where>; it is not in the second image. Fill the spot with the
<surrounding material>." with the render attached second. Then crop that thing out of the
photo (or drop the photo) for any next generation, and check that no prompt line names it. One fix per edit: image models repaint the whole image
every turn, so stacking fixes drifts. Order fixes by importance; small curvature or
perspective differences need no fix (the alignment absorbs them). If a result got worse, go
back to the previous image instead of patching on.

**Is a camera fit active?** Yes when `scene.fit.json` exists next to `scene.yaml`: then
renders use it and `align.py` gets `--same-frame`.

## References

- `references/scene-schema.md` — the scene file: objects, materials, lights, camera, fit.
- `references/troubleshooting.md` — alignment failures, light tuning, common image-model drift.
