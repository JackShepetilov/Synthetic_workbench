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
# Share of appearances reserved for the pose the object was normalized in. Every mesh in
# this project is stored resting on z = 0 in the orientation it is designed to sit in, so
# its +Z is the natural "up" — an internal fact about the asset, not a measurement of the
# evaluation population. Weighting by toppling energy alone has no way to know it, and
# treats a tuna can standing on its blank underside as exactly as likely as one showing its
# printed lid, which cost that class 0.387 of average precision in E-022.
DEFAULT_NATURAL_POSE_SHARE = 0.5
# How far a computed pose may sit from +Z and still count as the natural one.
NATURAL_POSE_TOLERANCE_DEGREES = 20.0


def mesh_volume_centroid(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """Centre of mass of the closed mesh itself, at uniform density.

    This is not interchangeable with the centroid of the convex hull. For a C-shaped body
    like a spring clamp the hull swallows the whole opening between the jaws, and its
    centroid lands in that void — far enough from the true centre of mass that every
    resting pose comes out unstable and the object cannot be placed at all.

    Signed tetrahedra against the origin; the mesh's own winding carries the sign, so a
    closed surface sums to its enclosed volume regardless of where the origin sits.
    """
    a = points[triangles[:, 0]]
    b = points[triangles[:, 1]]
    c = points[triangles[:, 2]]
    volumes = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    total = float(volumes.sum())
    if abs(total) < 1e-12:
        return points.mean(axis=0)
    centres = (a + b + c) / 4.0
    return (volumes[:, None] * centres).sum(axis=0) / total


def volume_centroid(points: np.ndarray, hull: ConvexHull) -> np.ndarray:
    """Centre of mass of the solid convex hull at uniform density.

    Each facet is decomposed into a tetrahedron with an interior point. SciPy does not
    guarantee that a facet's vertices are wound consistently, so the sign of each
    tetrahedron's volume is taken from the facet's own outward normal rather than from the
    winding. Summing the raw signed volumes instead cancels most of the object away and
    puts the centroid outside it — which is silent, because a symmetric shape still comes
    out right and only an asymmetric one shows the error.
    """
    interior = points[hull.vertices].mean(axis=0)
    normals = hull.equations[:, :3]
    total = 0.0
    weighted = np.zeros(3)
    for index, simplex in enumerate(hull.simplices):
        a, b, c = points[simplex]
        if float(np.dot(np.cross(b - a, c - a), normals[index])) < 0.0:
            b, c = c, b
        volume = float(np.dot(a - interior, np.cross(b - interior, c - interior))) / 6.0
        total += volume
        weighted += volume * (a + b + c + interior) / 4.0
    if abs(total) < 1e-12:
        return interior
    return weighted / total


def candidate_directions(hull: ConvexHull) -> list[np.ndarray]:
    """Distinct outward facet directions, merged by angle and refined by area.

    The representative of a group is the area-weighted mean of every normal in it, not the
    normal of its largest triangle. On a scan those differ by several degrees, and for a
    marginal pose that is the difference between counting it and losing it: the upright
    cracker box survives a tilt of 16 degrees, and the largest single triangle on its base
    points 12 degrees away from the base's true normal.
    """
    normals = hull.equations[:, :3]
    points = hull.points
    areas = np.zeros(len(normals))
    for index, simplex in enumerate(hull.simplices):
        a, b, c = points[simplex]
        areas[index] = 0.5 * float(np.linalg.norm(np.cross(b - a, c - a)))

    order = np.argsort(-areas)
    limit = np.cos(np.radians(DIRECTION_MERGE_DEGREES))
    groups: list[dict] = []
    for index in order:
        normal = normals[index]
        for group in groups:
            if float(np.dot(normal, group["seed"])) >= limit:
                group["sum"] += areas[index] * normal
                break
        else:
            groups.append({"seed": normal / np.linalg.norm(normal), "sum": areas[index] * normal})

    refined = []
    for group in groups:
        vector = group["sum"]
        length = float(np.linalg.norm(vector))
        refined.append(vector / length if length > 1e-12 else group["seed"])
    return refined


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
    triangles: np.ndarray | None = None,
    natural_pose_share: float = DEFAULT_NATURAL_POSE_SHARE,
    recover_natural_pose: bool = False,
) -> list[dict]:
    """Resting poses, most stable first, each naming the mesh axis that ends up pointing up."""
    points = np.asarray(vertices, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError(f"expected an (N, 3) vertex array, got {points.shape}")
    if len(points) < 4:
        raise ValueError("at least four vertices are required")
    hull = ConvexHull(points)
    # The mesh's own centre of mass when the faces are available; the hull's only as a
    # fallback, because for a non-convex body the two are not the same point.
    centre = (
        mesh_volume_centroid(points, np.asarray(triangles, dtype=np.int64))
        if triangles is not None and len(triangles) > 0
        else volume_centroid(points, hull)
    )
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
        # How far the centre of mass has to be lifted to tip the object over the nearest
        # edge of its contact patch. This is the weight a pose deserves: sampling the poses
        # uniformly would put a mug on its side in four appearances out of six, because it
        # has four marginal side poses and two good upright ones, which is the error the
        # per-class table exists to remove.
        barrier = float(np.hypot(margin, com_height) - com_height)
        poses.append(
            {
                "up_axis_mesh": [round(float(v), 6) for v in up],
                "toppling_tilt_degrees": round(tilt, 2),
                "toppling_margin": round(float(margin), 6),
                "toppling_energy": round(barrier, 6),
                "contact_span": round(float(span), 6),
            }
        )
    poses.sort(key=lambda pose: -pose["toppling_tilt_degrees"])
    if max_poses is not None:
        poses = poses[:max_poses]
    total = sum(pose["toppling_energy"] for pose in poses)
    for pose in poses:
        pose["weight"] = pose["toppling_energy"] / total if total > 0 else 0.0

    # Reserve a share for the orientation the mesh is stored in, if it survived as a stable
    # pose, and let toppling energy divide what is left.
    limit = np.cos(np.radians(NATURAL_POSE_TOLERANCE_DEGREES))
    natural = None
    for pose in poses:
        if float(pose["up_axis_mesh"][2]) >= limit:
            if natural is None or pose["up_axis_mesh"][2] > natural["up_axis_mesh"][2]:
                natural = pose
    if recover_natural_pose and natural is None and 0.0 < natural_pose_share < 1.0 and poses:
        # The mesh was normalized resting on z = 0, so standing upright is a resting pose
        # whatever the contact test made of its scanned base. When the two disagree the
        # test is what is wrong: the cracker box and the sugar box both lost it to a base
        # a few millimetres out of flat, and real cereal boxes stand up.
        margin, span, com_height = contact_margin(points, np.array([0.0, 0.0, -1.0]), centre, extent)
        tilt = float(np.degrees(np.arctan2(max(margin, 0.0), max(com_height, 1e-9))))
        # Trusting the normalization is not the same as believing anything can be stood on
        # end. Half the ordinary threshold still admits a box whose scanned base is a few
        # millimetres out of flat and still refuses a pencil.
        if tilt >= 0.5 * minimum_tilt_degrees:
            natural = {
                "up_axis_mesh": [0.0, 0.0, 1.0],
                "toppling_tilt_degrees": round(tilt, 2),
                "toppling_margin": round(float(max(margin, 0.0)), 6),
                "toppling_energy": round(
                    float(np.hypot(max(margin, 0.0), com_height) - com_height), 6
                ),
                "contact_span": round(float(span), 6),
                "weight": 0.0,
                "recovered_from_normalization": True,
            }
            poses.append(natural)

    if natural is not None and 0.0 < natural_pose_share < 1.0 and len(poses) > 1:
        remainder = sum(pose["weight"] for pose in poses if pose is not natural)
        for pose in poses:
            if pose is natural:
                pose["weight"] = natural_pose_share
            else:
                pose["weight"] = (
                    (1.0 - natural_pose_share) * pose["weight"] / remainder if remainder > 0 else 0.0
                )
        natural["natural_orientation"] = True

    for pose in poses:
        pose["weight"] = round(pose["weight"], 6)
    return poses
