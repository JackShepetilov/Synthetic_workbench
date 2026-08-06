from __future__ import annotations

import unittest

from synthetic_workbench.detection_metrics import evaluate_detection_records
from synthetic_workbench.evaluation_slices import (
    analyze_detections,
    build_evaluation_slices,
    calibration_by_class,
    class_confusion,
    false_positive_taxonomy,
    recall_by_size,
    recall_by_visibility,
    slice_by_target_count,
    target_empty_report,
)


CLASS_NAMES = {1: "one", 2: "two"}


def taxonomy_fixture() -> tuple[list[dict], list[dict]]:
    """One image containing exactly one example of every failure category."""
    truth = [
        {
            "image_id": 1,
            "boxes": [[0, 0, 20, 20], [100, 100, 140, 140]],
            "labels": [1, 2],
        }
    ]
    predictions = [
        {
            "image_id": 1,
            "boxes": [
                [0, 0, 20, 20],        # exact hit -> true positive
                [1, 1, 19, 19],        # IoU 0.81 with a claimed box -> duplicate
                [0, 0, 20, 8],         # IoU 0.40 with the same box -> fragment
                [100, 100, 140, 140],  # perfectly on the class-2 object -> wrong_class
                [300, 300, 320, 320],  # nothing there -> background
            ],
            "labels": [1, 1, 1, 1, 1],
            "scores": [0.9, 0.8, 0.7, 0.6, 0.55],
        }
    ]
    return predictions, truth


class AnalyzeDetectionTests(unittest.TestCase):
    def test_only_the_highest_scoring_overlap_is_matched(self) -> None:
        predictions, truth = taxonomy_fixture()
        analysis = analyze_detections(predictions, truth, [1, 2])
        matched = [detection["matched"] for detection in analysis["detections"]]
        self.assertEqual(matched, [True, False, False, False, False])
        self.assertEqual(analysis["detections"][0]["truth_position"], 0)
        self.assertEqual(len(analysis["instances"]), 2)
        self.assertIsNone(analysis["instances"][1]["matched_detection"])

    def test_out_of_protocol_predictions_are_counted_not_silently_dropped(self) -> None:
        """A 21-class checkpoint scored under the frozen five-class protocol."""
        truth = [{"image_id": 1, "boxes": [[0, 0, 20, 20]], "labels": [1]}]
        predictions = [
            {
                "image_id": 1,
                "boxes": [[0, 0, 20, 20], [50, 50, 70, 70], [80, 80, 90, 90]],
                "labels": [1, 12, 12],
                "scores": [0.9, 0.8, 0.7],
            }
        ]
        analysis = analyze_detections(predictions, truth, [1, 2])
        self.assertEqual(len(analysis["detections"]), 1)
        self.assertEqual(analysis["discarded_outside_class_set"], 2)
        self.assertEqual(analysis["discarded_class_histogram"], {"12": 2})

        slices = build_evaluation_slices(predictions, truth, {1: "one", 2: "two"})
        self.assertEqual(slices["discarded_outside_class_set"], 2)
        self.assertEqual(slices["protocol_class_ids"], [1, 2])
        # The discarded secondary detections must not become false positives.
        self.assertEqual(slices["false_positive_taxonomy"]["false_positives"], 0)
        self.assertEqual(slices["false_positive_taxonomy"]["true_positives"], 1)

    def test_unknown_image_id_is_rejected(self) -> None:
        truth = [{"image_id": 1, "boxes": [], "labels": []}]
        predictions = [{"image_id": 9, "boxes": [[0, 0, 1, 1]], "labels": [1], "scores": [0.9]}]
        with self.assertRaises(ValueError):
            analyze_detections(predictions, truth, [1])


