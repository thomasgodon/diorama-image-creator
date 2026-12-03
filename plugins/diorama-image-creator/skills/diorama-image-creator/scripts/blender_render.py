"""Blender (background mode) renderer for an exported scene. Run through render.py, not directly.

blender -b --factory-startup -P blender_render.py -- <export_dir> <variant> <out> [samples]
variant:
  day        sunlight, lamps off                      (the reference for the image model)
  night      moonlight, lamps off
  day_on     sunlight, every lamp + lit window on     (preview for step 3)
  night_on   moonlight, every lamp + lit window on    (preview for step 3)
  passes     per switch: <out>/<switch>_irr.npy (light falling on a white world) and
             <switch>_mask.npy (the lamp / lit window itself); linear, float16, top row first
Output (not passes): RGBA PNG with a transparent background.
"""
import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
export_dir, variant, out = argv[0], argv[1], argv[2]
samples = int(argv[3]) if len(argv) > 3 else 128
night = variant.startswith("night")
lamps_on = variant.endswith("_on")

with open(os.path.join(export_dir, "scene.json")) as fh:
    S = json.load(fh)
MATS = S["materials"]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=os.path.join(export_dir, "scene.obj"), forward_axis="Y", up_axis="Z")
sc = bpy.context.scene


def lin(c):
    return tuple(max(0.0, x) ** 2.2 for x in c)


def vary(c, k):
    return tuple(max(0.0, min(1.0, x * k)) for x in c)


def build_material(mat, spec):
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    outn = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], outn.inputs[0])
    base = spec["color"]
    bsdf.inputs["Base Color"].default_value = (*lin(base), 1)
    bsdf.inputs["Roughness"].default_value = spec.get("rough", 0.75)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    pat = spec.get("pattern")
    if pat and pat[0] == "brick":
        _, bw, rh, mortar, axes = pat
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(tc.outputs["Object"], sep.inputs[0])
        comb = nt.nodes.new("ShaderNodeCombineXYZ")

        def axis(sp, slot):
            if sp == "xy":
                add = nt.nodes.new("ShaderNodeMath")
                add.operation = "ADD"
                nt.links.new(sep.outputs["X"], add.inputs[0])
                nt.links.new(sep.outputs["Y"], add.inputs[1])
                nt.links.new(add.outputs[0], comb.inputs[slot])
            else:
                nt.links.new(sep.outputs[sp.upper()], comb.inputs[slot])
        a, b = ("xy", "z") if axes == "xy+z" else axes.split()
        axis(a, 0)
        axis(b, 1)
        br = nt.nodes.new("ShaderNodeTexBrick")
        br.inputs["Scale"].default_value = 1.0
        br.inputs["Brick Width"].default_value = bw
        br.inputs["Row Height"].default_value = rh
        br.inputs["Mortar Size"].default_value = mortar
        br.inputs["Color1"].default_value = (*lin(vary(base, 1.12)), 1)
        br.inputs["Color2"].default_value = (*lin(vary(base, 0.86)), 1)
        br.inputs["Mortar"].default_value = (*lin(vary(base, 0.55 if sum(base) < 0.6 else 1.35)), 1)
        nt.links.new(comb.outputs[0], br.inputs["Vector"])
        nt.links.new(br.outputs["Color"], bsdf.inputs["Base Color"])
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.35
        nt.links.new(br.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    elif (pat and pat[0] == "noise") or spec.get("plant"):
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = 2.5 if pat else 6.0
        nz.inputs["Detail"].default_value = 6.0
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*lin(vary(base, 0.75)), 1)
        ramp.color_ramp.elements[1].color = (*lin(vary(base, 1.2)), 1)
        nt.links.new(nz.outputs["Fac"], ramp.inputs[0])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = max(spec.get("rough", 0.85), 0.8)
    return bsdf


def mat_key(ob):
    return ob.data.materials[0].name.split(".")[0] if ob.data.materials else ""


