from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from synthetic_workbench.real_evaluation import (
    RealManifestDetectionDataset,
    build_real_manifest,
    write_real_manifest,
)


class RealEvaluationManifestTests(unittest.TestCase):
    def _fixture(self, root: Path) -> tuple[Path, Path]:
        dataset_root = root / "ycbv"
        scene = dataset_root / "test" / "000048"
        (scene / "rgb").mkdir(parents=True)
        (scene / "mask_visib").mkdir()
        Image.new("RGB", (640, 480), (32, 64, 96)).save(scene / "rgb" / "000001.png")
        classes = [
            (1, "003_cracker_box", 2),
            (2, "004_sugar_box", 3),
            (3, "005_tomato_soup_can", 4),
            (4, "006_mustard_bottle", 5),
            (5, "035_power_drill", 15),
        ]
        targets = []
        ground_truth = []
        ground_truth_info = []
        for index, (_, _, source_id) in enumerate(classes):
            x = 10 + index * 30
            y = 20 + index * 20
            width = 10 + index
            height = 12 + index
            mask = np.zeros((480, 640), dtype=np.uint8)
            mask[y : y + height, x : x + width] = 255
            Image.fromarray(mask).save(
                scene / "mask_visib" / f"000001_{index:06d}.png"
            )
            targets.append(
                {"scene_id": 48, "im_id": 1, "obj_id": source_id, "inst_count": 1}
            )
            ground_truth.append({"obj_id": source_id})
            ground_truth_info.append(
                {
                    "bbox_visib": [x, y, width - 1, height - 1],
                    "px_count_visib": width * height,
                    "visib_fract": 0.75,
                }
            )
        (dataset_root / "test_targets_bop19.json").write_text(
            json.dumps(targets), encoding="utf-8"
        )
        (scene / "scene_gt.json").write_text(
            json.dumps({"1": ground_truth}), encoding="utf-8"
        )
        (scene / "scene_gt_info.json").write_text(
            json.dumps({"1": ground_truth_info}), encoding="utf-8"
        )
        config = {
            "schema_version": 1,
            "dataset_name": "fixture",
            "source_page": "https://example.invalid",
            "license": "MIT",
            "selection": {
                "target_list": "test_targets_bop19.json",
                "policy": "all_unique_images_in_official_target_list",
                "expected_image_count": 1,
                "expected_scene_count": 1,
                "annotation_authority": "visible_instance_mask",
                "listed_pixel_count_tolerance": 1,
            },
            "evaluation": {"iou_threshold": 0.5, "score_threshold": 0.5},
            "archives": [],
            "classes": [
                {"class_id": class_id, "class_name": name, "ycbv_object_id": source_id}
                for class_id, name, source_id in classes
            ],
        }
        config_path = root / "config.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        return dataset_root, config_path

    def test_manifest_boxes_and_areas_come_from_visible_masks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset_root, config_path = self._fixture(root)
            manifest = build_real_manifest(dataset_root, config_path)
            self.assertEqual(manifest["statistics"]["image_count"], 1)
            self.assertEqual(manifest["statistics"]["annotation_count"], 5)
            self.assertEqual(manifest["annotations"][0]["bbox"], [10, 20, 10, 12])
            self.assertEqual(manifest["annotations"][0]["area"], 120)

    def test_one_pixel_source_area_disagreement_is_audited(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset_root, config_path = self._fixture(root)
            info_path = dataset_root / "test" / "000048" / "scene_gt_info.json"
            info = json.loads(info_path.read_text(encoding="utf-8"))
            info["1"][0]["px_count_visib"] -= 1
            info_path.write_text(json.dumps(info), encoding="utf-8")
            manifest = build_real_manifest(dataset_root, config_path)
            self.assertEqual(manifest["annotations"][0]["bop_pixel_count_delta"], 1)
            self.assertEqual(
                manifest["statistics"]["bop_pixel_count_cross_check"]["1"], 1
            )

    def test_written_manifest_loads_as_detection_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset_root, config_path = self._fixture(root)
            manifest_path = root / "manifest.json"
            receipt = write_real_manifest(dataset_root, config_path, manifest_path)
            dataset = RealManifestDetectionDataset(dataset_root, manifest_path)
            image, target = dataset[0]
            self.assertEqual(tuple(image.shape), (3, 480, 640))
            self.assertEqual(tuple(target["boxes"].shape), (5, 4))
            self.assertEqual(target["labels"].tolist(), [1, 2, 3, 4, 5])
            self.assertEqual(len(receipt["manifest_sha256"]), 64)

    def test_manifest_rejects_listed_bbox_that_disagrees_with_mask(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset_root, config_path = self._fixture(root)
            info_path = dataset_root / "test" / "000048" / "scene_gt_info.json"
            info = json.loads(info_path.read_text(encoding="utf-8"))
            info["1"][0]["bbox_visib"] = [0, 0, 1, 1]
            info_path.write_text(json.dumps(info), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disagrees with converted bbox_visib"):
                build_real_manifest(dataset_root, config_path)


if __name__ == "__main__":
    unittest.main()