class FalsePositiveTaxonomyTests(unittest.TestCase):
    def test_every_category_is_identified_once(self) -> None:
        predictions, truth = taxonomy_fixture()
        analysis = analyze_detections(predictions, truth, [1, 2])
        report = false_positive_taxonomy(analysis, CLASS_NAMES, score_threshold=0.5)
        counts = {name: record["count"] for name, record in report["categories"].items()}
        self.assertEqual(
            counts, {"duplicate": 1, "fragment": 1, "wrong_class": 1, "background": 1}
        )
        self.assertEqual(report["true_positives"], 1)
        self.assertEqual(report["false_positives"], 4)

    def test_taxonomy_totals_agree_with_the_aggregate_metric(self) -> None:
        predictions, truth = taxonomy_fixture()
        aggregate = evaluate_detection_records(
            predictions, truth, CLASS_NAMES, iou_threshold=0.5, score_threshold=0.5
        )
        analysis = analyze_detections(predictions, truth, [1, 2])
        report = false_positive_taxonomy(analysis, CLASS_NAMES, score_threshold=0.5)
        self.assertEqual(report["true_positives"], aggregate["true_positives"])
        self.assertEqual(report["false_positives"], aggregate["false_positives"])

    def test_invalid_fragment_floor_is_rejected(self) -> None:
        predictions, truth = taxonomy_fixture()
        analysis = analyze_detections(predictions, truth, [1, 2])
        with self.assertRaises(ValueError):
            false_positive_taxonomy(analysis, CLASS_NAMES, fragment_iou_floor=0.9)


class TargetCountTests(unittest.TestCase):
    def test_images_are_grouped_by_ground_truth_count(self) -> None:
        truth = [
            {"image_id": 1, "boxes": [], "labels": []},
            {"image_id": 2, "boxes": [[0, 0, 10, 10]], "labels": [1]},
            {"image_id": 3, "boxes": [[0, 0, 10, 10], [50, 50, 60, 60]], "labels": [1, 1]},
        ]
        predictions = [
            {"image_id": 1, "boxes": [[5, 5, 9, 9]], "labels": [1], "scores": [0.9]},
            {"image_id": 2, "boxes": [[0, 0, 10, 10]], "labels": [1], "scores": [0.9]},
            {
                "image_id": 3,
                "boxes": [[0, 0, 10, 10], [50, 50, 60, 60]],
                "labels": [1, 1],
                "scores": [0.9, 0.8],
            },
        ]
        analysis = analyze_detections(predictions, truth, [1])
        groups = slice_by_target_count(analysis, score_threshold=0.5)["groups"]
        self.assertEqual(groups["0"]["images"], 1)
        self.assertEqual(groups["0"]["false_positives"], 1)
        self.assertIsNone(groups["0"]["recall"])
        self.assertEqual(groups["1"]["true_positives"], 1)
        self.assertEqual(groups["2"]["true_positives"], 2)
        self.assertEqual(groups["2"]["predictions_per_image"], 2.0)

    def test_four_or_more_targets_share_one_group(self) -> None:
        boxes = [[index * 20, 0, index * 20 + 10, 10] for index in range(5)]
        truth = [{"image_id": 1, "boxes": boxes, "labels": [1] * 5}]
        analysis = analyze_detections([], truth, [1])
        groups = slice_by_target_count(analysis)["groups"]
        self.assertEqual(list(groups), ["4_or_more"])
        self.assertEqual(groups["4_or_more"]["support"], 5)


