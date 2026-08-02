import unreal
import os


level_subsystem = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
level_subsystem.load_level("/Game/SyntheticWorkbench/Levels/L_M1_Capture")
actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
rigs = [
    actor
    for actor in actor_subsystem.get_all_level_actors()
    if actor.get_class().get_name() == "SWCaptureRig"
]
if len(rigs) != 1:
    raise RuntimeError(f"Expected one SWCaptureRig, found {len(rigs)}")
rig = rigs[0]

project_directory = os.path.abspath(unreal.Paths.project_dir())
pair_index = 1
while True:
    pair_name = f"nanite_off_pair_{pair_index:03d}"
    relative_narrow = f"Saved/SyntheticWorkbench/M6/narrow_control_v4/smoke/{pair_name}"
    relative_domain = f"Saved/SyntheticWorkbench/M6/domain_randomized_v4/smoke/{pair_name}"
    narrow = os.path.abspath(os.path.join(project_directory, relative_narrow))
    domain = os.path.abspath(os.path.join(project_directory, relative_domain))
    if not os.path.exists(narrow) and not os.path.exists(domain):
        break
    pair_index += 1

for output_directory in (narrow, domain):
    if os.path.commonpath([project_directory, output_directory]) != project_directory:
        raise RuntimeError(f"Output escaped project directory: {output_directory}")
    result = rig.capture_batch(510001, 10, output_directory)
    if result:
        raise RuntimeError(f"Capture failed for {output_directory}: {result}")
    print(f"M6_NANITE_OFF_CAPTURED={output_directory}")
print(f"M6_NANITE_OFF_PAIR_COMPLETE={pair_name}")
