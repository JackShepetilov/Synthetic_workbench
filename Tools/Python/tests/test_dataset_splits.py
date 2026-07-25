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


if __name__ == "__main__":
    unittest.main()
