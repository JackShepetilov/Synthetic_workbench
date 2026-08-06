"""Reference implementation of the M7 scene composition, in ordinary Python.

The C++ sampler in `SWCaptureRig.cpp` must produce exactly this composition. Keeping
a readable reference here means the generator can be checked against a second,
independently written implementation instead of only against itself — the same
discipline that caught the confounded `domain_randomized_v1` pilot.

Two properties drive the design.

*Balance.* Class exposure must be even without a per-frame random draw, which would
only be balanced in expectation. Classes are therefore issued from a continuous
cyclic walk: the class sequence across the whole split is simply
`0, 1, ..., N-1, 0, 1, ...`, so every class is used an equal number of times whenever
the total draw count is a multiple of N.

*Random access.* D-015 requires frame `i` to be reproducible without generating
frames `0..i-1`, so the walk position is computed in closed form from the periodic
pattern rather than accumulated. `cursor(i) = (i // period) * per_period +
prefix[i % period]`.

Occlusion is **not** modelled here: it is a property of rendered geometry, not of the
plan. A simulated split therefore carries placeholder visibility values, and only the
composition and exposure parts of the dataset audit are meaningful against it.
"""

from __future__ import annotations

import json
from pathlib import Path


class CompositionPlan:
    def __init__(self, spec: dict) -> None:
        distribution = spec["scene_distribution"]
        self.period = int(distribution["pattern_period"])
        self.pattern = [
            (int(entry["total_objects"]), int(entry["primary_objects"]))
            for entry in distribution["pattern"]
        ]
        if len(self.pattern) != self.period:
            raise ValueError("pattern length does not match the declared period")
        self.primary_class_ids = [int(value) for value in spec["primary_class_ids"]]
        self.secondary_class_ids = [int(value) for value in spec["secondary_class_ids"]]
        if not self.primary_class_ids or not self.secondary_class_ids:
            raise ValueError("both class tiers must be non-empty")

        # Closed-form cursors: how many objects of each tier were issued before the
        # frame at a given offset inside one period.
        self.primary_prefix: list[int] = [0]
        self.secondary_prefix: list[int] = [0]
        for total, primary in self.pattern:
            secondary = total - primary
            if secondary < 0:
                raise ValueError("a pattern entry asks for more primary than total objects")
            self.primary_prefix.append(self.primary_prefix[-1] + primary)
            self.secondary_prefix.append(self.secondary_prefix[-1] + secondary)
        self.primary_per_period = self.primary_prefix[-1]
        self.secondary_per_period = self.secondary_prefix[-1]
        self.objects_per_period = self.primary_per_period + self.secondary_per_period

    def composition(self, frame_index: int) -> tuple[int, int]:
        """(total objects, primary objects) for one frame."""
        if frame_index < 0:
            raise ValueError("frame_index must be non-negative")
        return self.pattern[frame_index % self.period]

    def _cursor(self, frame_index: int, prefix: list[int], per_period: int) -> int:
        return (frame_index // self.period) * per_period + prefix[frame_index % self.period]

    def class_assignment(self, frame_index: int) -> list[int]:
        """Class identifiers placed in this frame, primary tier first."""
        total, primary_count = self.composition(frame_index)
        secondary_count = total - primary_count

        primary_cursor = self._cursor(frame_index, self.primary_prefix, self.primary_per_period)
        secondary_cursor = self._cursor(
            frame_index, self.secondary_prefix, self.secondary_per_period
        )
        assignment = [
            self.primary_class_ids[(primary_cursor + offset) % len(self.primary_class_ids)]
            for offset in range(primary_count)
        ]
        assignment.extend(
            self.secondary_class_ids[
                (secondary_cursor + offset) % len(self.secondary_class_ids)
            ]
            for offset in range(secondary_count)
        )
        if len(set(assignment)) != len(assignment):
            # A tier shorter than the per-frame demand would repeat a class in one
            # scene. That is legal for a renderer but breaks the one-instance-per-class
            # assumption the registry relies on, so it is refused loudly.
            raise ValueError(
                f"frame {frame_index} would place the same class twice: {assignment}"
            )
        return assignment

    def expected_annotations(self, frame_count: int) -> int:
        if frame_count % self.period:
            raise ValueError("frame_count must cover a whole number of pattern periods")
        return (frame_count // self.period) * self.objects_per_period


def load_plan(spec_path: Path) -> CompositionPlan:
    return CompositionPlan(json.loads(spec_path.read_text(encoding="utf-8")))


def simulate_split(plan: CompositionPlan, frame_count: int) -> dict:
    """A COCO-shaped document carrying only what the plan can actually determine.

    Occlusion and area are placeholders chosen to satisfy the declared quotas, so a
    dataset audit run against this document exercises composition and class exposure
    and says nothing about geometry.
    """
    images: list[dict] = []
    annotations: list[dict] = []
    annotation_id = 1
    # Placeholder occlusion cycle: 60% low, 24% medium, 16% hard, no severe.
    occlusion_cycle = [0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.15, 0.22, 0.30, 0.45, 0.55, 0.60]
    for frame_index in range(frame_count):
        image_id = frame_index + 1
        images.append({"id": image_id, "file_name": f"frame_{frame_index:06d}_rgb.png"})
        for position, class_id in enumerate(plan.class_assignment(frame_index)):
            annotations.append(
                {
                    "id": annotation_id,
                    "image_id": image_id,
                    "category_id": class_id,
                    "area": 1500,
                    "occlusion_fraction": occlusion_cycle[
                        (annotation_id - 1) % len(occlusion_cycle)
                    ],
                }
            )
            annotation_id += 1
    return {"images": images, "annotations": annotations}
