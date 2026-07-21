import unittest

import numpy as np

from synthetic_workbench.frame_validation import (
    decode_instance_ids,
    is_rgb_exposure_too_dark,
    rgb_quality_metrics,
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


if __name__ == "__main__":
    unittest.main()
