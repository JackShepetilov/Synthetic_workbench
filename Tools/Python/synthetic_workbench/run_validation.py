from __future__ import annotations

import hashlib
import json
from pathlib import Path

from synthetic_workbench.frame_validation import validate_frame_file


RANGE_BINDINGS = (
    ("object", "x_cm", "object_x_min_cm", "object_x_max_cm"),
    ("object", "y_cm", "object_y_min_cm", "object_y_max_cm"),
    ("object", "yaw_degrees", "object_yaw_min_degrees", "object_yaw_max_degrees"),
    ("camera", "azimuth_degrees", "camera_azimuth_min_degrees", "camera_azimuth_max_degrees"),
    ("camera", "distance_cm", "camera_distance_min_cm", "camera_distance_max_cm"),
    ("camera", "height_cm", "camera_height_min_cm", "camera_height_max_cm"),
    (
        "camera",
        "target_height_cm",
        "camera_target_height_min_cm",
        "camera_target_height_max_cm",
    ),
    ("camera", "horizontal_fov_degrees", "camera_fov_min_degrees", "camera_fov_max_degrees"),
    ("light", "intensity", "light_intensity_min", "light_intensity_max"),
)


def derive_frame_seed(base_seed: int, frame_index: int) -> int:
    value = (base_seed & 0xFFFFFFFF) ^ ((0x9E3779B9 * (frame_index + 1)) & 0xFFFFFFFF)
    value ^= value >> 16
    value = (value * 0x7FEB352D) & 0xFFFFFFFF
    value ^= value >> 15
    value = (value * 0x846CA68B) & 0xFFFFFFFF
    value ^= value >> 16
    return value & 0x7FFFFFFF


