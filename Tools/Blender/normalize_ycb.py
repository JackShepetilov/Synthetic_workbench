"""Normalize one YCB OBJ into an Unreal-friendly FBX.

Run with Blender, not system Python:
    blender --background --factory-startup --python normalize_ycb.py -- \
        --source-obj .../textured.obj --output-fbx .../003_cracker_box.fbx \
        --object-name SM_003_CrackerBox

YCB Google meshes use metres and Z-up. The normalized mesh keeps metre-scale
geometry in Blender, uses a bottom-centre pivot, and exports an FBX whose unit
metadata lets Unreal convert metres to centimetres on import.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-obj", required=True, type=Path)
    parser.add_argument("--output-fbx", required=True, type=Path)
    parser.add_argument("--object-name", required=True)
    parser.add_argument("--source-forward", default="NEGATIVE_Y")
    parser.add_argument("--source-up", default="Z")
    return parser.parse_args(argv)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bounds_for_object(obj: bpy.types.Object) -> tuple[Vector, Vector]:
    coordinates = [vertex.co.copy() for vertex in obj.data.vertices]
    if not coordinates:
        raise RuntimeError("Imported mesh contains no vertices")
    minimum = Vector(tuple(min(value[axis] for value in coordinates) for axis in range(3)))
    maximum = Vector(tuple(max(value[axis] for value in coordinates) for axis in range(3)))
    return minimum, maximum


def vector_list(value: Vector) -> list[float]:
    return [round(float(component), 9) for component in value]


def main() -> None:
    args = parse_args()
    source_obj = args.source_obj.resolve()
    output_fbx = args.output_fbx.resolve()
    if not source_obj.is_file():
        raise FileNotFoundError(source_obj)

    source_dir = source_obj.parent
    source_mtl = source_dir / "textured.mtl"
    source_texture = source_dir / "texture_map.png"
    output_fbx.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1.0

    result = bpy.ops.wm.obj_import(
        filepath=str(source_obj),
        forward_axis=args.source_forward,
        up_axis=args.source_up,
        global_scale=1.0,
        use_split_objects=False,
        use_split_groups=False,
        validate_meshes=True,
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"OBJ import failed: {result}")

    mesh_objects = sorted(
        (obj for obj in bpy.context.selected_objects if obj.type == "MESH"),
        key=lambda obj: obj.name,
    )
    if not mesh_objects:
        raise RuntimeError("OBJ import created no mesh objects")

    bpy.ops.object.select_all(action="DESELECT")
    for obj in mesh_objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = mesh_objects[0]
    if len(mesh_objects) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    imported_min, imported_max = bounds_for_object(obj)
    pivot_shift = Vector(
        (
            -0.5 * (imported_min.x + imported_max.x),
            -0.5 * (imported_min.y + imported_max.y),
            -imported_min.z,
        )
    )
    for vertex in obj.data.vertices:
        vertex.co += pivot_shift
    obj.data.validate(clean_customdata=False)
    obj.data.update()
    obj.location = Vector((0.0, 0.0, 0.0))
    obj.name = args.object_name
    obj.data.name = args.object_name

    normalized_min, normalized_max = bounds_for_object(obj)
    normalized_size = normalized_max - normalized_min

    copied_texture = output_fbx.parent / source_texture.name
    if source_texture.is_file():
        shutil.copy2(source_texture, copied_texture)
        for image in bpy.data.images:
            if image.source == "FILE" and Path(bpy.path.abspath(image.filepath)).name == source_texture.name:
                image.filepath = str(copied_texture)

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    export_result = bpy.ops.export_scene.fbx(
        filepath=str(output_fbx),
        use_selection=True,
        object_types={"MESH"},
        global_scale=1.0,
        apply_unit_scale=True,
        apply_scale_options="FBX_SCALE_UNITS",
        axis_forward="-Y",
        axis_up="Z",
        use_space_transform=True,
        bake_space_transform=False,
        mesh_smooth_type="FACE",
        use_mesh_modifiers=True,
        use_tspace=True,
        path_mode="RELATIVE",
        embed_textures=False,
        bake_anim=False,
        add_leaf_bones=False,
    )
    if "FINISHED" not in export_result or not output_fbx.is_file():
        raise RuntimeError(f"FBX export failed: {export_result}")

    report = {
        "schema_version": 1,
        "object_name": args.object_name,
        "blender_version": bpy.app.version_string,
        "source": {
            "obj": str(source_obj),
            "obj_sha256": sha256(source_obj),
            "mtl_sha256": sha256(source_mtl) if source_mtl.is_file() else None,
            "texture_sha256": sha256(source_texture) if source_texture.is_file() else None,
            "forward_axis": args.source_forward,
            "up_axis": args.source_up,
            "units": "metres",
        },
        "normalization": {
            "imported_bounds_min_m": vector_list(imported_min),
            "imported_bounds_max_m": vector_list(imported_max),
            "pivot_shift_m": vector_list(pivot_shift),
            "pivot_policy": "bottom_center",
            "normalized_bounds_min_m": vector_list(normalized_min),
            "normalized_bounds_max_m": vector_list(normalized_max),
            "normalized_size_m": vector_list(normalized_size),
            "vertex_count": len(obj.data.vertices),
            "polygon_count": len(obj.data.polygons),
            "uv_layer_count": len(obj.data.uv_layers),
            "material_slot_count": len(obj.material_slots),
        },
        "fbx": {
            "path": str(output_fbx),
            "sha256": sha256(output_fbx),
            "axis_forward": "-Y",
            "axis_up": "Z",
            "apply_unit_scale": True,
            "apply_scale_options": "FBX_SCALE_UNITS",
        },
    }
    report_path = output_fbx.with_suffix(".normalization.json")
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("NORMALIZED_FBX:", output_fbx)
    print("REPORT:", report_path)
    print("SIZE_M:", vector_list(normalized_size))
    print("PIVOT_POLICY: bottom_center")
    print("UV_LAYERS:", len(obj.data.uv_layers))
    print("MATERIAL_SLOTS:", len(obj.material_slots))


if __name__ == "__main__":
    main()

