from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.real_evaluation import (
    load_real_evaluation_config,
    write_real_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Freeze and validate the independent BOP YCB-V real test manifest"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("Config/SyntheticWorkbench/real_evaluation_m6.json"),
    )
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M6/real_bop19/manifest.json"),
    )
    args = parser.parse_args()
    project_root = args.project_root.resolve()
    config_path = (project_root / args.config).resolve()
    config = load_real_evaluation_config(config_path)
    dataset_root = (project_root / str(config["dataset_root"])).resolve()
    output_path = (project_root / args.output).resolve()
    receipt = write_real_manifest(dataset_root, config_path, output_path)
    receipt_path = output_path.with_name("manifest_receipt.json")
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
