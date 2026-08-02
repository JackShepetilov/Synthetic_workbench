from __future__ import annotations

import hashlib
import json
from pathlib import Path

from synthetic_workbench.run_validation import derive_frame_seed


REQUIRED_SPLITS = ("train", "validation", "test")


def canonical_sha256(document: dict) -> str:
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_and_validate_split_config(path: Path) -> dict:
    path = path.resolve()
    document = json.loads(path.read_text(encoding="utf-8"))
    schema_version = int(document.get("schema_version", -1))
    if schema_version not in (1, 2):
        raise ValueError("dataset split schema_version must be 1 or 2")
    renderer_variant = document.get("renderer_variant")
    if renderer_variant not in ("narrow_v1", "domain_randomized_v4"):
        raise ValueError("unsupported renderer_variant")
    if schema_version == 1 and renderer_variant != "narrow_v1":
        raise ValueError("schema_version 1 is reserved for renderer_variant narrow_v1")
    if schema_version == 2 and document.get("mask_proxy_warmup_policy") != (
        "frame_zero_all_registered_target_and_occluder_roles"
    ):
        raise ValueError("schema_version 2 requires the explicit mask proxy warmup policy")
    if document.get("placement_policy") != "rotating_three_object_measured_occlusion_v4":
        raise ValueError(
            "Milestone 5 split config requires the accepted placement policy v4"
        )
    if [int(value) for value in document.get("class_ids", [])] != [1, 2, 3, 4, 5]:
        raise ValueError("class_ids must be the stable YCB registry IDs [1,2,3,4,5]")
    if int(document.get("objects_per_frame", -1)) != 3:
        raise ValueError("objects_per_frame must be 3")

    splits = document.get("splits", {})
    if tuple(splits) != REQUIRED_SPLITS:
        raise ValueError(f"splits must be ordered exactly as {REQUIRED_SPLITS}")

    output_paths: set[str] = set()
    all_frame_seeds: dict[int, tuple[str, int]] = {}
    domain_base_seeds = {"train": 510001, "validation": 520001, "test": 530001}
    for split_name in REQUIRED_SPLITS:
        split = splits[split_name]
        base_seed = int(split["base_seed"])
        frame_count = int(split["frame_count"])
        relative_output = Path(str(split["relative_output"]))
        if base_seed <= 0 or frame_count <= 0:
            raise ValueError(f"{split_name} requires positive base_seed and frame_count")
        if relative_output.is_absolute() or ".." in relative_output.parts:
            raise ValueError(f"{split_name} output must be a project-relative path")
        normalized_output = relative_output.as_posix().lower()
        if schema_version == 2:
            expected_prefix = (
                "saved/syntheticworkbench/m6/domain_randomized_v4/"
                if renderer_variant == "domain_randomized_v4"
                else "saved/syntheticworkbench/m6/narrow_control_v4/"
            )
            if not normalized_output.startswith(expected_prefix):
                raise ValueError(
                    f"{split_name} M6 output must be below {expected_prefix}"
                )
            if base_seed != domain_base_seeds[split_name]:
                raise ValueError(
                    f"{split_name} paired M6 base_seed must be "
                    f"{domain_base_seeds[split_name]}"
                )
        if normalized_output in output_paths:
            raise ValueError(f"duplicate output directory: {relative_output}")
        output_paths.add(normalized_output)
        for frame_index in range(frame_count):
            frame_seed = derive_frame_seed(base_seed, frame_index)
            previous = all_frame_seeds.get(frame_seed)
            if previous is not None:
                raise ValueError(
                    f"frame_seed collision {frame_seed}: "
                    f"{previous[0]}[{previous[1]}] and {split_name}[{frame_index}]"
                )
            all_frame_seeds[frame_seed] = (split_name, frame_index)

    document["config_sha256"] = canonical_sha256(document)
    document["total_frames"] = sum(
        int(splits[name]["frame_count"]) for name in REQUIRED_SPLITS
    )
    document["total_annotations_expected"] = (
        document["total_frames"] * int(document["objects_per_frame"])
    )
    return document


def write_split_plan(config_path: Path, output_path: Path) -> dict:
    plan = load_and_validate_split_config(config_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan
