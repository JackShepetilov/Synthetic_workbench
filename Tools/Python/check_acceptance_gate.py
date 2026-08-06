from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.dataset_spec import (
    audit_split_against_spec,
    evaluate_acceptance_gate,
    load_dataset_spec,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Apply the pre-declared M7 acceptance gate to a diagnosis, and optionally "
            "audit generated dataset splits against the declared scene distribution."
        )
    )
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument(
        "--diagnosis",
        type=Path,
        default=None,
        help="diagnosis.json produced by diagnose_real_evaluation.py",
    )
    parser.add_argument(
        "--split",
        type=Path,
        action="append",
        default=[],
        help="annotations_coco.json of a generated split; may be repeated",
    )
    parser.add_argument("--output", type=Path, default=None)
    arguments = parser.parse_args()

    spec = load_dataset_spec(arguments.spec)
    report: dict = {"spec": str(arguments.spec.resolve()), "name": spec["name"]}

    if arguments.split:
        audits = [audit_split_against_spec(path, spec) for path in arguments.split]
        report["dataset_audits"] = audits
        report["dataset_valid"] = all(audit["valid"] for audit in audits)

    if arguments.diagnosis is not None:
        diagnosis = json.loads(arguments.diagnosis.read_text(encoding="utf-8"))
        report["acceptance_gate"] = evaluate_acceptance_gate(diagnosis, spec)

    print(json.dumps(report, indent=2))
    if arguments.output is not None:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    gate_failed = "acceptance_gate" in report and not report["acceptance_gate"]["passed"]
    dataset_failed = report.get("dataset_valid") is False
    return 1 if (gate_failed or dataset_failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
