from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.real_split import (
    build_real_split,
    load_split_config,
    write_real_split,
)


def manifest_document() -> dict:
    """Four scenes: two with targets per population, plus one target-empty scene."""
    images, annotations = [], []
    annotation_id = 1
    layout = {10: [1, 2], 11: [1, 2], 12: [], 13: [1, 2]}
    for scene_id, classes in layout.items():
        for frame_id in range(1, 3):
            image_id = scene_id * 1_000_000 + frame_id
            images.append(
                {
                    "id": image_id,
                    "scene_id": scene_id,
                    "frame_id": frame_id,
                    "file_name": f"test/{scene_id:06d}/rgb/{frame_id:06d}.png",
                    "width": 640,
                    "height": 480,
                }
            )
            for class_id in classes:
                annotations.append(
                    {
                        "id": annotation_id,
                        "image_id": image_id,
                        "category_id": class_id,
                        "bbox": [0, 0, 10, 10],
                        "area": 100,
                        "visibility_fraction": 1.0,
                    }
                )
                annotation_id += 1
    return {
        "schema_version": 1,
        "dataset_name": "fixture",
        "categories": [{"id": 1, "name": "one"}, {"id": 2, "name": "two"}],
        "images": images,
        "annotations": annotations,
        "statistics": {"image_count": len(images)},
    }


def write_manifest(directory: Path) -> Path:
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest_document(), indent=2), encoding="utf-8")
    return path


def config_document(manifest_path: Path) -> dict:
    digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest().upper()
    return {
        "schema_version": 1,
        "name": "fixture_split",
        "source_manifest": str(manifest_path),
        "source_manifest_sha256": digest,
        "grouping": "scene",
        "populations": {
            "calibration": {
                "purpose": "diagnosis",
                "scenes": [10],
                "expected_images": 3,
                "expected_annotations": 4,
            },
            "sealed_test": {
                "purpose": "final measurement",
                "scenes": [11, 13],
                "expected_images": 5,
                "expected_annotations": 8,
            },
        },
        "within_scene_exception": {
            "scene_id": 12,
            "rule": "contiguous_first_half_by_frame_id",
            "calibration_count": 1,
            "sealed_test_count": 1,
            "reason": "only target-empty scene",
        },
        "required_properties": {
            "disjoint_image_ids": True,
            "both_populations_cover_class_ids": [1, 2],
            "both_populations_contain_target_empty_images": True,
            "union_equals_source_manifest": True,
        },
    }


def write_config(directory: Path, manifest_path: Path, **overrides) -> Path:
    document = config_document(manifest_path)
    document.update(overrides)
    path = directory / "split.json"
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return path


class ConfigValidationTests(unittest.TestCase):
    def test_scene_in_both_populations_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            document = config_document(manifest)
            document["populations"]["sealed_test"]["scenes"] = [10, 11]
            config = write_config(base, manifest, populations=document["populations"])
            with self.assertRaises(ValueError):
                load_split_config(config)

    def test_non_scene_grouping_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            config = write_config(base, manifest, grouping="image")
            with self.assertRaises(ValueError):
                load_split_config(config)


class BuildSplitTests(unittest.TestCase):
    def test_split_is_disjoint_and_reconstructs_the_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            config = write_config(base, manifest)
            result = build_real_split(manifest, config)

        calibration = result["manifests"]["calibration"]
        sealed = result["manifests"]["sealed_test"]
        calibration_ids = {int(item["id"]) for item in calibration["images"]}
        sealed_ids = {int(item["id"]) for item in sealed["images"]}
        self.assertEqual(calibration_ids & sealed_ids, set())
        self.assertEqual(len(calibration_ids | sealed_ids), 8)
        self.assertEqual(calibration["statistics"]["target_empty_image_count"], 1)
        self.assertEqual(sealed["statistics"]["target_empty_image_count"], 1)
        self.assertEqual(
            calibration["statistics"]["per_class_support"], {"1": 2, "2": 2}
        )
        self.assertEqual(sealed["statistics"]["per_class_support"], {"1": 4, "2": 4})
        self.assertEqual(sealed["statistics"]["scenes_contributing_per_class"]["1"], 2)
        self.assertEqual(calibration["population_purpose"], "diagnosis")

    def test_manifest_hash_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            config = write_config(base, manifest, source_manifest_sha256="00" * 32)
            with self.assertRaises(ValueError):
                build_real_split(manifest, config)

    def test_wrong_expected_counts_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            document = config_document(manifest)
            document["populations"]["calibration"]["expected_images"] = 99
            config = write_config(base, manifest, populations=document["populations"])
            with self.assertRaises(ValueError):
                build_real_split(manifest, config)

    def test_population_missing_a_class_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            document = config_document(manifest)
            document["categories"] = None
            document.pop("categories")
            document["required_properties"]["both_populations_cover_class_ids"] = [1, 2, 3]
            config = write_config(
                base, manifest, required_properties=document["required_properties"]
            )
            with self.assertRaises(ValueError):
                build_real_split(manifest, config)

    def test_unassigned_scene_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            document = config_document(manifest)
            document["populations"]["sealed_test"]["scenes"] = [11]
            document["populations"]["sealed_test"]["expected_images"] = 2
            document["populations"]["sealed_test"]["expected_annotations"] = 4
            config = write_config(base, manifest, populations=document["populations"])
            with self.assertRaises(ValueError):
                build_real_split(manifest, config)


class WriteSplitTests(unittest.TestCase):
    def test_plan_and_manifests_are_written_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            config = write_config(base, manifest)
            output = base / "split"
            plan = write_real_split(manifest, config, output)

            self.assertTrue((output / "calibration_manifest.json").is_file())
            self.assertTrue((output / "sealed_test_manifest.json").is_file())
            self.assertTrue((output / "real_split_plan.json").is_file())
            self.assertIn("sealed_test_policy", plan)
            self.assertEqual(len(plan["populations"]), 2)

            # Re-running with identical inputs is idempotent, not an error.
            again = write_real_split(manifest, config, output)
            self.assertEqual(
                again["populations"]["sealed_test"]["manifest_sha256"],
                plan["populations"]["sealed_test"]["manifest_sha256"],
            )

    def test_changed_split_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = write_manifest(base)
            config = write_config(base, manifest)
            output = base / "split"
            write_real_split(manifest, config, output)

            document = config_document(manifest)
            document["populations"]["calibration"]["purpose"] = "something else"
            changed = write_config(base, manifest, populations=document["populations"])
            with self.assertRaises(ValueError):
                write_real_split(manifest, changed, output)


if __name__ == "__main__":
    unittest.main()
