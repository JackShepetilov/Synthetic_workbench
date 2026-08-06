from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.real_split import write_real_split


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Split the frozen real YCB-V manifest into a calibration population and a "
            "sealed final-test population, proving disjointness, full class coverage, "
            "target-empty coverage, and exact reconstruction of the source manifest."
        )
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()

    plan = write_real_split(arguments.manifest, arguments.config, arguments.output)
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
