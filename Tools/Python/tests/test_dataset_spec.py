from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.dataset_spec import (
    audit_split_against_spec,
    evaluate_acceptance_gate,
    load_dataset_spec,
)


def spec_document() -> dict:
    """A miniature of the real spec: primary classes 1-5, one secondary class 6."""
    return {
        "schema_version": 2,
        "name": "fixture_spec",
        "written_before_training": True,
        "primary_class_ids": [1, 2, 3, 4, 5],
        "secondary_class_ids": [6],
        "scene_distribution": {
            "pattern_period": 4,
            "assignment": "deterministic_by_frame_index_modulo_period",
            "pattern": [
                {"total_objects": 4, "primary_objects": 4},
                {"total_objects": 4, "primary_objects": 4},
                {"total_objects": 4, "primary_objects": 2},
                {"total_objects": 4, "primary_objects": 0},
            ],
            "primary_empty_frame_fraction": 0.25,
        },
        "object_pose": {
            "requirement": "three stable orientations",
            "minimum_orientations_per_class": 3,
        },
        "occlusion_quotas": {
            "bands": {
                "low_0_10": {"maximum_share": 0.60},
                "medium_10_35": {"minimum_share": 0.20},
                "hard_35_70": {"minimum_share": 0.08},
                "severe_70_plus": {"maximum_share": 0.0},
            },
            "visibility_floor": {
                "minimum_visible_fraction_of_amodal": 0.30,
                "absolute_minimum_visible_pixels": 200,
            },
        },
        "class_exposure": {
            "primary_share_per_class": {"minimum": 0.10, "maximum": 0.20},
            "secondary_share_per_class": {"minimum": 0.30, "maximum": 0.60},
            "minimum_distinct_total_counts_per_class": 1,
        },
        "acceptance_gate": {
            "evaluated_on": "fixture",
            "calibration_manifest_sha256": "AA" * 32,
            "iou_threshold": 0.5,
            "score_threshold": 0.5,
            "policy": "fixture policy",
            "criteria": {
                "precision": {"minimum": 0.60},
                "false_detections_per_target_empty_image": {"maximum": 0.50},
            },
        },
    }


def coco_document() -> dict:
    """Exactly satisfies the fixture spec: four frames of four objects each.

    Frames one and two are all primary, frame three is half primary, and frame four
    carries no primary class at all while still holding four real objects.
    """
    images = [{"id": index, "file_name": f"frame_{index}.png"} for index in range(1, 5)]
    layout = {
        1: [1, 2, 3, 4],
        2: [5, 1, 2, 3],
        3: [4, 5, 6, 6],
        4: [6, 6, 6, 6],
    }
    occlusions = [0.05, 0.05, 0.20, 0.50]
    annotations = []
    annotation_id = 1
    for image_id, classes in layout.items():
        for position, category_id in enumerate(classes):
            annotations.append(
                {
                    "id": annotation_id,
                    "image_id": image_id,
                    "category_id": category_id,
                    "area": 1500,
                    "occlusion_fraction": occlusions[position],
                }
            )
            annotation_id += 1
    return {"images": images, "annotations": annotations}


def write_json(directory: Path, name: str, document: dict) -> Path:
    path = directory / name
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return path


def diagnosis_document(precision: float, empty_rate: float) -> dict:
    return {
        "manifest_sha256": "AA" * 32,
        "predictions_sha256": "BB" * 32,
        "iou_threshold": 0.5,
        "score_threshold": 0.5,
        "aggregate": {
            "map50": 0.7,
            "precision": precision,
            "recall": 0.7,
            "per_class": {"1": {"ap50": 0.7}, "2": {"ap50": 0.6}},
        },
        "frame_quality_census": {"frames_with_targets": 100, "clean_success": 50},
        "slices": {
            "target_empty": {"false_detections_per_image": empty_rate},
            "false_positive_taxonomy": {
                "categories": {"background": {"share_of_false_positives": 0.2}}
            },
        },
    }


