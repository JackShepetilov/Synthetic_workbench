from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def _common_metadata(document: dict) -> dict:
    randomization = document["randomization"]
    light = randomization["light"]
    return {
        "frame_key": document["frame_key"],
        "frame_index": int(document["frame_index"]),
        "base_seed": int(document["base_seed"]),
        "seed": int(document["seed"]),
        "width": int(document["width"]),
        "height": int(document["height"]),
        "camera": document["camera"],
        "objects": document["objects"],
        "randomization": {
            "base_seed": int(randomization["base_seed"]),
            "frame_index": int(randomization["frame_index"]),
            "frame_seed": int(randomization["frame_seed"]),
            "object": randomization["object"],
            "objects": randomization["objects"],
            "camera": randomization["camera"],
            "light_intensity": float(light["intensity"]),
        },
    }


def audit_paired_renderers(
    narrow_directory: Path,
    domain_directory: Path,
    frame_limit: int | None = None,
) -> dict:
    narrow_directory = narrow_directory.resolve()
    domain_directory = domain_directory.resolve()
    narrow_manifest = json.loads(
        (narrow_directory / "run_manifest.json").read_text(encoding="utf-8")
    )
    domain_manifest = json.loads(
        (domain_directory / "run_manifest.json").read_text(encoding="utf-8")
    )
    for field in (
        "base_seed",
        "placement_policy",
        "class_catalog",
        "mask_proxy_warmup_policy",
        "mask_proxy_warmup_cycles",
    ):
        if narrow_manifest[field] != domain_manifest[field]:
            raise ValueError(f"paired renderer manifests disagree on {field}")
    if narrow_manifest.get("renderer_variant") != "narrow_v1":
        raise ValueError("narrow manifest must use renderer_variant narrow_v1")
    if domain_manifest.get("renderer_variant") != "domain_randomized_v4":
        raise ValueError("domain manifest must use renderer_variant domain_randomized_v4")
    if narrow_manifest["mask_proxy_warmup_policy"] != (
        "frame_zero_all_registered_target_and_occluder_roles"
    ):
        raise ValueError("paired manifests must declare the accepted mask proxy warmup")
    available = min(
        int(narrow_manifest["frame_count"]), int(domain_manifest["frame_count"])
    )
    frame_count = available if frame_limit is None else int(frame_limit)
    if frame_count <= 0 or frame_count > available:
        raise ValueError("frame_limit lies outside the available paired frames")
    if frame_limit is None and int(narrow_manifest["frame_count"]) != int(
        domain_manifest["frame_count"]
    ):
        raise ValueError("full paired audit requires equal frame counts")

    mask_matches = 0
    visibility_matches = 0
    common_metadata_matches = 0
    rgb_differences = 0
    for frame_index in range(frame_count):
        key = f"frame_{frame_index:06d}"
        narrow_metadata = json.loads(
            (narrow_directory / f"{key}.json").read_text(encoding="utf-8")
        )
        domain_metadata = json.loads(
            (domain_directory / f"{key}.json").read_text(encoding="utf-8")
        )
        if _common_metadata(narrow_metadata) != _common_metadata(domain_metadata):
            raise ValueError(f"{key} geometry/camera/common metadata differ")
        common_metadata_matches += 1
        if "domain" not in domain_metadata["randomization"]:
            raise ValueError(f"{key} lacks recorded domain parameters")
        if _sha256(narrow_directory / f"{key}_mask.png") != _sha256(
            domain_directory / f"{key}_mask.png"
        ):
            raise ValueError(f"{key} exact instance masks differ")
        mask_matches += 1
        if _sha256(narrow_directory / f"{key}_visibility.json") != _sha256(
            domain_directory / f"{key}_visibility.json"
        ):
            raise ValueError(f"{key} visibility sidecars differ")
        visibility_matches += 1
        if _sha256(narrow_directory / f"{key}_rgb.png") != _sha256(
            domain_directory / f"{key}_rgb.png"
        ):
            rgb_differences += 1

    if rgb_differences != frame_count:
        raise ValueError(
            f"only {rgb_differences}/{frame_count} paired RGB products differ"
        )
    return {
        "valid": True,
        "frame_count": frame_count,
        "base_seed": int(narrow_manifest["base_seed"]),
        "narrow_renderer_variant": narrow_manifest.get("renderer_variant", "narrow_v1"),
        "domain_renderer_variant": domain_manifest["renderer_variant"],
        "common_metadata_matches": common_metadata_matches,
        "exact_mask_matches": mask_matches,
        "exact_visibility_matches": visibility_matches,
        "rgb_differences": rgb_differences,
    }
