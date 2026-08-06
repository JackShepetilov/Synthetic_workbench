from __future__ import annotations

import collections
import json
import unittest
from pathlib import Path

from synthetic_workbench.composition_plan import CompositionPlan, load_plan, simulate_split


PROJECT_ROOT = Path(__file__).resolve().parents[3]
REAL_SPEC = PROJECT_ROOT / "Config" / "SyntheticWorkbench" / "dataset_spec_m7.json"


def fixture_spec() -> dict:
    return {
        "primary_class_ids": [1, 2, 3],
        "secondary_class_ids": [4, 5],
        "scene_distribution": {
            "pattern_period": 4,
            "pattern": [
                {"total_objects": 3, "primary_objects": 2},
                {"total_objects": 2, "primary_objects": 0},
                {"total_objects": 3, "primary_objects": 3},
                {"total_objects": 2, "primary_objects": 1},
            ],
        },
    }


class PlanStructureTests(unittest.TestCase):
    def test_composition_follows_the_declared_pattern(self) -> None:
        plan = CompositionPlan(fixture_spec())
        self.assertEqual(plan.composition(0), (3, 2))
        self.assertEqual(plan.composition(1), (2, 0))
        self.assertEqual(plan.composition(5), (2, 0))  # period wraps
        self.assertEqual(plan.objects_per_period, 10)
        self.assertEqual(plan.primary_per_period, 6)

    def test_pattern_length_must_match_the_period(self) -> None:
        spec = fixture_spec()
        spec["scene_distribution"]["pattern_period"] = 5
        with self.assertRaises(ValueError):
            CompositionPlan(spec)

    def test_more_primary_than_total_is_rejected(self) -> None:
        spec = fixture_spec()
        spec["scene_distribution"]["pattern"][0] = {
            "total_objects": 1,
            "primary_objects": 2,
        }
        with self.assertRaises(ValueError):
            CompositionPlan(spec)

    def test_expected_annotations_requires_whole_periods(self) -> None:
        plan = CompositionPlan(fixture_spec())
        self.assertEqual(plan.expected_annotations(8), 20)
        with self.assertRaises(ValueError):
            plan.expected_annotations(7)


class RandomAccessTests(unittest.TestCase):
    """D-015: frame i must be reproducible without walking frames 0..i-1."""

    def sequential_assignment(self, plan: CompositionPlan, frame_count: int) -> list[list[int]]:
        primary_cursor = 0
        secondary_cursor = 0
        frames: list[list[int]] = []
        for frame_index in range(frame_count):
            total, primary_count = plan.composition(frame_index)
            secondary_count = total - primary_count
            assignment = [
                plan.primary_class_ids[(primary_cursor + offset) % len(plan.primary_class_ids)]
                for offset in range(primary_count)
            ]
            assignment.extend(
                plan.secondary_class_ids[
                    (secondary_cursor + offset) % len(plan.secondary_class_ids)
                ]
                for offset in range(secondary_count)
            )
            primary_cursor += primary_count
            secondary_cursor += secondary_count
            frames.append(assignment)
        return frames

    def test_closed_form_cursor_matches_a_sequential_walk(self) -> None:
        plan = CompositionPlan(fixture_spec())
        expected = self.sequential_assignment(plan, 40)
        for frame_index, wanted in enumerate(expected):
            self.assertEqual(plan.class_assignment(frame_index), wanted, f"frame {frame_index}")

    def test_a_late_frame_does_not_depend_on_earlier_frames(self) -> None:
        plan = CompositionPlan(fixture_spec())
        direct = plan.class_assignment(37)
        walked = self.sequential_assignment(plan, 38)[37]
        self.assertEqual(direct, walked)


class BalanceTests(unittest.TestCase):
    def test_no_class_repeats_inside_one_frame(self) -> None:
        plan = CompositionPlan(fixture_spec())
        for frame_index in range(40):
            assignment = plan.class_assignment(frame_index)
            self.assertEqual(len(assignment), len(set(assignment)))

    def test_a_tier_too_small_for_the_scene_is_refused(self) -> None:
        spec = fixture_spec()
        # Ask for three secondary objects while only two secondary classes exist.
        spec["scene_distribution"]["pattern"][1] = {
            "total_objects": 3,
            "primary_objects": 0,
        }
        plan = CompositionPlan(spec)
        with self.assertRaises(ValueError):
            plan.class_assignment(1)

    def test_real_specification_balances_both_tiers(self) -> None:
        plan = load_plan(REAL_SPEC)
        counts: collections.Counter[int] = collections.Counter()
        for frame_index in range(3000):
            counts.update(plan.class_assignment(frame_index))
        primary = {counts[class_id] for class_id in plan.primary_class_ids}
        secondary = {counts[class_id] for class_id in plan.secondary_class_ids}
        # Every class is drawn about equally often. The pattern used to place the five primary
        # classes 990 times each against 560 for the other sixteen, which was right while only
        # those five were scored; all twenty-one are scored now, so the tiers differ only by
        # the rounding that an integer pattern cannot avoid.
        self.assertLessEqual(max(primary) - min(primary), 1)
        self.assertLessEqual(max(secondary) - min(secondary), 1)
        spread = max(max(primary), max(secondary)) - min(min(primary), min(secondary))
        self.assertLessEqual(spread, 0.05 * min(min(primary), min(secondary)))
        self.assertEqual(sum(counts.values()), plan.expected_annotations(3000))

    def test_every_class_appears_in_at_least_four_scene_sizes(self) -> None:
        plan = load_plan(REAL_SPEC)
        sizes: dict[int, set[int]] = collections.defaultdict(set)
        for frame_index in range(3000):
            total, _ = plan.composition(frame_index)
            for class_id in plan.class_assignment(frame_index):
                sizes[class_id].add(total)
        for class_id, observed in sorted(sizes.items()):
            self.assertGreaterEqual(len(observed), 4, f"class {class_id}: {sorted(observed)}")


class SimulationTests(unittest.TestCase):
    def test_simulated_split_has_the_expected_shape(self) -> None:
        plan = load_plan(REAL_SPEC)
        document = simulate_split(plan, 200)
        self.assertEqual(len(document["images"]), 200)
        self.assertEqual(len(document["annotations"]), plan.expected_annotations(200))
        self.assertTrue(
            all("occlusion_fraction" in item for item in document["annotations"])
        )


if __name__ == "__main__":
    unittest.main()
