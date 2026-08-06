from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.dataset_splits import load_and_validate_split_config


def _valid_document() -> dict:
    return {
        "schema_version": 1,
        "dataset_name": "test",
        "renderer_variant": "narrow_v1",
        "placement_policy": "rotating_three_object_measured_occlusion_v4",
        "objects_per_frame": 3,
        "class_ids": [1, 2, 3, 4, 5],
        "splits": {
            "train": {
                "base_seed": 101,
                "frame_count": 3,
                "relative_output": "Saved/test/train",
            },
            "validation": {
                "base_seed": 202,
                "frame_count": 2,
                "relative_output": "Saved/test/validation",
            },
            "test": {
                "base_seed": 303,
                "frame_count": 2,
                "relative_output": "Saved/test/test",
            },
        },
    }


class DatasetSplitTests(unittest.TestCase):
    def _write(self, document: dict, root: Path) -> Path:
        path = root / "splits.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_accepts_unique_fixed_splits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            plan = load_and_validate_split_config(
                self._write(_valid_document(), Path(temporary))
            )
        self.assertEqual(plan["total_frames"], 7)
        self.assertEqual(plan["total_annotations_expected"], 21)
        self.assertEqual(len(plan["config_sha256"]), 64)

    def test_rejects_duplicate_output_directory(self) -> None:
        document = _valid_document()
        document["splits"]["test"]["relative_output"] = "Saved/test/train"
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "duplicate output"):
                load_and_validate_split_config(
                    self._write(document, Path(temporary))
                )

    def test_rejects_unversioned_placement_policy(self) -> None:
        document = _valid_document()
        document["placement_policy"] = "rotating_three_object_measured_occlusion_v3"
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "requires placement policy"):
                load_and_validate_split_config(
                    self._write(document, Path(temporary))
                )

    def test_accepts_fixed_m6_domain_splits(self) -> None:
        document = _valid_document()
        document["schema_version"] = 2
        document["renderer_variant"] = "domain_randomized_v4"
        document["mask_proxy_warmup_policy"] = (
            "frame_zero_all_registered_target_and_occluder_roles"
        )
        for split_name, base_seed in (
            ("train", 510001),
            ("validation", 520001),
            ("test", 530001),
        ):
            document["splits"][split_name]["base_seed"] = base_seed
            document["splits"][split_name]["relative_output"] = (
                f"Saved/SyntheticWorkbench/M6/domain_randomized_v4/{split_name}"
            )
        with tempfile.TemporaryDirectory() as temporary:
            plan = load_and_validate_split_config(
                self._write(document, Path(temporary))
            )
        self.assertEqual(plan["renderer_variant"], "domain_randomized_v4")

    def test_accepts_fixed_m6_narrow_control_splits(self) -> None:
        document = _valid_document()
        document["schema_version"] = 2
        document["dataset_name"] = "m6_narrow_control"
        document["mask_proxy_warmup_policy"] = (
            "frame_zero_all_registered_target_and_occluder_roles"
        )
        for split_name, base_seed in (
            ("train", 510001),
            ("validation", 520001),
            ("test", 530001),
        ):
            document["splits"][split_name]["base_seed"] = base_seed
            document["splits"][split_name]["relative_output"] = (
                f"Saved/SyntheticWorkbench/M6/narrow_control_v4/{split_name}"
            )
        with tempfile.TemporaryDirectory() as temporary:
            plan = load_and_validate_split_config(
                self._write(document, Path(temporary))
            )
        self.assertEqual(plan["renderer_variant"], "narrow_v1")

    def test_rejects_unapproved_m6_domain_seed(self) -> None:
        document = _valid_document()
        document["schema_version"] = 2
        document["renderer_variant"] = "domain_randomized_v4"
        document["mask_proxy_warmup_policy"] = (
            "frame_zero_all_registered_target_and_occluder_roles"
        )
        for split_name, base_seed in (
            ("train", 510001),
            ("validation", 520001),
            ("test", 530001),
        ):
            document["splits"][split_name]["base_seed"] = base_seed
            document["splits"][split_name]["relative_output"] = (
                f"Saved/SyntheticWorkbench/M6/domain_randomized_v4/{split_name}"
            )
        document["splits"]["train"]["base_seed"] = 510002
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "M6 base_seed must be"):
                load_and_validate_split_config(
                    self._write(document, Path(temporary))
                )


