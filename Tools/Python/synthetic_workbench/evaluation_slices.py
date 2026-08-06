"""Diagnostic slices that expose *where* a detector fails, not only how much.

Aggregate mAP/precision/recall hide the M6 failure modes: an over-confident
cardinality prior, duplicate hypotheses on one physical object, and detections on
frames that contain no target at all. Every function here consumes the same
prediction and ground-truth records used by `detection_metrics` and adds no new
annotation authority.

Matching semantics are deliberately identical to `detection_metrics`: per class,
detections are sorted by descending score and greedily assigned to the
highest-IoU unmatched ground-truth box of the same class. Score thresholding is
applied *after* matching, so a slice is always a subset of the aggregate result.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict

import numpy as np

from synthetic_workbench.detection_metrics import box_iou_xyxy


SIZE_BANDS = (
    ("small", 0.0, 32.0 * 32.0),
    ("medium", 32.0 * 32.0, 96.0 * 96.0),
    ("large", 96.0 * 96.0, math.inf),
)

VISIBILITY_BANDS = (
    ("heavily_occluded_0_25", 0.0, 0.25),
    ("occluded_25_50", 0.25, 0.50),
    ("partially_visible_50_75", 0.50, 0.75),
    ("mostly_visible_75_100", 0.75, math.inf),
)

BACKGROUND_KEY = "background"


def _truth_index(ground_truth: list[dict]) -> dict[int, dict]:
    indexed: dict[int, dict] = {}
    for record in ground_truth:
        image_id = int(record["image_id"])
        boxes = np.asarray(record["boxes"], dtype=np.float64).reshape(-1, 4)
        labels = np.asarray(record["labels"], dtype=np.int64)
        if len(boxes) != len(labels):
            raise ValueError(f"image {image_id}: boxes/labels length mismatch")
        visibility = record.get("visibility")
        if visibility is None:
            visibility_values = [None] * len(labels)
        else:
            visibility_values = [float(value) for value in visibility]
            if len(visibility_values) != len(labels):
                raise ValueError(f"image {image_id}: visibility length mismatch")
        areas = record.get("areas")
        if areas is None:
            area_values = [
                float(max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])) for box in boxes
            ]
        else:
            area_values = [float(value) for value in areas]
            if len(area_values) != len(labels):
                raise ValueError(f"image {image_id}: areas length mismatch")
        indexed[image_id] = {
            "boxes": boxes,
            "labels": labels,
            "visibility": visibility_values,
            "areas": area_values,
        }
    return indexed


def analyze_detections(
    predictions: list[dict],
    ground_truth: list[dict],
    class_ids: list[int],
    iou_threshold: float = 0.5,
) -> dict:
    """Single matching pass producing per-detection and per-instance records.

    Every slice below is derived from this result, so all slices agree with each
    other and with the aggregate metric by construction.
    """
    class_ids = [int(value) for value in class_ids]
    truth = _truth_index(ground_truth)
    known_images = set(truth)

    instances: list[dict] = []
    instance_lookup: dict[tuple[int, int], int] = {}
    for image_id in sorted(truth):
        record = truth[image_id]
        for position, label in enumerate(record["labels"]):
            instance_lookup[(image_id, position)] = len(instances)
            instances.append(
                {
                    "image_id": image_id,
                    "position": position,
                    "class_id": int(label),
                    "visibility": record["visibility"][position],
                    "area": record["areas"][position],
                    "matched_detection": None,
                }
            )

    by_class: dict[int, list[dict]] = defaultdict(list)
    registered = set(class_ids)
    discarded_outside_class_set = 0
    discarded_classes: Counter[int] = Counter()
    for record in predictions:
        image_id = int(record["image_id"])
        if image_id not in known_images:
            raise ValueError(f"prediction references unknown image_id {image_id}")
        boxes = np.asarray(record["boxes"], dtype=np.float64).reshape(-1, 4)
        labels = np.asarray(record["labels"], dtype=np.int64)
        scores = np.asarray(record["scores"], dtype=np.float64)
        for box, label, score in zip(boxes, labels, scores, strict=True):
            # A model trained on more classes than the protocol scores is evaluated by
            # discarding its out-of-protocol predictions. That is the intended
            # semantic, but it is counted rather than silent so the five-class
            # protocol stays auditable against a twenty-one-class checkpoint.
            if int(label) not in registered:
                discarded_outside_class_set += 1
                discarded_classes[int(label)] += 1
                continue
            by_class[int(label)].append(
                {"image_id": image_id, "box": box, "score": float(score)}
            )

    detections: list[dict] = []
    for class_id in class_ids:
        taken: dict[int, np.ndarray] = {}
        candidates = sorted(by_class.get(class_id, []), key=lambda item: -item["score"])
        for candidate in candidates:
            image_id = candidate["image_id"]
            record = truth[image_id]
            same_class = np.where(record["labels"] == class_id)[0]
            if image_id not in taken:
                taken[image_id] = np.zeros(len(record["labels"]), dtype=bool)

            all_ious = (
                box_iou_xyxy(candidate["box"].reshape(1, 4), record["boxes"])[0]
                if len(record["boxes"])
                else np.zeros(0)
            )
            same_ious = all_ious[same_class] if len(same_class) else np.zeros(0)
            best_same_iou = float(same_ious.max()) if len(same_ious) else 0.0
            if len(all_ious):
                best_any_position = int(np.argmax(all_ious))
                best_any_iou = float(all_ious[best_any_position])
                best_any_class = int(record["labels"][best_any_position])
            else:
                best_any_iou, best_any_class = 0.0, None

            matched_position = None
            if len(same_ious):
                order = same_class[np.argsort(-same_ious)]
                for position in order:
                    if all_ious[position] < iou_threshold:
                        break
                    if not taken[image_id][position]:
                        matched_position = int(position)
                        taken[image_id][position] = True
                        break

            detection = {
                "index": len(detections),
                "image_id": image_id,
                "class_id": class_id,
                "score": candidate["score"],
                "box": candidate["box"],
                "matched": matched_position is not None,
                "truth_position": matched_position,
                "best_same_class_iou": best_same_iou,
                "best_any_iou": best_any_iou,
                "best_any_class": best_any_class,
            }
            if matched_position is not None:
                instance = instances[instance_lookup[(image_id, matched_position)]]
                instance["matched_detection"] = detection["index"]
            detections.append(detection)

    return {
        "iou_threshold": float(iou_threshold),
        "class_ids": class_ids,
        "detections": detections,
        "instances": instances,
        "truth": truth,
        "discarded_outside_class_set": discarded_outside_class_set,
        "discarded_class_histogram": {
            str(class_id): count for class_id, count in sorted(discarded_classes.items())
        },
    }


def _thresholded(analysis: dict, score_threshold: float) -> list[dict]:
    return [
        detection
        for detection in analysis["detections"]
        if detection["score"] >= score_threshold
    ]


def _counts(true_positives: int, false_positives: int, support: int) -> dict:
    predicted = true_positives + false_positives
    return {
        "support": support,
        "predictions": predicted,
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": support - true_positives,
        "precision": round(true_positives / predicted, 6) if predicted else 0.0,
        "recall": round(true_positives / support, 6) if support else None,
    }


def slice_by_target_count(analysis: dict, score_threshold: float = 0.5) -> dict:
    """Group images by how many ground-truth targets they contain.

    A detector trained only on fixed three-object scenes carries a cardinality
    prior; this slice makes that prior measurable.
    """
    per_image_support: Counter[int] = Counter()
    for instance in analysis["instances"]:
        per_image_support[instance["image_id"]] += 1
    image_count = {image_id: per_image_support.get(image_id, 0) for image_id in analysis["truth"]}

    groups: dict[str, dict] = {}
    for image_id, count in image_count.items():
        key = "4_or_more" if count >= 4 else str(count)
        group = groups.setdefault(
            key, {"images": 0, "tp": 0, "fp": 0, "support": 0, "predictions": 0}
        )
        group["images"] += 1
        group["support"] += count

    for detection in _thresholded(analysis, score_threshold):
        count = image_count[detection["image_id"]]
        key = "4_or_more" if count >= 4 else str(count)
        group = groups[key]
        group["predictions"] += 1
        if detection["matched"]:
            group["tp"] += 1
        else:
            group["fp"] += 1

    def sort_key(item: tuple[str, dict]) -> tuple[int, str]:
        return (99, item[0]) if item[0] == "4_or_more" else (int(item[0]), item[0])

    return {
        "score_threshold": float(score_threshold),
        "groups": {
            key: {
                "images": group["images"],
                **_counts(group["tp"], group["fp"], group["support"]),
                "predictions_per_image": round(group["predictions"] / group["images"], 4)
                if group["images"]
                else 0.0,
            }
            for key, group in sorted(groups.items(), key=sort_key)
        },
    }


def target_empty_report(
    analysis: dict,
    class_names: dict[int, str],
    score_threshold: float = 0.5,
) -> dict:
    """Behaviour on frames that contain no target of any registered class."""
    with_targets = {instance["image_id"] for instance in analysis["instances"]}
    empty_images = sorted(set(analysis["truth"]) - with_targets)
    empty_set = set(empty_images)

    per_image: Counter[int] = Counter()
    per_class: Counter[int] = Counter()
    scores: list[float] = []
    for detection in _thresholded(analysis, score_threshold):
        if detection["image_id"] in empty_set:
            per_image[detection["image_id"]] += 1
            per_class[detection["class_id"]] += 1
            scores.append(detection["score"])

    total = int(sum(per_image.values()))
    return {
        "score_threshold": float(score_threshold),
        "target_empty_images": len(empty_images),
        "images_with_at_least_one_detection": len(per_image),
        "clean_images": len(empty_images) - len(per_image),
        "false_detections": total,
        "false_detections_per_image": round(total / len(empty_images), 4)
        if empty_images
        else 0.0,
        "maximum_false_detections_in_one_image": max(per_image.values()) if per_image else 0,
        "by_predicted_class": {
            str(class_id): {
                "class_name": class_names.get(class_id, str(class_id)),
                "false_detections": per_class.get(class_id, 0),
            }
            for class_id in analysis["class_ids"]
        },
        "score_summary": {
            "mean": round(float(np.mean(scores)), 6) if scores else None,
            "maximum": round(float(np.max(scores)), 6) if scores else None,
        },
    }


def false_positive_taxonomy(
    analysis: dict,
    class_names: dict[int, str],
    score_threshold: float = 0.5,
    fragment_iou_floor: float = 0.1,
) -> dict:
    """Classify every false positive by *why* it is wrong.

    Categories are evaluated in order and are mutually exclusive:
    `duplicate` (correct object, already claimed by a higher-scoring detection),
    `fragment` (same class, partial overlap below the IoU threshold),
    `wrong_class` (well localized on an object of another class), and
    `background` (no meaningful overlap with any annotated object).
    """
    if not 0.0 <= fragment_iou_floor <= analysis["iou_threshold"]:
        raise ValueError("fragment_iou_floor must lie in [0, iou_threshold]")
    categories = ("duplicate", "fragment", "wrong_class", "background")
    overall: Counter[str] = Counter()
    per_class: dict[int, Counter[str]] = {
        class_id: Counter() for class_id in analysis["class_ids"]
    }
    true_positives = 0
    for detection in _thresholded(analysis, score_threshold):
        if detection["matched"]:
            true_positives += 1
            continue
        if detection["best_same_class_iou"] >= analysis["iou_threshold"]:
            category = "duplicate"
        elif detection["best_same_class_iou"] >= fragment_iou_floor:
            category = "fragment"
        elif (
            detection["best_any_iou"] >= analysis["iou_threshold"]
            and detection["best_any_class"] != detection["class_id"]
        ):
            category = "wrong_class"
        else:
            category = "background"
        overall[category] += 1
        per_class[detection["class_id"]][category] += 1

    total = int(sum(overall.values()))
    return {
        "score_threshold": float(score_threshold),
        "fragment_iou_floor": float(fragment_iou_floor),
        "true_positives": true_positives,
        "false_positives": total,
        "categories": {
            name: {
                "count": overall.get(name, 0),
                "share_of_false_positives": round(overall.get(name, 0) / total, 6)
                if total
                else 0.0,
            }
            for name in categories
        },
        "per_class": {
            str(class_id): {
                "class_name": class_names.get(class_id, str(class_id)),
                **{name: per_class[class_id].get(name, 0) for name in categories},
            }
            for class_id in analysis["class_ids"]
        },
    }


def _band_recall(
    analysis: dict,
    bands: tuple[tuple[str, float, float], ...],
    value_key: str,
    score_threshold: float,
    class_names: dict[int, str] | None = None,
) -> dict:
    """Recall per band, always broken down by class.

    The aggregate band recall is confounded whenever class composition varies
    across bands: on the real YCB-V set the 25-50% visibility band is 38/39
    cracker box, the detector's strongest class, which makes occluded recall look
    higher than unoccluded recall. The per-class breakdown is therefore part of
    the result rather than an optional extra.
    """
    matched_at_threshold = {
        detection["index"]
        for detection in _thresholded(analysis, score_threshold)
        if detection["matched"]
    }
    names = class_names or {}
    result: dict[str, dict] = {
        name: {"support": 0, "matched": 0, "by_class": defaultdict(lambda: [0, 0])}
        for name, _, _ in bands
    }
    unknown = 0
    for instance in analysis["instances"]:
        value = instance[value_key]
        if value is None:
            unknown += 1
            continue
        for name, low, high in bands:
            if low <= value < high:  # the final band uses an infinite upper bound
                record = result[name]
                hit = instance["matched_detection"] in matched_at_threshold
                record["support"] += 1
                record["by_class"][instance["class_id"]][0] += 1
                if hit:
                    record["matched"] += 1
                    record["by_class"][instance["class_id"]][1] += 1
                break

    def describe(record: dict) -> dict:
        return {
            "support": record["support"],
            "matched": record["matched"],
            "recall": round(record["matched"] / record["support"], 6)
            if record["support"]
            else None,
            "distinct_classes": len(record["by_class"]),
            "by_class": {
                str(class_id): {
                    "class_name": names.get(class_id, str(class_id)),
                    "support": support,
                    "matched": matched,
                    "recall": round(matched / support, 6) if support else None,
                }
                for class_id, (support, matched) in sorted(record["by_class"].items())
            },
        }

    return {
        "score_threshold": float(score_threshold),
        "instances_without_value": unknown,
        "bands": {name: describe(record) for name, record in result.items()},
    }


def recall_by_visibility(
    analysis: dict,
    score_threshold: float = 0.5,
    class_names: dict[int, str] | None = None,
) -> dict:
    """Recall grouped by annotated visible fraction; requires `visibility` in truth."""
    return _band_recall(analysis, VISIBILITY_BANDS, "visibility", score_threshold, class_names)


def recall_by_size(
    analysis: dict,
    score_threshold: float = 0.5,
    class_names: dict[int, str] | None = None,
) -> dict:
    """Recall grouped by COCO-style object area bands."""
    return _band_recall(analysis, SIZE_BANDS, "area", score_threshold, class_names)


def class_confusion(
    analysis: dict,
    class_names: dict[int, str],
    score_threshold: float = 0.5,
) -> dict:
    """Confusion between true and predicted class, including both background rows.

    An unmatched instance is attributed to the best-overlapping thresholded
    detection of another class when one exists, otherwise to background.
    """
    thresholded = {detection["index"] for detection in _thresholded(analysis, score_threshold)}
    keys = [str(class_id) for class_id in analysis["class_ids"]] + [BACKGROUND_KEY]
    matrix = {row: {column: 0 for column in keys} for row in keys}

    unmatched_by_image: dict[int, list[dict]] = defaultdict(list)
    for detection in analysis["detections"]:
        if detection["index"] in thresholded and not detection["matched"]:
            unmatched_by_image[detection["image_id"]].append(detection)

    consumed: set[int] = set()
    for instance in analysis["instances"]:
        row = str(instance["class_id"])
        if instance["matched_detection"] in thresholded:
            matrix[row][row] += 1
            continue
        box = analysis["truth"][instance["image_id"]]["boxes"][instance["position"]]
        best_detection, best_iou = None, 0.0
        for detection in unmatched_by_image.get(instance["image_id"], []):
            if detection["class_id"] == instance["class_id"] or detection["index"] in consumed:
                continue
            iou = float(
                box_iou_xyxy(box.reshape(1, 4), detection["box"].reshape(1, 4))[0][0]
            )
            if iou >= analysis["iou_threshold"] and iou > best_iou:
                best_detection, best_iou = detection, iou
        if best_detection is None:
            matrix[row][BACKGROUND_KEY] += 1
        else:
            consumed.add(best_detection["index"])
            matrix[row][str(best_detection["class_id"])] += 1

    for detections in unmatched_by_image.values():
        for detection in detections:
            if detection["index"] not in consumed:
                matrix[BACKGROUND_KEY][str(detection["class_id"])] += 1

    return {
        "score_threshold": float(score_threshold),
        "labels": {
            str(class_id): class_names.get(class_id, str(class_id))
            for class_id in analysis["class_ids"]
        },
        "matrix": matrix,
    }


def calibration_by_class(
    analysis: dict,
    class_names: dict[int, str],
    bins: int = 10,
) -> dict:
    """Reliability of the confidence score: predicted confidence versus hit rate.

    A well-calibrated detector whose score is 0.8 should be right about 80% of the
    time. Expected calibration error (ECE) is the support-weighted mean absolute
    gap across bins.
    """
    if bins <= 0:
        raise ValueError("bins must be positive")
    edges = np.linspace(0.0, 1.0, bins + 1)

    def build(detections: list[dict]) -> dict:
        records = []
        gaps, weights = [], []
        for index in range(bins):
            low, high = float(edges[index]), float(edges[index + 1])
            selected = [
                detection
                for detection in detections
                if (low <= detection["score"] < high)
                or (index == bins - 1 and detection["score"] == 1.0)
            ]
            if not selected:
                records.append(
                    {"bin_low": round(low, 4), "bin_high": round(high, 4), "count": 0,
                     "mean_score": None, "hit_rate": None, "gap": None}
                )
                continue
            mean_score = float(np.mean([item["score"] for item in selected]))
            hit_rate = float(np.mean([1.0 if item["matched"] else 0.0 for item in selected]))
            records.append(
                {
                    "bin_low": round(low, 4),
                    "bin_high": round(high, 4),
                    "count": len(selected),
                    "mean_score": round(mean_score, 6),
                    "hit_rate": round(hit_rate, 6),
                    "gap": round(mean_score - hit_rate, 6),
                }
            )
            gaps.append(abs(mean_score - hit_rate))
            weights.append(len(selected))
        total = int(sum(weights))
        ece = float(np.average(gaps, weights=weights)) if total else None
        return {
            "detections": len(detections),
            "expected_calibration_error": round(ece, 6) if ece is not None else None,
            "bins": records,
        }

    per_class = {
        str(class_id): {
            "class_name": class_names.get(class_id, str(class_id)),
            **build(
                [d for d in analysis["detections"] if d["class_id"] == class_id]
            ),
        }
        for class_id in analysis["class_ids"]
    }
    return {"overall": build(analysis["detections"]), "per_class": per_class}


def build_evaluation_slices(
    predictions: list[dict],
    ground_truth: list[dict],
    class_names: dict[int, str],
    iou_threshold: float = 0.5,
    score_threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Every diagnostic slice from one matching pass."""
    class_ids = sorted(int(value) for value in class_names)
    analysis = analyze_detections(predictions, ground_truth, class_ids, iou_threshold)
    return {
        "iou_threshold": float(iou_threshold),
        "score_threshold": float(score_threshold),
        "image_count": len(analysis["truth"]),
        "instance_count": len(analysis["instances"]),
        "detection_count": len(analysis["detections"]),
        "protocol_class_ids": analysis["class_ids"],
        "discarded_outside_class_set": analysis["discarded_outside_class_set"],
        "discarded_class_histogram": analysis["discarded_class_histogram"],
        "by_target_count": slice_by_target_count(analysis, score_threshold),
        "target_empty": target_empty_report(analysis, class_names, score_threshold),
        "false_positive_taxonomy": false_positive_taxonomy(
            analysis, class_names, score_threshold
        ),
        "recall_by_visibility": recall_by_visibility(analysis, score_threshold, class_names),
        "recall_by_size": recall_by_size(analysis, score_threshold, class_names),
        "class_confusion": class_confusion(analysis, class_names, score_threshold),
        "calibration": calibration_by_class(analysis, class_names, calibration_bins),
    }
