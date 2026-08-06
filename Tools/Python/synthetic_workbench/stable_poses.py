"""Physically stable resting orientations of a rigid body, from its geometry alone.

A body resting on a plane is stable when the vertical projection of its centre of mass
falls inside the polygon its contact points span, and the distance from that projection to
the polygon's edge is how far it can be tilted before it topples. That distance is the
useful quantity: a pose can be stable in the mathematical sense and still be a knife-edge
balance no real scene would contain.

The one thing that has to be right for a laser scan is what counts as a face. A scanned flat
face is not flat — it carries millimetres of noise, so its triangles disagree on both normal
and plane offset, and grouping by coplanarity fragments it into slivers that support nothing.
Contact is therefore defined by *extremity* rather than by planarity: for a candidate
direction, the contact set is every point within a tolerance of the furthest one along it.
That is what actually touches the table, and it is indifferent to how the face is triangulated.
"""

from __future__ import annotations

import numpy as np
from scipy.spatial import ConvexHull

# Candidate down-directions closer than this are the same resting pose.
DIRECTION_MERGE_DEGREES = 12.0
# A point this close to the extreme, as a fraction of the object's size, is touching.
CONTACT_TOLERANCE_FRACTION = 0.02
# Minimum tilt, in degrees, that the object must survive before it topples. This is the
# physically meaningful criterion and the scale-free one: a margin expressed as a fraction
# of the object's size rejects a pencil lying on its side, which is perfectly stable, while
# accepting a tall box standing on end, which is not.
DEFAULT_MINIMUM_TILT_DEGREES = 15.0


def volume_centroid(points: np.ndarray, hull: ConvexHull) -> np.ndarray:
    """Centre of mass of the solid convex hull at uniform density."""
    interior = points[hull.vertices].mean(axis=0)
    total = 0.0
    weighted = np.zeros(3)
    for simplex in hull.simplices:
        a, b, c = points[simplex]
        volume = float(np.dot(a - interior, np.cross(b - interior, c - interior))) / 6.0
        total += volume
        weighted += volume * (a + b + c + interior) / 4.0
    if abs(total) < 1e-12:
        return interior
    return weighted / total


def candidate_directions(hull: ConvexHull) -> list[np.ndarray]:
    """Distinct outward facet normals, area-weighted, merged by angle."""
    normals = hull.equations[:, :3]
    areas = np.zeros(len(normals))
    points = hull.points
    for index, simplex in enumerate(hull.simplices):
        a, b, c = points[simplex]
        areas[index] = 0.5 * float(np.linalg.norm(np.cross(b - a, c - a)))
    order = np.argsort(-areas)
    limit = np.cos(np.radians(DIRECTION_MERGE_DEGREES))
    kept: list[np.ndarray] = []
    for index in order:
        normal = normals[index]
        if all(float(np.dot(normal, other)) < limit for other in kept):
            kept.append(normal / np.linalg.norm(normal))
    return kept


def contact_margin(points: np.ndarray, down: np.ndarray, centre: np.ndarray, extent: float) -> tuple[float, float, float]:
    """Toppling margin, contact-patch span and centre-of-mass height for resting on ``down``."""
    projection = points @ down
    tolerance = CONTACT_TOLERANCE_FRACTION * extent
    contact = points[projection >= projection.max() - tolerance]
    if len(contact) < 3:
        return -np.inf, 0.0, 0.0
    # How high the centre of mass sits above what touches the table.
    com_height = float(projection.max() - centre @ down)

    axis_u = np.cross(down, np.array([0.0, 0.0, 1.0]))
    if np.linalg.norm(axis_u) < 1e-6:
        axis_u = np.cross(down, np.array([0.0, 1.0, 0.0]))
    axis_u /= np.linalg.norm(axis_u)
    axis_v = np.cross(down, axis_u)

    flat = np.column_stack([contact @ axis_u, contact @ axis_v])
    target = np.array([float(centre @ axis_u), float(centre @ axis_v)])
    span = float(np.linalg.norm(flat.max(axis=0) - flat.min(axis=0)))
    try:
        polygon = ConvexHull(flat)
    except Exception:
        return -np.inf, span, com_height
    # 2D hull equations are outward: inside is negative, so the distance to the nearest
    # edge is the negation of the largest value.
    distances = polygon.equations[:, :2] @ target + polygon.equations[:, 2]
    return float(-distances.max()), span, com_height


def stable_poses(
    vertices: np.ndarray,
    minimum_tilt_degrees: float = DEFAULT_MINIMUM_TILT_DEGREES,
    max_poses: int | None = None,
) -> list[dict]:
    """Resting poses, most stable first, each naming the mesh axis that ends up pointing up."""
    points = np.asarray(vertices, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError(f"expected an (N, 3) vertex array, got {points.shape}")
    if len(points) < 4:
        raise ValueError("at least four vertices are required")
    hull = ConvexHull(points)
    centre = volume_centroid(points, hull)
    extent = float(np.max(points.max(axis=0) - points.min(axis=0)))

    poses = []
    for down in candidate_directions(hull):
        margin, span, com_height = contact_margin(points, down, centre, extent)
        if not np.isfinite(margin) or margin <= 0.0:
            continue
        tilt = float(np.degrees(np.arctan2(margin, max(com_height, 1e-9))))
        if tilt < minimum_tilt_degrees:
            continue
        up = -down
        poses.append(
            {
                "up_axis_mesh": [round(float(v), 6) for v in up],
                "toppling_tilt_degrees": round(tilt, 2),
                "toppling_margin": round(float(margin), 6),
                "contact_span": round(float(span), 6),
            }
        )
    poses.sort(key=lambda pose: -pose["toppling_tilt_degrees"])
    return poses if max_poses is None else poses[:max_poses]
