from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from synthetic_workbench.frame_validation import validate_frame, validate_frame_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate one Synthetic Workbench frame bundle")
    parser.add_argument(
        "frame",
        type=Path,
        help="A one-frame directory or one exact frame_NNNNNN.json metadata file",
    )
    args = parser.parse_args()
    try:
        frame = args.frame.resolve()
        result = (
            validate_frame_file(frame, write_outputs=True)
            if frame.is_file()
            else validate_frame(frame, write_outputs=True)
        )
    except Exception as exc:  # CLI boundary: report a concise failure and non-zero exit.
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
