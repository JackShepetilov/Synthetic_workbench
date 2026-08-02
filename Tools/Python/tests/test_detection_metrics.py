from __future__ import annotations

import unittest

from synthetic_workbench.detection_metrics import (
    evaluate_detection_records,
    per_image_detection_errors,
)


class DetectionMetricTests(unittest.TestCase):
    def test_perfect_predictions_have_unit_ap_precision_recall(self) -> None:
        truth = [
            {
                "image_id": 1,
                "boxes": [[10, 10, 30, 30], [40, 40, 60, 60]],
                "labels": [1, 2],
            }
        ]
        predictions = [
            {
                "image_id": 1,
                "boxes": [[10, 10, 30, 30], [40, 40, 60, 60]],
                "labels": [1, 2],
                "scores": [0.99, 0.98],
            }
        ]
        result = evaluate_detection_records(
            predictions, truth, {1: "one", 2: "two"}
        )
        self.assertEqual(result["map50"], 1.0)
        self.assertEqual(result["precision"], 1.0)
        self.assertEqual(result["recall"], 1.0)

    def test_high_score_false_positive_reduces_precision(self) -> None:
        truth = [{"image_id": 1, "boxes": [[10, 10, 30, 30]], "labels": [1]}]
        predictions = [
            {
                "image_id": 1,
                "boxes": [[100, 100, 120, 120], [10, 10, 30, 30]],
                "labels": [1, 1],
                "scores": [0.99, 0.90],
            }
        ]
        result = evaluate_detection_records(predictions, truth, {1: "one"})
        self.assertEqual(result["precision"], 0.5)
        self.assertEqual(result["recall"], 1.0)
        self.assertEqual(result["per_class"]["1"]["ap50"], 0.5)

    def test_per_image_errors_match_one_box_and_count_duplicates(self) -> None:
        truth = {
            "image_id": 7,
            "boxes": [[10, 10, 30, 30], [50, 50, 70, 70]],
            "labels": [1, 2],
        }
        prediction = {
            "image_id": 7,
            "boxes": [[10, 10, 30, 30], [11, 11, 29, 29], [100, 100, 120, 120]],
            "labels": [1, 1, 2],
            "scores": [0.99, 0.90, 0.80],
        }
        self.assertEqual(
            per_image_detection_errors(prediction, truth, [1, 2]),
            {"true_positives": 1, "false_positives": 2, "false_negatives": 1},
        )


if __name__ == "__main__":
    unittest.main()
