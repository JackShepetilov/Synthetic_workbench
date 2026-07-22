import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from synthetic_workbench.frame_validation import (
    decode_instance_ids,
    is_rgb_exposure_too_dark,
    rgb_quality_metrics,
    validate_frame_file,
    visible_box,
)


class FrameValidationTests(unittest.TestCase):
    def test_rgb_encoding_round_trip_and_inclusive_box(self) -> None:
        mask = np.zeros((5, 7, 3), dtype=np.uint8)
        instance_id = 0x030201
        mask[1:4, 2:6] = (0x01, 0x02, 0x03)
        id_map = decode_instance_ids(mask)
        self.assertEqual(visible_box(id_map, instance_id), ((2, 1, 4, 3), 12))

    def test_rgb_quality_is_measured_only_inside_visible_mask(self) -> None:
        rgb = np.zeros((7, 7, 3), dtype=np.uint8)
        visible = np.zeros((7, 7), dtype=bool)
        visible[1:6, 1:6] = True
        rgb[visible] = (100, 120, 140)
        rgb[3, 3] = (255, 255, 255)
        metrics = rgb_quality_metrics(rgb, visible)
        self.assertEqual(metrics["white_clip_fraction"], 0.04)
        self.assertEqual(metrics["black_clip_fraction"], 0.0)
        self.assertEqual(metrics["interior_pixel_count"], 9)
        self.assertGreater(metrics["mask_boundary_luminance_contrast_mean"], 5.0)

    def test_dark_product_pixels_do_not_imply_underexposure(self) -> None:
        rgb = np.zeros((10, 10, 3), dtype=np.uint8)
        visible = np.ones((10, 10), dtype=bool)
        rgb[:2, :, :] = (180, 60, 20)
        metrics = rgb_quality_metrics(rgb, visible)
        self.assertEqual(metrics["black_clip_fraction"], 0.8)
        self.assertFalse(is_rgb_exposure_too_dark(metrics))

        black_metrics = rgb_quality_metrics(np.zeros_like(rgb), visible)
        self.assertTrue(is_rgb_exposure_too_dark(black_metrics))

    def test_active_but_invisible_object_is_reported_without_annotation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory:
            root = Path(temp_directory)
            metadata = {
                "frame_key": "frame_000000",
                "seed": 7,
                "width": 32,
                "height": 32,
                "objects": [
                    {"instance_id": 1, "class_id": 1, "class_name": "visible"},
                    {"instance_id": 2, "class_id": 2, "class_name": "offscreen"},
                ],
            }
            (root / "frame_000000.json").write_text(json.dumps(metadata), encoding="utf-8")

            mask = np.zeros((32, 32, 3), dtype=np.uint8)
            mask[8:24, 8:24, 0] = 1
            Image.fromarray(mask, mode="RGB").save(root / "frame_000000_mask.png")

            rgb = np.full((32, 32, 3), 20, dtype=np.uint8)
            yy, xx = np.indices((16, 16))
            checker = np.where((xx + yy) % 2 == 0, 80, 220).astype(np.uint8)
            rgb[8:24, 8:24, :] = checker[..., None]
            Image.fromarray(rgb, mode="RGB").save(root / "frame_000000_rgb.png")

            result = validate_frame_file(root / "frame_000000.json")
            self.assertEqual([item["instance_id"] for item in result["instances"]], [1])
            self.assertEqual(result["invisible_instance_ids"], [2])
            self.assertTrue((root / "frame_000000_overlay.png").is_file())

    def test_visibility_sidecar_is_checked_against_exact_mask_support(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory:
            root = Path(temp_directory)
            metadata = {
                "frame_key": "frame_000000",
                "seed": 7,
                "width": 32,
                "height": 32,
                "objects": [{"instance_id": 1, "class_id": 1, "class_name": "object"}],
            }
            (root / "frame_000000.json").write_text(json.dumps(metadata), encoding="utf-8")
            mask = np.zeros((32, 32, 3), dtype=np.uint8)
            mask[8:24, 8:24, 0] = 1
            Image.fromarray(mask, mode="RGB").save(root / "frame_000000_mask.png")
            rgb = np.full((32, 32, 3), 20, dtype=np.uint8)
            yy, xx = np.indices((16, 16))
            checker = np.where((xx + yy) % 2 == 0, 80, 220).astype(np.uint8)
            rgb[8:24, 8:24, :] = checker[..., None]
            Image.fromarray(rgb, mode="RGB").save(root / "frame_000000_rgb.png")
            visibility = {
                "schema_version": 1,
                "frame_key": "frame_000000",
                "placement_profile": "hard_occlusion",
                "instances": [
                    {
                        "instance_id": 1,
                        "class_id": 1,
                        "class_name": "object",
                        "visible_pixel_count": 256,
                        "amodal_pixel_count": 512,
                        "visible_fraction": 0.5,
                        "occlusion_fraction": 0.5,
                    }
                ],
            }
            sidecar = root / "frame_000000_visibility.json"
            sidecar.write_text(json.dumps(visibility), encoding="utf-8")

            result = validate_frame_file(root / "frame_000000.json")
            self.assertEqual(result["placement_profile"], "hard_occlusion")
            self.assertEqual(result["instances"][0]["occlusion_fraction"], 0.5)

            visibility["instances"][0]["visible_pixel_count"] = 255
            sidecar.write_text(json.dumps(visibility), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match mask count"):
                validate_frame_file(root / "frame_000000.json", write_outputs=False)


if __name__ == "__main__":
    unittest.main()
