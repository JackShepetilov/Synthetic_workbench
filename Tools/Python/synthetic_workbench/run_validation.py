from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from synthetic_workbench.composition_plan import load_plan
from synthetic_workbench.frame_validation import validate_frame_file


# Heavy occlusion is governed by the declared share quota, not by rejecting the instance.
#
# This was a per-instance ceiling of 0.70 inherited from Milestone 6, and D-052 derived the
# visibility floor from it by restating it in visibility terms - neither number was measured.
# The reference data breaches it: 1.3% of real instances are occluded beyond 70% and BOP
# annotates them, and this generator produces 1.0%, so a rule that rejects the run on the first
# one describes no population either side of the sim-to-real gap. D-058 already declared the
# band that governs this, `severe_70_plus` at a maximum share of 1.3%, and it is audited over
# the whole split in dataset_spec where a share belongs.
#
# The threshold survives as the band boundary. What no longer survives is failing a 4,200-frame
# run because one instance in a thousand stood where a real one also stands.
SEVERE_OCCLUSION_THRESHOLD = 0.70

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
    manifest_schema_version = int(manifest.get("schema_version", 1))
    class_catalog = manifest.get("class_catalog", [])
    catalog_by_id = {int(category["id"]): str(category["name"]) for category in class_catalog}
    if manifest_schema_version >= 2 and (
        not catalog_by_id or len(catalog_by_id) != len(class_catalog)
    ):
        raise ValueError("manifest class_catalog must be non-empty with unique class IDs")
    manifest_frames = manifest.get("frames", [])
    if frame_count < 1 or len(manifest_frames) != frame_count:
        raise ValueError(
            f"manifest frame count mismatch: declared={frame_count}, listed={len(manifest_frames)}"
        )

    metadata_files = sorted(
        path
        for path in run_directory.glob("frame_*.json")
        if not path.name.endswith(("_annotations.json", "_visibility.json"))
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
    observed_class_ids: set[int] = set()
    instance_to_class: dict[int, int] = {}
    shortfall_counts: Counter[str] = Counter()
    shortfall_by_class: dict[str, Counter[str]] = {}
    instances_measured = 0
    below_visible_floor = 0
    not_visible = 0
    # The floor the specification declares, not the one the generator's config still carries.
    #
    # `minimum_visible_pixels` is 1000 in the manifest because Milestone 6 wrote it there for
    # five large boxes. D-052 superseded it - the large marker projects about 1139 pixels in
    # total, so any occlusion at all put it under, and the floor demanded that the marker never
    # be occluded while the quotas beside it demanded crowding. The replacement is the spec's
    # `absolute_minimum_visible_pixels`, and this check reads it whenever a split declares a
    # composition policy; runs that declare none keep the older field, which is still correct
    # for the five-box splits it was written for.
    minimum_visible_pixels = int(config["minimum_visible_pixels"])
    # How many objects a frame should carry.
    #
    # Milestone 5 and 6 placed a fixed number every frame, so a single number from the
    # randomisation config was enough. Milestone 7 places what the declared composition
    # pattern asks for, which varies from frame to frame, so the constant would reject
    # every frame that is not the one size it knows about.
    #
    # Where a composition policy is declared, the expectation comes from the same reference
    # implementation of the pattern that the specification is audited against, and the check
    # becomes stronger rather than weaker: it verifies that the generator placed exactly the
    # classes the pattern called for, not merely the right number of objects.
    expected_active_objects = int(config.get("active_objects_per_frame", 1))
    composition_policy = manifest.get("composition_policy") or {}
    composition_plan = None
    shortfall_tolerance = None
    if composition_policy:
        spec_path = Path(str(composition_policy.get("dataset_spec", ""))).resolve()
        if not spec_path.is_file():
            raise ValueError(
                f"manifest declares a composition policy but its specification is missing: {spec_path}"
            )
        composition_plan = load_plan(spec_path)
        spec_document = json.loads(spec_path.read_text(encoding="utf-8"))
        shortfall_tolerance = (
            spec_document.get("frame_quality", {}).get("per_instance_shortfall_tolerance")
        )
        minimum_visible_pixels = int(
            spec_document["occlusion_quotas"]["visibility_floor"][
                "absolute_minimum_visible_pixels"
            ]
        )
    requires_visibility = str(manifest.get("placement_policy", "")).startswith(
        "rotating_three_object_measured_occlusion_"
    )
    # The band names and boundaries are the specification's, so the reported counts mean what
    # the quotas mean. They used to stop at 0.60 while the spec bands stopped at 0.70, which
    # made the report's `severe` a different population from the audited one.
    occlusion_band_counts = {
        "low_0_10": 0,
        "medium_10_35": 0,
        "hard_35_70": 0,
        "severe_70_plus": 0,
    }
    placement_profile_counts: dict[str, int] = {}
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

        objects = metadata.get("objects", [])
        if composition_plan is not None:
            planned_total, planned_primary = composition_plan.composition(frame_index)
            if len(objects) != planned_total:
                raise ValueError(
                    f"{frame_key} has {len(objects)} active objects; the declared "
                    f"composition pattern asks for {planned_total}"
                )
            planned_classes = sorted(composition_plan.class_assignment(frame_index))
            placed_classes = sorted(int(obj["class_id"]) for obj in objects)
            if placed_classes != planned_classes:
                raise ValueError(
                    f"{frame_key} placed classes {placed_classes}; the declared "
                    f"composition pattern asks for {planned_classes}"
                )
            recorded = randomization.get("composition") or {}
            if int(recorded.get("total_objects", -1)) != planned_total or int(
                recorded.get("primary_objects", -1)
            ) != planned_primary:
                raise ValueError(
                    f"{frame_key} records a composition the pattern does not produce"
                )
        elif len(objects) != expected_active_objects:
            raise ValueError(
                f"{frame_key} has {len(objects)} active objects; expected {expected_active_objects}"
            )
        randomized_objects = randomization.get("objects", [])
        if manifest_schema_version >= 2 and len(randomized_objects) != len(objects):
            raise ValueError(f"{frame_key} randomization.objects disagrees with metadata objects")
        for obj in objects:
            class_id = int(obj["class_id"])
            instance_id = int(obj["instance_id"])
            class_name = str(obj["class_name"])
            if manifest_schema_version >= 2 and catalog_by_id.get(class_id) != class_name:
                raise ValueError(
                    f"{frame_key} class {class_id}/{class_name!r} disagrees with class_catalog"
                )
            previous_class = instance_to_class.setdefault(instance_id, class_id)
            if previous_class != class_id:
                raise ValueError(f"instance {instance_id} changes class across frames")
            observed_class_ids.add(class_id)

        if int(manifest_frame["frame_index"]) != frame_index:
            raise ValueError(f"{frame_key} manifest frame_index is inconsistent")
        if int(manifest_frame["frame_seed"]) != expected_seed:
            raise ValueError(f"{frame_key} manifest frame_seed is inconsistent")
        generation_time_ms = float(manifest_frame["generation_time_ms"])
        if generation_time_ms <= 0.0:
            raise ValueError(f"{frame_key} generation_time_ms must be positive")
        generation_times_ms.append(generation_time_ms)

        frame_result = validate_frame_file(metadata_path, write_outputs=write_outputs)
        if requires_visibility and frame_result["placement_profile"] is None:
            raise ValueError(f"{frame_key} is missing its required visibility sidecar")
        # Every object placed in the frame must appear in the visibility sidecar. Under a
        # composition policy the count comes from the pattern rather than from a constant,
        # for the same reason as the placement check above.
        required_visible = (
            composition_plan.composition(frame_index)[0]
            if composition_plan is not None
            else expected_active_objects
        )
        # An object can be placed and then not appear: hidden completely by the one in front
        # of it, or outside the frame entirely once the camera narrowed to the real optics.
        #
        # The pattern says how many objects the frame carries, and that is what the placement
        # check above verifies. How many of them survive to be seen is a property of the
        # crowding and the framing - 26 instances in 19,530 were fully occluded at the old
        # camera, and the narrower one adds about one in 380 that falls outside the frustum.
        # They leave no mask, so they are not annotated and cannot be; counting them keeps the
        # fact in the report, where a raise would only stop the run for a valid scene.
        not_visible_count = required_visible - len(frame_result["instances"])
        if not_visible_count < 0:
            raise ValueError(
                f"{frame_key} has {len(frame_result['instances'])} visible objects; "
                f"the pattern places only {required_visible}"
            )
        not_visible += not_visible_count
        instances_measured += len(frame_result["instances"])
        for shortfall in frame_result.get("quality_shortfalls", []):
            check = str(shortfall["check"])
            shortfall_counts[check] += 1
            shortfall_by_class.setdefault(check, Counter())[
                str(shortfall["class_name"])
            ] += 1
        for instance in frame_result["instances"]:
            # Below the floor the instance is not annotated, and that is the whole of it.
            #
            # The export drops these, dataset_spec then audits the exported annotations against
            # the same floor, and the count is reported here. Raising as well would fail a run
            # for producing an occlusion its own annotation policy already handles - and would
            # make the floor unreachable by construction, which is how the 1000-pixel version
            # of it ended up forbidding the large marker from ever being occluded.
            if int(instance["visible_pixel_count"]) < minimum_visible_pixels:
                below_visible_floor += 1
                continue
            occlusion = instance.get("occlusion_fraction")
            if occlusion is not None:
                value = float(occlusion)
                if value < 0.10:
                    occlusion_band_counts["low_0_10"] += 1
                elif value < 0.35:
                    occlusion_band_counts["medium_10_35"] += 1
                elif value < SEVERE_OCCLUSION_THRESHOLD:
                    occlusion_band_counts["hard_35_70"] += 1
                else:
                    occlusion_band_counts["severe_70_plus"] += 1
        profile = frame_result.get("placement_profile")
        if profile is not None:
            placement_profile_counts[profile] = placement_profile_counts.get(profile, 0) + 1
        validation_results.append(frame_result)

    missing_classes = sorted(set(catalog_by_id) - observed_class_ids)
    if missing_classes:
        raise ValueError(f"run never makes catalog classes visible in metadata: {missing_classes}")

    # The declared share, audited over the split rather than at the instance that missed.
    if shortfall_tolerance and instances_measured:
        allowed = {
            "texture_sharpness": float(
                shortfall_tolerance["texture_sharpness_maximum_share"]
            ),
            "dark_exposure": float(shortfall_tolerance["dark_exposure_maximum_share"]),
            "white_clipping": float(shortfall_tolerance["white_clipping_maximum_share"]),
            "boundary_contrast": float(
                shortfall_tolerance["boundary_contrast_maximum_share"]
            ),
        }
        # All three reported together. Raising on the first one costs a full pass over the
        # split to learn the next number, and they are one judgement about the same renders.
        exceeded = []
        for check, maximum in sorted(allowed.items()):
            share = shortfall_counts.get(check, 0) / instances_measured
            if share > maximum:
                worst = shortfall_by_class.get(check, Counter()).most_common(3)
                exceeded.append(
                    f"{check} {share:.2%} above the declared {maximum:.2%} "
                    + "(" + ", ".join(f"{name} {count}" for name, count in worst) + ")"
                )
        if exceeded:
            measured = {
                check: round(shortfall_counts.get(check, 0) / instances_measured, 5)
                for check in allowed
            }
            raise ValueError(
                "per-instance quality shortfall exceeds the declared tolerance: "
                + "; ".join(exceeded)
                + f". measured over {instances_measured} instances: {measured}"
            )

    result = {
        "valid": True,
        "run_directory": str(run_directory),
        "base_seed": base_seed,
        "frame_count": frame_count,
        "frame_keys": expected_keys,
        "class_catalog": class_catalog,
        "observed_class_ids": sorted(observed_class_ids),
        "generation_time_ms": {
            "total": round(sum(generation_times_ms), 3),
            "mean": round(sum(generation_times_ms) / len(generation_times_ms), 3),
            "minimum": round(min(generation_times_ms), 3),
            "maximum": round(max(generation_times_ms), 3),
        },
        "quality_shortfall_summary": {
            "instances_measured": instances_measured,
            "below_visible_pixel_floor": below_visible_floor,
            "placed_but_not_visible": not_visible,
            "counts": dict(shortfall_counts),
            "share": {
                check: round(count / instances_measured, 6) if instances_measured else 0.0
                for check, count in shortfall_counts.items()
            },
            "by_class": {
                check: dict(sorted(counts.items(), key=lambda item: -item[1]))
                for check, counts in shortfall_by_class.items()
            },
        },
        "occlusion_summary": {
            "band_counts": occlusion_band_counts,
            "placement_profile_frame_counts": placement_profile_counts,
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
        "placement_policy",
    )
    mismatches: list[str] = []
    for field in deterministic_manifest_fields:
        if first_manifest.get(field) != second_manifest.get(field):
            mismatches.append(f"manifest:{field}")

    frame_count = int(first_manifest["frame_count"])
    for frame_index in range(frame_count):
        frame_key = f"frame_{frame_index:06d}"
        suffixes = [".json", "_rgb.png", "_mask.png"]
        visibility_suffix = "_visibility.json"
        if (first_run / f"{frame_key}{visibility_suffix}").is_file() or (
            second_run / f"{frame_key}{visibility_suffix}"
        ).is_file():
            suffixes.append(visibility_suffix)
        for suffix in suffixes:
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
        "compared_products_per_frame": ["metadata", "rgb", "mask", "visibility_when_present"],
        "mismatches": mismatches,
    }
