from __future__ import annotations

import math
import statistics
from collections import defaultdict

import numpy as np


def box_iou_xyxy(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    first = np.asarray(first, dtype=np.float64).reshape(-1, 4)
    second = np.asarray(second, dtype=np.float64).reshape(-1, 4)
    if len(first) == 0 or len(second) == 0:
        return np.zeros((len(first), len(second)), dtype=np.float64)
    top_left = np.maximum(first[:, None, :2], second[None, :, :2])
    bottom_right = np.minimum(first[:, None, 2:], second[None, :, 2:])
    intersection = np.prod(np.clip(bottom_right - top_left, 0.0, None), axis=2)
    first_area = np.prod(np.clip(first[:, 2:] - first[:, :2], 0.0, None), axis=1)
    second_area = np.prod(
        np.clip(second[:, 2:] - second[:, :2], 0.0, None), axis=1
    )
    union = first_area[:, None] + second_area[None, :] - intersection
    return np.divide(
        intersection,
        union,
        out=np.zeros_like(intersection),
        where=union > 0,
    )


def interpolated_ap(recall: np.ndarray, precision: np.ndarray) -> float:
    recall = np.asarray(recall, dtype=np.float64)
    precision = np.asarray(precision, dtype=np.float64)
    padded_recall = np.concatenate(([0.0], recall, [1.0]))
    padded_precision = np.concatenate(([0.0], precision, [0.0]))
    padded_precision = np.maximum.accumulate(padded_precision[::-1])[::-1]
    changed = np.where(padded_recall[1:] != padded_recall[:-1])[0]
    return float(
        np.sum(
            (padded_recall[changed + 1] - padded_recall[changed])
            * padded_precision[changed + 1]
        )
    )


def evaluate_detection_records(
    predictions: list[dict],
    ground_truth: list[dict],
    class_names: dict[int, str],
    iou_threshold: float = 0.5,
    score_threshold: float = 0.5,
) -> dict:
    truth_by_class_image: dict[int, dict[int, np.ndarray]] = defaultdict(dict)
    for record in ground_truth:
        image_id = int(record["image_id"])
        boxes = np.asarray(record["boxes"], dtype=np.float64).reshape(-1, 4)
        labels = np.asarray(record["labels"], dtype=np.int64)
        for class_id in class_names:
            truth_by_class_image[class_id][image_id] = boxes[labels == class_id]

    prediction_by_class: dict[int, list[tuple[float, int, np.ndarray]]] = defaultdict(
        list
    )
    for record in predictions:
        image_id = int(record["image_id"])
        boxes = np.asarray(record["boxes"], dtype=np.float64).reshape(-1, 4)
        labels = np.asarray(record["labels"], dtype=np.int64)
        scores = np.asarray(record["scores"], dtype=np.float64)
        for box, label, score in zip(boxes, labels, scores, strict=True):
            prediction_by_class[int(label)].append((float(score), image_id, box))

    per_class: dict[str, dict] = {}
    average_precisions: list[float] = []
    global_tp = 0
    global_fp = 0
    global_support = 0
    for class_id, class_name in sorted(class_names.items()):
        truths = truth_by_class_image[class_id]
        support = sum(len(boxes) for boxes in truths.values())
        global_support += support
        matched = {
            image_id: np.zeros(len(boxes), dtype=bool) for image_id, boxes in truths.items()
        }
        detections = sorted(
            prediction_by_class.get(class_id, []), key=lambda item: item[0], reverse=True
        )
        true_positive = np.zeros(len(detections), dtype=np.float64)
        false_positive = np.zeros(len(detections), dtype=np.float64)
        for index, (_, image_id, predicted_box) in enumerate(detections):
            candidate_boxes = truths.get(image_id, np.empty((0, 4)))
            if len(candidate_boxes) == 0:
                false_positive[index] = 1.0
                continue
            ious = box_iou_xyxy(predicted_box.reshape(1, 4), candidate_boxes)[0]
            best_index = int(np.argmax(ious))
            if ious[best_index] >= iou_threshold and not matched[image_id][best_index]:
                true_positive[index] = 1.0
                matched[image_id][best_index] = True
            else:
                false_positive[index] = 1.0

        cumulative_tp = np.cumsum(true_positive)
        cumulative_fp = np.cumsum(false_positive)
        recall = cumulative_tp / support if support else np.zeros_like(cumulative_tp)
        precision = np.divide(
            cumulative_tp,
            cumulative_tp + cumulative_fp,
            out=np.zeros_like(cumulative_tp),
            where=(cumulative_tp + cumulative_fp) > 0,
        )
        ap50 = interpolated_ap(recall, precision) if support else math.nan
        threshold_count = sum(score >= score_threshold for score, _, _ in detections)
        threshold_tp = int(true_positive[:threshold_count].sum())
        threshold_fp = int(false_positive[:threshold_count].sum())
        threshold_fn = support - threshold_tp
        threshold_precision = (
            threshold_tp / (threshold_tp + threshold_fp)
            if threshold_tp + threshold_fp
            else 0.0
        )
        threshold_recall = threshold_tp / support if support else 0.0
        global_tp += threshold_tp
        global_fp += threshold_fp
        per_class[str(class_id)] = {
            "class_name": class_name,
            "support": support,
            "detections": len(detections),
            "ap50": round(ap50, 6) if not math.isnan(ap50) else None,
            "precision_at_score_threshold": round(threshold_precision, 6),
            "recall_at_score_threshold": round(threshold_recall, 6),
            "false_negatives_at_score_threshold": threshold_fn,
            "pr_curve": {
                "recall": recall.tolist(),
                "precision": precision.tolist(),
            },
        }
        if not math.isnan(ap50):
            average_precisions.append(ap50)

    global_precision = global_tp / (global_tp + global_fp) if global_tp + global_fp else 0.0
    global_recall = global_tp / global_support if global_support else 0.0
    return {
        "iou_threshold": iou_threshold,
        "score_threshold": score_threshold,
        "map50": round(statistics.mean(average_precisions), 6),
        "precision": round(global_precision, 6),
        "recall": round(global_recall, 6),
        "true_positives": global_tp,
        "false_positives": global_fp,
        "false_negatives": global_support - global_tp,
        "per_class": per_class,
    }


def per_image_detection_errors(
    prediction: dict,
    truth: dict,
    class_ids: list[int],
    iou_threshold: float = 0.5,
    score_threshold: float = 0.5,
) -> dict[str, int]:
    predicted_boxes = np.asarray(prediction["boxes"], dtype=np.float64).reshape(-1, 4)
    predicted_labels = np.asarray(prediction["labels"], dtype=np.int64)
    predicted_scores = np.asarray(prediction["scores"], dtype=np.float64)
    truth_boxes = np.asarray(truth["boxes"], dtype=np.float64).reshape(-1, 4)
    truth_labels = np.asarray(truth["labels"], dtype=np.int64)
    true_positives = 0
    false_positives = 0
    false_negatives = 0
    for class_id in class_ids:
        class_truth = truth_boxes[truth_labels == class_id]
        matched = np.zeros(len(class_truth), dtype=bool)
        prediction_indices = np.where(
            (predicted_labels == class_id) & (predicted_scores >= score_threshold)
        )[0]
        prediction_indices = prediction_indices[
            np.argsort(predicted_scores[prediction_indices])[::-1]
        ]
        for prediction_index in prediction_indices:
            if len(class_truth) == 0:
                false_positives += 1
                continue
            overlaps = box_iou_xyxy(
                predicted_boxes[prediction_index].reshape(1, 4), class_truth
            )[0]
            best_index = int(np.argmax(overlaps))
            if overlaps[best_index] >= iou_threshold and not matched[best_index]:
                matched[best_index] = True
                true_positives += 1
            else:
                false_positives += 1
        false_negatives += int((~matched).sum())
    return {
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }
