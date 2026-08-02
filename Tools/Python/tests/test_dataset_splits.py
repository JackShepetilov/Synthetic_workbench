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
            with self.assertRaisesRegex(ValueError, "placement policy v4"):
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
            with self.assertRaisesRegex(ValueError, "paired M6 base_seed"):
                load_and_validate_split_config(
                    self._write(document, Path(temporary))
                )


if __name__ == "__main__":
    unittest.main()