# merge the triangle soup into meshes; round hard edges, make plants bushy
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0005)
    bm.to_mesh(ob.data)
    bm.free()
    spec = MATS.get(mat_key(ob), {})
    if spec.get("plant"):
        strength, scale, kind = spec["plant"]
        tex = bpy.data.textures.new(f"bush_{mat_key(ob)}", "CLOUDS")
        tex.noise_scale = scale
        if kind == "SIMPLE":
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.subdivide_edges(bm, edges=bm.edges, cuts=1, use_grid_fill=True)
            bm.to_mesh(ob.data)
            bm.free()
            rem = ob.modifiers.new("rem", "REMESH")
            rem.mode = "VOXEL"
            rem.voxel_size = 0.08
        else:
            sub = ob.modifiers.new("sub", "SUBSURF")
            sub.levels = sub.render_levels = 2
        dis = ob.modifiers.new("dis", "DISPLACE")
        dis.texture = tex
        dis.texture_coords = "GLOBAL"
        dis.strength = strength
        dis.mid_level = 0.5
        for p in ob.data.polygons:
            p.use_smooth = True
    elif spec.get("base") not in ("glass", "water") and spec.get("rough", 0.75) > 0.15:
        bev = ob.modifiers.new("bev", "BEVEL")
        bev.width = 0.02
        bev.segments = 2
        bev.limit_method = "ANGLE"

for mat in bpy.data.materials:
    key = mat.name.split(".")[0]
    if key not in MATS:
        continue
    bsdf = build_material(mat, MATS[key])
    if MATS[key].get("lit_by") and lamps_on:
        bsdf.inputs["Emission Color"].default_value = (1.0, 0.55, 0.22, 1)
        bsdf.inputs["Emission Strength"].default_value = 2.2 if night else 0.8

# camera
cam = S["camera"]
cd = bpy.data.cameras.new("cam")
cd.sensor_fit = "HORIZONTAL"
cd.angle = cam["angle_x"]
cd.shift_x = cam["shift_x"]
cd.shift_y = cam["shift_y"]
cd.clip_end = 1000
co = bpy.data.objects.new("cam", cd)
r, u, f = Vector(cam["right"]), Vector(cam["up"]), Vector(cam["forward"])
co.matrix_world = Matrix((
    (r.x, u.x, -f.x, cam["location"][0]),
    (r.y, u.y, -f.y, cam["location"][1]),
    (r.z, u.z, -f.z, cam["location"][2]),
    (0, 0, 0, 1)))
sc.collection.objects.link(co)
sc.camera = co

# sun / moon: the direction towards it; default behind-left of the camera, high up
fh_ = Vector((f.x, f.y, 0)).normalized()
rh_ = Vector((r.x, r.y, 0)).normalized()
sun_dir = Vector(S.get("sun", {}).get("dir") or (-fh_ * 0.55 - rh_ * 0.45 + Vector((0, 0, 0.75)))).normalized()
ld = bpy.data.lights.new("sun", "SUN")
ld.angle = math.radians(4)
ld.energy, ld.color = (0.6, (0.55, 0.65, 1.0)) if night else (4.0, (1.0, 0.93, 0.82))
so = bpy.data.objects.new("sun", ld)
so.rotation_euler = sun_dir.to_track_quat("Z", "Y").to_euler()
sc.collection.objects.link(so)

w = bpy.data.worlds.new("w")
w.use_nodes = True
bg = w.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.06, 0.08, 0.15, 1) if night else (0.55, 0.62, 0.75, 1)
bg.inputs[1].default_value = 1.6 if night else 0.6
sc.world = w


# lamps. kind: point (bulb visible) | up (uplight) | down (ceiling spot, bulb hidden) | hidden
def make_light(name, kind, at, energy, color):
    spot = kind in ("up", "down")
    l = bpy.data.lights.new(name, "SPOT" if spot else "POINT")
    if kind == "up":
        l.spot_size, l.spot_blend = math.radians(70), 0.6
    elif kind == "down":
        l.spot_size, l.spot_blend = math.radians(120), 0.5
    l.energy = energy
    l.color = color
    l.shadow_soft_size = 0.08
    o = bpy.data.objects.new(name, l)
    o.location = at
    if kind == "up":
        o.rotation_euler = (math.pi, 0, 0)
    sc.collection.objects.link(o)
    return o


def bulb(at, kind, material):
    if kind in ("down", "hidden"):
        return None
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.07 if kind == "up" else 0.09,
                                         location=(at[0], at[1], at[2] + 0.02), segments=12, ring_count=8)
    b = bpy.context.active_object
    b.data.materials.append(material)
    b.visible_shadow = False
    return b