class TargetEmptyTests(unittest.TestCase):
    def test_detections_on_empty_frames_are_counted(self) -> None:
        truth = [
            {"image_id": 1, "boxes": [], "labels": []},
            {"image_id": 2, "boxes": [], "labels": []},
            {"image_id": 3, "boxes": [[0, 0, 10, 10]], "labels": [1]},
        ]
        predictions = [
            {"image_id": 1, "boxes": [[0, 0, 5, 5], [8, 8, 9, 9]], "labels": [1, 2],
             "scores": [0.9, 0.7]},
            {"image_id": 2, "boxes": [], "labels": [], "scores": []},
            {"image_id": 3, "boxes": [[0, 0, 10, 10]], "labels": [1], "scores": [0.95]},
        ]
        analysis = analyze_detections(predictions, truth, [1, 2])
        report = target_empty_report(analysis, CLASS_NAMES, score_threshold=0.5)
        self.assertEqual(report["target_empty_images"], 2)
        self.assertEqual(report["images_with_at_least_one_detection"], 1)
        self.assertEqual(report["clean_images"], 1)
        self.assertEqual(report["false_detections"], 2)
        self.assertEqual(report["false_detections_per_image"], 1.0)
        self.assertEqual(report["by_predicted_class"]["1"]["false_detections"], 1)
        self.assertEqual(report["by_predicted_class"]["2"]["false_detections"], 1)

    def test_score_threshold_excludes_weak_detections(self) -> None:
        truth = [{"image_id": 1, "boxes": [], "labels": []}]
        predictions = [
            {"image_id": 1, "boxes": [[0, 0, 5, 5]], "labels": [1], "scores": [0.3]}
        ]
        analysis = analyze_detections(predictions, truth, [1])
        report = target_empty_report(analysis, CLASS_NAMES, score_threshold=0.5)
        self.assertEqual(report["false_detections"], 0)
        self.assertEqual(report["clean_images"], 1)


class BandRecallTests(unittest.TestCase):
    def test_recall_is_reported_per_visibility_band(self) -> None:
        truth = [
            {
                "image_id": 1,
                "boxes": [[0, 0, 40, 40], [100, 100, 140, 140]],
                "labels": [1, 1],
                "visibility": [0.9, 0.2],
            }
        ]
        predictions = [
            {"image_id": 1, "boxes": [[0, 0, 40, 40]], "labels": [1], "scores": [0.9]}
        ]
        analysis = analyze_detections(predictions, truth, [1])
        bands = recall_by_visibility(analysis)["bands"]
        self.assertEqual(bands["mostly_visible_75_100"]["recall"], 1.0)
        self.assertEqual(bands["heavily_occluded_0_25"]["recall"], 0.0)
        self.assertIsNone(bands["occluded_25_50"]["recall"])

    def test_band_recall_exposes_class_composition(self) -> None:
        """An easy class concentrated in one band must not read as band difficulty."""
        truth = [
            {
                "image_id": 1,
                "boxes": [[0, 0, 40, 40], [100, 100, 140, 140], [200, 200, 240, 240]],
                "labels": [1, 2, 2],
                "visibility": [0.3, 0.3, 0.9],
            }
        ]
        predictions = [
            {
                "image_id": 1,
                "boxes": [[0, 0, 40, 40], [100, 100, 140, 140]],
                "labels": [1, 2],
                "scores": [0.9, 0.9],
            }
        ]
        analysis = analyze_detections(predictions, truth, [1, 2])
        bands = recall_by_visibility(analysis, class_names=CLASS_NAMES)["bands"]
        occluded = bands["occluded_25_50"]
        self.assertEqual(occluded["recall"], 1.0)
        self.assertEqual(occluded["distinct_classes"], 2)
        self.assertEqual(occluded["by_class"]["1"]["class_name"], "one")
        self.assertEqual(occluded["by_class"]["1"]["recall"], 1.0)
        self.assertEqual(occluded["by_class"]["2"]["recall"], 1.0)
        self.assertEqual(bands["mostly_visible_75_100"]["distinct_classes"], 1)
        self.assertEqual(bands["mostly_visible_75_100"]["recall"], 0.0)

    def test_missing_visibility_is_reported_not_guessed(self) -> None:
        truth = [{"image_id": 1, "boxes": [[0, 0, 40, 40]], "labels": [1]}]
        analysis = analyze_detections([], truth, [1])
        report = recall_by_visibility(analysis)
        self.assertEqual(report["instances_without_value"], 1)
        self.assertTrue(all(band["support"] == 0 for band in report["bands"].values()))

    def test_size_bands_use_box_area_when_areas_are_absent(self) -> None:
        truth = [
            {
                "image_id": 1,
                "boxes": [[0, 0, 10, 10], [0, 0, 200, 200]],
                "labels": [1, 1],
            }
        ]
        analysis = analyze_detections([], truth, [1])
        bands = recall_by_size(analysis)["bands"]
        self.assertEqual(bands["small"]["support"], 1)
        self.assertEqual(bands["large"]["support"], 1)
        self.assertEqual(bands["medium"]["support"], 0)


