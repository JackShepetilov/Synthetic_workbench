import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.run_validation import (
    compare_deterministic_outputs,
    derive_frame_seed,
    validate_sample_bounds,
)


class RunValidationTests(unittest.TestCase):
    def test_frame_seed_derivation_has_stable_known_values(self) -> None:
        self.assertEqual(
            [derive_frame_seed(12345, index) for index in range(5)],
            [1868776673, 1162198605, 1788576683, 1604413160, 1195200802],
        )

    def test_sample_bounds_reject_out_of_range_value(self) -> None:
        config = {
            "object_x_min_cm": -8,
            "object_x_max_cm": 8,
            "object_y_min_cm": -8,
            "object_y_max_cm": 8,
            "object_yaw_min_degrees": 0,
            "object_yaw_max_degrees": 360,
            "camera_azimuth_min_degrees": -65,
            "camera_azimuth_max_degrees": -40,
            "camera_distance_min_cm": 62,
            "camera_distance_max_cm": 78,
            "camera_height_min_cm": 30,
            "camera_height_max_cm": 42,
            "camera_target_height_min_cm": 8,
            "camera_target_height_max_cm": 14,
            "camera_fov_min_degrees": 55,
            "camera_fov_max_degrees": 68,
            "light_intensity_min": 10,
            "light_intensity_max": 25,
        }
        metadata = {
            "frame_key": "frame_000000",
            "randomization": {
                "enabled": True,
                "object": {"x_cm": 0, "y_cm": 0, "yaw_degrees": 180},
                "camera": {
                    "azimuth_degrees": -50,
                    "distance_cm": 70,
                    "height_cm": 36,
                    "target_height_cm": 10,
                    "horizontal_fov_degrees": 60,
                },
                "light": {"intensity": 20},
            },
        }
        validate_sample_bounds(metadata, config)
        metadata["randomization"]["camera"]["distance_cm"] = 80
        with self.assertRaisesRegex(ValueError, "outside"):
            validate_sample_bounds(metadata, config)

    def test_deterministic_comparison_detects_changed_core_product(self) -> None:
        with tempfile.TemporaryDirectory() as first_temp, tempfile.TemporaryDirectory() as second_temp:
            first = Path(first_temp)
            second = Path(second_temp)
            manifest = {
                "base_seed": 12345,
                "frame_count": 2,
                "width": 640,
                "height": 480,
                "randomization_config": {"test": True},
            }
            for directory in (first, second):
                (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                for index in range(2):
                    key = f"frame_{index:06d}"
                    (directory / f"{key}.json").write_text(f"metadata-{index}", encoding="utf-8")
                    (directory / f"{key}_rgb.png").write_bytes(f"rgb-{index}".encode())
                    (directory / f"{key}_mask.png").write_bytes(f"mask-{index}".encode())
                    (directory / f"{key}_visibility.json").write_text(
                        f"visibility-{index}", encoding="utf-8"
                    )

            self.assertTrue(compare_deterministic_outputs(first, second)["identical"])
            (second / "frame_000001_mask.png").write_bytes(b"changed")
            comparison = compare_deterministic_outputs(first, second)
            self.assertFalse(comparison["identical"])
            self.assertEqual(comparison["mismatches"], ["frame_000001_mask.png"])

            (second / "frame_000001_visibility.json").write_text("changed", encoding="utf-8")
            comparison = compare_deterministic_outputs(first, second)
            self.assertEqual(
                comparison["mismatches"],
                ["frame_000001_mask.png", "frame_000001_visibility.json"],
            )


if __name__ == "__main__":
    unittest.main()
