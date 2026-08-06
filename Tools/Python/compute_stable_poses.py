"""Derive each object's physically stable resting orientations from its own geometry.

The generator currently applies the same three orientations to all twenty-one classes —
identity, pitch 90 and roll 90, uniformly — so a mug lies on its side a third of the time
and scissors stand on edge. Real objects rest in a small set of stable poses, and which
poses those are is a property of the mesh, not of the six real scenes we happen to have.

Method. Take the convex hull of the source scan. A rigid body resting on a plane is stable
on a hull facet exactly when the vertical projection of its centre of mass falls inside that
facet's support polygon; the further inside, the more it must be tilted before it topples.
Facets that are nearly coplanar are merged first, because a scan turns one flat face into
hundreds of triangles and each alone would be too small to support anything.

The output records, per class, the mesh-local axis that points up in each stable pose. The
rotation itself is built in the engine with `FQuat::FindBetweenNormals`, so no Euler
convention has to be agreed between this file and the renderer.

    py -3 Tools\\Python\\compute_stable_poses.py --output Config\\SyntheticWorkbench\\resting_poses_m7.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull

COPLANAR_DEGREES = 8.0
# A pose counts as stable only if the centre of mass projects this far inside the support
# polygon, as a fraction of the object's largest dimension. A knife-edge balance is stable
# in the mathematical sense and useless in a scene.
MARGIN_FRACTION = 0.04


def load_obj_vertices(path: Path) -> np.ndarray:
    vertices = []
    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            if line.startswith("v "):
                parts = line.split()
                vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
    if not vertices:
        raise ValueError(f"no vertices in {path}")
    return np.asarray(vertices, dtype=np.float64)


def hull_centroid(points: np.ndarray, hull: ConvexHull) -> np.ndarray:
    """Volume centroid of the hull, as the centre of mass of a uniform-density solid."""
    interior = points[hull.vertices].mean(axis=0)
    total = 0.0
    weighted = np.zeros(3)
    for simplex in hull.simplices:
        a, b, c = points[simplex]
        volume = float(np.dot(a - interior, np.cross(b - interior, c - interior))) / 6.0
        centre = (a + b + c + interior) / 4.0
        total += volume
        weighted += volume * centre
    if abs(total) < 1e-12:
        return interior
    return weighted / total


def merged_facets(points: np.ndarray, hull: ConvexHull) -> list[tuple[np.ndarray, list[int]]]:
    """Group hull facets whose outward normals agree to within COPLANAR_DEGREES."""
    normals = hull.equations[:, :3]
    offsets = hull.equations[:, 3]
    limit = np.cos(np.radians(COPLANAR_DEGREES))
    groups: list[dict] = []
    for index in range(len(normals)):
        normal = normals[index]
        placed = False
        for group in groups:
            if float(np.dot(normal, group["normal"])) >= limit and abs(offsets[index] - group["offset"]) < 0.002:
                group["members"].append(index)
                stacked = normals[group["members"]]
                group["normal"] = stacked.mean(axis=0) / np.linalg.norm(stacked.mean(axis=0))
                group["offset"] = float(np.mean(offsets[group["members"]]))
                placed = True
                break
        if not placed:
            groups.append({"normal": normal.copy(), "offset": float(offsets[index]), "members": [index]})
    out = []
    for group in groups:
        vertex_ids = sorted({int(v) for member in group["members"] for v in hull.simplices[member]})
        out.append((group["normal"], vertex_ids))
    return out


def support_margin(points: np.ndarray, vertex_ids: list[int], normal: np.ndarray, centre: np.ndarray) -> float:
    """Signed distance from the projected centre of mass to the support polygon's edge."""
    reference = points[vertex_ids[0]]
    axis_u = np.cross(normal, np.array([0.0, 0.0, 1.0]))
    if np.linalg.norm(axis_u) < 1e-6:
        axis_u = np.cross(normal, np.array([0.0, 1.0, 0.0]))
    axis_u = axis_u / np.linalg.norm(axis_u)
    axis_v = np.cross(normal, axis_u)

    flat = np.array([[np.dot(points[i] - reference, axis_u), np.dot(points[i] - reference, axis_v)] for i in vertex_ids])
    target = np.array([np.dot(centre - reference, axis_u), np.dot(centre - reference, axis_v)])
    if len(flat) < 3:
        return -np.inf
    try:
        polygon = ConvexHull(flat)
    except Exception:
        return -np.inf
    # Hull equations are outward normals: a negative value means inside, so the distance to
    # the nearest edge is the negation of the largest.
    distances = polygon.equations[:, :2] @ target + polygon.equations[:, 2]
    return float(-distances.max())


def stable_poses(vertices: np.ndarray) -> list[dict]:
    hull = ConvexHull(vertices)
    centre = hull_centroid(vertices, hull)
    extent = float(np.max(vertices.max(axis=0) - vertices.min(axis=0)))
    minimum_margin = MARGIN_FRACTION * extent

    poses = []
    for normal, vertex_ids in merged_facets(vertices, hull):
        margin = support_margin(vertices, vertex_ids, normal, centre)
        if margin < minimum_margin:
            continue
        # Resting on this facet puts its outward normal downwards, so the mesh axis that
        # ends up pointing at the sky is the opposite one.
        up = -normal
        area_points = vertices[vertex_ids]
        span = float(np.linalg.norm(area_points.max(axis=0) - area_points.min(axis=0)))
        poses.append(
            {
                "up_axis_mesh": [round(float(v), 6) for v in (up / np.linalg.norm(up))],
                "support_margin_cm": round(margin * 100.0, 4),
                "support_span_cm": round(span * 100.0, 4),
            }
        )
    poses.sort(key=lambda p: -p["support_margin_cm"])
    return poses


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path("Data/Source/YCB"))
    parser.add_argument("--catalog", type=Path, default=Path("Config/SyntheticWorkbench/ycbv_object_catalog.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-poses", type=int, default=4)
    args = parser.parse_args()

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    document = {
        "schema_version": 1,
        "purpose": "Physically stable resting orientations per class, computed from mesh geometry.",
        "method": {
            "tool": "Tools/Python/compute_stable_poses.py",
            "coplanar_merge_degrees": COPLANAR_DEGREES,
            "minimum_support_margin_fraction_of_extent": MARGIN_FRACTION,
            "frame": "up_axis_mesh is a unit vector in the mesh's own coordinates; the renderer "
                     "builds the rotation with FQuat::FindBetweenNormals so no Euler convention "
                     "is shared between the two",
            "note": "Poses are kept in descending order of support margin and truncated to the "
                    "most stable few, because a scan produces many barely-stable slivers.",
        },
        "objects": {},
    }

    for entry in catalog["objects"]:
        name = str(entry["name"])
        obj_path = args.source_root / name / "google_16k" / "textured.obj"
        if not obj_path.is_file():
            print(f"{name:24s} SOURCE MISSING")
            continue
        vertices = load_obj_vertices(obj_path)
        poses = stable_poses(vertices)[: args.max_poses]
        document["objects"][name] = {
            "class_id": int(entry["class_id"]),
            "vertex_count": int(len(vertices)),
            "stable_poses": poses,
        }
        axes = ", ".join(
            f"[{p['up_axis_mesh'][0]:+.2f} {p['up_axis_mesh'][1]:+.2f} {p['up_axis_mesh'][2]:+.2f}] "
            f"m={p['support_margin_cm']:.2f}cm"
            for p in poses
        )
        print(f"{name:24s} {len(poses)} stable  {axes}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
