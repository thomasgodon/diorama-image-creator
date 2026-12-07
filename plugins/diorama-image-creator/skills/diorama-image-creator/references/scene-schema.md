# Scene file (`scene.yaml`)

One YAML file per room. Metres, Z up. Pick the origin at a corner of the room or plot and
write the axis convention in `meta.notes` ("X = window wall left->right, Y = front->back").
`assets/example-living-room.yaml` is a complete example.

## Contents
- Top level
- Objects (types, repeats, regions)
- Materials
- Lights
- Camera and fit

## Top level

```yaml
meta: {name: living room, kind: indoor, notes: "..."}   # kind: indoor | outdoor
output: {width: 2560, height: 1600, background: "#16101a"}
camera: {az: 20, el: 38, fov: 32}
style_words: "polished 3D game art of a cosy ..."   # optional: short style line in the day prompt
style: "Style: ..."                    # optional: replaces the whole default style paragraph
sun: {dir: [-0.5, -0.4, 0.8]}         # optional: direction towards the sun
materials: {...}                       # optional overrides / additions
objects: [...]
lights: [...]
```
`output.background_words` (optional) replaces the background sentence in the prompts. Keep the
background plain (no gradient, no glow): alignment finds the room by its silhouette.

**Style.** By default the system instructions open with a style paragraph for a polished 3D
video-game diorama look (`STYLE` in `scripts/prompts.py`). `style:` replaces that paragraph
(write a full paragraph: shapes, materials, plants, light, colour, what to avoid);
`style_words:` replaces the short summary in the day prompt (repeated there because some
models give system instructions little weight). Leave both out for the default.

## Objects

Every object: `type`, optional `name` (shown in labels and the prompt inventory), `material`,
`region` (groups the inventory: "No other objects in <region> than these"), `describe` (words
for the prompt, e.g. "white low sideboard with 3 doors": only the look of the modelled shape,
never extra items on or around it — "with a vase on top" puts a vase in the image that is not
in the render), `lit_by: <switch>` (the object glows
with that switch; mostly glass), `passes: false` (left out of the light passes, see below),
`repeat`.

**`passes: false`** — for lampshades, pendants and other fixtures right at a light. The image
model rarely draws them in exactly the same spot as the model, and in a light pass the model's
copy blocks the view of what is behind it, so a dark patch appears next to the lamp the image
draws (in that light's layer and in every other layer that lights the area). The object still
renders in `day`/`night`, so the image model sees it. Give the light inside such a shade
`kind: hidden`, or its bulb glows beside the drawn lamp.

| type | fields | notes |
|---|---|---|
| `box` | `at: [cx, cy, z0]`, `size: [dx, dy, dz]`, `rot` (deg around Z), `top` (material of the top face) | centre in X/Y, bottom at z0 |
| `prism` | `polygon: [[x, y], ...]`, `z: [z0, z1]`, `top` | floors, slabs, beds, paths, any footprint |
| `cylinder` | `at: [cx, cy, z0]`, `r`, `h` | posts, pots, lamp stems |
| `cone` | `at`, `r`, `h` | |
| `ellipsoid` | `at: [cx, cy, cz]`, `r: [rx, ry, rz]` or `r` | |
| `beam` | `from: [x, y, z]`, `to: [x, y, z]`, `r` | rails, branches, frames |
| `wall` | `from: [x, y]`, `to: [x, y]`, `h`, `t` (0.15), `z0`, `side` (center/left/right of the line), `top`, `openings` | see below |
| `gable_roof` | `rect: [x0, y0, x1, y1]`, `eave`, `ridge`, `axis: x\|y` (ridge direction), `overhang`, `gable_material` | |
| `plant` | `kind`, `at: [x, y]`, `h`, `r` | kinds: tree, multistem, conifer, shrub, ball, grass. A hedge is a `box` with material `hedge`. |

**Wall openings**: `openings: [{at, w, z0, z1, glass, lit_by, material}]` — `at` = distance
along the wall from `from` to the opening's centre; `z0`/`z1` sill and top (a door: z0 0);
`glass: false` leaves it open (a doorway). The glass pane gets `lit_by` for a window that glows
when a room light is on.

**Cut-away (indoor)**: give the walls on the camera side a low `h` (0.4–0.9) and `top: cut`,
so the room is visible. The back walls keep their real height. No ceiling.

**Repeats**: `repeat: {n: 5, step: [dx, dy(, dz)]}` (a row) or
`repeat: {grid: [rows, cols], step: [dx, dy]}`. Counts stay exact in the prompt inventory.

## Materials

Presets (use by name): plaster, cut, brick, roof_tiles, concrete, stone, pavers, gravel, deck,
oak (floor boards), wood, fence, tiles, lawn, soil, foliage, foliage_light, hedge, grass, bark,
glass, metal, black, white, fabric, leather, rug, water, solar.

Override or add:
```yaml
materials:
  sofa: {like: fabric, color: "#6d7a86"}           # new material based on a preset
  oak: {color: "#a07850"}                          # recolour a preset
  terrazzo: {color: "#d8d2c8", rough: 0.4, pattern: [noise]}
```
Fields: `color` (hex or [r, g, b]), `rough` (0..1), `pattern`
(`[brick, width, row height, mortar, axes]` with axes `"xy+z"` vertical walls, `"x y"` boards
along X, `"y x"` along Y, `"z xy"` vertical slats; or `[noise]`), `plant`
(`[displacement m, noise size m, CC|SIMPLE]` → bumpy foliage). Colours only steer the render;
the image model takes the real colours from the photos, so they need to be close, not exact.

## Lights

```yaml
lights:
  - {name: ceiling spot, switch: spots, kind: down, at: [1.5, 1.5, 2.55], power: 30}
  - {name: floor lamp, switch: floor_lamp, kind: point, at: [4.4, 3.6, 1.65], power: 25, color: warm, gain: 1.0}
```
`switch` groups lights into one light layer (same switch = they always go on together).
`kind`: point | up | down | hidden. `power` in W, relative strength between lights (the light
layers are auto-exposed, so absolute watts do not matter). `color`: warm | neutral | cool |
hex. `gain`: extra factor for this light's layer.

## Camera and fit

`camera: {az, el, fov, zoom, shift_x, shift_y, frame}` — `az` 0 looks towards +Y, 90 towards
+X; `el` degrees down from the horizon; `fov` horizontal degrees (25–40 looks like a model,
lower = flatter); `zoom` > 1 crops in; `shift_x`/`shift_y` move the picture by a fraction of
the width/height; `frame: [x0, y0, x1, y1]` frames only that part of the scene.

`scene.fit.json` (written by `fit_camera.py`, next to the scene file) overrides the camera
with values fitted to a generated image: `az, el, fov, sx, sy, sz` (stylised proportions:
the image model often draws a room taller or deeper than it is), `zoom, shift_x, shift_y`.
Every export uses it while it exists; delete it (or pass `--no-fit`) to go back to the plain
camera, e.g. before generating a new day image from scratch.
