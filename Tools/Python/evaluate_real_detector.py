from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.checkpoint_evaluation import evaluate_checkpoint_on_real
from synthetic_workbench.real_evaluation import load_real_evaluation_config


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate a frozen Synthetic Workbench detector on frozen real BOP YCB-V frames"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("Config/SyntheticWorkbench/real_evaluation_m6.json"),
    )
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M6/real_bop19/manifest.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M6/narrow_on_real_bop19"),
    )
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument(
        "--checkpoint-sha256",
        help="Required frozen SHA-256 when evaluating a checkpoint other than the accepted M5 baseline",
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    project_root = args.project_root.resolve()
    config_path = (project_root / args.config).resolve()
    config = load_real_evaluation_config(config_path)
    checkpoint = args.checkpoint or Path(config["accepted_checkpoint"]["relative_path"])
    if args.checkpoint is not None and not args.checkpoint_sha256:
        parser.error("--checkpoint-sha256 is required with --checkpoint")
    summary = evaluate_checkpoint_on_real(
        project_root=project_root,
        config_path=config_path,
        manifest_path=(project_root / args.manifest).resolve(),
        checkpoint_path=(project_root / checkpoint).resolve(),
        output_directory=(project_root / args.output).resolve(),
        overwrite=args.overwrite,
        expected_checkpoint_sha256=args.checkpoint_sha256,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
