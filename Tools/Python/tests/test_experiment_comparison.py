from __future__ import annotations

import unittest

from synthetic_workbench.experiment_comparison import build_real_comparison


def _summary(checkpoint: str, map50: float, class_ap: float) -> dict:
    return {
        "model_name": "detector",
        "checkpoint_sha256": checkpoint,
        "manifest_sha256": "manifest",
        "image_count": 10,
        "metrics": {
            "iou_threshold": 0.5,
            "score_threshold": 0.5,
            "map50": map50,
            "precision": 0.4,
            "recall": 0.6,
            "per_class": {
                "1": {
                    "class_name": "object",
                    "support": 5,
                    "ap50": class_ap,
                }
            },
        },
    }


class ExperimentComparisonTests(unittest.TestCase):
    def test_computes_domain_minus_narrow_delta(self) -> None:
        comparison = build_real_comparison(
            _summary("narrow", 0.4, 0.3),
            _summary("domain", 0.55, 0.6),
        )
        self.assertAlmostEqual(comparison["metrics"]["map50"]["delta"], 0.15)
        self.assertAlmostEqual(comparison["per_class"]["1"]["delta_ap50"], 0.3)

    def test_rejects_different_real_manifest(self) -> None:
        narrow = _summary("narrow", 0.4, 0.3)
        randomized = _summary("domain", 0.55, 0.6)
        randomized["manifest_sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "manifest_sha256"):
            build_real_comparison(narrow, randomized)


if __name__ == "__main__":
    unittest.main()
