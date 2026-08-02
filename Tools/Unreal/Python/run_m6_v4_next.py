import unreal
import json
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

project_directory = os.path.abspath(unreal.Paths.project_dir())
config_paths = [
    "Config/SyntheticWorkbench/dataset_splits_m6_narrow_control.json",
    "Config/SyntheticWorkbench/dataset_splits_m6_domain.json",
]

next_run = None
for relative_config_path in config_paths:
    config_path = os.path.join(project_directory, relative_config_path)
    with open(config_path, "r", encoding="utf-8") as config_file:
        config = json.load(config_file)
    for split_name in ("train", "validation", "test"):
        split = config["splits"][split_name]
        output_directory = os.path.abspath(
            os.path.join(project_directory, split["relative_output"])
        )
        if os.path.commonpath([project_directory, output_directory]) != project_directory:
            raise RuntimeError(f"Output escaped project directory: {output_directory}")
        manifest_path = os.path.join(output_directory, "run_manifest.json")
        if os.path.exists(manifest_path):
            continue
        if os.path.exists(output_directory):
            raise RuntimeError(f"Refusing to overwrite incomplete run: {output_directory}")
        next_run = (
            config["renderer_variant"],
            split_name,
            int(split["base_seed"]),
            int(split["frame_count"]),
            output_directory,
        )
        break
    if next_run is not None:
        break

if next_run is None:
    print("M6_V4_NEXT_ALL_COMPLETE")
else:
    renderer_variant, split_name, base_seed, frame_count, output_directory = next_run
    result = rig.capture_batch(base_seed, frame_count, output_directory)
    if result:
        raise RuntimeError(f"Capture failed for {output_directory}: {result}")
    print(
        "M6_V4_NEXT_CAPTURED="
        f"{renderer_variant}:{split_name}:{frame_count}:{output_directory}"
    )
