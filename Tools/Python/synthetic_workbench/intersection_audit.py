"""Do any two placed objects intersect?

An object resting on a table cannot share space with another one, and a training image
that shows two meshes fused is not a picture of anything. Nothing checked this until a
render was inspected by eye and showed a wood block driven through a bottle.

The test uses the world-space bounds the capture measured and recorded per frame, not a
footprint re-derived from the pivot and the registry size. That derivation is wrong for
a tipped object: the pivot sits at the upright bottom centre and ends up at the edge of
the footprint once the object is laid on its side, which made an earlier ad-hoc audit
report intersections that were not there and miss ones that were.

A world axis-aligned box encloses the mesh, so disjoint boxes prove the meshes are
disjoint. Overlapping boxes do not prove the meshes touch, so the report separates a
strict violation count from the penetration depth that produced it.
"""

from __future__ import annotations

import json
from pathlib import Path


REQUIRED_FIELDS = ("world_bounds_origin_cm", "world_bounds_extent_cm")


def _boxes(document: dict) -> list[dict]:
    boxes = []
    for entry in document.get("objects", []):
        if any(field not in entry for field in REQUIRED_FIELDS):
            raise ValueError(
                f"frame {document.get('frame_key')} object {entry.get('class_id')} has no "
                "recorded world bounds; it predates the intersection audit"
            )
        boxes.append(
            {
                "class_id": int(entry["class_id"]),
                "class_name": str(entry.get("class_name", entry["class_id"])),
                "origin": [float(v) for v in entry["world_bounds_origin_cm"]],
                "extent": [float(v) for v in entry["world_bounds_extent_cm"]],
            }
        )
    return boxes


def pair_penetration_cm(first: dict, second: dict) -> float:
    """Smallest translation along an axis that would separate the two boxes.

    Zero or negative means the boxes are already disjoint on at least one axis.
    """
    penetrations = []
    for axis in range(3):
        gap = (
            first["extent"][axis]
            + second["extent"][axis]
            - abs(first["origin"][axis] - second["origin"][axis])
        )
        penetrations.append(gap)
    return min(penetrations)


def audit_frame(document: dict, tolerance_cm: float = 0.0) -> dict:
    boxes = _boxes(document)
    violations = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            penetration = pair_penetration_cm(boxes[i], boxes[j])
            if penetration > tolerance_cm:
                violations.append(
                    {
                        "first": boxes[i]["class_name"],
                        "second": boxes[j]["class_name"],
                        "penetration_cm": round(penetration, 4),
                    }
                )
    violations.sort(key=lambda item: -item["penetration_cm"])
    return {
        "frame_key": document.get("frame_key"),
        "objects": len(boxes),
        "pairs": len(boxes) * (len(boxes) - 1) // 2,
        "violations": violations,
    }


def audit_run(run_directory: Path, tolerance_cm: float = 0.0) -> dict:
    frames = sorted(
        path
        for path in run_directory.glob("frame_*.json")
        if not path.name.endswith(("_visibility.json", "_annotations.json"))
    )
    if not frames:
        raise ValueError(f"no frame metadata found in {run_directory}")

    frame_reports = []
    frames_with_violation = 0
    total_violations = 0
    total_pairs = 0
    worst = None
    for path in frames:
        report = audit_frame(json.loads(path.read_text(encoding="utf-8")), tolerance_cm)
        total_pairs += report["pairs"]
        if report["violations"]:
            frames_with_violation += 1
            total_violations += len(report["violations"])
            candidate = report["violations"][0]
            if worst is None or candidate["penetration_cm"] > worst["penetration_cm"]:
                worst = {**candidate, "frame_key": report["frame_key"]}
        frame_reports.append(report)

    return {
        "run": str(run_directory.resolve()),
        "tolerance_cm": tolerance_cm,
        "frames": len(frames),
        "frames_with_violation": frames_with_violation,
        "frame_violation_share": round(frames_with_violation / len(frames), 6),
        "intersecting_pairs": total_violations,
        "total_pairs": total_pairs,
        "pair_violation_share": round(total_violations / total_pairs, 6) if total_pairs else 0.0,
        "worst": worst,
        "valid": total_violations == 0,
        "frames_detail": [report for report in frame_reports if report["violations"]],
    }
