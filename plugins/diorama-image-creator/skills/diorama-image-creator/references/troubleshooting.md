# Troubleshooting and lessons

## The image model

| Symptom | Why | Do |
|---|---|---|
| Objects added (extra chairs, plants, windows) or dropped (a low hedge, a step) | The model treats the render as a hint; small, low-contrast things get lost | The inventory with counts per region is in the prompt; send a fix prompt for the one thing that is off. Never regenerate from scratch for a small fix. |
| Content from style examples appears (someone else's furniture) | Attached images leak their content | Never attach style examples; describe the style in words. Attach only the render and the user's own photos. |
| Things from the photos appear that are not in the render (a car, bins, a bench, decoration), or the model follows the photo's layout over the render | The photos show more than the render, or the prompt names things the render does not show; the model then trusts the photos | Fix prompt to remove it (render attached second). Then: crop the photos to what the render shows, drop photos that mainly show other things, and make sure no prompt line or `describe:` names anything not in the render — model it or leave it out. |
| A fix makes something else worse | Every edit repaints the whole image | One fix per edit; if it got worse, go back to the previous image. |
| Camera angle, height or room proportions changed | Normal; the model "improves" the composition | Do not fight it: fit the Blender camera to the image (step 5, `fit_camera.py`). |
| Lights on in the day image, or lit windows | The model likes cosy lighting | The prompt says every light off; send a fix prompt "switch off every lamp, keep everything else identical". Light always comes from the Blender passes, never from the model. |
| Background not plain (a floor plane, gradient, props) | — | Fix prompt: "plain even dark background, nothing else". The alignment finds the room by its silhouette against a plain background. |
| A real number plate, house number or face appears | — | Fix prompt to remove it; check before using the image anywhere. |
| Slightly bowed walls or lines (lens-like) | The model's own perspective | Usually leave it: the local warp follows it. Only if it bothers the user: fix prompt "all wall edges are straight lines". |
| A material or colour differs from the photos | The model guessed | Fix prompt naming the object and the material ("the coffee table is dark walnut, not cream"); add `describe:` to that object so the next prompt pack says it too. |

## Alignment (`align.py`)

- **Low edge correlation (< ~0.4) or the overlay's main lines miss by more than a wall
  thickness**: fit the camera with keypoints, re-render `day` + `passes`, align with
  `--same-frame`.
- **The room touches the image edge** (close-ups): silhouette matching cannot work; use the
  keypoint fit and `--same-frame`. With `deliver.py --crop` the sides are cropped instead of
  padding top/bottom.
- **"the render must be the RGBA render_day.png"**: pass `render_day.png`, not `_view.png`.
- **Image-model night drifted from the day image** (only with the optional image-model night):
  that is why it gets its own alignment. If it drifted a lot, use the Blender night instead.

## Night image (`night.py`)

- **Too bright / too dark**: `--target` (default 0.035; 0.02 dark .. 0.06 light).
- **Too colourful / too grey**: `--sat` (default 0.7).
- **Blocky shapes of the Blender shadows show**: raise `--blur` (e.g. 24).
- **The day's sun shadows are still visible**: expected, the day image is relit, not repainted.
  If it bothers the user, fix the day image ("soft overcast daylight, no hard shadows") or use
  the optional image-model night.
- **The background next to the room looks wrong**: the room is found by its silhouette on a
  plain background; fix the day image's background.
- **"missing render_night.png"**: `render.py <scene> work night` (after a camera fit: again).
- After any new generated image, only `deliver` + `align` + `light_passes` need to run again:
  minutes, no Blender — unless the camera fit changed (then re-render `day` + `passes`).

## Light layers (`light_passes.py`)

- **Too strong / too weak overall**: `--strength` (the baked `_on` image) or `--gain lamp=0.6`.
- **One switch wrong**: `--gain <switch>=F`; check `out/passes/<day|night>/preview_<switch>.png`.
- **Light on the background next to the room**: the room's silhouette in the generated image
  limits the spill; a busy background breaks that — fix the background.
- **A ghost copy of edges in night_on**: run step 7 with `--day work/day.png` (colours from
  the day image, detail from the night image).
- **A light in the wrong place**: fix its `at` in `scene.yaml`, check with
  `scene.py label`, re-render `passes`, rerun `light_passes`.
- **A switch has 0 % coverage**: its lights are outside the view; leave it out.
- **A dark patch next to a lamp (looks like a shadow), only with lights on**: a model object at the
  lamp (shade, pendant) sits a bit beside the lamp the image draws and blocks the light pass there.
  It shows in every layer that lights the area, not only the lamp's own. Mark the object
  `passes: false`, give its light `kind: hidden`, re-render `passes`, rerun `light_passes`.
  Find it by comparing `preview_<switch>.png` per switch: the switch whose preview shows the
  patch is the one to look at, not always the lamp's own.
- **Whole-floor / cut-away views far too bright**: many lights add up over a large area; start
  with `--gain lamp=0.3` and tune per switch. Users judge brightness on the device, not in the
  preview: ask after they have seen it there.

## Blender

- **Not found**: set the `BLENDER` environment variable to the executable.
- **Slow**: no GPU found; use `--samples 32` for previews. Passes take one render per switch.
- **Bumpy plants look like blobs**: that is intended; the image model turns them into plants.
  Give them `describe:` words.
