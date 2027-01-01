# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Draws the app's icon and writes every file made from it. Only needed to change the icon: the files are committed.

It shows a viewgram standing in the ring of detectors of an invented scanner, with one line of response through its
brightest spot. Blender renders it. There are three drawings: the full one, one with fewer and larger parts for 32 to
64 pixels, and one with only the ring and the viewgram for the sizes below. From a new environment (about two minutes):

    uv run --no-project --python 3.13 --with bpy==5.3.1 --with pillow --with numpy packaging/icon/draw_icon.py
"""

from __future__ import annotations

import io
import math
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
IN_PACKAGE = HERE.parents[1] / "src" / "pet_projection_data_visualization" / "icons"
# purple to yellow, like the viewer's plasma colour map
COLOUR_MAP = ("#1a0b4b", "#4b0fa3", "#9120a8", "#d0427f", "#f58350", "#fcc53a", "#f7f98a")
TILE = 1024  # pixels of a drawing


@dataclass(frozen=True)
class Drawing:
    """Lengths are in radii of the ring. Its axis is z, and the lines of response of the viewgram run along x."""

    detectors: int
    rows: int
    half_length: float  # of the ring
    thickness: float  # of a detector
    half_viewgram: tuple[float, float]  # tangential, axial
    bins: tuple[int, int]
    contrast: float
    yaw: float  # degrees between the scanner's axis and the eye
    zoom: float
    line_radius: float  # 0: no line of response
    bright_ring: bool = False


FULL = Drawing(22, 2, 0.5, 0.2, (0.80, 0.58), (12, 8), 1.0, 40, 1940, 0.024)
SMALL = Drawing(14, 1, 0.5, 0.24, (0.82, 0.62), (6, 4), 1.2, 42, 2130, 0.05)
TINY = Drawing(9, 1, 0.28, 0.3, (0.74, 0.80), (4, 3), 1.15, 36, 2050, 0.0, bright_ring=True)


def drawing_for(size: int) -> Drawing:
    return FULL if size > 64 else SMALL if size >= 32 else TINY


# ---- the scene ------------------------------------------------------------------------------------------------------


def rgb(colour: str) -> np.ndarray:
    return np.array([int(colour[i : i + 2], 16) for i in (1, 3, 5)], float)


def linear(colour: np.ndarray) -> tuple[float, ...]:
    """Blender takes colours without the sRGB curve."""
    c = np.clip(colour / 255, 0, 1)
    return tuple(np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).tolist())


def map_colour(value: float) -> np.ndarray:
    stops = np.array([rgb(c) for c in COLOUR_MAP])
    at = np.linspace(0, 1, len(stops))
    return np.array([np.interp(value, at, stops[:, i]) for i in range(3)])


def counts(y: float, z: float) -> float:
    """The viewgram of an invented phantom: a warm body and three hot spots. ``y`` and ``z`` go from -1 to 1."""
    value = 0.42 * math.sqrt(max(0.0, 1 - (y / 0.72) ** 2)) / (1 + math.exp((abs(z) - 0.8) * 14))
    for y0, z0, height, width in ((0.34, 0.12, 1.0, 0.13), (-0.12, -0.35, 0.75, 0.12), (-0.46, 0.42, 0.6, 0.10)):
        value += height * math.exp(-(((y - y0) / width) ** 2) / 2 - ((z - z0) / (width * 1.5)) ** 2 / 2)
    return value


def material(
    colour: str | np.ndarray,
    roughness: float,
    glow: float = 0.0,
    coat: float = 1.0,
    metal: float = 0.0,
    alpha: float = 1.0,
) -> bpy.types.Material:
    made = bpy.data.materials.new("m")
    made.use_nodes = True
    inputs = made.node_tree.nodes["Principled BSDF"].inputs
    rgba = (*linear(rgb(colour) if isinstance(colour, str) else colour), 1)
    values = {"Base Color": rgba, "Emission Color": rgba, "Emission Strength": glow, "Roughness": roughness}
    values |= {"Metallic": metal, "Coat Weight": coat, "Coat Roughness": 0.08, "Alpha": alpha}
    for name, value in values.items():
        inputs[name].default_value = value
    return made


def box(size: tuple[float, float, float], place: Matrix, look: bpy.types.Material, bevel: float) -> None:
    bpy.ops.mesh.primitive_cube_add(size=1)
    made = bpy.context.object
    made.data.transform(Matrix.Diagonal((*size, 1)))
    made.matrix_world = place
    made.data.materials.append(look)
    rounded = made.modifiers.new("bevel", "BEVEL")
    rounded.width, rounded.segments = bevel, 4
    for face in made.data.polygons:
        face.use_smooth = True
    made.modifiers.new("normals", "WEIGHTED_NORMAL")


def axes(x: Vector, y: Vector, z: Vector, origin: Vector) -> Matrix:
    made = Matrix((x, y, z)).transposed().to_4x4()
    made.translation = origin
    return made


def add_ring(d: Drawing) -> None:
    body = material("#bfe9f2", 0.4, 0.25, 0) if d.bright_ring else material("#7d93a6", 0.32, 0, 0.6, 0.35)
    lit = material("#35b9cc", 0.22, 0.55)
    unlit = lit if d.bright_ring else material("#2f6f7c", 0.2, 0.12)
    clear = material("#8fe6f2", 0.08, 0.12, alpha=0.2)
    up = Vector((0, 0, 1))
    crystal = 0.05
    width = 2 * math.tan(math.pi / d.detectors) * 0.9
    pitch = 2 * d.half_length / d.rows
    for i in range(d.detectors):
        angle = 2 * math.pi * (i + 0.5) / d.detectors
        out = Vector((math.cos(angle), math.sin(angle), 0))
        along = Vector((-out.y, out.x, 0))
        for j in range(d.rows):
            row = up * (-d.half_length + (j + 0.5) * pitch)
            size = (d.thickness, width, pitch * 0.94)
            if math.cos(angle) > 0.72 and not d.bright_ring:  # between the eye and the viewgram
                box(size, axes(out, along, up, out * (1 + d.thickness / 2) + row), clear, 0.03)
                continue
            box(size, axes(out, along, up, out * (1 + d.thickness / 2 + crystal) + row), body, 0.03)
            look = lit if abs(math.sin(angle)) < 0.72 else unlit  # where the viewgram's lines of response end
            size = (crystal, width * 0.92, pitch * 0.94**2)
            box(size, axes(out, along, up, out * (1 + crystal / 2) + row), look, 0.02)


def add_viewgram(d: Drawing) -> None:
    (half_y, half_z), (ny, nz) = d.half_viewgram, d.bins
    frame = material("#eefcff", 0.25, 0.55 if d is FULL else 0.9)
    box((0.05, 2 * half_y + 0.09, 2 * half_z + 0.09), Matrix.Translation((-0.03, 0, 0)), frame, 0.02)
    for i in range(ny):
        for j in range(nz):
            y, z = (i + 0.5) / ny * 2 - 1, (j + 0.5) / nz * 2 - 1
            value = min(1.0, counts(y * 0.95, z) * d.contrast)
            height = 0.05 + 0.10 * value
            size = (height, 2 * half_y / ny * 0.965, 2 * half_z / nz * 0.965)
            place = Matrix.Translation((height / 2, y * half_y, z * half_z))
            box(size, place, material(map_colour(value), 0.3, 0.55 + 0.5 * value, 0.5), 0.012)


def add_line_of_response(d: Drawing) -> None:
    y, z = 0.32, 0.07  # through the brightest spot
    half = math.sqrt(1 - y * y) - 0.03
    look = material("#ffa62e", 0.25, 1.25)
    bpy.ops.mesh.primitive_cylinder_add(radius=d.line_radius, depth=2 * half, vertices=48)
    bpy.context.object.matrix_world = axes(Vector((0, 0, -1)), Vector((0, 1, 0)), Vector((1, 0, 0)), Vector((0, y, z)))
    bpy.context.object.data.materials.append(look)
    for end in (-half, half):
        bpy.ops.mesh.primitive_uv_sphere_add(
            radius=d.line_radius * 2.3, segments=64, ring_count=32, location=(end, y, z)
        )
        bpy.ops.object.shade_smooth()
        bpy.context.object.data.materials.append(look)


def add_camera_and_lights(scene: bpy.types.Scene, d: Drawing) -> None:
    turn = Matrix.Rotation(math.radians(d.yaw), 3, "Y") @ Matrix.Rotation(math.radians(-16), 3, "X")
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.matrix_world = Matrix.Translation(turn @ Vector((0, 0, 6))) @ turn.to_4x4()
    camera.data.lens = d.zoom / TILE * 36
    camera.data.shift_x, camera.data.shift_y = -0.005, -0.002
    for place, energy, size, colour in (
        ((-3, 5, 3.5), 420, 2.5, "#ffffff"),
        ((5, 1.5, 1.5), 160, 2, "#8fdcff"),
        ((0, -4, 3), 60, 3, "#b58cff"),
        ((1, 4, -4), 260, 2, "#7fe9ff"),
    ):
        light = bpy.data.lights.new("light", "AREA")
        light.energy, light.size, light.color = energy, size, linear(rgb(colour))
        lamp = bpy.data.objects.new("light", light)
        scene.collection.objects.link(lamp)
        lamp.location = turn @ Vector(place)
        lamp.rotation_euler = (-lamp.location).to_track_quat("-Z", "Y").to_euler()
    scene.world = bpy.data.worlds.new("world")
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes["Background"].inputs
    background[0].default_value, background[1].default_value = (0.02, 0.09, 0.11, 1), 1.6


def render(d: Drawing) -> Image.Image:
    """The scanner on a transparent background."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    add_ring(d)
    add_viewgram(d)
    if d.line_radius:
        add_line_of_response(d)
    add_camera_and_lights(scene, d)
    scene.render.engine = "CYCLES"
    scene.cycles.samples, scene.cycles.use_denoising, scene.cycles.max_bounces = 72, True, 10
    scene.render.resolution_x = scene.render.resolution_y = TILE if d is FULL else 400
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"  # the others make the colours paler
    scene.render.image_settings.color_mode = "RGBA"
    with tempfile.TemporaryDirectory() as folder:
        scene.render.filepath = str(Path(folder) / "scanner.png")
        bpy.ops.render.render(write_still=True)
        return Image.open(scene.render.filepath).convert("RGBA").resize((TILE, TILE), Image.Resampling.LANCZOS)


