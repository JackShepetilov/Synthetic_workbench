from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.paired_renderer_audit import audit_paired_renderers


def _manifest(renderer: str) -> dict:
    return {
        "base_seed": 510001,
        "frame_count": 1,
        "placement_policy": "rotating_three_object_measured_occlusion_v4",
        "class_catalog": [{"id": 1, "name": "003_cracker_box"}],
        "renderer_variant": renderer,
        "mask_proxy_warmup_policy": (
            "frame_zero_all_registered_target_and_occluder_roles"
        ),
        "mask_proxy_warmup_cycles": 2,
    }


def _metadata(domain: bool) -> dict:
    randomization = {
        "base_seed": 510001,
        "frame_index": 0,
        "frame_seed": 1723578853,
        "object": {"x_cm": 0.0},
        "objects": [{"instance_id": 1}],
        "camera": {"horizontal_fov_degrees": 60.0},
        "light": {"intensity": 12.0, "rgb_linear": [1.0, 1.0, 1.0]},
    }
    if domain:
        randomization["domain"] = {"saturation": 1.1}
        randomization["light"]["rgb_linear"] = [0.9, 1.0, 0.95]
    return {
        "frame_key": "frame_000000",
        "frame_index": 0,
        "base_seed": 510001,
        "seed": 1723578853,
        "width": 640,
        "height": 480,
        "camera": {"horizontal_fov_degrees": 60.0},
        "objects": [{"instance_id": 1}],
        "randomization": randomization,
    }


class PairedRendererAuditTests(unittest.TestCase):
    def _make_pair(self, root: Path) -> tuple[Path, Path]:
        narrow = root / "narrow"
        domain = root / "domain"
        narrow.mkdir()
        domain.mkdir()
        (narrow / "run_manifest.json").write_text(
            json.dumps(_manifest("narrow_v1")), encoding="utf-8"
        )
        (domain / "run_manifest.json").write_text(
            json.dumps(_manifest("domain_randomized_v4")), encoding="utf-8"
        )
        key = "frame_000000"
        (narrow / f"{key}.json").write_text(
            json.dumps(_metadata(False)), encoding="utf-8"
        )
        (domain / f"{key}.json").write_text(
            json.dumps(_metadata(True)), encoding="utf-8"
        )
        for directory in (narrow, domain):
            (directory / f"{key}_mask.png").write_bytes(b"same-mask")
            (directory / f"{key}_visibility.json").write_bytes(b"same-visibility")
        (narrow / f"{key}_rgb.png").write_bytes(b"narrow-rgb")
        (domain / f"{key}_rgb.png").write_bytes(b"domain-rgb")
        return narrow, domain

    def test_accepts_exact_labels_and_different_rgb(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            narrow, domain = self._make_pair(Path(temporary))
            report = audit_paired_renderers(narrow, domain)
        self.assertTrue(report["valid"])
        self.assertEqual(report["exact_mask_matches"], 1)
        self.assertEqual(report["rgb_differences"], 1)

    def test_rejects_changed_mask(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            narrow, domain = self._make_pair(Path(temporary))
            (domain / "frame_000000_mask.png").write_bytes(b"changed-mask")
            with self.assertRaisesRegex(ValueError, "exact instance masks differ"):
                audit_paired_renderers(narrow, domain)

    def test_rejects_legacy_domain_renderer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            narrow, domain = self._make_pair(Path(temporary))
            legacy = _manifest("domain_randomized_v3")
            (domain / "run_manifest.json").write_text(
                json.dumps(legacy), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "domain_randomized_v4"):
                audit_paired_renderers(narrow, domain)


if __name__ == "__main__":
    unittest.main()
