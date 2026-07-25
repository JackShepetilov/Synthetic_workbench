import unreal

import json
from pathlib import Path


PROJECT_ROOT = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
CONFIG_PATH = PROJECT_ROOT / "Config" / "SyntheticWorkbench" / "dataset_splits_m5.json"
LEVEL_PATH = "/Game/SyntheticWorkbench/Levels/L_M1_Capture"


def _load_config():
    document = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if int(document.get("schema_version", -1)) != 1:
        raise RuntimeError("M5 split config schema_version must be 1")
    if tuple(document.get("splits", {})) != ("train", "validation", "test"):
        raise RuntimeError("M5 split order must be train, validation, test")
    return document


def _complete_manifest_matches(
    output_directory, base_seed, frame_count, placement_policy
):
    manifest_path = output_directory / "run_manifest.json"
    if not manifest_path.is_file():
        return False
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return (
        manifest.get("status") == "complete"
        and int(manifest.get("base_seed", -1)) == base_seed
        and int(manifest.get("frame_count", -1)) == frame_count
        and manifest.get("placement_policy") == placement_policy
    )


def generate():
    config = _load_config()
    placement_policy = str(config["placement_policy"])
    unreal.EditorLoadingAndSavingUtils.load_map(LEVEL_PATH)
    world = unreal.EditorLevelLibrary.get_editor_world()
    rigs = unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SWCaptureRig)
    if len(rigs) != 1:
        raise RuntimeError(f"Expected exactly one SWCaptureRig, found {len(rigs)}")
    rig = rigs[0]

    for split_name, split in config["splits"].items():
        base_seed = int(split["base_seed"])
        frame_count = int(split["frame_count"])
        output_directory = PROJECT_ROOT / str(split["relative_output"])
        if output_directory.exists():
            if _complete_manifest_matches(
                output_directory, base_seed, frame_count, placement_policy
            ):
                print(f"M5_REUSE split={split_name} path={output_directory}")
                continue
            raise RuntimeError(
                f"Refusing to overwrite incomplete or mismatched split: {output_directory}"
            )
        print(
            f"M5_CAPTURE_START split={split_name} seed={base_seed} "
            f"frames={frame_count} path={output_directory}"
        )
        error = rig.capture_batch(base_seed, frame_count, str(output_directory))
        if error:
            raise RuntimeError(f"{split_name} capture failed: {error}")
        if not _complete_manifest_matches(
            output_directory, base_seed, frame_count, placement_policy
        ):
            raise RuntimeError(f"{split_name} manifest is missing or inconsistent")
        print(f"M5_CAPTURE_DONE split={split_name}")

    print("M5_GENERATION_COMPLETE")


generate()