def validate_sample_bounds(metadata: dict, config: dict) -> None:
    randomization = metadata.get("randomization", {})
    if randomization.get("enabled") is not True:
        raise ValueError(f"{metadata.get('frame_key')} has randomization disabled")
    for group_name, value_name, minimum_name, maximum_name in RANGE_BINDINGS:
        value = float(randomization[group_name][value_name])
        minimum = float(config[minimum_name])
        maximum = float(config[maximum_name])
        if not minimum <= value <= maximum:
            raise ValueError(
                f"{metadata['frame_key']} sampled {group_name}.{value_name}={value} "
                f"outside [{minimum}, {maximum}]"
            )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_run(run_directory: Path, write_outputs: bool = True) -> dict:
    run_directory = run_directory.resolve()
    manifest_path = run_directory / "run_manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"run manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("status") != "complete":
        raise ValueError("run manifest status must be 'complete'")

    frame_count = int(manifest["frame_count"])
    base_seed = int(manifest["base_seed"])
    config = manifest["randomization_config"]
    manifest_frames = manifest.get("frames", [])
    if frame_count < 1 or len(manifest_frames) != frame_count:
        raise ValueError(
            f"manifest frame count mismatch: declared={frame_count}, listed={len(manifest_frames)}"
        )

    metadata_files = sorted(
        path
        for path in run_directory.glob("frame_*.json")
        if not path.name.endswith("_annotations.json")
    )
    if len(metadata_files) != frame_count:
        raise ValueError(
            f"expected {frame_count} frame metadata files, found {len(metadata_files)}"
        )

    expected_keys = [f"frame_{index:06d}" for index in range(frame_count)]
    listed_keys = [str(frame["frame_key"]) for frame in manifest_frames]
    if listed_keys != expected_keys:
        raise ValueError(f"manifest frame keys are not the exact ordered sequence: {listed_keys}")
    if len(set(listed_keys)) != len(listed_keys):
        raise ValueError("manifest frame keys are not unique")

    validation_results = []
    generation_times_ms = []
    minimum_visible_pixels = int(config["minimum_visible_pixels"])
    for frame_index, (frame_key, metadata_path, manifest_frame) in enumerate(
        zip(expected_keys, metadata_files, manifest_frames, strict=True)
    ):
        if metadata_path.stem != frame_key:
            raise ValueError(
                f"metadata order/key mismatch: expected {frame_key}, found {metadata_path.stem}"
            )
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        expected_seed = derive_frame_seed(base_seed, frame_index)
        if metadata.get("frame_key") != frame_key or int(metadata.get("frame_index", -1)) != frame_index:
            raise ValueError(f"{frame_key} identity fields disagree with its filename")
        if int(metadata.get("base_seed")) != base_seed or int(metadata.get("seed")) != expected_seed:
            raise ValueError(f"{frame_key} seed fields do not match deterministic derivation")
        randomization = metadata.get("randomization", {})
        if (
            int(randomization.get("base_seed", -1)) != base_seed
            or int(randomization.get("frame_index", -1)) != frame_index
            or int(randomization.get("frame_seed", -1)) != expected_seed
        ):
            raise ValueError(f"{frame_key} randomization identity is inconsistent")
        validate_sample_bounds(metadata, config)

        if int(manifest_frame["frame_index"]) != frame_index:
            raise ValueError(f"{frame_key} manifest frame_index is inconsistent")
        if int(manifest_frame["frame_seed"]) != expected_seed:
            raise ValueError(f"{frame_key} manifest frame_seed is inconsistent")
        generation_time_ms = float(manifest_frame["generation_time_ms"])
        if generation_time_ms <= 0.0:
            raise ValueError(f"{frame_key} generation_time_ms must be positive")
        generation_times_ms.append(generation_time_ms)

        frame_result = validate_frame_file(metadata_path, write_outputs=write_outputs)
        for instance in frame_result["instances"]:
            if int(instance["visible_pixel_count"]) < minimum_visible_pixels:
                raise ValueError(
                    f"{frame_key} instance {instance['instance_id']} has only "
                    f"{instance['visible_pixel_count']} visible pixels; minimum is "
                    f"{minimum_visible_pixels}"
                )
        validation_results.append(frame_result)

    result = {
        "valid": True,
        "run_directory": str(run_directory),
        "base_seed": base_seed,
        "frame_count": frame_count,
        "frame_keys": expected_keys,
        "generation_time_ms": {
            "total": round(sum(generation_times_ms), 3),
            "mean": round(sum(generation_times_ms) / len(generation_times_ms), 3),
            "minimum": round(min(generation_times_ms), 3),
            "maximum": round(max(generation_times_ms), 3),
        },
        "frames": validation_results,
    }
    if write_outputs:
        (run_directory / "validation_report.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
    return result


def compare_deterministic_outputs(first_run: Path, second_run: Path) -> dict:
    first_manifest = json.loads((first_run / "run_manifest.json").read_text(encoding="utf-8"))
    second_manifest = json.loads((second_run / "run_manifest.json").read_text(encoding="utf-8"))
    deterministic_manifest_fields = (
        "base_seed",
        "frame_count",
        "width",
        "height",
        "randomization_config",
    )
    mismatches: list[str] = []
    for field in deterministic_manifest_fields:
        if first_manifest.get(field) != second_manifest.get(field):
            mismatches.append(f"manifest:{field}")

    frame_count = int(first_manifest["frame_count"])
    for frame_index in range(frame_count):
        frame_key = f"frame_{frame_index:06d}"
        for suffix in (".json", "_rgb.png", "_mask.png"):
            relative_name = f"{frame_key}{suffix}"
            first_path = first_run / relative_name
            second_path = second_run / relative_name
            if not first_path.is_file() or not second_path.is_file():
                mismatches.append(f"missing:{relative_name}")
            elif _sha256(first_path) != _sha256(second_path):
                mismatches.append(relative_name)

    return {
        "identical": not mismatches,
        "compared_frame_count": frame_count,
        "compared_products_per_frame": ["metadata", "rgb", "mask"],
        "mismatches": mismatches,
    }
