"""Idempotent, deferred FBX import for the five-object YCB portfolio subset.

Run this module inside the Unreal Editor Python environment. Import work is
deferred to the next Slate tick so AssetTools does not pump the task graph from
inside an MCP tool invocation.
"""

from __future__ import annotations

import unreal


OBJECTS = {
    "004_sugar_box": (
        "Data/Normalized/YCB/004_sugar_box/004_sugar_box_normalized.fbx",
        "/Game/SyntheticWorkbench/YCB/004_SugarBox_FBX",
        "SM_004_SugarBox",
    ),
    "005_tomato_soup_can": (
        "Data/Normalized/YCB/005_tomato_soup_can/005_tomato_soup_can_normalized.fbx",
        "/Game/SyntheticWorkbench/YCB/005_TomatoSoupCan_FBX",
        "SM_005_TomatoSoupCan",
    ),
    "006_mustard_bottle": (
        "Data/Normalized/YCB/006_mustard_bottle/006_mustard_bottle_normalized.fbx",
        "/Game/SyntheticWorkbench/YCB/006_MustardBottle_FBX",
        "SM_006_MustardBottle",
    ),
    "035_power_drill": (
        "Data/Normalized/YCB/035_power_drill/035_power_drill_normalized.fbx",
        "/Game/SyntheticWorkbench/YCB/035_PowerDrill_FBX",
        "SM_035_PowerDrill",
    ),
}

_pending_handle = None


def _make_task(source: str, destination: str, mesh_name: str) -> unreal.AssetImportTask:
    ui = unreal.FbxImportUI()
    ui.set_editor_properties(
        {
            "automated_import_should_detect_type": False,
            "import_mesh": True,
            "import_as_skeletal": False,
            "import_animations": False,
            "import_materials": True,
            "import_textures": True,
            "mesh_type_to_import": unreal.FBXImportType.FBXIT_STATIC_MESH,
            "original_import_type": unreal.FBXImportType.FBXIT_STATIC_MESH,
            "override_full_name": True,
        }
    )
    static_data = ui.get_editor_property("static_mesh_import_data")
    static_data.set_editor_properties(
        {
            "convert_scene": True,
            "convert_scene_unit": True,
            "transform_vertex_to_absolute": True,
            "bake_pivot_in_vertex": False,
            "combine_meshes": True,
            "generate_lightmap_u_vs": True,
            "auto_generate_collision": False,
            "build_nanite": False,
            "normal_import_method": unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS,
        }
    )
    task = unreal.AssetImportTask()
    task.set_editor_properties(
        {
            "filename": source,
            "destination_path": destination,
            "destination_name": mesh_name,
            "automated": True,
            "async_": False,
            "replace_existing": False,
            "replace_existing_settings": False,
            "save": True,
            "factory": unreal.FbxFactory(),
            "options": ui,
        }
    )
    return task


def schedule_import(object_ids: tuple[str, ...] | list[str]) -> None:
    """Schedule missing objects for import; existing meshes are never overwritten."""
    global _pending_handle
    if _pending_handle is not None:
        raise RuntimeError("A YCB import is already pending")
    requested = tuple(object_ids)
    unknown = sorted(set(requested) - OBJECTS.keys())
    if unknown:
        raise ValueError(f"Unknown YCB object ids: {unknown}")

    def import_on_next_tick(_delta_seconds: float) -> None:
        global _pending_handle
        unreal.unregister_slate_post_tick_callback(_pending_handle)
        _pending_handle = None
        for object_id in requested:
            relative_source, destination, mesh_name = OBJECTS[object_id]
            expected = f"{destination}/{mesh_name}"
            if unreal.EditorAssetLibrary.does_asset_exist(expected):
                unreal.log(f"SW_IMPORT_SKIPPED object={object_id} existing={expected}")
                continue
            source = unreal.Paths.convert_relative_path_to_full(
                unreal.Paths.project_dir() + relative_source
            )
            try:
                task = _make_task(source, destination, mesh_name)
                unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
                paths = list(task.get_editor_property("imported_object_paths"))
                unreal.log(f"SW_IMPORT_DONE object={object_id} paths={paths!r}")
            except Exception as exc:
                unreal.log_error(f"SW_IMPORT_FAILED object={object_id} error={exc!r}")
                break

    _pending_handle = unreal.register_slate_post_tick_callback(import_on_next_tick)
    unreal.log(f"SW_IMPORT_SCHEDULED objects={requested!r}")
