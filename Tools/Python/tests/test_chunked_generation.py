from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from synthetic_workbench.chunked_generation import (
    chunk_directory_name,
    merge_chunks,
    plan_chunks,
)


def write_chunk(root: Path, name: str, offset: int, count: int, **overrides) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    frames = []
    for step in range(count):
        index = offset + step
        key = f"frame_{index:06d}"
        (directory / f"{key}.json").write_text(json.dumps({"frame_key": key}), encoding="utf-8")
        (directory / f"{key}_rgb.png").write_bytes(b"png")
        frames.append({"frame_index": index, "frame_key": key, "generation_time_ms": 100.0})
    manifest = {
        "schema_version": 2,
        "status": "complete",
        "run_key": name,
        "base_seed": 710001,
        "frame_count": count,
        "width": 640,
        "height": 480,
        "placement_policy": "declared_composition_pattern_v1",
        "renderer_variant": "m7_twenty_one_class_v1",
        "randomization_config": {"registered_object_count": 21},
        "class_catalog": [{"id": 1, "name": "003_cracker_box"}],
        "frames": frames,
    }
    manifest.update(overrides)
    (directory / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


class PlanChunksTest(unittest.TestCase):
    def test_exact_multiple(self):
        self.assertEqual(plan_chunks(1000, 500), [(0, 500), (500, 500)])

    def test_remainder_is_a_short_final_chunk(self):
        self.assertEqual(plan_chunks(1100, 500), [(0, 500), (500, 500), (1000, 100)])

    def test_single_chunk(self):
        self.assertEqual(plan_chunks(40, 500), [(0, 40)])

    def test_rejects_non_positive(self):
        with self.assertRaises(ValueError):
            plan_chunks(0, 500)
        with self.assertRaises(ValueError):
            plan_chunks(10, 0)

    def test_directory_name_carries_the_offset(self):
        self.assertEqual(chunk_directory_name("train", 500), "train_from000500")
        self.assertEqual(chunk_directory_name("validation", 0), "validation_from000000")


class MergeChunksTest(unittest.TestCase):
    def test_merges_in_order_and_moves_files(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            chunks = [
                write_chunk(root, "train_from000000", 0, 3),
                write_chunk(root, "train_from000003", 3, 2),
            ]
            merged = merge_chunks(root / "train", chunks, 5)
            self.assertEqual(merged["frame_count"], 5)
            self.assertEqual(
                [frame["frame_key"] for frame in merged["frames"]],
                [f"frame_{index:06d}" for index in range(5)],
            )
            self.assertEqual(merged["mean_generation_time_ms"], 100.0)
            self.assertEqual(merged["total_generation_time_ms"], 500.0)
            self.assertEqual(len(sorted((root / "train").glob("frame_*"))), 10)
            for chunk in chunks:
                self.assertEqual(sorted(chunk.glob("frame_*")), [])

    def test_refuses_a_destination_that_already_holds_frames(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            chunks = [write_chunk(root, "train_from000000", 0, 2)]
            destination = root / "train"
            destination.mkdir()
            (destination / "frame_000000.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                merge_chunks(destination, chunks, 2)
            self.assertIn("already holds", str(caught.exception))
            # the source chunk is untouched, so the run can still be recovered
            self.assertEqual(len(sorted(chunks[0].glob("frame_*"))), 4)

    def test_rejects_chunks_of_different_datasets(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            chunks = [
                write_chunk(root, "train_from000000", 0, 2),
                write_chunk(root, "train_from000002", 2, 2, base_seed=999),
            ]
            with self.assertRaises(ValueError) as caught:
                merge_chunks(root / "train", chunks, 4)
            self.assertIn("base_seed", str(caught.exception))

    def test_rejects_a_gap_in_the_frame_sequence(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            chunks = [
                write_chunk(root, "train_from000000", 0, 2),
                write_chunk(root, "train_from000003", 3, 2),
            ]
            with self.assertRaises(ValueError) as caught:
                merge_chunks(root / "train", chunks, 4)
            self.assertIn("exact ordered sequence", str(caught.exception))

    def test_rejects_an_incomplete_chunk(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            chunks = [write_chunk(root, "train_from000000", 0, 2, status="partial")]
            with self.assertRaises(ValueError) as caught:
                merge_chunks(root / "train", chunks, 2)
            self.assertIn("not 'complete'", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
