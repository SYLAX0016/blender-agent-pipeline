"""Minimal headless Blender scene builder compatible with Blender 4.x and 5.x."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy  # type: ignore[import-not-found]


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        script_args = argv[argv.index("--") + 1 :]
    else:
        script_args = []

    parser = argparse.ArgumentParser(description="Build and render a minimal test scene.")
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory where minimal_render.png will be written.",
    )
    return parser.parse_args(script_args)


def _select_render_engine(scene: bpy.types.Scene) -> str:
    try:
        bpy.ops.preferences.addon_enable(module="cycles")
    except (AttributeError, RuntimeError, ValueError) as exc:
        print(f"Note: could not enable cycles addon: {exc}")

    try:
        scene.render.engine = "CYCLES"
        return "CYCLES"
    except (TypeError, ValueError):
        pass

    enum_items = scene.render.bl_rna.properties["engine"].enum_items
    available = [item.identifier for item in enum_items]

    for candidate in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        if candidate in available:
            scene.render.engine = candidate
            return candidate

    scene.render.engine = available[0]
    return available[0]


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _build_scene() -> None:
    scene = bpy.context.scene
    engine = _select_render_engine(scene)

    # Ground plane
    bpy.ops.mesh.primitive_plane_add(size=8.0, location=(0.0, 0.0, 0.0))
    plane = bpy.context.active_object
    plane.name = "GroundPlane"

    # Subject cube
    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 0.0, 1.0))
    cube = bpy.context.active_object
    cube.name = "HeroCube"

    # Key light
    bpy.ops.object.light_add(type="SUN", location=(4.0, -4.0, 6.0))
    sun = bpy.context.active_object
    sun.name = "KeySun"
    sun.data.energy = 3.0

    # Camera aimed at the cube
    bpy.ops.object.camera_add(location=(4.5, -4.5, 3.5))
    camera = bpy.context.active_object
    camera.name = "MainCamera"
    direction = cube.location - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera

    # Fast deterministic render settings
    scene.render.resolution_x = 256
    scene.render.resolution_y = 256
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    if engine == "CYCLES":
        scene.cycles.device = "CPU"
        scene.cycles.samples = 4
        scene.cycles.use_denoising = False
    elif hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 8


def main() -> None:
    args = _parse_args(sys.argv)
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    render_path = output_dir / "minimal_render.png"

    _clear_scene()
    _build_scene()

    bpy.context.scene.render.filepath = str(render_path)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
