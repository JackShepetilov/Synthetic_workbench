from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.coco_export import export_run_to_coco
from synthetic_workbench.dataset_splits import (
    REQUIRED_SPLITS,
    load_and_validate_split_config,
)
from synthetic_workbench.frame_validation import validate_frame_file
from synthetic_workbench.run_validation import validate_run


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate and export every frozen Milestone 5 split"
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("Saved/SyntheticWorkbench/M5/dataset_report.json"),
    )
    args = parser.parse_args()

    project_root = args.project_root.resolve()
    plan = load_and_validate_split_config(args.config)
    split_reports: dict[str, dict] = {}
    total_images = 0
    total_annotations = 0
    total_generation_ms = 0.0

    for split_name in REQUIRED_SPLITS:
        split_config = plan["splits"][split_name]
        split_directory = project_root / str(split_config["relative_output"])
        manifest = json.loads(
            (split_directory / "run_manifest.json").read_text(encoding="utf-8")
        )
        if manifest.get("placement_policy") != plan["placement_policy"]:
            raise ValueError(
                f"{split_name} placement policy {manifest.get('placement_policy')!r} "
                f"does not match frozen {plan['placement_policy']!r}"
            )
        validation = validate_run(split_directory, write_outputs=False)
        coco = export_run_to_coco(split_directory)
        expected_images = int(split_config["frame_count"])
        expected_annotations = expected_images * int(plan["objects_per_frame"])
        if len(coco["images"]) != expected_images:
            raise ValueError(
                f"{split_name} has {len(coco['images'])} images; "
                f"expected {expected_images}"
            )
        if len(coco["annotations"]) != expected_annotations:
            raise ValueError(
                f"{split_name} has {len(coco['annotations'])} annotations; "
                f"expected {expected_annotations}"
            )

        evidence_indices = sorted({0, expected_images // 2, expected_images - 1})
        evidence_overlays: list[str] = []
        for frame_index in evidence_indices:
            metadata_path = split_directory / f"frame_{frame_index:06d}.json"
            frame_result = validate_frame_file(metadata_path, write_outputs=True)
            evidence_overlays.append(frame_result["overlay"])

        split_reports[split_name] = {
            "directory": str(split_directory.resolve()),
            "base_seed": int(split_config["base_seed"]),
            "placement_policy": manifest["placement_policy"],
            "images": len(coco["images"]),
            "annotations": len(coco["annotations"]),
            "categories": len(coco["categories"]),
            "observed_class_ids": validation["observed_class_ids"],
            "generation_time_ms": validation["generation_time_ms"],
            "occlusion_summary": validation["occlusion_summary"],
            "coco_path": str((split_directory / "annotations_coco.json").resolve()),
            "evidence_overlays": evidence_overlays,
        }
        total_images += len(coco["images"])
        total_annotations += len(coco["annotations"])
        total_generation_ms += float(validation["generation_time_ms"]["total"])
        print(
            f"M5_PREPARED split={split_name} images={len(coco['images'])} "
            f"annotations={len(coco['annotations'])}"
        )

    if total_images != int(plan["total_frames"]):
        raise ValueError("aggregate image count disagrees with frozen split plan")
    if total_annotations != int(plan["total_annotations_expected"]):
        raise ValueError("aggregate annotation count disagrees with frozen split plan")

    report = {
        "valid": True,
        "config_sha256": plan["config_sha256"],
        "renderer_variant": plan["renderer_variant"],
        "total_images": total_images,
        "total_annotations": total_annotations,
        "total_generation_time_ms": round(total_generation_ms, 3),
        "mean_generation_time_ms": round(total_generation_ms / total_images, 3),
        "splits": split_reports,
    }
    report_path = (
        args.report if args.report.is_absolute() else project_root / args.report
    ).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"valid": True, "report": str(report_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
