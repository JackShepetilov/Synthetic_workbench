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
        # Weights renormalize over whatever survives, so compare the poses themselves.
        self.assertEqual(
            [(p["up_axis_mesh"], p["toppling_tilt_degrees"]) for p in limited],
            [(p["up_axis_mesh"], p["toppling_tilt_degrees"]) for p in full[:2]],
        )

    def test_rejects_malformed_input(self):
        with self.assertRaises(ValueError):
            stable_poses(np.zeros((3, 3)))
        with self.assertRaises(ValueError):
            stable_poses(np.zeros((10, 2)))


class NaturalPoseTest(unittest.TestCase):
    def test_recovery_is_off_by_default_and_will_not_stand_a_rod_on_end(self):
        rod = box(0.05, 0.05, 1.0)
        self.assertNotIn((0, 0, 1), axes_of(stable_poses(rod)))
        # Even asked for, it refuses: trusting the normalization is not believing that
        # anything can balance. The rod survives a tilt of about three degrees.
        self.assertNotIn((0, 0, 1), axes_of(stable_poses(rod, recover_natural_pose=True)))

    def test_recovery_restores_a_box_whose_base_is_marginal(self):
        # A box tall enough that its upright pose sits just under the ordinary threshold.
        tall = box(1.0, 3.0, 4.0)
        without = stable_poses(tall)
        with_recovery = stable_poses(tall, recover_natural_pose=True)
        if (0, 0, 1) not in axes_of(without):
            self.assertIn((0, 0, 1), axes_of(with_recovery))

    def test_the_natural_pose_takes_the_declared_share(self):
        poses = stable_poses(box(1.0, 1.0, 1.0), natural_pose_share=0.5)
        natural = [p for p in poses if p.get("natural_orientation")]
        self.assertEqual(len(natural), 1)
        self.assertAlmostEqual(natural[0]["weight"], 0.5, places=6)
        self.assertAlmostEqual(sum(p["weight"] for p in poses), 1.0, places=5)

    def test_share_of_zero_leaves_the_energy_weighting_alone(self):
        poses = stable_poses(box(1.0, 0.6, 0.3), natural_pose_share=0.0)
        self.assertFalse(any(p.get("natural_orientation") for p in poses))


if __name__ == "__main__":
    unittest.main()


class VolumeCentroidTest(unittest.TestCase):
    """The centroid is the input every stability judgement depends on, and it was wrong.

    SciPy's hull facets are not consistently wound, so summing raw signed tetrahedron
    volumes cancelled most of the object away. A cube, a slab and a rod are all symmetric
    enough that the error vanished, which is why the first version of this file passed.
    These cases are asymmetric on purpose.
    """

    def test_pyramid_centroid_sits_a_quarter_of_the_way_up(self):
        from scipy.spatial import ConvexHull

        from synthetic_workbench.stable_poses import volume_centroid

        base = [[-1.0, -1.0, 0.0], [1.0, -1.0, 0.0], [1.0, 1.0, 0.0], [-1.0, 1.0, 0.0]]
        points = np.array(base + [[0.0, 0.0, 4.0]], dtype=np.float64)
        centroid = volume_centroid(points, ConvexHull(points))
        self.assertAlmostEqual(centroid[0], 0.0, places=6)
        self.assertAlmostEqual(centroid[1], 0.0, places=6)
        self.assertAlmostEqual(centroid[2], 1.0, places=6)

    def test_offset_box_centroid_is_its_centre(self):
        from scipy.spatial import ConvexHull

        from synthetic_workbench.stable_poses import volume_centroid

        points = np.array(
            [[x, y, z] for x in (10.0, 14.0) for y in (-3.0, 5.0) for z in (7.0, 8.0)],
            dtype=np.float64,
        )
        centroid = volume_centroid(points, ConvexHull(points))
        np.testing.assert_allclose(centroid, [12.0, 1.0, 7.5], atol=1e-6)

    def test_a_tall_cylinder_stands_on_its_ends(self):
        from synthetic_workbench.stable_poses import stable_poses

        angles = np.linspace(0.0, 2.0 * np.pi, 64, endpoint=False)
        ring = np.column_stack([5.0 * np.cos(angles), 5.0 * np.sin(angles)])
        points = np.vstack([
            np.column_stack([ring, np.zeros(len(ring))]),
            np.column_stack([ring, np.full(len(ring), 14.0)]),
        ])
        axes = axes_of(stable_poses(points))
        self.assertIn((0, 0, 1), axes)
        self.assertIn((0, 0, -1), axes)