if __name__ == "__main__":
    unittest.main()


def _m7_spec_document() -> dict:
    """Minimal M7 dataset specification: period 4, six objects per period."""
    return {
        "schema_version": 2,
        "scene_distribution": {
            "pattern_period": 4,
            "pattern": [
                {"total_objects": 2, "primary_objects": 1},
                {"total_objects": 1, "primary_objects": 0},
                {"total_objects": 2, "primary_objects": 2},
                {"total_objects": 1, "primary_objects": 1},
            ],
        },
    }


def _m7_document(spec_hash: str) -> dict:
    return {
        "schema_version": 3,
        "dataset_name": "m7 test",
        "renderer_variant": "m7_twenty_one_class_v1",
        "placement_policy": "declared_composition_pattern_v1",
        "mask_proxy_warmup_policy": "frame_zero_all_registered_target_and_occluder_roles",
        "dataset_spec": "dataset_spec_m7.json",
        "dataset_spec_sha256": spec_hash,
        "class_ids": list(range(1, 22)),
        "splits": {
            "train": {
                "base_seed": 710001,
                "frame_count": 8,
                "relative_output": "Saved/SyntheticWorkbench/M7/twenty_one_class_v1/train",
            },
            "validation": {
                "base_seed": 720001,
                "frame_count": 4,
                "relative_output": "Saved/SyntheticWorkbench/M7/twenty_one_class_v1/validation",
            },
            "test": {
                "base_seed": 730001,
                "frame_count": 4,
                "relative_output": "Saved/SyntheticWorkbench/M7/twenty_one_class_v1/test",
            },
        },
    }


class M7SplitContractTests(unittest.TestCase):
    def _prepare(self, root: Path, **changes) -> Path:
        spec_path = root / "dataset_spec_m7.json"
        spec_path.write_text(json.dumps(_m7_spec_document()), encoding="utf-8")
        import hashlib

        spec_hash = hashlib.sha256(spec_path.read_bytes()).hexdigest().upper()
        document = _m7_document(spec_hash)
        document.update(changes)
        path = root / "splits.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_valid_m7_config_computes_the_exact_annotation_count(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._prepare(Path(directory))
            plan = load_and_validate_split_config(path)
        self.assertEqual(plan["total_frames"], 16)
        # four periods across the three splits, six objects per period
        self.assertEqual(plan["total_annotations_expected"], 24)

    def test_twenty_one_classes_are_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._prepare(Path(directory))
            plan = load_and_validate_split_config(path)
        self.assertEqual(len(plan["class_ids"]), 21)

    def test_fixed_objects_per_frame_is_rejected_for_m7(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._prepare(Path(directory), objects_per_frame=3)
            with self.assertRaises(ValueError) as caught:
                load_and_validate_split_config(path)
        self.assertIn("composition pattern", str(caught.exception))

    def test_frame_count_not_a_whole_number_of_periods_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self._prepare(root)
            document = json.loads(path.read_text(encoding="utf-8"))
            document["splits"]["train"]["frame_count"] = 7
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                load_and_validate_split_config(path)
        self.assertIn("multiple of the composition pattern period", str(caught.exception))

    def test_dataset_spec_hash_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._prepare(Path(directory), dataset_spec_sha256="00" * 32)
            with self.assertRaises(ValueError) as caught:
                load_and_validate_split_config(path)
        self.assertIn("dataset specification hash mismatch", str(caught.exception))

    def test_m6_renderer_variant_is_rejected_under_schema_three(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._prepare(Path(directory), renderer_variant="domain_randomized_v4")
            with self.assertRaises(ValueError):
                load_and_validate_split_config(path)

    def test_reusing_the_m6_base_seeds_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self._prepare(root)
            document = json.loads(path.read_text(encoding="utf-8"))
            document["splits"]["train"]["base_seed"] = 510001
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                load_and_validate_split_config(path)
        self.assertIn("base_seed must be 710001", str(caught.exception))

    def test_unknown_schema_version_names_the_supported_ones(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._prepare(Path(directory), schema_version=9)
            with self.assertRaises(ValueError) as caught:
                load_and_validate_split_config(path)
        self.assertIn("1, 2, 3", str(caught.exception))
