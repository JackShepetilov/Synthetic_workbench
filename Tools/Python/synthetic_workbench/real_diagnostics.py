"""Diagnosis of a stored real-benchmark evaluation.

Two jobs, both reactions to the rejected M6 result:

1. Compute the diagnostic slices from `evaluation_slices` against the frozen real
   manifest, so a failure can be attributed instead of merely reported.
2. Build overlay groups whose names state their actual selection rule and whose
   index carries the per-frame TP/FP/FN. The superseded `representative` group was
   chosen by uniform manifest index and contained one clean frame out of 24; the
   name implied a quality claim the selection never made.

Depends only on numpy and Pillow: diagnosing a stored prediction file must not
require a GPU, a checkpoint, or torch.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from synthetic_workbench.detection_metrics import (
    evaluate_detection_records,
    per_image_detection_errors,
)
from synthetic_workbench.evaluation_slices import build_evaluation_slices


GROUND_TRUTH_COLOR = (0, 255, 0)
PREDICTION_COLOR = (255, 64, 64)

GROUP_RULES = {
    "uniform_sample": "evenly spaced manifest indices; no quality criterion applied",
    "clean_success": "at least one true positive with zero false positives and zero false negatives",
    "mixed": "at least one true positive and at least one error",
    "target_empty_false_positive": "no ground-truth target present and at least one detection emitted",
    "worst_failure": (
        "at least one ground-truth target and zero true positives, ranked by total error "
        "count; target-empty frames belong to their own group instead"
    ),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def load_manifest_ground_truth(manifest_path: Path) -> dict:
    """Ground-truth records carrying the visibility and area needed by the slices."""
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    if int(document.get("schema_version", -1)) != 1:
        raise ValueError("real manifest schema_version must be 1")
    class_names = {int(item["id"]): str(item["name"]) for item in document["categories"]}
    images = {int(item["id"]): item for item in document["images"]}
    records: dict[int, dict] = {
        image_id: {
            "image_id": image_id,
            "boxes": [],
            "labels": [],
            "visibility": [],
            "areas": [],
        }
        for image_id in images
    }
    for annotation in document["annotations"]:
        image_id = int(annotation["image_id"])
        if image_id not in records:
            raise ValueError(f"annotation references unknown image {image_id}")
        x, y, width, height = (float(value) for value in annotation["bbox"])
        record = records[image_id]
        record["boxes"].append([x, y, x + width, y + height])
        record["labels"].append(int(annotation["category_id"]))
        record["visibility"].append(float(annotation["visibility_fraction"]))
        record["areas"].append(float(annotation["area"]))
    ordered = [records[image_id] for image_id in sorted(records)]
    return {"ground_truth": ordered, "class_names": class_names, "images": images}


def per_frame_records(
    predictions: list[dict],
    ground_truth: list[dict],
    images: dict[int, dict],
    class_ids: list[int],
    iou_threshold: float = 0.5,
    score_threshold: float = 0.5,
) -> list[dict]:
    truth_by_id = {int(record["image_id"]): record for record in ground_truth}
    prediction_by_id = {int(record["image_id"]): record for record in predictions}
    rows: list[dict] = []
    for index, image_id in enumerate(sorted(truth_by_id)):
        truth = truth_by_id[image_id]
        prediction = prediction_by_id.get(
            image_id, {"image_id": image_id, "boxes": [], "labels": [], "scores": []}
        )
        errors = per_image_detection_errors(
            prediction, truth, class_ids, iou_threshold, score_threshold
        )
        thresholded = sum(
            1 for score in prediction["scores"] if float(score) >= score_threshold
        )
        image_record = images[image_id]
        rows.append(
            {
                "index": index,
                "image_id": image_id,
                "scene_id": int(image_record["scene_id"]),
                "frame_id": int(image_record["frame_id"]),
                "file_name": str(image_record["file_name"]),
                "ground_truth_count": len(truth["labels"]),
                "thresholded_predictions": thresholded,
                "true_positives": errors["true_positives"],
                "false_positives": errors["false_positives"],
                "false_negatives": errors["false_negatives"],
                "error_count": errors["false_positives"] + errors["false_negatives"],
            }
        )
    return rows


def build_overlay_groups(rows: list[dict], per_group: int = 12) -> dict:
    """Assign frames to groups named after the rule that selected them."""
    if per_group <= 0:
        raise ValueError("per_group must be positive")

    def take(candidates: list[dict], key) -> list[dict]:
        return sorted(candidates, key=key)[:per_group]

    uniform_indices = (
        np.linspace(0, len(rows) - 1, num=min(per_group, len(rows)), dtype=int).tolist()
        if rows
        else []
    )
    groups = {
        "uniform_sample": [rows[index] for index in uniform_indices],
        "clean_success": take(
            [
                row
                for row in rows
                if row["ground_truth_count"] > 0
                and row["true_positives"] > 0
                and row["error_count"] == 0
            ],
            key=lambda row: (-row["true_positives"], row["image_id"]),
        ),
        "mixed": take(
            [row for row in rows if row["true_positives"] > 0 and row["error_count"] > 0],
            key=lambda row: (-row["error_count"], row["image_id"]),
        ),
        "target_empty_false_positive": take(
            [
                row
                for row in rows
                if row["ground_truth_count"] == 0 and row["thresholded_predictions"] > 0
            ],
            key=lambda row: (-row["false_positives"], row["image_id"]),
        ),
        "worst_failure": take(
            [
                row
                for row in rows
                if row["ground_truth_count"] > 0
                and row["true_positives"] == 0
                and row["error_count"] > 0
            ],
            key=lambda row: (-row["error_count"], row["image_id"]),
        ),
    }
    return {
        name: {
            "selection_rule": GROUP_RULES[name],
            "population": _population(rows, name),
            "selected": len(members),
            "frames": [
                {
                    **row,
                    "overlay": f"{name}/scene_{row['scene_id']:06d}_frame_{row['frame_id']:06d}.png",
                }
                for row in members
            ],
        }
        for name, members in groups.items()
    }


def _population(rows: list[dict], name: str) -> int:
    if name == "uniform_sample":
        return len(rows)
    if name == "clean_success":
        return sum(
            1
            for row in rows
            if row["ground_truth_count"] > 0
            and row["true_positives"] > 0
            and row["error_count"] == 0
        )
    if name == "mixed":
        return sum(1 for row in rows if row["true_positives"] > 0 and row["error_count"] > 0)
    if name == "target_empty_false_positive":
        return sum(
            1
            for row in rows
            if row["ground_truth_count"] == 0 and row["thresholded_predictions"] > 0
        )
    return sum(
        1
        for row in rows
        if row["ground_truth_count"] > 0
        and row["true_positives"] == 0
        and row["error_count"] > 0
    )


def frame_quality_census(rows: list[dict]) -> dict:
    """What the whole benchmark actually looks like, so no group can imply otherwise."""
    with_targets = [row for row in rows if row["ground_truth_count"] > 0]
    return {
        "frames": len(rows),
        "frames_with_targets": len(with_targets),
        "target_empty_frames": len(rows) - len(with_targets),
        "clean_success": sum(
            1 for row in with_targets if row["true_positives"] > 0 and row["error_count"] == 0
        ),
        "mixed": sum(
            1 for row in with_targets if row["true_positives"] > 0 and row["error_count"] > 0
        ),
        "no_true_positive": sum(1 for row in with_targets if row["true_positives"] == 0),
        "target_empty_with_detections": sum(
            1
            for row in rows
            if row["ground_truth_count"] == 0 and row["thresholded_predictions"] > 0
        ),
    }


def _label(draw: ImageDraw.ImageDraw, point: tuple[float, float], text: str, color) -> None:
    bounds = draw.textbbox(point, text)
    draw.rectangle(bounds, fill=(0, 0, 0))
    draw.text(point, text, fill=color)


def render_overlay(
    image_path: Path,
    truth: dict,
    prediction: dict,
    class_names: dict[int, str],
    output_path: Path,
    score_threshold: float,
) -> None:
    image = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    for box, label in zip(truth["boxes"], truth["labels"], strict=True):
        draw.rectangle(list(box), outline=GROUND_TRUTH_COLOR, width=3)
        _label(
            draw,
            (box[0], max(0.0, box[1] - 12)),
            f"GT {class_names.get(int(label), label)}",
            GROUND_TRUTH_COLOR,
        )
    for box, label, score in zip(
        prediction["boxes"], prediction["labels"], prediction["scores"], strict=True
    ):
        if float(score) < score_threshold:
            continue
        draw.rectangle(list(box), outline=PREDICTION_COLOR, width=3)
        _label(
            draw,
            (box[0], min(image.height - 12.0, box[1] + 2)),
            f"P {class_names.get(int(label), label)} {float(score):.2f}",
            PREDICTION_COLOR,
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)


def diagnose_real_evaluation(
    manifest_path: Path,
    predictions_path: Path,
    output_directory: Path,
    dataset_root: Path | None = None,
    iou_threshold: float = 0.5,
    score_threshold: float = 0.5,
    per_group: int = 12,
    overwrite: bool = False,
) -> dict:
    manifest_path = manifest_path.resolve()
    predictions_path = predictions_path.resolve()
    output_directory = output_directory.resolve()
    summary_path = output_directory / "diagnosis.json"
    if summary_path.exists() and not overwrite:
        raise ValueError(
            f"diagnosis already exists; use a new directory or --overwrite: {output_directory}"
        )

    loaded = load_manifest_ground_truth(manifest_path)
    ground_truth = loaded["ground_truth"]
    class_names = loaded["class_names"]
    images = loaded["images"]
    class_ids = sorted(class_names)
    stored_predictions = json.loads(predictions_path.read_text(encoding="utf-8"))
    # A stored prediction file may cover the whole benchmark while the manifest
    # describes one population of it. Restrict to the population, but require that
    # every image in the population was actually predicted.
    predictions = [
        record for record in stored_predictions if int(record["image_id"]) in images
    ]
    predicted_ids = {int(record["image_id"]) for record in predictions}
    missing = sorted(set(images) - predicted_ids)
    if missing:
        raise ValueError(
            f"{len(missing)} manifest images have no prediction record, first: {missing[:5]}"
        )
    outside_population = len(stored_predictions) - len(predictions)

    aggregate = evaluate_detection_records(
        predictions, ground_truth, class_names, iou_threshold, score_threshold
    )
    slices = build_evaluation_slices(
        predictions, ground_truth, class_names, iou_threshold, score_threshold
    )
    rows = per_frame_records(
        predictions, ground_truth, images, class_ids, iou_threshold, score_threshold
    )
    groups = build_overlay_groups(rows, per_group)
    census = frame_quality_census(rows)

    rendered = 0
    if dataset_root is not None:
        dataset_root = dataset_root.resolve()
        truth_by_id = {int(record["image_id"]): record for record in ground_truth}
        prediction_by_id = {int(record["image_id"]): record for record in predictions}
        for name, group in groups.items():
            for frame in group["frames"]:
                image_id = int(frame["image_id"])
                render_overlay(
                    dataset_root / frame["file_name"],
                    truth_by_id[image_id],
                    prediction_by_id.get(
                        image_id,
                        {"boxes": [], "labels": [], "scores": []},
                    ),
                    class_names,
                    output_directory / "overlays" / frame["overlay"],
                    score_threshold,
                )
                rendered += 1

    compact_aggregate = json.loads(json.dumps(aggregate))
    for record in compact_aggregate["per_class"].values():
        record.pop("pr_curve", None)

    diagnosis = {
        "schema_version": 1,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "predictions": str(predictions_path),
        "predictions_sha256": sha256_file(predictions_path),
        "predicted_images_in_population": len(predictions),
        "prediction_records_outside_population": outside_population,
        "iou_threshold": float(iou_threshold),
        "score_threshold": float(score_threshold),
        "aggregate": compact_aggregate,
        "frame_quality_census": census,
        "slices": slices,
        "overlay_groups": {
            name: {
                "selection_rule": group["selection_rule"],
                "population": group["population"],
                "selected": group["selected"],
                "frames": group["frames"],
            }
            for name, group in groups.items()
        },
        "overlays_rendered": rendered,
    }
    output_directory.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(diagnosis, indent=2) + "\n", encoding="utf-8")
    (output_directory / "per_frame.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    (output_directory / "diagnosis.md").write_text(
        render_markdown(diagnosis), encoding="utf-8"
    )
    return diagnosis


def render_markdown(diagnosis: dict) -> str:
    aggregate = diagnosis["aggregate"]
    census = diagnosis["frame_quality_census"]
    slices = diagnosis["slices"]
    lines = [
        "# Real-benchmark diagnosis",
        "",
        f"Manifest `{diagnosis['manifest_sha256']}`, "
        f"predictions `{diagnosis['predictions_sha256']}`.",
        f"IoU {diagnosis['iou_threshold']}, score {diagnosis['score_threshold']}.",
        "",
        "## Aggregate",
        "",
        f"- mAP@0.5 `{aggregate['map50']}`, precision `{aggregate['precision']}`, "
        f"recall `{aggregate['recall']}`",
        f"- {aggregate['true_positives']} TP / {aggregate['false_positives']} FP / "
        f"{aggregate['false_negatives']} FN",
        "",
        "## Frame quality census",
        "",
        "| Population | Frames |",
        "|---|---:|",
    ]
    for key, value in census.items():
        lines.append(f"| {key.replace('_', ' ')} | {value} |")

    taxonomy = slices["false_positive_taxonomy"]
    lines += [
        "",
        "## Why the false positives happen",
        "",
        "| Category | Count | Share |",
        "|---|---:|---:|",
    ]
    for name, record in taxonomy["categories"].items():
        lines.append(
            f"| {name} | {record['count']} | {record['share_of_false_positives']:.3f} |"
        )

    lines += [
        "",
        "## Behaviour by ground-truth object count",
        "",
        "| Targets in image | Images | Support | Predictions | TP | FP | Precision | Recall |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, group in slices["by_target_count"]["groups"].items():
        recall = "n/a" if group["recall"] is None else f"{group['recall']:.4f}"
        lines.append(
            f"| {key} | {group['images']} | {group['support']} | {group['predictions']} | "
            f"{group['true_positives']} | {group['false_positives']} | "
            f"{group['precision']:.4f} | {recall} |"
        )

    empty = slices["target_empty"]
    lines += [
        "",
        "## Target-empty frames",
        "",
        f"- {empty['images_with_at_least_one_detection']} of {empty['target_empty_images']} "
        f"emit at least one detection",
        f"- {empty['false_detections']} false detections "
        f"({empty['false_detections_per_image']} per empty image)",
        "",
        "## Recall by annotated visibility",
        "",
        "Read the per-class column first: band recall is confounded whenever one class",
        "dominates a band.",
        "",
        "| Band | Support | Matched | Recall | Classes | Class detail |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for name, band in slices["recall_by_visibility"]["bands"].items():
        recall = "n/a" if band["recall"] is None else f"{band['recall']:.4f}"
        detail = "; ".join(
            f"{record['class_name']} {record['matched']}/{record['support']}"
            for record in band["by_class"].values()
        )
        lines.append(
            f"| {name} | {band['support']} | {band['matched']} | {recall} | "
            f"{band['distinct_classes']} | {detail or 'n/a'} |"
        )

    lines += [
        "",
        "## Overlay groups",
        "",
        "| Group | Selection rule | Population | Rendered |",
        "|---|---|---:|---:|",
    ]
    for name, group in diagnosis["overlay_groups"].items():
        lines.append(
            f"| {name} | {group['selection_rule']} | {group['population']} | "
            f"{group['selected']} |"
        )
    return "\n".join(lines) + "\n"
