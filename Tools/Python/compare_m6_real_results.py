from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.experiment_comparison import compare_real_result_files


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare narrow and domain-randomized checkpoints on one frozen real manifest"
    )
    parser.add_argument(
        "--narrow",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M6/narrow_on_real_bop19/evaluation_summary.json"),
    )
    parser.add_argument(
        "--domain-randomized",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M6/domain_randomized_on_real_bop19/evaluation_summary.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M6/comparison_v1"),
    )
    args = parser.parse_args()
    comparison = compare_real_result_files(
        args.narrow.resolve(), args.domain_randomized.resolve(), args.output.resolve()
    )
    print(json.dumps(comparison, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
