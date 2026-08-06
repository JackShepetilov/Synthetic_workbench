from __future__ import annotations

import hashlib
import json
from pathlib import Path

from synthetic_workbench.class_ids import validate_dense_class_ids
from synthetic_workbench.run_validation import derive_frame_seed


REQUIRED_SPLITS = ("train", "validation", "test")

MASK_PROXY_WARMUP = "frame_zero_all_registered_target_and_occluder_roles"

# One row per milestone contract. Keeping the milestone-specific rules in a table
# rather than as accumulated inline branches means each milestone's frozen contract
# stays readable, and adding a milestone cannot silently relax an older one.
SCHEMA_CONTRACTS: dict[int, dict] = {
    1: {
        "milestone": "M5",
        "renderer_variants": ("narrow_v1",),
        "placement_policy": "rotating_three_object_measured_occlusion_v4",
        "mask_proxy_warmup_policy": None,
        "output_prefixes": None,
        "base_seeds": None,
        "objects_per_frame": 3,
        "requires_dataset_spec": False,
    },
    2: {
        "milestone": "M6",
        "renderer_variants": ("narrow_v1", "domain_randomized_v4"),
        "placement_policy": "rotating_three_object_measured_occlusion_v4",
        "mask_proxy_warmup_policy": MASK_PROXY_WARMUP,
        "output_prefixes": {
            "narrow_v1": "saved/syntheticworkbench/m6/narrow_control_v4/",
            "domain_randomized_v4": "saved/syntheticworkbench/m6/domain_randomized_v4/",
        },
        "base_seeds": {"train": 510001, "validation": 520001, "test": 530001},
        "objects_per_frame": 3,
        "requires_dataset_spec": False,
    },
    3: {
        "milestone": "M7",
        "renderer_variants": ("m7_twenty_one_class_v1",),
        "placement_policy": "declared_composition_pattern_v1",
        "mask_proxy_warmup_policy": MASK_PROXY_WARMUP,
        "output_prefixes": {
            "m7_twenty_one_class_v1": "saved/syntheticworkbench/m7/twenty_one_class_v1/",
        },
        "base_seeds": {"train": 710001, "validation": 720001, "test": 730001},
        # Scene size is no longer a constant; it is owned by the dataset
        # specification's composition pattern and audited after generation.
        "objects_per_frame": None,
        "requires_dataset_spec": True,
    },
}


def canonical_sha256(document: dict) -> str:
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def load_and_validate_split_config(path: Path) -> dict:
    path = path.resolve()
    document = json.loads(path.read_text(encoding="utf-8"))
    schema_version = int(document.get("schema_version", -1))
    contract = SCHEMA_CONTRACTS.get(schema_version)
    if contract is None:
        supported = ", ".join(str(key) for key in sorted(SCHEMA_CONTRACTS))
        raise ValueError(f"dataset split schema_version must be one of {supported}")

    renderer_variant = document.get("renderer_variant")
    if renderer_variant not in contract["renderer_variants"]:
        raise ValueError(
            f"{contract['milestone']} schema {schema_version} allows renderer variants "
            f"{contract['renderer_variants']}, got {renderer_variant!r}"
        )
    if document.get("placement_policy") != contract["placement_policy"]:
        raise ValueError(
            f"{contract['milestone']} split config requires placement policy "
            f"{contract['placement_policy']!r}"
        )
    if contract["mask_proxy_warmup_policy"] is not None and document.get(
        "mask_proxy_warmup_policy"
    ) != contract["mask_proxy_warmup_policy"]:
        raise ValueError(
            f"schema_version {schema_version} requires the explicit mask proxy warmup policy"
        )
    validate_dense_class_ids(document.get("class_ids", []), "dataset split config")
    if contract["objects_per_frame"] is not None:
        if int(document.get("objects_per_frame", -1)) != contract["objects_per_frame"]:
            raise ValueError(
                f"objects_per_frame must be {contract['objects_per_frame']}"
            )
    elif "objects_per_frame" in document:
        raise ValueError(
            "scene size is owned by the dataset specification composition pattern; "
            "remove objects_per_frame from the split config"
        )

    composition = None
    if contract["requires_dataset_spec"]:
        spec_reference = document.get("dataset_spec")
        declared_hash = document.get("dataset_spec_sha256")
        if not spec_reference or not declared_hash:
            raise ValueError(
                f"{contract['milestone']} split config must name its dataset "
                "specification and pin its SHA-256"
            )
        spec_path = (path.parent / Path(spec_reference).name).resolve()
        if not spec_path.is_file():
            raise ValueError(f"dataset specification not found beside the split config: {spec_path}")
        actual_hash = sha256_file(spec_path)
        if actual_hash != str(declared_hash).upper():
            raise ValueError(
                f"dataset specification hash mismatch: {actual_hash} != {declared_hash}"
            )
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        distribution = spec["scene_distribution"]
        composition = {
            "period": int(distribution["pattern_period"]),
            "objects_per_period": sum(
                int(entry["total_objects"]) for entry in distribution["pattern"]
            ),
        }

    splits = document.get("splits", {})
    if tuple(splits) != REQUIRED_SPLITS:
        raise ValueError(f"splits must be ordered exactly as {REQUIRED_SPLITS}")

    output_paths: set[str] = set()
    all_frame_seeds: dict[int, tuple[str, int]] = {}
    for split_name in REQUIRED_SPLITS:
        split = splits[split_name]
        base_seed = int(split["base_seed"])
        frame_count = int(split["frame_count"])
        relative_output = Path(str(split["relative_output"]))
        if base_seed <= 0 or frame_count <= 0:
            raise ValueError(f"{split_name} requires positive base_seed and frame_count")
        if composition is not None and frame_count % composition["period"] != 0:
            # The dataset audit requires the realized composition shares to equal the
            # declared ones exactly. That is only attainable when the split covers a
            # whole number of pattern periods.
            raise ValueError(
                f"{split_name} frame_count {frame_count} is not a multiple of the "
                f"composition pattern period {composition['period']}, so the declared "
                "shares cannot be met exactly"
            )
        if relative_output.is_absolute() or ".." in relative_output.parts:
            raise ValueError(f"{split_name} output must be a project-relative path")
        normalized_output = relative_output.as_posix().lower()
        if contract["output_prefixes"] is not None:
            expected_prefix = contract["output_prefixes"][renderer_variant]
            if not normalized_output.startswith(expected_prefix):
                raise ValueError(
                    f"{split_name} {contract['milestone']} output must be below {expected_prefix}"
                )
        if contract["base_seeds"] is not None:
            expected_seed = contract["base_seeds"][split_name]
            if base_seed != expected_seed:
                raise ValueError(
                    f"{split_name} {contract['milestone']} base_seed must be {expected_seed}"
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
    if contract["objects_per_frame"] is not None:
        document["total_annotations_expected"] = (
            document["total_frames"] * int(document["objects_per_frame"])
        )
    else:
        document["total_annotations_expected"] = (
            document["total_frames"] // composition["period"]
        ) * composition["objects_per_period"]
    return document


def write_split_plan(config_path: Path, output_path: Path) -> dict:
    plan = load_and_validate_split_config(config_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan
