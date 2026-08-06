from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from synthetic_workbench.detector_training import train_detector


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Train the Milestone 5 synthetic-only Faster R-CNN baseline"
    )
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--evaluation-batch-size", type=int, default=2)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--learning-rate", type=float, default=0.0025)
    parser.add_argument("--seed", type=int, default=550001)
    parser.add_argument("--score-threshold", type=float, default=0.5)
    parser.add_argument(
        "--sensor-noise",
        type=Path,
        default=None,
        help="Measured sensor-noise profile to add to the training split as an augmentation",
    )
    parser.add_argument(
        "--augment",
        action="store_true",
        help="Flip, scale jitter, colour jitter and correlated sensor noise on the train split",
    )
    parser.add_argument("--noise-correlation-radius", type=int, default=1)
    parser.add_argument(
        "--sensor-noise-scale",
        type=float,
        default=1.0,
        help="Multiplier on the measured noise amplitude; 1.0 reproduces the measurement",
    )
    parser.add_argument(
        "--torch-home",
        type=Path,
        help="Reuse an explicit project-local torchvision cache instead of creating one beside the output",
    )
    parser.add_argument(
        "--no-pretrained",
        action="store_true",
        help="Initialize the ready-made architecture without COCO weights",
    )
    args = parser.parse_args()
    torch_cache = (
        args.torch_home.resolve()
        if args.torch_home is not None
        else args.output.resolve().parent / "torch_cache"
    )
    torch_cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TORCH_HOME", str(torch_cache))
    summary = train_detector(
        train_directory=args.train,
        validation_directory=args.validation,
        test_directory=args.test,
        output_directory=args.output,
        epochs=args.epochs,
        batch_size=args.batch_size,
        evaluation_batch_size=args.evaluation_batch_size,
        workers=args.workers,
        learning_rate=args.learning_rate,
        seed=args.seed,
        pretrained=not args.no_pretrained,
        score_threshold=args.score_threshold,
        sensor_noise_config=args.sensor_noise,
        sensor_noise_scale=args.sensor_noise_scale,
        augment=args.augment,
        noise_correlation_radius=args.noise_correlation_radius,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
