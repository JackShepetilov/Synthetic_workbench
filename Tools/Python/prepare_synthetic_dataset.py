from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.dataset_preparation import prepare_synthetic_dataset


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate, audit, and export a frozen synthetic dataset to COCO"
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = prepare_synthetic_dataset(args.config, args.project_root, args.report)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
