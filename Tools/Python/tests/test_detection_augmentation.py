from __future__ import annotations

import unittest
from pathlib import Path

import torch

from synthetic_workbench.detection_augmentation import CorrelatedSensorNoise, DetectionAugmentation

CONFIG = Path(__file__).resolve().parents[3] / "Config" / "SyntheticWorkbench" / "sensor_noise_m7.json"


def sample(boxes: list[list[float]], size: tuple[int, int] = (120, 160)):
    image = torch.rand(3, *size)
    target = {
        "boxes": torch.tensor(boxes, dtype=torch.float32).reshape(-1, 4),
        "labels": torch.arange(1, len(boxes) + 1, dtype=torch.int64),
        "area": torch.tensor([(b[2] - b[0]) * (b[3] - b[1]) for b in boxes], dtype=torch.float32),
        "iscrowd": torch.zeros(len(boxes), dtype=torch.int64),
        "image_id": torch.tensor(1),
    }
    return image, target


class FlipTest(unittest.TestCase):
    def test_a_flip_carries_the_boxes(self):
        torch.manual_seed(0)
        aug = DetectionAugmentation(
            horizontal_flip_probability=1.0, scale_range=(1.0, 1.0),
            brightness=0.0, contrast=0.0, saturation=0.0,
        )
        image, target = sample([[10.0, 20.0, 40.0, 60.0]])
        out_image, out_target = aug(image, target)
        self.assertTrue(torch.equal(out_image, torch.flip(image, dims=[2])))
        # width 160, so x spans 10..40 become 120..150
        torch.testing.assert_close(out_target["boxes"][0], torch.tensor([120.0, 20.0, 150.0, 60.0]))

    def test_no_flip_leaves_the_boxes_alone(self):
        aug = DetectionAugmentation(
            horizontal_flip_probability=0.0, scale_range=(1.0, 1.0),
            brightness=0.0, contrast=0.0, saturation=0.0,
        )
        image, target = sample([[10.0, 20.0, 40.0, 60.0]])
        _, out_target = aug(image, target)
        torch.testing.assert_close(out_target["boxes"], target["boxes"])


class ScaleTest(unittest.TestCase):
    def test_zooming_in_grows_the_box_and_keeps_it_centred(self):
        torch.manual_seed(3)
        aug = DetectionAugmentation(
            horizontal_flip_probability=0.0, scale_range=(2.0, 2.0),
            brightness=0.0, contrast=0.0, saturation=0.0,
        )
        # A box centred in the image should stay centred and double in size.
        image, target = sample([[70.0, 50.0, 90.0, 70.0]])
        out_image, out_target = aug(image, target)
        self.assertEqual(out_image.shape, image.shape)
        box = out_target["boxes"][0]
        self.assertAlmostEqual(float((box[0] + box[2]) / 2), 80.0, delta=1.0)
        self.assertAlmostEqual(float((box[3] - box[1])), 40.0, delta=1.5)

    def test_zooming_out_shrinks_the_box_and_pads(self):
        torch.manual_seed(5)
        aug = DetectionAugmentation(
            horizontal_flip_probability=0.0, scale_range=(0.5, 0.5),
            brightness=0.0, contrast=0.0, saturation=0.0,
        )
        image, target = sample([[60.0, 40.0, 100.0, 80.0]])
        out_image, out_target = aug(image, target)
        self.assertEqual(out_image.shape, image.shape)
        box = out_target["boxes"][0]
        self.assertAlmostEqual(float(box[2] - box[0]), 20.0, delta=1.5)
        # the padding is black, so the corners must be exactly zero
        self.assertEqual(float(out_image[:, 0, 0].abs().max()), 0.0)

    def test_boxes_stay_inside_the_image(self):
        torch.manual_seed(7)
        aug = DetectionAugmentation(horizontal_flip_probability=0.5, scale_range=(0.6, 1.6))
        for _ in range(30):
            image, target = sample([[5.0, 5.0, 155.0, 115.0], [70.0, 50.0, 90.0, 70.0]])
            _, out = aug(image, target)
            if out["boxes"].numel():
                self.assertGreaterEqual(float(out["boxes"].min()), 0.0)
                self.assertLessEqual(float(out["boxes"][:, 0::2].max()), 160.0)
                self.assertLessEqual(float(out["boxes"][:, 1::2].max()), 120.0)

    def test_a_box_cropped_to_a_sliver_is_dropped_with_its_label(self):
        torch.manual_seed(11)
        aug = DetectionAugmentation(
            horizontal_flip_probability=0.0, scale_range=(3.0, 3.0),
            brightness=0.0, contrast=0.0, saturation=0.0,
        )
        # A box at the far edge leaves the frame entirely when the image is tripled.
        image, target = sample([[0.0, 0.0, 6.0, 6.0], [70.0, 50.0, 90.0, 70.0]])
        _, out = aug(image, target)
        self.assertEqual(out["boxes"].shape[0], out["labels"].shape[0])
        self.assertEqual(out["boxes"].shape[0], out["area"].shape[0])
        self.assertLess(out["boxes"].shape[0], 2)


class PhotometricTest(unittest.TestCase):
    def test_colour_jitter_stays_in_range_and_leaves_boxes_alone(self):
        torch.manual_seed(13)
        aug = DetectionAugmentation(horizontal_flip_probability=0.0, scale_range=(1.0, 1.0))
        image, target = sample([[10.0, 20.0, 40.0, 60.0]])
        out_image, out_target = aug(image, target)
        self.assertGreaterEqual(float(out_image.min()), 0.0)
        self.assertLessEqual(float(out_image.max()), 1.0)
        torch.testing.assert_close(out_target["boxes"], target["boxes"])


class CorrelatedNoiseTest(unittest.TestCase):
    def test_correlated_noise_keeps_the_measured_amplitude(self):
        torch.manual_seed(17)
        white = CorrelatedSensorNoise.from_config(CONFIG, correlation_radius=0)
        correlated = CorrelatedSensorNoise.from_config(CONFIG, correlation_radius=2)
        flat = torch.full((3, 256, 256), 80.0 / 255.0)
        a = (white(flat) * 255.0)[0]
        b = (correlated(flat) * 255.0)[0]
        # Same per-pixel spread within a reasonable margin...
        self.assertAlmostEqual(float(a.std()), float(b.std()), delta=1.5)

    def test_correlated_noise_has_less_high_frequency_energy(self):
        torch.manual_seed(19)
        white = CorrelatedSensorNoise.from_config(CONFIG, correlation_radius=0)
        correlated = CorrelatedSensorNoise.from_config(CONFIG, correlation_radius=2)
        flat = torch.full((3, 256, 256), 80.0 / 255.0)

        def roughness(image: torch.Tensor) -> float:
            plane = image[0]
            return float((plane[:, 1:] - plane[:, :-1]).abs().mean())

        # ...but spread over larger neighbourhoods, which is the whole point: at equal
        # variance it takes far less of the fine texture with it.
        self.assertLess(roughness(correlated(flat)), roughness(white(flat)))

    def test_rejects_a_negative_radius(self):
        with self.assertRaises(ValueError):
            CorrelatedSensorNoise.from_config(CONFIG, correlation_radius=-1)


class ConstructionTest(unittest.TestCase):
    def test_rejects_impossible_settings(self):
        with self.assertRaises(ValueError):
            DetectionAugmentation(horizontal_flip_probability=1.5)
        with self.assertRaises(ValueError):
            DetectionAugmentation(scale_range=(0.0, 1.0))
        with self.assertRaises(ValueError):
            DetectionAugmentation(scale_range=(1.5, 1.0))


if __name__ == "__main__":
    unittest.main()