class SpecLoadingTests(unittest.TestCase):
    def load(self, **changes) -> dict:
        document = spec_document()
        for key, value in changes.items():
            document[key] = value
        with tempfile.TemporaryDirectory() as directory:
            path = write_json(Path(directory), "spec.json", document)
            return load_dataset_spec(path)

    def test_valid_specification_loads(self) -> None:
        self.assertEqual(self.load()["name"], "fixture_spec")

    def test_specification_written_after_training_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.load(written_before_training=False)

    def test_pattern_that_does_not_fill_the_period_is_rejected(self) -> None:
        distribution = copy.deepcopy(spec_document()["scene_distribution"])
        distribution["pattern"] = distribution["pattern"][:2]
        with self.assertRaises(ValueError):
            self.load(scene_distribution=distribution)

    def test_more_primary_objects_than_total_is_rejected(self) -> None:
        distribution = copy.deepcopy(spec_document()["scene_distribution"])
        distribution["pattern"][0] = {"total_objects": 2, "primary_objects": 5}
        with self.assertRaises(ValueError):
            self.load(scene_distribution=distribution)

    def test_empty_fraction_inconsistent_with_the_pattern_is_rejected(self) -> None:
        distribution = copy.deepcopy(spec_document()["scene_distribution"])
        distribution["primary_empty_frame_fraction"] = 0.5
        with self.assertRaises(ValueError):
            self.load(scene_distribution=distribution)

    def test_renumbering_the_primary_classes_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.load(primary_class_ids=[1, 2, 3])

    def test_a_class_cannot_be_primary_and_secondary(self) -> None:
        with self.assertRaises(ValueError):
            self.load(secondary_class_ids=[5, 6])

    def test_yaw_only_pose_requirement_is_rejected(self) -> None:
        pose = copy.deepcopy(spec_document()["object_pose"])
        pose["minimum_orientations_per_class"] = 1
        with self.assertRaises(ValueError):
            self.load(object_pose=pose)

    def test_criterion_without_any_bound_is_rejected(self) -> None:
        gate = copy.deepcopy(spec_document()["acceptance_gate"])
        gate["criteria"]["precision"] = {}
        with self.assertRaises(ValueError):
            self.load(acceptance_gate=gate)


class SplitAuditTests(unittest.TestCase):
    def audit(self, document: dict | None = None, spec: dict | None = None) -> dict:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            path = write_json(base, "annotations_coco.json", document or coco_document())
            return audit_split_against_spec(path, spec or spec_document())

    def test_conforming_split_passes(self) -> None:
        report = self.audit()
        self.assertTrue(report["valid"], report["failures"])
        self.assertEqual(
            report["composition_share"],
            {"4/0": 0.25, "4/2": 0.25, "4/4": 0.5},
        )
        self.assertEqual(report["minimum_visible_pixels"], 1500)
        self.assertEqual(report["class_share"]["1"], 0.125)
        self.assertEqual(report["class_share"]["6"], 0.375)

    def test_wrong_scene_composition_fails(self) -> None:
        document = coco_document()
        document["annotations"][0]["category_id"] = 6  # frame 1 is no longer all primary
        report = self.audit(document)
        self.assertFalse(report["valid"])
        self.assertTrue(
            any("primary" in failure for failure in report["failures"]), report["failures"]
        )

    def test_a_declared_class_that_never_appears_fails(self) -> None:
        spec = spec_document()
        spec["secondary_class_ids"] = [6, 7]
        report = self.audit(spec=spec)
        self.assertFalse(report["valid"])
        self.assertTrue(
            any("class 7 is declared but never appears" in f for f in report["failures"])
        )

    def test_undeclared_class_in_the_split_fails(self) -> None:
        document = coco_document()
        document["annotations"][0]["category_id"] = 99
        report = self.audit(document)
        self.assertFalse(report["valid"])
        self.assertTrue(any("undeclared class" in f for f in report["failures"]))

    def test_all_low_occlusion_fails_the_quota(self) -> None:
        document = coco_document()
        for annotation in document["annotations"]:
            annotation["occlusion_fraction"] = 0.0
        report = self.audit(document)
        self.assertFalse(report["valid"])
        self.assertTrue(any("medium_10_35" in failure for failure in report["failures"]))

    def test_severe_occlusion_is_not_allowed(self) -> None:
        document = coco_document()
        document["annotations"][0]["occlusion_fraction"] = 0.9
        report = self.audit(document)
        self.assertFalse(report["valid"])
        self.assertTrue(any("severe_70_plus" in failure for failure in report["failures"]))

    def test_support_below_the_absolute_floor_fails(self) -> None:
        document = coco_document()
        document["annotations"][0]["area"] = 100
        report = self.audit(document)
        self.assertFalse(report["valid"])
        self.assertTrue(any("absolute floor" in failure for failure in report["failures"]))

    def test_a_small_object_may_be_occluded_within_its_own_share(self) -> None:
        """The old absolute floor forbade any occlusion of a small object."""
        document = coco_document()
        # A marker-sized instance: whole projection 1100 px, 40% of it visible.
        document["annotations"][0]["area"] = 440
        document["annotations"][0]["amodal_area"] = 1100
        report = self.audit(document)
        self.assertTrue(report["valid"], report["failures"])
        self.assertEqual(report["minimum_visible_fraction"], 0.4)

    def test_a_heavily_occluded_instance_passes_if_enough_of_it_is_visible(self) -> None:
        """D-060: how much is left, not what share was taken."""
        # 220 of 1100 pixels is 80% occluded, past the ceiling the old fractional floor
        # restated, and the real photographs carry instances like it. It clears the pixel
        # floor, so it is a label a detector can learn from and it is kept.
        document = coco_document()
        document["annotations"][0]["area"] = 220
        document["annotations"][0]["amodal_area"] = 1100
        report = self.audit(document)
        self.assertTrue(report["valid"], report["failures"])
        self.assertEqual(report["minimum_visible_fraction"], 0.2)

    def test_the_same_occlusion_fails_when_too_little_survives(self) -> None:
        # The same 80% occlusion of a marker-sized object leaves 20 pixels, which is not a
        # label. The pixel floor is what separates the two cases.
        document = coco_document()
        document["annotations"][0]["area"] = 20
        document["annotations"][0]["amodal_area"] = 100
        report = self.audit(document)
        self.assertFalse(report["valid"])
        self.assertTrue(any("absolute floor" in failure for failure in report["failures"]))

    def test_missing_occlusion_field_is_an_error_not_a_pass(self) -> None:
        document = coco_document()
        document["annotations"][0].pop("occlusion_fraction")
        with self.assertRaises(ValueError):
            self.audit(document)

    def test_class_share_outside_its_tier_bounds_fails(self) -> None:
        spec = spec_document()
        spec["class_exposure"]["primary_share_per_class"] = {"minimum": 0.20, "maximum": 0.30}
        report = self.audit(spec=spec)
        self.assertFalse(report["valid"])
        self.assertTrue(
            any("primary class" in f and "below" in f for f in report["failures"])
        )

    def test_too_few_distinct_scene_sizes_fails(self) -> None:
        spec = spec_document()
        spec["class_exposure"]["minimum_distinct_total_counts_per_class"] = 2
        report = self.audit(spec=spec)
        self.assertFalse(report["valid"])
        self.assertTrue(any("distinct scene sizes" in f for f in report["failures"]))