BULB = bpy.data.materials.new("bulb")
BULB.use_nodes = True
_b = next(n for n in BULB.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
_b.inputs["Base Color"].default_value = (1.0, 0.8, 0.5, 1)
_b.inputs["Emission Color"].default_value = (1.0, 0.62, 0.3, 1)
_b.inputs["Emission Strength"].default_value = 30.0
if lamps_on:
    for i, L in enumerate(S["lights"]):
        # indoor rooms are small and closed: the same watts look much brighter than outdoors
        k = (1.5 if night else 1.0) if S.get("kind") == "indoor" else (6.0 if night else 2.0)
        make_light(f"lamp{i}", L["kind"], L["at"], L["power"] * k, L["color"])
        bulb(L["at"], L["kind"], BULB)

# render settings
sc.render.engine = "CYCLES"
sc.cycles.samples = samples
sc.cycles.use_denoising = True
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for dev_type in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = dev_type
            prefs.get_devices()
            if any(d.type == dev_type for d in prefs.devices):
                for d in prefs.devices:
                    d.use = True
                sc.cycles.device = "GPU"
                print("cycles device:", dev_type)
                break
        except Exception:
            continue
except Exception as e:  # noqa: BLE001
    print("GPU setup failed, using CPU:", e)
sc.render.resolution_x = cam["width"]
sc.render.resolution_y = cam["height"]
sc.render.resolution_percentage = 100
sc.render.film_transparent = True
sc.view_settings.view_transform = "AgX"
if night:
    sc.view_settings.exposure = 0.7
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGBA"
sc.render.filepath = out
if variant != "passes":
    bpy.ops.render.render(write_still=True)
    print("rendered", out)
    raise SystemExit

# ---- light passes (white light; colour and real surface colours come later in light_passes.py)
import numpy as np  # noqa: E402

os.makedirs(out, exist_ok=True)
so.hide_render = True
bg.inputs[1].default_value = 0.0
sc.render.film_transparent = False
sc.view_settings.view_transform = "Standard"
sc.view_settings.exposure = 0.0
sc.render.image_settings.file_format = "OPEN_EXR"
sc.render.image_settings.color_mode = "RGB"
sc.render.image_settings.color_depth = "32"


def flat(name, color, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = 1.0
    b.inputs["Specular IOR Level"].default_value = 0.0
    if emit:
        b.inputs["Emission Color"].default_value = (1, 1, 1, 1)
        b.inputs["Emission Strength"].default_value = emit
    return m


# objects with `passes: false` are left out: a lampshade or fixture the generated image draws in
# another spot would block the view and cast a shadow, so a dark patch shows next to the drawn lamp
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    if MATS.get(mat_key(ob), {}).get("passes") is False:
        bpy.data.objects.remove(ob, do_unlink=True)

WHITE, BLACK = flat("p_white", (0.8, 0.8, 0.8)), flat("p_black", (0, 0, 0))
WIN_EMIT, MASK_EMIT = flat("p_win", (0, 0, 0), 6.0), flat("p_mask", (0, 0, 0), 1.0)
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
orig = {o.name: [s.material.name.split(".")[0] if s.material else "" for s in o.material_slots] for o in meshes}


def paint(pick):
    for o in meshes:
        for s, n in zip(o.material_slots, orig[o.name]):
            s.material = pick(n)


def grab(path):
    img = bpy.data.images.load(path)
    w_, h_ = img.size
    px = np.empty(w_ * h_ * 4, np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h_, w_, 4)[::-1, :, :3].mean(-1).astype(np.float16)


def shot(key, kind, n):
    sc.cycles.samples = n
    p = os.path.join(out, f"{key}_{kind}.exr")
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    np.save(os.path.join(out, f"{key}_{kind}.npy"), grab(p))
    os.remove(p)


for key in S["switches"]:
    hit = lambda n: MATS.get(n, {}).get("lit_by") == key
    made = []
    for L in S["lights"]:
        if L["switch"] != key:
            continue
        made.append(make_light(f"L_{key}", L["kind"], L["at"], L["power"] * 6.0, (1, 1, 1)))
        b = bulb(L["at"], L["kind"], MASK_EMIT)
        if b:
            made.append(b)
    paint(lambda n: WIN_EMIT if hit(n) else WHITE)
    shot(key, "irr", samples)
    for o in made:
        if o.type == "LIGHT":
            o.hide_render = True
    paint(lambda n: MASK_EMIT if hit(n) else BLACK)
    shot(key, "mask", 8)
    for o in made:
        bpy.data.objects.remove(o, do_unlink=True)
    print("pass", key)