class ClassConfusionTests(unittest.TestCase):
    def test_confusion_and_background_rows(self) -> None:
        predictions, truth = taxonomy_fixture()
        analysis = analyze_detections(predictions, truth, [1, 2])
        matrix = class_confusion(analysis, CLASS_NAMES, score_threshold=0.5)["matrix"]
        self.assertEqual(matrix["1"]["1"], 1)
        self.assertEqual(matrix["2"]["1"], 1)
        self.assertEqual(matrix["2"]["background"], 0)
        self.assertEqual(matrix["background"]["1"], 3)

    def test_missed_instance_without_any_overlap_falls_to_background(self) -> None:
        truth = [{"image_id": 1, "boxes": [[0, 0, 10, 10]], "labels": [1]}]
        analysis = analyze_detections([], truth, [1, 2])
        matrix = class_confusion(analysis, CLASS_NAMES)["matrix"]
        self.assertEqual(matrix["1"]["background"], 1)


class CalibrationTests(unittest.TestCase):
    def test_perfect_calibration_has_zero_error(self) -> None:
        truth = [
            {"image_id": 1, "boxes": [[0, 0, 10, 10]], "labels": [1]},
            {"image_id": 2, "boxes": [], "labels": []},
        ]
        predictions = [
            {"image_id": 1, "boxes": [[0, 0, 10, 10]], "labels": [1], "scores": [0.95]},
            {"image_id": 2, "boxes": [[0, 0, 10, 10]], "labels": [1], "scores": [0.05]},
        ]
        analysis = analyze_detections(predictions, truth, [1])
        report = calibration_by_class(analysis, CLASS_NAMES, bins=10)
        self.assertEqual(report["overall"]["expected_calibration_error"], 0.05)
        self.assertEqual(report["overall"]["detections"], 2)

    def test_overconfident_detector_has_positive_gap(self) -> None:
        truth = [{"image_id": index, "boxes": [], "labels": []} for index in range(1, 5)]
        predictions = [
            {"image_id": index, "boxes": [[0, 0, 10, 10]], "labels": [1], "scores": [0.9]}
            for index in range(1, 5)
        ]
        analysis = analyze_detections(predictions, truth, [1])
        report = calibration_by_class(analysis, CLASS_NAMES, bins=10)
        self.assertEqual(report["overall"]["expected_calibration_error"], 0.9)
        occupied = [record for record in report["overall"]["bins"] if record["count"]]
        self.assertEqual(len(occupied), 1)
        self.assertEqual(occupied[0]["hit_rate"], 0.0)

    def test_zero_bins_is_rejected(self) -> None:
        analysis = analyze_detections([], [{"image_id": 1, "boxes": [], "labels": []}], [1])
        with self.assertRaises(ValueError):
            calibration_by_class(analysis, CLASS_NAMES, bins=0)


class BuildSlicesTests(unittest.TestCase):
    def test_all_slices_are_produced_and_internally_consistent(self) -> None:
        predictions, truth = taxonomy_fixture()
        slices = build_evaluation_slices(predictions, truth, CLASS_NAMES)
        for key in (
            "by_target_count",
            "target_empty",
            "false_positive_taxonomy",
            "recall_by_visibility",
            "recall_by_size",
            "class_confusion",
            "calibration",
        ):
            self.assertIn(key, slices)
        self.assertEqual(slices["image_count"], 1)
        self.assertEqual(slices["instance_count"], 2)
        self.assertEqual(slices["detection_count"], 5)
        taxonomy = slices["false_positive_taxonomy"]
        group = slices["by_target_count"]["groups"]["2"]
        self.assertEqual(group["true_positives"], taxonomy["true_positives"])
        self.assertEqual(group["false_positives"], taxonomy["false_positives"])


if __name__ == "__main__":
    unittest.main()
