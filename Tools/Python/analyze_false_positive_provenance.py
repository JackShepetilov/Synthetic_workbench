from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.false_positive_provenance import (
    classify_false_positive_provenance,
    load_object_catalog,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Separate false positives that land on a real but unlabelled YCB-V object "
            "from those that land on nothing, using the untouched BOP ground truth for "
            "all twenty-one objects."
        )
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--iou-threshold", type=float, default=0.5)
    parser.add_argument("--score-threshold", type=float, default=0.5)
    parser.add_argument("--top", type=int, default=12)
    arguments = parser.parse_args()

    catalog = load_object_catalog(arguments.catalog)
    report = classify_false_positive_provenance(
        arguments.manifest,
        arguments.predictions,
        arguments.dataset_root,
        catalog,
        arguments.iou_threshold,
        arguments.score_threshold,
    )
    compact = {
        **{key: value for key, value in report.items() if key not in ("attracting_unlabelled_objects", "confusions")},
        "attracting_unlabelled_objects": report["attracting_unlabelled_objects"][: arguments.top],
        "confusions": report["confusions"][: arguments.top],
    }
    print(json.dumps(compact, indent=2))
    if arguments.output is not None:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
