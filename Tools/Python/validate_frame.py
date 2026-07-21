from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from synthetic_workbench.frame_validation import validate_frame


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate one Synthetic Workbench frame bundle")
    parser.add_argument("frame_directory", type=Path)
    args = parser.parse_args()
    try:
        result = validate_frame(args.frame_directory.resolve(), write_outputs=True)
    except Exception as exc:  # CLI boundary: report a concise failure and non-zero exit.
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

