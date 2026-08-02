import unreal

level_path = "/Game/SyntheticWorkbench/Levels/L_M1_Capture"
world = unreal.EditorLevelLibrary.get_editor_world()
if not world or world.get_path_name().split(":", 1)[0] != level_path:
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(level_path)
actors = unreal.EditorLevelLibrary.get_all_level_actors()
rigs = [actor for actor in actors if actor.get_class().get_name() == "SWCaptureRig"]
if len(rigs) != 1:
    raise RuntimeError(f"Expected one SWCaptureRig, found {len(rigs)}")
rig = rigs[0]
print(f"RIG={rig.get_path_name()}")
print(f"CAPTURE_BATCH_DOC={rig.capture_batch.__doc__}")
print(f"GENERATE_BATCH_DOC={rig.generate_batch_only_from_editor.__doc__}")
