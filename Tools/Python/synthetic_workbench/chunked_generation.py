"""Chunked generation of a synthetic split, and the merge that follows it.

A single Editor session cannot render a whole split. The rendering state the capture
holds grows until an allocation fails, which is why the generator takes a frame-index
offset from its output directory name (``..._from000500``) rather than from a property:
a frame's seed is derived from the base seed and its index, so a second batch starting
at index zero would silently reproduce the first batch.

This module owns the two halves of that arrangement that do not need the Editor: the
plan that says which chunks to render, and the merge that turns the chunk directories
back into one split whose manifest a validator will accept.

The merge **moves** frames rather than copying them, so it is not repeatable against the
same destination. It therefore refuses to run when the destination already holds frames,
instead of clearing the way first — an earlier version began by deleting the split
directories and emptied all three when it was re-run after a successful merge.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

MANIFEST_NAME = "run_manifest.json"

# Fields that describe what was rendered rather than how long it took. Every chunk of a
# split must agree on all of them, or the chunks are not halves of the same dataset.
IDENTITY_FIELDS = (
    "schema_version",
    "base_seed",
    "width",
    "height",
    "placement_policy",
    "renderer_variant",
    "composition_policy",
    "mask_proxy_warmup_policy",
    "mask_proxy_warmup_cycles",
    "randomization_config",
    "class_catalog",
)


def plan_chunks(frame_count: int, chunk_size: int) -> list[tuple[int, int]]:
    """Return ``(offset, count)`` pairs covering ``frame_count`` frames exactly."""
    if frame_count < 1:
        raise ValueError(f"frame_count must be positive, got {frame_count}")
    if chunk_size < 1:
        raise ValueError(f"chunk_size must be positive, got {chunk_size}")
    chunks: list[tuple[int, int]] = []
    offset = 0
    while offset < frame_count:
        chunks.append((offset, min(chunk_size, frame_count - offset)))
        offset += chunk_size
    return chunks


def chunk_directory_name(split_name: str, offset: int) -> str:
    """The directory name the generator parses its frame-index offset out of."""
    return f"{split_name}_from{offset:06d}"


def _frame_files(directory: Path) -> list[Path]:
    return sorted(directory.glob("frame_*"))


def _load_manifest(directory: Path) -> dict:
    path = directory / MANIFEST_NAME
    if not path.is_file():
        raise ValueError(f"chunk manifest not found: {path}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("status") != "complete":
        raise ValueError(f"chunk manifest status is {manifest.get('status')!r}, not 'complete': {path}")
    return manifest


def merge_chunks(
    destination: Path,
    chunk_directories: list[Path],
    expected_frame_count: int,
) -> dict:
    """Move every chunk's frames into ``destination`` and write one merged manifest.

    Returns the merged manifest. Raises before moving anything if the chunks do not
    describe one dataset, if their frame keys are not the exact ordered sequence, or if
    the destination already holds frames.
    """
    destination = Path(destination)
    chunk_directories = [Path(directory) for directory in chunk_directories]
    if not chunk_directories:
        raise ValueError("no chunk directories given")

    if destination.exists():
        existing = _frame_files(destination)
        if existing:
            raise ValueError(
                f"{destination} already holds {len(existing)} frame files. The merge moves "
                f"frames rather than copying them, so it will not run against a populated "
                f"destination. Move or delete it deliberately first."
            )

    manifests = [_load_manifest(directory) for directory in chunk_directories]
    reference = manifests[0]
    for directory, manifest in zip(chunk_directories[1:], manifests[1:]):
        for field in IDENTITY_FIELDS:
            if manifest.get(field) != reference.get(field):
                raise ValueError(
                    f"chunk {directory.name} disagrees with {chunk_directories[0].name} "
                    f"on {field!r}; these are not chunks of one dataset"
                )

    merged_frames: list[dict] = []
    for manifest in manifests:
        merged_frames.extend(manifest.get("frames", []))

    expected_keys = [f"frame_{index:06d}" for index in range(expected_frame_count)]
    listed_keys = [str(frame["frame_key"]) for frame in merged_frames]
    if listed_keys != expected_keys:
        raise ValueError(
            f"merged frame keys are not the exact ordered sequence 0..{expected_frame_count - 1}; "
            f"got {len(listed_keys)} keys starting {listed_keys[:3]}"
        )

    destination.mkdir(parents=True, exist_ok=True)
    moved = 0
    for directory in chunk_directories:
        for path in _frame_files(directory):
            target = destination / path.name
            if target.exists():
                raise ValueError(f"refusing to overwrite {target} while merging {directory.name}")
            shutil.move(str(path), str(target))
            moved += 1

    times = [float(frame.get("generation_time_ms", 0.0)) for frame in merged_frames]
    merged = dict(reference)
    merged["frame_count"] = expected_frame_count
    merged["frames"] = merged_frames
    merged["total_generation_time_ms"] = sum(times)
    merged["mean_generation_time_ms"] = sum(times) / len(times) if times else 0.0
    merged["merged_from_chunks"] = [directory.name for directory in chunk_directories]
    (destination / MANIFEST_NAME).write_text(
        json.dumps(merged, indent=2) + "\n", encoding="utf-8"
    )
    merged["_moved_file_count"] = moved
    return merged
