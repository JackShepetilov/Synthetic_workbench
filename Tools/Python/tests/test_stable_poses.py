from __future__ import annotations

import unittest

import numpy as np

from synthetic_workbench.stable_poses import stable_poses


def box(x: float, y: float, z: float) -> np.ndarray:
    return np.array([[a, b, c] for a in (0.0, x) for b in (0.0, y) for c in (0.0, z)], dtype=np.float64)


def axes_of(poses: list[dict]) -> list[tuple[int, int, int]]:
    return [tuple(int(round(v)) for v in pose["up_axis_mesh"]) for pose in poses]


class StablePoseTest(unittest.TestCase):
    def test_cube_rests_on_every_face(self):
        poses = stable_poses(box(1.0, 1.0, 1.0))
        self.assertEqual(len(poses), 6)
        self.assertEqual(sorted(axes_of(poses)), sorted([
            (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)
        ]))
        for pose in poses:
            self.assertAlmostEqual(pose["toppling_tilt_degrees"], 45.0, delta=0.5)

    def test_slab_rests_only_on_its_two_broad_faces(self):
        poses = stable_poses(box(1.0, 1.0, 0.05))
        self.assertEqual(sorted(axes_of(poses)), sorted([(0, 0, 1), (0, 0, -1)]))
        # A slab is very hard to tip: the criterion should say so.
        self.assertGreater(poses[0]["toppling_tilt_degrees"], 80.0)

    def test_a_rod_lies_down_and_refuses_to_stand_on_end(self):
        poses = stable_poses(box(0.05, 0.05, 1.0))
        axes = axes_of(poses)
        self.assertNotIn((0, 0, 1), axes)
        self.assertNotIn((0, 0, -1), axes)
        self.assertEqual(len(axes), 4)

    def test_a_margin_expressed_as_a_fraction_of_size_would_have_rejected_the_rod(self):
        # The regression this guards: judging stability by margin over largest extent
        # rejects a pencil lying on its side, which is why the criterion is the tilt angle.
        poses = stable_poses(box(0.05, 0.05, 1.0))
        margins = [pose["toppling_margin"] for pose in poses]
        self.assertTrue(all(margin < 0.03 * 1.0 for margin in margins))
        self.assertTrue(all(pose["toppling_tilt_degrees"] > 40.0 for pose in poses))

    def test_poses_are_ordered_by_how_hard_they_are_to_tip(self):
        poses = stable_poses(box(1.0, 0.6, 0.3))
        tilts = [pose["toppling_tilt_degrees"] for pose in poses]
        self.assertEqual(tilts, sorted(tilts, reverse=True))

    def test_up_axes_are_unit_vectors(self):
        for pose in stable_poses(box(1.0, 0.6, 0.3)):
            self.assertAlmostEqual(float(np.linalg.norm(pose["up_axis_mesh"])), 1.0, places=4)

    def test_a_noisy_scan_of_a_flat_face_still_finds_it(self):
        # The reason contact is defined by extremity rather than coplanarity: a scanned
        # face carries millimetres of noise, and grouping by plane fits fragments it.
        rng = np.random.default_rng(11)
        points = []
        for a in np.linspace(0, 10, 22):
            for b in np.linspace(0, 10, 22):
                points.append([a, b, rng.normal(0.0, 0.03)])
                points.append([a, b, 4.0 + rng.normal(0.0, 0.03)])
        poses = stable_poses(np.array(points, dtype=np.float64))
        self.assertIn((0, 0, 1), axes_of(poses))
        self.assertIn((0, 0, -1), axes_of(poses))

    def test_max_poses_truncates_to_the_most_stable(self):
        full = stable_poses(box(1.0, 1.0, 1.0))
        limited = stable_poses(box(1.0, 1.0, 1.0), max_poses=2)
        self.assertEqual(len(limited), 2)
        self.assertEqual(limited, full[:2])

    def test_rejects_malformed_input(self):
        with self.assertRaises(ValueError):
            stable_poses(np.zeros((3, 3)))
        with self.assertRaises(ValueError):
            stable_poses(np.zeros((10, 2)))


if __name__ == "__main__":
    unittest.main()
