from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from synthetic_workbench.run_validation import compare_deterministic_outputs, validate_run


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a Synthetic Workbench batch run")
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--compare", type=Path, help="Validate and compare another deterministic run")
    args = parser.parse_args()
    try:
        result = validate_run(args.run_directory, write_outputs=True)
        if args.compare is not None:
            comparison_run = validate_run(args.compare, write_outputs=True)
            comparison = compare_deterministic_outputs(
                args.run_directory.resolve(), args.compare.resolve()
            )
            result["comparison_run"] = comparison_run["run_directory"]
            result["deterministic_comparison"] = comparison
            if not comparison["identical"]:
                raise ValueError(
                    "deterministic run comparison failed: "
                    + ", ".join(comparison["mismatches"][:20])
                )
    except Exception as exc:  # CLI boundary: concise JSON failure and non-zero exit.
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
