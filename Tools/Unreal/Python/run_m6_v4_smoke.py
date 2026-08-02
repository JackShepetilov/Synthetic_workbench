import unreal
import os

level_path = "/Game/SyntheticWorkbench/Levels/L_M1_Capture"
level_subsystem = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
level_subsystem.load_level(level_path)
actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
rigs = [
    actor
    for actor in actor_subsystem.get_all_level_actors()
    if actor.get_class().get_name() == "SWCaptureRig"
]
if len(rigs) != 1:
    raise RuntimeError(f"Expected one SWCaptureRig, found {len(rigs)}")
rig = rigs[0]

runs = [
    "Saved/SyntheticWorkbench/M6/narrow_control_v4/smoke/proof_001",
    "Saved/SyntheticWorkbench/M6/domain_randomized_v4/smoke/proof_001",
    "Saved/SyntheticWorkbench/M6/domain_randomized_v4/smoke/proof_002",
    "Saved/SyntheticWorkbench/M6/domain_randomized_v4/smoke/proof_003",
    "Saved/SyntheticWorkbench/M6/domain_randomized_v4/smoke/proof_004",
]
project_directory = os.path.normpath(unreal.Paths.project_dir())
for relative_output_directory in runs:
    output_directory = os.path.normpath(
        os.path.join(project_directory, relative_output_directory)
    )
    if os.path.commonpath([project_directory, output_directory]) != project_directory:
        raise RuntimeError(f"Output escaped project directory: {output_directory}")
    result = rig.capture_batch(510001, 10, output_directory)
    if result:
        raise RuntimeError(f"Capture failed for {output_directory}: {result}")
    print(f"M6_V4_SMOKE_CAPTURED={output_directory}")
print("M6_V4_SMOKE_SERIES_COMPLETE")
