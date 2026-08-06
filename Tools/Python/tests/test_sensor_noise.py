from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import torch

from synthetic_workbench.sensor_noise import SensorNoise

CONFIG = Path(__file__).resolve().parents[3] / "Config" / "SyntheticWorkbench" / "sensor_noise_m7.json"


class SensorNoiseConfigTest(unittest.TestCase):
    def test_shipped_config_loads_and_subtracts_our_own_noise(self):
        noise = SensorNoise.from_config(CONFIG)
        document = json.loads(CONFIG.read_text(encoding="utf-8"))
        real = document["measured_real"]["Cb"][3]
        ours = document["measured_rendered"]["Cb"][3]
        expected = (real * real - ours * ours) ** 0.5
        self.assertAlmostEqual(float(noise.deviations[1][3]), expected, places=5)

    def test_chroma_is_noisier_than_luma_as_measured(self):
        noise = SensorNoise.from_config(CONFIG)
        # The whole point of measuring per channel: Cb carries more noise than Y in the
        # bins that matter, so an RGB-uniform Gaussian would be the wrong model.
        self.assertGreater(float(noise.deviations[1][3]), float(noise.deviations[0][3]))
        self.assertGreater(float(noise.deviations[0][3]), float(noise.deviations[2][3]))

    def test_rejects_a_malformed_profile(self):
        with self.assertRaises(ValueError):
            SensorNoise([10.0], {"Y": [1.0], "Cb": [1.0], "Cr": [1.0]})
        with self.assertRaises(ValueError):
            SensorNoise([10.0, 5.0], {"Y": [1.0, 1.0], "Cb": [1.0, 1.0], "Cr": [1.0, 1.0]})
        with self.assertRaises(ValueError):
            SensorNoise([10.0, 20.0], {"Y": [1.0, 1.0], "Cb": [1.0, 1.0]})
        with self.assertRaises(ValueError):
            SensorNoise([10.0, 20.0], {"Y": [1.0, -1.0], "Cb": [1.0, 1.0], "Cr": [1.0, 1.0]})


class SensorNoiseApplicationTest(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(4242)

    def test_output_stays_in_range_and_keeps_shape(self):
        noise = SensorNoise.from_config(CONFIG)
        image = torch.rand(3, 32, 48)
        result = noise(image)
        self.assertEqual(result.shape, image.shape)
        self.assertGreaterEqual(float(result.min()), 0.0)
        self.assertLessEqual(float(result.max()), 1.0)

    def test_it_actually_perturbs_a_flat_patch_by_about_the_declared_amount(self):
        noise = SensorNoise.from_config(CONFIG)
        # A mid-grey patch sits in the 60-100 bin, where the luma gap is about 6.3 levels.
        image = torch.full((3, 200, 200), 80.0 / 255.0)
        result = noise(image) * 255.0
        luma = 0.299 * result[0] + 0.587 * result[1] + 0.114 * result[2]
        self.assertAlmostEqual(float(luma.mean()), 80.0, delta=0.5)
        self.assertGreater(float(luma.std()), 3.0)
        self.assertLess(float(luma.std()), 12.0)

    def test_scale_zero_is_the_identity(self):
        noise = SensorNoise.from_config(CONFIG, scale=0.0)
        image = torch.rand(3, 8, 8)
        self.assertTrue(torch.equal(noise(image), image))

    def test_rejects_a_batch(self):
        noise = SensorNoise.from_config(CONFIG)
        with self.assertRaises(ValueError):
            noise(torch.rand(2, 3, 8, 8))

    def test_dark_pixels_get_less_noise_than_mid_tones(self):
        noise = SensorNoise.from_config(CONFIG)
        dark = noise(torch.full((3, 200, 200), 8.0 / 255.0)) * 255.0
        mid = noise(torch.full((3, 200, 200), 80.0 / 255.0)) * 255.0
        dark_luma = 0.299 * dark[0] + 0.587 * dark[1] + 0.114 * dark[2]
        mid_luma = 0.299 * mid[0] + 0.587 * mid[1] + 0.114 * mid[2]
        self.assertLess(float(dark_luma.std()), float(mid_luma.std()))


class DatasetHookTest(unittest.TestCase):
    def test_dataset_applies_the_augmentation_to_the_image_only(self):
        from synthetic_workbench.coco_detection_dataset import CocoDetectionDataset
        from PIL import Image
        import numpy as np

        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            Image.fromarray(np.full((16, 16, 3), 120, dtype=np.uint8)).save(directory / "f.png")
            coco = {
                "images": [{"id": 1, "file_name": "f.png", "width": 16, "height": 16}],
                "categories": [{"id": 1, "name": "003_cracker_box"}],
                "annotations": [
                    {"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 2, 3, 4], "area": 12}
                ],
            }
            (directory / "annotations_coco.json").write_text(json.dumps(coco), encoding="utf-8")

            plain = CocoDetectionDataset(directory)[0]
            marked = CocoDetectionDataset(directory, image_augmentation=lambda t: t * 0.0)[0]
            self.assertGreater(float(plain[0].max()), 0.0)
            self.assertEqual(float(marked[0].max()), 0.0)
            self.assertTrue(torch.equal(plain[1]["boxes"], marked[1]["boxes"]))
            self.assertTrue(torch.equal(plain[1]["labels"], marked[1]["labels"]))


if __name__ == "__main__":
    unittest.main()
