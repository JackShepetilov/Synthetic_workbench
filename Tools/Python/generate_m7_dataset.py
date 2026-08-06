"""Render every split of a frozen M7 split configuration, in Editor-sized chunks.

The Editor renders each chunk through ``SWCaptureRig::CaptureBatch`` and is restarted
between chunks by default, because the capture's rendering state grows until an
allocation fails partway through a long run. Chunk directories carry their frame-index
offset in their name; see ``synthetic_workbench.chunked_generation``.

Nothing here decides what a frame contains. The level, the rig's properties and the
frozen split configuration do, and this only drives them.

    py -3 Tools\\Python\\generate_m7_dataset.py --config Config\\SyntheticWorkbench\\dataset_splits_m7.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from synthetic_workbench.chunked_generation import (
    chunk_directory_name,
    merge_chunks,
    plan_chunks,
)
from synthetic_workbench.dataset_splits import REQUIRED_SPLITS, load_and_validate_split_config

JOB_TEMPLATE = '''import unreal
import os

level_subsystem = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
level_subsystem.load_level({level_path!r})

actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
rigs = [
    actor
    for actor in actor_subsystem.get_all_level_actors()
    if actor.get_class().get_name() == "SWCaptureRig"
]
if len(rigs) != 1:
    raise RuntimeError("Expected one SWCaptureRig, found %d" % len(rigs))
rig = rigs[0]

project_directory = os.path.normpath(unreal.Paths.project_dir())
output_directory = os.path.normpath(os.path.join(project_directory, {relative_output!r}))
if os.path.commonpath([project_directory, output_directory]) != project_directory:
    raise RuntimeError("Output escaped project directory: %s" % output_directory)

result = rig.capture_batch({base_seed}, {frame_count}, output_directory)
if result:
    raise RuntimeError("Capture failed: %s" % result)
print("CHUNK_COMPLETE=%s" % output_directory)
'''


def submit_unreal_python(project_root: Path, code: str, job_path: Path, timeout: float) -> str:
    """Send a job to the Editor and return its raw response.

    The response is not the completion signal. Unreal's MCP tool abandons a call after
    thirty seconds of Python execution and reports `PYTHON_EXECUTION_TIMEOUT`, while the
    Editor carries on and finishes the batch — a five-hundred frame chunk takes about a
    minute. The chunk's own manifest is the only trustworthy statement that it finished,
    so the caller waits for that and this only reports what the endpoint said.
    """
    job_path.write_text(code, encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            str(project_root / "Tools" / "Unreal" / "invoke_unreal_python.py"),
            str(job_path),
            "--timeout",
            str(timeout),
        ],
        cwd=str(project_root),
        capture_output=True,
        text=True,
    )
    return (completed.stdout or "") + (completed.stderr or "")


def wait_for_chunk(directory: Path, expected_frames: int, deadline_seconds: float) -> dict:
    """Block until the chunk's manifest says it rendered exactly the frames asked for."""
    manifest_path = directory / "run_manifest.json"
    deadline = time.time() + deadline_seconds
    last_seen = -1
    while time.time() < deadline:
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                manifest = None  # still being written
            if manifest and manifest.get("status") == "complete":
                if int(manifest.get("frame_count", -1)) != expected_frames:
                    raise RuntimeError(
                        f"{directory.name} reported {manifest.get('frame_count')} frames, "
                        f"expected {expected_frames}"
                    )
                return manifest
        rendered = len(
            [
                path
                for path in directory.glob("frame_*.json")
                if not path.name.endswith(("_annotations.json", "_visibility.json"))
            ]
        ) if directory.is_dir() else 0
        if rendered != last_seen:
            last_seen = rendered
            print(f"    {rendered}/{expected_frames} frames", flush=True)
        time.sleep(5.0)
    raise RuntimeError(
        f"{directory.name} did not complete within {deadline_seconds:.0f}s "
        f"(last seen {last_seen} frames)"
    )


def _completed_chunk(directory: Path, expected_frames: int) -> dict | None:
    """Return an already-rendered chunk's manifest, so a long run can be resumed."""
    manifest_path = directory / "run_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if manifest.get("status") != "complete":
        return None
    if int(manifest.get("frame_count", -1)) != expected_frames:
        return None
    rendered = [
        path
        for path in directory.glob("frame_*.json")
        if not path.name.endswith(("_annotations.json", "_visibility.json"))
    ]
    return manifest if len(rendered) == expected_frames else None


def lifecycle(project_root: Path, action: str, timeout_seconds: int = 420) -> str:
    script = project_root / "Tools" / "Unreal" / "SafeEditorLifecycle.ps1"
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-Action",
            action,
            "-TimeoutSeconds",
            str(timeout_seconds),
        ],
        cwd=str(project_root),
        capture_output=True,
        text=True,
    )
    output = (completed.stdout or "").strip()
    if completed.returncode != 0:
        raise RuntimeError(f"SafeEditorLifecycle {action} failed:\n{output}\n{completed.stderr}")
    return output


