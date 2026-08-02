import unreal


level_subsystem = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
level_subsystem.load_level("/Game/SyntheticWorkbench/Levels/L_M1_Capture")
actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
for actor in actor_subsystem.get_all_level_actors():
    if not actor.get_actor_label().startswith("SW_M3_") and actor.get_actor_label() != "SW_M1_CrackerBox":
        continue
    components = actor.get_components_by_class(unreal.StaticMeshComponent)
    for component in components:
        mesh = component.get_editor_property("static_mesh")
        settings = mesh.get_editor_property("nanite_settings")
        print(
            "YCB_NANITE="
            f"{actor.get_actor_label()}:{mesh.get_path_name()}:enabled={settings.enabled}"
        )