class AcceptanceGateTests(unittest.TestCase):
    def test_gate_passes_when_every_criterion_holds(self) -> None:
        result = evaluate_acceptance_gate(
            diagnosis_document(precision=0.8, empty_rate=0.1), spec_document()
        )
        self.assertTrue(result["passed"])
        self.assertEqual(result["failed_criteria"], [])

    def test_gate_names_every_failing_criterion(self) -> None:
        result = evaluate_acceptance_gate(
            diagnosis_document(precision=0.3, empty_rate=3.4), spec_document()
        )
        self.assertFalse(result["passed"])
        self.assertEqual(
            sorted(result["failed_criteria"]),
            ["false_detections_per_target_empty_image", "precision"],
        )

    def test_threshold_mismatch_is_rejected(self) -> None:
        diagnosis = diagnosis_document(precision=0.8, empty_rate=0.1)
        diagnosis["score_threshold"] = 0.7
        with self.assertRaises(ValueError):
            evaluate_acceptance_gate(diagnosis, spec_document())

    def test_gate_refuses_a_diagnosis_of_another_population(self) -> None:
        diagnosis = diagnosis_document(precision=0.8, empty_rate=0.1)
        diagnosis["manifest_sha256"] = "CC" * 32
        with self.assertRaises(ValueError):
            evaluate_acceptance_gate(diagnosis, spec_document())

    def test_minimum_per_class_ap_uses_the_worst_class(self) -> None:
        diagnosis = diagnosis_document(precision=0.8, empty_rate=0.1)
        spec = spec_document()
        spec["acceptance_gate"]["criteria"]["minimum_per_class_ap50"] = {"minimum": 0.65}
        result = evaluate_acceptance_gate(diagnosis, spec)
        self.assertEqual(result["criteria"]["minimum_per_class_ap50"]["value"], 0.6)
        self.assertFalse(result["passed"])


if __name__ == "__main__":
    unittest.main()
