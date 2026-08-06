"""Where does a false positive actually land?

`evaluation_slices.false_positive_taxonomy` can only reason about objects that are
annotated. The Synthetic Workbench manifest annotates five of the twenty-one YCB-V
objects, so it must call a detection on a real pitcher "background" — indistinguishable
from a detection on an empty table.

BOP ships ground truth for every object in these scenes. This module reads it and
separates the two, which is what turns "77.7% of false positives are background" into
"59.3% land on a real object that was never labelled, and the confusions are
shape-plausible". That distinction decides whether the fix is more classes, unlabelled
hard negatives, or more background variety.

Read-only with respect to every frozen artefact: the manifest, the stored predictions
and the BOP ground truth are inputs.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from synthetic_workbench.detection_metrics import box_iou_xyxy


PROVENANCE = ("overlaps_registered_target", "unlabelled_real_object", "nothing_annotated")


def load_object_catalog(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    if int(document.get("schema_version", -1)) != 1:
        raise ValueError("object catalog schema_version must be 1")
    objects = document["objects"]
    by_source = {int(item["ycbv_object_id"]): str(item["name"]) for item in objects}
    if len(by_source) != len(objects):
        raise ValueError("YCB-V object identifiers must be unique in the catalog")
    class_ids = [int(item["class_id"]) for item in objects]
    if sorted(class_ids) != list(range(1, len(objects) + 1)):
        raise ValueError("catalog class identifiers must be a dense range starting at 1")
    return {
        "names_by_source_id": by_source,
        "source_id_by_class_id": {int(i["class_id"]): int(i["ycbv_object_id"]) for i in objects},
        "name_by_class_id": {int(i["class_id"]): str(i["name"]) for i in objects},
    }


def load_all_visible_objects(
    dataset_root: Path,
    images: list[dict],
) -> dict[int, list[tuple[int, list[float]]]]:
    """Every visible YCB-V instance per image, from the untouched BOP ground truth.

    Boxes use the same extent-to-inclusive conversion as the frozen manifest, so a
    BOP box and a manifest box for the same instance are identical.
    """
    dataset_root = dataset_root.resolve()
    per_image: dict[int, list[tuple[int, list[float]]]] = defaultdict(list)
    cache: dict[int, tuple[dict, dict]] = {}
    for record in images:
        image_id = int(record["id"])
        scene_id = int(record["scene_id"])
        frame_key = str(int(record["frame_id"]))
        if scene_id not in cache:
            scene_directory = dataset_root / "test" / f"{scene_id:06d}"
            ground_truth_path = scene_directory / "scene_gt.json"
            info_path = scene_directory / "scene_gt_info.json"
            if not ground_truth_path.is_file() or not info_path.is_file():
                raise ValueError(f"BOP ground truth is missing for scene {scene_id}")
            cache[scene_id] = (
                json.loads(ground_truth_path.read_text(encoding="utf-8")),
                json.loads(info_path.read_text(encoding="utf-8")),
            )
        scene_gt, scene_info = cache[scene_id]
        if frame_key not in scene_gt:
            raise ValueError(f"scene {scene_id} has no ground truth for frame {frame_key}")
        for instance, info in zip(scene_gt[frame_key], scene_info[frame_key], strict=True):
            x, y, width, height = (int(value) for value in info["bbox_visib"])
            if width <= 0 or height <= 0 or int(info["px_count_visib"]) <= 0:
                continue  # the object is in the scene but not visible in this frame
            per_image[image_id].append(
                (int(instance["obj_id"]), [float(x), float(y), float(x + width + 1), float(y + height + 1)])
            )
        per_image.setdefault(image_id, [])
    return per_image


def classify_false_positive_provenance(
    manifest_path: Path,
    predictions_path: Path,
    dataset_root: Path,
    catalog: dict,
    iou_threshold: float = 0.5,
    score_threshold: float = 0.5,
) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if int(manifest.get("schema_version", -1)) != 1:
        raise ValueError("manifest schema_version must be 1")
    images = manifest["images"]
    image_ids = {int(item["id"]) for item in images}
    registered_class_names = {
        int(item["id"]): str(item["name"]) for item in manifest["categories"]
    }
    registered_source_ids = {
        catalog["source_id_by_class_id"][class_id] for class_id in registered_class_names
    }

    targets: dict[int, list[tuple[int, list[float]]]] = defaultdict(list)
    for annotation in manifest["annotations"]:
        x, y, width, height = (float(value) for value in annotation["bbox"])
        targets[int(annotation["image_id"])].append(
            (int(annotation["category_id"]), [x, y, x + width, y + height])
        )

    everything = load_all_visible_objects(dataset_root, images)
    predictions = [
        record
        for record in json.loads(predictions_path.read_text(encoding="utf-8"))
        if int(record["image_id"]) in image_ids
    ]
    if {int(record["image_id"]) for record in predictions} != image_ids:
        raise ValueError("predictions do not cover every image in the manifest")

    counts: Counter[str] = Counter()
    attracting: Counter[int] = Counter()
    confusions: Counter[tuple[str, str]] = Counter()
    true_positives = 0

    for record in predictions:
        image_id = int(record["image_id"])
        registered = targets.get(image_id, [])
        claimed = [False] * len(registered)
        registered_boxes = (
            np.asarray([box for _, box in registered], dtype=np.float64)
            if registered
            else np.empty((0, 4))
        )
        unlabelled = [
            (source_id, box)
            for source_id, box in everything.get(image_id, [])
            if source_id not in registered_source_ids
        ]
        unlabelled_boxes = (
            np.asarray([box for _, box in unlabelled], dtype=np.float64)
            if unlabelled
            else np.empty((0, 4))
        )

        scores = np.asarray(record["scores"], dtype=np.float64)
        for index in np.argsort(-scores):
            score = float(scores[index])
            if score < score_threshold:
                continue
            label = int(record["labels"][index])
            box = np.asarray(record["boxes"][index], dtype=np.float64).reshape(1, 4)

            matched = -1
            best_iou = 0.0
            for position, (class_id, _) in enumerate(registered):
                if class_id != label or claimed[position]:
                    continue
                value = float(box_iou_xyxy(box, registered_boxes[position : position + 1])[0][0])
                if value >= iou_threshold and value > best_iou:
                    matched, best_iou = position, value
            if matched >= 0:
                claimed[matched] = True
                true_positives += 1
                continue

            if len(registered_boxes) and float(box_iou_xyxy(box, registered_boxes).max()) >= iou_threshold:
                counts["overlaps_registered_target"] += 1
                continue
            if len(unlabelled_boxes):
                ious = box_iou_xyxy(box, unlabelled_boxes)[0]
                best = int(np.argmax(ious))
                if ious[best] >= iou_threshold:
                    source_id = unlabelled[best][0]
                    counts["unlabelled_real_object"] += 1
                    attracting[source_id] += 1
                    confusions[
                        (
                            catalog["names_by_source_id"].get(source_id, str(source_id)),
                            registered_class_names.get(label, str(label)),
                        )
                    ] += 1
                    continue
            counts["nothing_annotated"] += 1

    total = int(sum(counts.values()))
    return {
        "iou_threshold": float(iou_threshold),
        "score_threshold": float(score_threshold),
        "image_count": len(images),
        "true_positives": true_positives,
        "false_positives": total,
        "provenance": {
            name: {
                "count": counts.get(name, 0),
                "share": round(counts.get(name, 0) / total, 6) if total else 0.0,
            }
            for name in PROVENANCE
        },
        "attracting_unlabelled_objects": [
            {
                "ycbv_object_id": source_id,
                "name": catalog["names_by_source_id"].get(source_id, str(source_id)),
                "false_positives": count,
            }
            for source_id, count in attracting.most_common()
        ],
        "confusions": [
            {"real_object": real, "predicted_class": predicted, "count": count}
            for (real, predicted), count in confusions.most_common()
        ],
    }
