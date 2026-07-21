from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from synthetic_workbench.coco_export import export_run_to_coco


def main() -> int:
    parser = argparse.ArgumentParser(description="Export one Synthetic Workbench run to COCO detection JSON")
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    document = export_run_to_coco(args.run_directory, args.output)
    print(
        json.dumps(
            {
                "valid": True,
                "images": len(document["images"]),
                "annotations": len(document["annotations"]),
                "categories": len(document["categories"]),
                "output": str((args.output or args.run_directory / "annotations_coco.json").resolve()),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
