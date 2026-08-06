from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.real_diagnostics import (
    GROUP_RULES,
    build_overlay_groups,
    diagnose_real_evaluation,
    frame_quality_census,
    load_manifest_ground_truth,
    per_frame_records,
)


def manifest_document() -> dict:
    return {
        "schema_version": 1,
        "categories": [{"id": 1, "name": "one"}, {"id": 2, "name": "two"}],
        "images": [
            {"id": 1, "scene_id": 48, "frame_id": 1, "file_name": "test/000048/rgb/000001.png",
             "width": 640, "height": 480},
            {"id": 2, "scene_id": 48, "frame_id": 2, "file_name": "test/000048/rgb/000002.png",
             "width": 640, "height": 480},
            {"id": 3, "scene_id": 49, "frame_id": 3, "file_name": "test/000049/rgb/000003.png",
             "width": 640, "height": 480},
        ],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [0, 0, 40, 40],
             "area": 1600, "visibility_fraction": 0.95},
            {"id": 2, "image_id": 3, "category_id": 2, "bbox": [100, 100, 40, 40],
             "area": 1600, "visibility_fraction": 0.20},
        ],
    }


def predictions_document() -> list[dict]:
    return [
        # image 1: exact hit -> clean success
        {"image_id": 1, "boxes": [[0, 0, 40, 40]], "labels": [1], "scores": [0.9]},
        # image 2: no ground truth at all -> target-empty false positive
        {"image_id": 2, "boxes": [[5, 5, 30, 30]], "labels": [1], "scores": [0.8]},
        # image 3: nothing emitted -> missed instance
        {"image_id": 3, "boxes": [], "labels": [], "scores": []},
    ]


class ManifestLoadingTests(unittest.TestCase):
    def test_visibility_and_area_reach_the_slices(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(manifest_document()), encoding="utf-8")
            loaded = load_manifest_ground_truth(path)
        self.assertEqual(loaded["class_names"], {1: "one", 2: "two"})
        self.assertEqual(len(loaded["ground_truth"]), 3)
        first = loaded["ground_truth"][0]
        self.assertEqual(first["boxes"], [[0.0, 0.0, 40.0, 40.0]])
        self.assertEqual(first["visibility"], [0.95])
        self.assertEqual(loaded["ground_truth"][1]["labels"], [])

    def test_wrong_schema_version_is_rejected(self) -> None:
        document = manifest_document()
        document["schema_version"] = 2
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_manifest_ground_truth(path)


class PerFrameTests(unittest.TestCase):
    def rows(self) -> list[dict]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(manifest_document()), encoding="utf-8")
            loaded = load_manifest_ground_truth(path)
        return per_frame_records(
            predictions_document(),
            loaded["ground_truth"],
            loaded["images"],
            sorted(loaded["class_names"]),
        )

    def test_each_frame_carries_its_own_error_counts(self) -> None:
        rows = self.rows()
        self.assertEqual(len(rows), 3)
        self.assertEqual(
            (rows[0]["true_positives"], rows[0]["false_positives"], rows[0]["false_negatives"]),
            (1, 0, 0),
        )
        self.assertEqual(rows[1]["ground_truth_count"], 0)
        self.assertEqual(rows[1]["false_positives"], 1)
        self.assertEqual(rows[2]["false_negatives"], 1)
        self.assertEqual(rows[2]["thresholded_predictions"], 0)

    def test_census_counts_every_population(self) -> None:
        census = frame_quality_census(self.rows())
        self.assertEqual(census["frames"], 3)
        self.assertEqual(census["frames_with_targets"], 2)
        self.assertEqual(census["target_empty_frames"], 1)
        self.assertEqual(census["clean_success"], 1)
        self.assertEqual(census["no_true_positive"], 1)
        self.assertEqual(census["target_empty_with_detections"], 1)

    def test_groups_are_named_after_their_selection_rule(self) -> None:
        groups = build_overlay_groups(self.rows(), per_group=12)
        self.assertEqual(set(groups), set(GROUP_RULES))
        self.assertEqual(groups["clean_success"]["population"], 1)
        self.assertEqual(groups["clean_success"]["frames"][0]["image_id"], 1)
        self.assertEqual(groups["target_empty_false_positive"]["population"], 1)
        self.assertEqual(groups["worst_failure"]["frames"][0]["image_id"], 3)
        self.assertEqual(groups["mixed"]["population"], 0)
        self.assertEqual(groups["uniform_sample"]["population"], 3)
        for group in groups.values():
            for frame in group["frames"]:
                for field in ("true_positives", "false_positives", "false_negatives"):
                    self.assertIn(field, frame)

    def test_group_size_must_be_positive(self) -> None:
        with self.assertRaises(ValueError):
            build_overlay_groups(self.rows(), per_group=0)


class DiagnosisTests(unittest.TestCase):
    def test_report_is_written_and_refuses_silent_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = base / "manifest.json"
            manifest.write_text(json.dumps(manifest_document()), encoding="utf-8")
            predictions = base / "real_predictions.json"
            predictions.write_text(json.dumps(predictions_document()), encoding="utf-8")
            output = base / "diagnosis"

            diagnosis = diagnose_real_evaluation(manifest, predictions, output)
            self.assertTrue((output / "diagnosis.json").is_file())
            self.assertTrue((output / "diagnosis.md").is_file())
            self.assertTrue((output / "per_frame.json").is_file())
            self.assertEqual(diagnosis["overlays_rendered"], 0)
            self.assertEqual(diagnosis["aggregate"]["true_positives"], 1)
            self.assertEqual(diagnosis["aggregate"]["false_positives"], 1)
            self.assertEqual(diagnosis["aggregate"]["false_negatives"], 1)
            self.assertEqual(
                diagnosis["slices"]["target_empty"]["false_detections"], 1
            )
            self.assertEqual(
                diagnosis["slices"]["recall_by_visibility"]["bands"][
                    "heavily_occluded_0_25"
                ]["recall"],
                0.0,
            )
            self.assertIn("Frame quality census", (output / "diagnosis.md").read_text(
                encoding="utf-8"
            ))

            with self.assertRaises(ValueError):
                diagnose_real_evaluation(manifest, predictions, output)


if __name__ == "__main__":
    unittest.main()
