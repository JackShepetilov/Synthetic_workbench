"""Split the frozen real benchmark into a calibration and a sealed test population.

M6 reported the whole 900-image YCB-V/BOP19 set as an untouched test, then used it
for diagnosis. That is a one-way door: the set has now influenced decisions and
cannot honestly serve as a final measurement again. This module performs the split
once, from a declared configuration, and proves the properties that make the
sealed population usable later:

* image identifiers are disjoint,
* the union reproduces the source manifest exactly,
* both populations cover every registered class,
* both populations contain target-empty images.

The emitted sub-manifests reuse the parent schema, so every existing consumer
(`RealManifestDetectionDataset`, `diagnose_real_evaluation`) accepts them without
change. Nothing here re-derives annotations: boxes, areas and visibility are
copied verbatim from the frozen manifest.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path


POPULATIONS = ("calibration", "sealed_test")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def load_split_config(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    if int(document.get("schema_version", -1)) != 1:
        raise ValueError("real split schema_version must be 1")
    if document.get("grouping") != "scene":
        raise ValueError("real split must group by scene")
    populations = document.get("populations", {})
    if tuple(populations) != POPULATIONS:
        raise ValueError(f"populations must be ordered exactly as {POPULATIONS}")
    seen: set[int] = set()
    for name in POPULATIONS:
        scenes = [int(value) for value in populations[name]["scenes"]]
        if not scenes:
            raise ValueError(f"{name} must list at least one scene")
        duplicates = seen.intersection(scenes)
        if duplicates:
            raise ValueError(f"scene assigned to both populations: {sorted(duplicates)}")
        seen.update(scenes)
    exception = document.get("within_scene_exception")
    if exception is not None:
        if exception.get("rule") != "contiguous_first_half_by_frame_id":
            raise ValueError("unsupported within-scene split rule")
        if int(exception["scene_id"]) in seen:
            raise ValueError("the within-scene exception scene must not also be assigned whole")
    return document


def _assign(document: dict, images: list[dict]) -> dict[str, list[dict]]:
    populations = document["populations"]
    by_scene: dict[int, list[dict]] = {}
    for image in images:
        by_scene.setdefault(int(image["scene_id"]), []).append(image)

    assignment: dict[str, list[dict]] = {name: [] for name in POPULATIONS}
    assigned_scenes: set[int] = set()
    for name in POPULATIONS:
        for scene_id in populations[name]["scenes"]:
            scene_id = int(scene_id)
            if scene_id not in by_scene:
                raise ValueError(f"scene {scene_id} is not present in the source manifest")
            assignment[name].extend(by_scene[scene_id])
            assigned_scenes.add(scene_id)

    exception = document.get("within_scene_exception")
    if exception is not None:
        scene_id = int(exception["scene_id"])
        if scene_id not in by_scene:
            raise ValueError(f"exception scene {scene_id} is not present in the manifest")
        ordered = sorted(by_scene[scene_id], key=lambda item: int(item["frame_id"]))
        head = int(exception["calibration_count"])
        tail = int(exception["sealed_test_count"])
        if head + tail != len(ordered):
            raise ValueError(
                f"within-scene counts {head}+{tail} do not match scene {scene_id} "
                f"size {len(ordered)}"
            )
        assignment["calibration"].extend(ordered[:head])
        assignment["sealed_test"].extend(ordered[head:])
        assigned_scenes.add(scene_id)

    missing = set(by_scene) - assigned_scenes
    if missing:
        raise ValueError(f"scenes missing from the split configuration: {sorted(missing)}")
    return assignment


def build_real_split(manifest_path: Path, config_path: Path) -> dict:
    manifest_path = manifest_path.resolve()
    config_path = config_path.resolve()
    document = load_split_config(config_path)

    declared_hash = str(document["source_manifest_sha256"]).upper()
    actual_hash = sha256_file(manifest_path)
    if actual_hash != declared_hash:
        raise ValueError(
            f"source manifest hash mismatch: {actual_hash} != {declared_hash}"
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if int(manifest.get("schema_version", -1)) != 1:
        raise ValueError("source manifest schema_version must be 1")
    images = manifest["images"]
    annotations_by_image: dict[int, list[dict]] = {int(im["id"]): [] for im in images}
    for annotation in manifest["annotations"]:
        annotations_by_image[int(annotation["image_id"])].append(annotation)

    assignment = _assign(document, images)
    required = document.get("required_properties", {})
    expected_classes = [int(value) for value in required.get("both_populations_cover_class_ids", [])]

    manifests: dict[str, dict] = {}
    statistics: dict[str, dict] = {}
    all_ids: list[int] = []
    for name in POPULATIONS:
        selected = sorted(assignment[name], key=lambda item: int(item["id"]))
        image_ids = [int(item["id"]) for item in selected]
        all_ids.extend(image_ids)
        annotations = [
            annotation for image_id in image_ids for annotation in annotations_by_image[image_id]
        ]
        support: Counter[int] = Counter(int(a["category_id"]) for a in annotations)
        empty = sum(1 for image_id in image_ids if not annotations_by_image[image_id])
        scenes = sorted({int(item["scene_id"]) for item in selected})

        declared = document["populations"][name]
        if len(image_ids) != int(declared["expected_images"]):
            raise ValueError(
                f"{name} has {len(image_ids)} images, configuration expects "
                f"{declared['expected_images']}"
            )
        if len(annotations) != int(declared["expected_annotations"]):
            raise ValueError(
                f"{name} has {len(annotations)} annotations, configuration expects "
                f"{declared['expected_annotations']}"
            )
        if expected_classes and sorted(support) != expected_classes:
            raise ValueError(
                f"{name} covers classes {sorted(support)}, expected {expected_classes}"
            )
        if required.get("both_populations_contain_target_empty_images") and empty == 0:
            raise ValueError(f"{name} contains no target-empty image")

        scenes_per_class = {
            str(class_id): len(
                {
                    int(a["image_id"]) // 1_000_000
                    for a in annotations
                    if int(a["category_id"]) == class_id
                }
            )
            for class_id in sorted(support)
        }
        manifests[name] = {
            **{
                key: value
                for key, value in manifest.items()
                if key not in ("images", "annotations", "statistics")
            },
            "population": name,
            "population_purpose": declared["purpose"],
            "parent_manifest_sha256": actual_hash,
            "split_config_sha256": sha256_file(config_path),
            "images": selected,
            "annotations": annotations,
            "statistics": {
                "image_count": len(image_ids),
                "scene_count": len(scenes),
                "scenes": scenes,
                "annotation_count": len(annotations),
                "target_empty_image_count": empty,
                "per_class_support": {str(k): support[k] for k in sorted(support)},
                "scenes_contributing_per_class": scenes_per_class,
            },
        }
        statistics[name] = manifests[name]["statistics"]

    if len(set(all_ids)) != len(all_ids):
        raise ValueError("image identifiers overlap between populations")
    if required.get("union_equals_source_manifest") and sorted(all_ids) != sorted(
        int(item["id"]) for item in images
    ):
        raise ValueError("the two populations do not reproduce the source manifest exactly")

    return {"manifests": manifests, "statistics": statistics, "source_sha256": actual_hash}


def write_real_split(
    manifest_path: Path,
    config_path: Path,
    output_directory: Path,
) -> dict:
    """Emit both sub-manifests and a plan; refuse to alter an existing frozen split."""
    result = build_real_split(manifest_path, config_path)
    output_directory = output_directory.resolve()
    output_directory.mkdir(parents=True, exist_ok=True)

    emitted: dict[str, dict] = {}
    for name, document in result["manifests"].items():
        path = output_directory / f"{name}_manifest.json"
        serialized = json.dumps(document, indent=2, sort_keys=True) + "\n"
        if path.exists():
            if path.read_text(encoding="utf-8") != serialized:
                raise ValueError(f"refusing to overwrite a different frozen split: {path}")
        else:
            path.write_text(serialized, encoding="utf-8")
        emitted[name] = {
            "manifest": str(path),
            "manifest_sha256": sha256_file(path),
            "statistics": result["statistics"][name],
        }

    plan = {
        "schema_version": 1,
        "source_manifest": str(manifest_path.resolve()),
        "source_manifest_sha256": result["source_sha256"],
        "split_config": str(config_path.resolve()),
        "split_config_sha256": sha256_file(config_path),
        "populations": emitted,
        "sealed_test_policy": (
            "The sealed population must not be inspected, tuned against, or reported "
            "until every model, threshold and dataset choice is frozen. Calibration is "
            "the only real population available for diagnosis."
        ),
    }
    plan_path = output_directory / "real_split_plan.json"
    serialized_plan = json.dumps(plan, indent=2, sort_keys=True) + "\n"
    if plan_path.exists():
        if plan_path.read_text(encoding="utf-8") != serialized_plan:
            raise ValueError(f"refusing to overwrite a different split plan: {plan_path}")
    else:
        plan_path.write_text(serialized_plan, encoding="utf-8")
    plan["plan_sha256"] = sha256_file(plan_path)
    return plan
