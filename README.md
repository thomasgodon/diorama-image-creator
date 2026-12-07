# Diorama image creator

A Claude Code skill that turns one real room, floor, garden or terrace into four matching
stylised 3D "miniature diorama" images:

| | lights off | lights on |
|---|---|---|
| **day** | `day.webp` | `day_on.webp` |
| **night** | `night.webp` | `night_on.webp` |

plus one additive light layer per switch (`passes/`, `lights.json`), so an app or dashboard
can light each lamp on its own.

## How it works

1. **Prerequisites**: checks Python packages and Blender.
2. **Gather information**: floor plan, photos and heights, until every object can be placed.
3. **Blender block model**: a measured 3D model of the room, rendered and refined with you
   until it is right.
4. **Lights**: you tell (or mark on the plan) where the lights are and which switch they are
   on; Blender renders them, you approve.
5. **Day prompt**: the skill writes the prompt pack; you run your own image model (Gemini,
   ChatGPT, ...) with the Blender render + your photos. The prompt names only what the render
   shows, and the photos are cropped to it: they set the materials, never add objects. The
   default look is polished 3D video-game art (a tabletop diorama like a city-builder game),
   set in the system instructions; `style:` in the scene file changes it.
6. **Align + light the day image**: the Blender model is aligned (and if needed re-fitted) to
   the generated image, and the lights are laid onto it.
7. **Night in Blender**: the approved day image is relit to night with the Blender night/day
   renders (no second image-model run), then the lights are laid onto it. An image-model night
   stays available as an option.

Blender owns the geometry and the light; the image model only owns the look. Because the
lights come from Blender and the night is the relit day image, all four images line up and
switching a lamp or going from day to night never makes the picture jump. If a generated image drifts from the real layout, the skill writes a targeted
fix prompt.

Nothing is uploaded anywhere: you run the image model yourself.

## Install

In Claude Code:
```
/plugin marketplace add thomasgodon/diorama-image-creator
/plugin install diorama-image-creator@diorama-image-creator
```
Then ask something like *"make a 3D diorama picture of my living room for my wall tablet"*.

Requirements: Python 3.9+ with `numpy pillow opencv-python-headless pyyaml`, and
[Blender](https://www.blender.org/download/) 4.2 or newer (a GPU helps but is optional).

## Layout

```
.claude-plugin/marketplace.json
plugins/diorama-image-creator/
  .claude-plugin/plugin.json
  skills/diorama-image-creator/
    SKILL.md                     the 7-step workflow
    scripts/                     scene model, Blender renderer, alignment, light layers, prompts
    references/                  scene file format, troubleshooting
    assets/example-living-room.yaml
```

## License

MIT