def restart_editor(project_root: Path, attempts: int = 3) -> str:
    """Restart the Editor, retrying a startup that failed its own safety assertions.

    `SafeEditorLifecycle` proves a fresh Editor by finding `-unattended` on the command
    line in the project log, polling for sixty seconds because the log is rotated at
    process start. That poll still loses occasionally under a chunked run, and the script
    terminates the exact process it started when it does, so the state after a failure is
    the same clean state a stop leaves. Retrying is therefore safe; hiding the failure is
    not, so every attempt is reported.
    """
    errors = []
    for attempt in range(1, attempts + 1):
        try:
            return lifecycle(project_root, "Restart")
        except RuntimeError as error:
            errors.append(f"attempt {attempt}: {error}")
            print(f"    restart attempt {attempt} failed, retrying", flush=True)
            time.sleep(15.0)
    raise RuntimeError("Editor restart failed on every attempt:\n" + "\n".join(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--chunk-size", type=int, default=500)
    parser.add_argument(
        "--splits",
        default=",".join(REQUIRED_SPLITS),
        help="comma-separated subset of splits to render",
    )
    parser.add_argument(
        "--keep-editor-running",
        action="store_true",
        help="do not restart the Editor between chunks; only safe for short runs",
    )
    parser.add_argument("--chunk-timeout", type=float, default=1800.0)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()

    project_root = args.project_root.resolve()
    plan = load_and_validate_split_config(args.config)
    level_path = "/Game/SyntheticWorkbench/Levels/L_M1_Capture"
    job_path = project_root / "Saved" / "SyntheticWorkbench" / "generate_chunk_job.py"
    job_path.parent.mkdir(parents=True, exist_ok=True)

    wanted = [name.strip() for name in args.splits.split(",") if name.strip()]
    report: dict = {"config": str(args.config), "chunk_size": args.chunk_size, "splits": {}}

    for split_name in wanted:
        if split_name not in plan["splits"]:
            raise SystemExit(f"unknown split {split_name!r}")
        split_config = plan["splits"][split_name]
        frame_count = int(split_config["frame_count"])
        base_seed = int(split_config["base_seed"])
        relative_split = str(split_config["relative_output"])
        split_directory = project_root / relative_split
        parent_relative = str(Path(relative_split).parent).replace("\\", "/")

        chunks = plan_chunks(frame_count, args.chunk_size)
        chunk_directories: list[Path] = []
        split_report = {"base_seed": base_seed, "frame_count": frame_count, "chunks": []}
        print(f"[{split_name}] {frame_count} frames in {len(chunks)} chunk(s)", flush=True)

        for offset, count in chunks:
            name = chunk_directory_name(split_name, offset)
            relative_output = f"{parent_relative}/{name}"
            directory = project_root / relative_output
            existing = _completed_chunk(directory, count)
            if existing is not None:
                chunk_directories.append(directory)
                split_report["chunks"].append(
                    {"name": name, "offset": offset, "frame_count": count, "reused": True}
                )
                print(f"  chunk {name}: already complete, reused", flush=True)
                continue
            if directory.exists() and sorted(directory.glob("frame_*")):
                raise SystemExit(
                    f"{directory} holds frames but no complete manifest for {count} frames; "
                    f"move it aside before re-rendering"
                )
            # A previous run's manifest left in an otherwise empty chunk directory would be
            # read by the merge if this chunk failed to render, and it agrees on every
            # identity field, so nothing downstream would notice.
            stale_manifest = directory / "run_manifest.json"
            if stale_manifest.is_file():
                stale_manifest.unlink()
            code = JOB_TEMPLATE.format(
                level_path=level_path,
                relative_output=relative_output,
                base_seed=base_seed,
                frame_count=count,
            )
            started = time.time()
            print(f"  chunk {name}: {count} frames from index {offset}", flush=True)
            response = submit_unreal_python(project_root, code, job_path, 60.0)
            manifest = wait_for_chunk(directory, count, args.chunk_timeout)
            elapsed = time.time() - started
            if "PYTHON_EXECUTION_TIMEOUT" not in response and "CHUNK_COMPLETE" not in response:
                print(f"    note: endpoint response was neither completion nor timeout", flush=True)
            chunk_directories.append(directory)
            split_report["chunks"].append(
                {
                    "name": name,
                    "offset": offset,
                    "frame_count": count,
                    "wall_seconds": elapsed,
                    "mean_generation_time_ms": manifest.get("mean_generation_time_ms"),
                }
            )
            print(f"    done in {elapsed:.1f}s", flush=True)

            is_last = (offset, count) == chunks[-1]
            if not args.keep_editor_running and not is_last:
                print("    restarting Editor", flush=True)
                print("    " + restart_editor(project_root), flush=True)

        merged = merge_chunks(split_directory, chunk_directories, frame_count)
        split_report["merged_files"] = merged.pop("_moved_file_count", None)
        split_report["mean_generation_time_ms"] = merged["mean_generation_time_ms"]
        report["splits"][split_name] = split_report
        print(
            f"[{split_name}] merged {split_report['merged_files']} files, "
            f"mean {merged['mean_generation_time_ms']:.2f} ms/frame",
            flush=True,
        )

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