# ---- the tile and the files -----------------------------------------------------------------------------------------


def blurred(picture: Image.Image, radius: float) -> np.ndarray:
    return np.asarray(picture.filter(ImageFilter.GaussianBlur(radius)), float)


def on_tile(scanner: Image.Image, margin: int, corner: int, glow: float) -> Image.Image:
    """``scanner`` on a teal tile with round corners, with a shadow below it and a glow around its bright parts."""
    size = round((TILE - 2 * margin) * 1.05)
    placed = Image.new("RGBA", (TILE, TILE))
    placed.paste(scanner.resize((size, size), Image.Resampling.LANCZOS), ((TILE - size) // 2,) * 2)
    y, x = np.mgrid[0:TILE, 0:TILE] / TILE
    from_light = np.clip(np.hypot(x - 0.42, y - 0.36) / 0.85, 0, 1)[..., None] ** 0.9
    tile = rgb("#348696") * (1 - from_light) + rgb("#0a222c") * from_light
    tile *= 1 - 0.45 * np.roll(blurred(placed.getchannel("A"), 26), 22, 0)[..., None] / 255
    pixels = np.asarray(placed, float)
    colour, alpha = pixels[..., :3], pixels[..., 3:] / 255
    tile = tile * (1 - alpha) + colour * alpha
    brightest = colour.max(-1, keepdims=True)
    vivid = (brightest - colour.min(-1, keepdims=True)) * brightest / 255**2 * alpha
    source = Image.fromarray(np.clip(colour * np.clip(vivid - 0.35, 0, 1) * 1.6, 0, 255).astype(np.uint8))
    tile = 255 - (255 - tile) * (255 - np.clip(blurred(source, 30) * glow, 0, 255)) / 255
    mask = Image.new("L", (4 * TILE, 4 * TILE))
    box_ = (4 * margin, 4 * margin, 4 * (TILE - margin) - 1, 4 * (TILE - margin) - 1)
    ImageDraw.Draw(mask).rounded_rectangle(box_, 4 * corner, fill=255)
    mask = mask.resize((TILE, TILE), Image.Resampling.LANCZOS)
    rim = np.clip(np.asarray(mask, float) - blurred(mask, 3), 0, 255) / 255 * (1 - y * 0.8)
    tile += (255 - tile) * np.clip(rim, 0, 1)[..., None] * 0.75
    made = Image.fromarray(np.clip(tile, 0, 255).astype(np.uint8)).convert("RGBA")
    made.putalpha(mask)
    return made


def png(picture: Image.Image) -> bytes:
    out = io.BytesIO()
    picture.save(out, "PNG", optimize=True)
    return out.getvalue()


def bitmap(picture: Image.Image) -> bytes:
    """A picture of an .ico file in the older format, which everything on Windows reads."""
    width, height = picture.size
    pixels = np.asarray(picture)[::-1]
    mask = np.packbits(pixels[..., 3] == 0, axis=1)
    rows = np.zeros((height, (width + 31) // 32 * 4), np.uint8)
    rows[:, : mask.shape[1]] = mask
    header = struct.pack("<IiiHHIIiiII", 40, width, 2 * height, 1, 32, 0, 0, 0, 0, 0, 0)
    return header + pixels[..., [2, 1, 0, 3]].tobytes() + rows.tobytes()


def ico(pictures: list[Image.Image]) -> bytes:
    contents = [bitmap(p) if p.width <= 64 else png(p) for p in pictures]
    header, at = struct.pack("<HHH", 0, 1, len(pictures)), 6 + 16 * len(pictures)
    for picture, content in zip(pictures, contents, strict=True):
        side = picture.width % 256  # 0 stands for 256
        header += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(content), at)
        at += len(content)
    return header + b"".join(contents)


def icns(pictures: dict[int, Image.Image]) -> bytes:
    kinds = {"icp4": 16, "icp5": 32, "ic07": 128, "ic08": 256}
    kinds |= {"ic11": 32, "ic12": 64, "ic13": 256, "ic14": 512}  # for screens with twice the pixels
    parts = [(kind.encode(), png(pictures[size])) for kind, size in kinds.items()]
    body = b"".join(kind + struct.pack(">I", 8 + len(data)) + data for kind, data in parts)
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def main() -> None:
    scanners = {d: render(d) for d in (FULL, SMALL, TINY)}

    def icon(size: int, margin: int, corner: int) -> Image.Image:
        d = drawing_for(size)
        tile = on_tile(scanners[d], margin, corner, 0.55 if d is FULL else 0.3)
        return tile.resize((size, size), Image.Resampling.LANCZOS)

    # Windows and Linux: nearly the whole square. macOS: the margins of Apple's template, less when small
    plain = {size: icon(size, 32 if size > 64 else 16, 210) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)}
    mac = {size: icon(size, 100, 185) if size > 64 else icon(size, 48, 200) for size in (16, 32, 64, 128, 256, 512)}
    IN_PACKAGE.mkdir(exist_ok=True)
    for size in (16, 24, 32, 48, 64, 128, 256):
        (IN_PACKAGE / f"{size}.png").write_bytes(png(plain[size]))
    (HERE / "app.ico").write_bytes(ico(list(plain.values())))
    (HERE / "app.icns").write_bytes(icns(mac))


if __name__ == "__main__":
    main()
