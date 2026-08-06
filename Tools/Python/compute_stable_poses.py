"""Declare each class's stable resting orientations, from the meshes the renderer uses.

The generator used to apply the same three orientations to all twenty-one classes, so a
mug lay on its side for a third of its appearances and scissors stood on edge. Which poses
an object can actually rest in is a property of its geometry, not of the handful of real
scenes we happen to hold, so it is computed rather than copied: fitting the generator to
the calibration population would be fitting to the evaluation.

Vertices come from `Tools/Unreal/Python/dump_ycb_vertices.py`, which reads the imported
static meshes. That is deliberate on both counts — four of the classes no longer have a
source scan on disk, and the poses are applied as actor rotations, so they have to be
expressed in the mesh frame the renderer actually uses.

    py -3 Tools\\Unreal\\invoke_unreal_python.py Tools\\Unreal\\Python\\dump_ycb_vertices.py
    py -3 Tools\\Python\\compute_stable_poses.py --output Config\\SyntheticWorkbench\\resting_poses_m7.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from synthetic_workbench.stable_poses import (
    CONTACT_TOLERANCE_FRACTION,
    DEFAULT_MINIMUM_TILT_DEGREES,
    DIRECTION_MERGE_DEGREES,
    stable_poses,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--vertices",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/ycb_mesh_vertices.json"),
        help="dump written by Tools/Unreal/Python/dump_ycb_vertices.py",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-poses", type=int, default=6)
    parser.add_argument("--minimum-tilt-degrees", type=float, default=DEFAULT_MINIMUM_TILT_DEGREES)
    args = parser.parse_args()

    if not args.vertices.is_file():
        raise SystemExit(
            f"{args.vertices} not found. Run Tools/Unreal/Python/dump_ycb_vertices.py "
            f"through the Editor first."
        )
    dump = json.loads(args.vertices.read_text(encoding="utf-8"))
    if dump.get("failures"):
        raise SystemExit(f"the vertex dump reports failures and must not be used: {dump['failures']}")

    document = {
        "schema_version": 1,
        "purpose": "Stable resting orientations per class, computed from the imported mesh geometry.",
        "method": {
            "tool": "Tools/Python/compute_stable_poses.py",
            "vertex_source": "Tools/Unreal/Python/dump_ycb_vertices.py, imported static meshes, LOD 0",
            "centre_of_mass": "the mesh's own signed-volume centroid, not the convex hull's",
            "natural_pose_share": "half of appearances are reserved for the orientation the mesh "
                                  "is stored in, which is the one it is designed to sit in. "
                                  "Toppling energy alone treats a tuna can standing on its blank "
                                  "underside as exactly as likely as one showing its printed lid, "
                                  "and that cost the class 0.387 of AP in E-022.",
            "criterion": "the tilt the object survives before toppling, "
                         f"at least {args.minimum_tilt_degrees} degrees",
            "direction_merge_degrees": DIRECTION_MERGE_DEGREES,
            "contact_tolerance_fraction": CONTACT_TOLERANCE_FRACTION,
            "frame": "up_axis_mesh is a unit vector in the mesh's own coordinates. The renderer "
                     "builds the rotation with FQuat::FindBetweenNormals(up_axis_mesh, world up) "
                     "and then applies yaw in world space, so no Euler convention is shared "
                     "between this file and SWCaptureRig.cpp.",
        },
        "objects": {},
    }

    problems = []
    for name in sorted(dump["objects"]):
        entry = dump["objects"][name]
        vertices = np.asarray(entry["vertices"], dtype=np.float64)
        triangles = entry.get("triangles")
        poses = stable_poses(
            vertices,
            minimum_tilt_degrees=args.minimum_tilt_degrees,
            max_poses=args.max_poses,
            triangles=np.asarray(triangles, dtype=np.int64) if triangles else None,
            # Every mesh here was normalized resting on z = 0 in the orientation it is
            # designed to sit in, so standing upright is known to be a resting pose even
            # where a scanned base is too far out of flat for the contact test to say so.
            # That is a fact about these assets, which is why the library does not assume it.
            recover_natural_pose=True,
        )
        if not poses:
            problems.append(name)
        document["objects"][name] = {
            "mesh": entry.get("mesh"),
            "vertex_count": int(len(vertices)),
            "stable_poses": poses,
        }
        summary = ", ".join(
            f"[{p['up_axis_mesh'][0]:+.2f} {p['up_axis_mesh'][1]:+.2f} {p['up_axis_mesh'][2]:+.2f}]"
            f" {p['toppling_tilt_degrees']:.0f}°"
            for p in poses
        )
        print(f"{name:24s} {len(poses)} stable  {summary}")

    if problems:
        raise SystemExit(
            "no stable pose found for "
            + ", ".join(problems)
            + " — the renderer refuses to place a class with none, so this must be "
              "understood rather than worked around"
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
