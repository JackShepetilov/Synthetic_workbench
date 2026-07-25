from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.dataset_splits import write_split_plan


def main() -> int:
    parser = argparse.ArgumentParser(description="Freeze and audit Milestone 5 dataset splits")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("../../Config/SyntheticWorkbench/dataset_splits_m5.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("../../Saved/SyntheticWorkbench/M5/narrow/split_plan.json"),
    )
    args = parser.parse_args()
    plan = write_split_plan(args.config, args.output)
    print(
        json.dumps(
            {
                "valid": True,
                "config_sha256": plan["config_sha256"],
                "total_frames": plan["total_frames"],
                "total_annotations_expected": plan["total_annotations_expected"],
                "output": str(args.output.resolve()),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
