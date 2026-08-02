import unreal


mesh_path = "/Game/SyntheticWorkbench/YCB/003_CrackerBox_FBX/SM_003_CrackerBox"
mesh = unreal.load_asset(mesh_path)
if not isinstance(mesh, unreal.StaticMesh):
    raise RuntimeError(f"Static mesh not found: {mesh_path}")

subsystem = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
settings = subsystem.get_nanite_settings(mesh)
if settings.enabled:
    settings.enabled = False
    subsystem.set_nanite_settings(mesh, settings, True)
    if not unreal.EditorAssetLibrary.save_loaded_asset(mesh, False):
        raise RuntimeError(f"Failed to save modified mesh: {mesh_path}")
    print(f"YCB_NANITE_MODIFIED={mesh_path}:enabled=False")
else:
    print(f"YCB_NANITE_ALREADY_DISABLED={mesh_path}")

verified = subsystem.get_nanite_settings(mesh)
if verified.enabled:
    raise RuntimeError(f"Nanite remained enabled after save: {mesh_path}")
print(f"YCB_NANITE_VERIFIED={mesh_path}:enabled={verified.enabled}")
