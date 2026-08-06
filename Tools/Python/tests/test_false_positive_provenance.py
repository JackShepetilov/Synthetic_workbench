from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.false_positive_provenance import (
    classify_false_positive_provenance,
    load_all_visible_objects,
    load_object_catalog,
)


CATALOG = {
    "schema_version": 1,
    "objects": [
        {"class_id": 1, "ycbv_object_id": 2, "name": "003_cracker_box"},
        {"class_id": 2, "ycbv_object_id": 11, "name": "019_pitcher_base"},
    ],
}


def build_dataset(base: Path) -> tuple[Path, Path, Path]:
    """One image: a registered cracker box and an unlabelled pitcher."""
    scene = base / "test" / "000048"
    (scene / "rgb").mkdir(parents=True)
    (scene / "scene_gt.json").write_text(
        json.dumps({"1": [{"obj_id": 2}, {"obj_id": 11}, {"obj_id": 14}]}), encoding="utf-8"
    )
    (scene / "scene_gt_info.json").write_text(
        json.dumps(
            {
                "1": [
                    {"bbox_visib": [0, 0, 39, 39], "px_count_visib": 1600},
                    {"bbox_visib": [100, 100, 39, 39], "px_count_visib": 1600},
                    {"bbox_visib": [0, 0, 0, 0], "px_count_visib": 0},
                ]
            }
        ),
        encoding="utf-8",
    )
    manifest = base / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "categories": [{"id": 1, "name": "003_cracker_box"}],
                "images": [
                    {
                        "id": 48_000_001,
                        "scene_id": 48,
                        "frame_id": 1,
                        "file_name": "test/000048/rgb/000001.png",
                        "width": 640,
                        "height": 480,
                    }
                ],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 48_000_001,
                        "category_id": 1,
                        "bbox": [0, 0, 40, 40],
                        "area": 1600,
                        "visibility_fraction": 1.0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    catalog = base / "catalog.json"
    catalog.write_text(json.dumps(CATALOG), encoding="utf-8")
    return manifest, catalog, base


def write_predictions(base: Path, boxes, labels, scores) -> Path:
    path = base / "real_predictions.json"
    path.write_text(
        json.dumps([{"image_id": 48_000_001, "boxes": boxes, "labels": labels, "scores": scores}]),
        encoding="utf-8",
    )
    return path


class CatalogTests(unittest.TestCase):
    def test_catalog_loads_both_directions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text(json.dumps(CATALOG), encoding="utf-8")
            catalog = load_object_catalog(path)
        self.assertEqual(catalog["names_by_source_id"][11], "019_pitcher_base")
        self.assertEqual(catalog["source_id_by_class_id"][1], 2)

    def test_non_dense_class_identifiers_are_rejected(self) -> None:
        document = json.loads(json.dumps(CATALOG))
        document["objects"][1]["class_id"] = 7
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_object_catalog(path)


class VisibleObjectTests(unittest.TestCase):
    def test_invisible_instances_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest_path, _, dataset_root = build_dataset(base)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            visible = load_all_visible_objects(dataset_root, manifest["images"])
        objects = visible[48_000_001]
        self.assertEqual([source for source, _ in objects], [2, 11])
        self.assertEqual(objects[0][1], [0.0, 0.0, 40.0, 40.0])


class ProvenanceTests(unittest.TestCase):
    def classify(self, boxes, labels, scores) -> dict:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest, catalog_path, dataset_root = build_dataset(base)
            predictions = write_predictions(base, boxes, labels, scores)
            catalog = load_object_catalog(catalog_path)
            return classify_false_positive_provenance(
                manifest, predictions, dataset_root, catalog
            )

    def test_detection_on_an_unlabelled_object_is_not_called_background(self) -> None:
        report = self.classify([[100, 100, 140, 140]], [1], [0.9])
        self.assertEqual(report["provenance"]["unlabelled_real_object"]["count"], 1)
        self.assertEqual(report["provenance"]["nothing_annotated"]["count"], 0)
        self.assertEqual(
            report["attracting_unlabelled_objects"][0]["name"], "019_pitcher_base"
        )
        self.assertEqual(report["confusions"][0]["real_object"], "019_pitcher_base")
        self.assertEqual(report["confusions"][0]["predicted_class"], "003_cracker_box")

    def test_detection_on_empty_space_stays_background(self) -> None:
        report = self.classify([[300, 300, 340, 340]], [1], [0.9])
        self.assertEqual(report["provenance"]["nothing_annotated"]["count"], 1)
        self.assertEqual(report["provenance"]["unlabelled_real_object"]["count"], 0)

    def test_true_positive_is_not_counted_as_a_false_positive(self) -> None:
        report = self.classify([[0, 0, 40, 40]], [1], [0.9])
        self.assertEqual(report["true_positives"], 1)
        self.assertEqual(report["false_positives"], 0)

    def test_second_detection_on_a_claimed_target_is_attributed_to_that_target(self) -> None:
        report = self.classify(
            [[0, 0, 40, 40], [1, 1, 39, 39]], [1, 1], [0.9, 0.8]
        )
        self.assertEqual(report["true_positives"], 1)
        self.assertEqual(report["provenance"]["overlaps_registered_target"]["count"], 1)

    def test_low_scoring_detections_are_ignored(self) -> None:
        report = self.classify([[100, 100, 140, 140]], [1], [0.2])
        self.assertEqual(report["false_positives"], 0)

    def test_predictions_missing_an_image_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest, catalog_path, dataset_root = build_dataset(base)
            predictions = base / "real_predictions.json"
            predictions.write_text(json.dumps([]), encoding="utf-8")
            with self.assertRaises(ValueError):
                classify_false_positive_provenance(
                    manifest, predictions, dataset_root, load_object_catalog(catalog_path)
                )


if __name__ == "__main__":
    unittest.main()
