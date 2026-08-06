from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.intersection_audit import (
    audit_frame,
    audit_run,
    pair_penetration_cm,
)


def box(class_id: int, name: str, origin, extent) -> dict:
    return {
        "class_id": class_id,
        "class_name": name,
        "world_bounds_origin_cm": list(origin),
        "world_bounds_extent_cm": list(extent),
    }


def frame(objects: list[dict], key: str = "frame_000000") -> dict:
    return {"frame_key": key, "objects": objects}


class PenetrationTests(unittest.TestCase):
    def test_boxes_apart_on_one_axis_do_not_intersect(self) -> None:
        first = {"origin": [0, 0, 0], "extent": [5, 5, 5]}
        second = {"origin": [20, 0, 0], "extent": [5, 5, 5]}
        self.assertLess(pair_penetration_cm(first, second), 0)

    def test_penetration_is_the_smallest_separating_move(self) -> None:
        first = {"origin": [0, 0, 0], "extent": [5, 5, 5]}
        # Deeply overlapped sideways, barely overlapped vertically.
        second = {"origin": [1, 0, 9], "extent": [5, 5, 5]}
        self.assertAlmostEqual(pair_penetration_cm(first, second), 1.0)

    def test_touching_boxes_are_not_a_violation(self) -> None:
        first = {"origin": [0, 0, 0], "extent": [5, 5, 5]}
        second = {"origin": [10, 0, 0], "extent": [5, 5, 5]}
        self.assertAlmostEqual(pair_penetration_cm(first, second), 0.0)


class FrameAuditTests(unittest.TestCase):
    def test_separated_scene_is_clean(self) -> None:
        report = audit_frame(frame([
            box(1, "a", (0, 0, 5), (4, 4, 5)),
            box(2, "b", (20, 0, 5), (4, 4, 5)),
            box(3, "c", (0, 20, 5), (4, 4, 5)),
        ]))
        self.assertEqual(report["violations"], [])
        self.assertEqual(report["pairs"], 3)

    def test_intersecting_pair_is_reported_with_its_depth(self) -> None:
        report = audit_frame(frame([
            box(1, "wood_block", (0, 0, 5), (10, 5, 5)),
            box(2, "bleach_cleanser", (6, 0, 5), (10, 5, 5)),
        ]))
        self.assertEqual(len(report["violations"]), 1)
        violation = report["violations"][0]
        self.assertEqual(violation["first"], "wood_block")
        self.assertEqual(violation["second"], "bleach_cleanser")
        self.assertAlmostEqual(violation["penetration_cm"], 10.0)

    def test_violations_are_sorted_worst_first(self) -> None:
        report = audit_frame(frame([
            box(1, "a", (0, 0, 5), (5, 5, 5)),
            box(2, "b", (9, 0, 5), (5, 5, 5)),
            box(3, "c", (1, 0, 5), (5, 5, 5)),
        ]))
        depths = [item["penetration_cm"] for item in report["violations"]]
        self.assertEqual(depths, sorted(depths, reverse=True))

    def test_a_tolerance_admits_a_shallow_touch(self) -> None:
        objects = [
            box(1, "a", (0, 0, 5), (5, 5, 5)),
            box(2, "b", (9.7, 0, 5), (5, 5, 5)),
        ]
        self.assertEqual(len(audit_frame(frame(objects))["violations"]), 1)
        self.assertEqual(len(audit_frame(frame(objects), tolerance_cm=0.5)["violations"]), 0)

    def test_missing_bounds_are_an_error_not_a_pass(self) -> None:
        document = frame([box(1, "a", (0, 0, 5), (5, 5, 5))])
        del document["objects"][0]["world_bounds_extent_cm"]
        with self.assertRaises(ValueError):
            audit_frame(document)


class RunAuditTests(unittest.TestCase):
    def write_run(self, directory: Path, frames: list[dict]) -> Path:
        run = directory / "run"
        run.mkdir()
        for index, document in enumerate(frames):
            (run / f"frame_{index:06d}.json").write_text(
                json.dumps(document), encoding="utf-8"
            )
            # Sidecars must be ignored by the frame discovery.
            (run / f"frame_{index:06d}_visibility.json").write_text("{}", encoding="utf-8")
        return run

    def test_clean_run_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            run = self.write_run(Path(directory), [
                frame([box(1, "a", (0, 0, 5), (4, 4, 5)), box(2, "b", (20, 0, 5), (4, 4, 5))]),
                frame([box(1, "a", (0, 0, 5), (4, 4, 5)), box(2, "b", (30, 0, 5), (4, 4, 5))]),
            ])
            report = audit_run(run)
        self.assertTrue(report["valid"])
        self.assertEqual(report["frames"], 2)
        self.assertEqual(report["intersecting_pairs"], 0)
        self.assertEqual(report["frames_detail"], [])

    def test_run_reports_shares_and_the_worst_offender(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            run = self.write_run(Path(directory), [
                frame([box(1, "a", (0, 0, 5), (4, 4, 5)), box(2, "b", (20, 0, 5), (4, 4, 5))]),
                frame([box(1, "a", (0, 0, 5), (5, 5, 5)), box(2, "b", (2, 0, 5), (5, 5, 5))],
                      key="frame_000001"),
            ])
            report = audit_run(run)
        self.assertFalse(report["valid"])
        self.assertEqual(report["frames_with_violation"], 1)
        self.assertEqual(report["frame_violation_share"], 0.5)
        self.assertEqual(report["worst"]["frame_key"], "frame_000001")
        self.assertAlmostEqual(report["worst"]["penetration_cm"], 8.0)

    def test_empty_directory_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                audit_run(Path(directory))


if __name__ == "__main__":
    unittest.main()
