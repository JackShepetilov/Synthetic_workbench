from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.real_diagnostics import diagnose_real_evaluation


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Diagnose a stored real-benchmark evaluation: slice the failure by target "
            "count, target-empty behaviour, false-positive cause, visibility, size, "
            "class confusion, and score calibration, then build honestly named "
            "overlay groups."
        )
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--dataset-root",
        type=Path,
        default=None,
        help="BOP dataset root; omit to compute the report without rendering overlays",
    )
    parser.add_argument("--iou-threshold", type=float, default=0.5)
    parser.add_argument("--score-threshold", type=float, default=0.5)
    parser.add_argument("--per-group", type=int, default=12)
    parser.add_argument("--overwrite", action="store_true")
    arguments = parser.parse_args()

    diagnosis = diagnose_real_evaluation(
        manifest_path=arguments.manifest,
        predictions_path=arguments.predictions,
        output_directory=arguments.output,
        dataset_root=arguments.dataset_root,
        iou_threshold=arguments.iou_threshold,
        score_threshold=arguments.score_threshold,
        per_group=arguments.per_group,
        overwrite=arguments.overwrite,
    )
    census = diagnosis["frame_quality_census"]
    aggregate = diagnosis["aggregate"]
    taxonomy = diagnosis["slices"]["false_positive_taxonomy"]["categories"]
    print(
        json.dumps(
            {
                "map50": aggregate["map50"],
                "precision": aggregate["precision"],
                "recall": aggregate["recall"],
                "frame_quality_census": census,
                "false_positive_categories": {
                    name: record["count"] for name, record in taxonomy.items()
                },
                "overlays_rendered": diagnosis["overlays_rendered"],
                "output": str(arguments.output.resolve()),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
