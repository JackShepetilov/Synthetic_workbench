from __future__ import annotations

import json
from pathlib import Path

from synthetic_workbench.coco_export import export_run_to_coco
from synthetic_workbench.composition_plan import load_plan
from synthetic_workbench.dataset_splits import REQUIRED_SPLITS, load_and_validate_split_config
from synthetic_workbench.frame_validation import validate_frame_file
from synthetic_workbench.run_validation import validate_run


def prepare_synthetic_dataset(
    config_path: Path,
    project_root: Path,
    report_path: Path,
) -> dict:
    project_root = project_root.resolve()
    plan = load_and_validate_split_config(config_path)
    split_reports: dict[str, dict] = {}
    total_images = 0
    total_annotations = 0
    total_generation_ms = 0.0
    total_unlabelled = 0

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
        if manifest.get("renderer_variant", "narrow_v1") != plan["renderer_variant"]:
            raise ValueError(
                f"{split_name} renderer variant {manifest.get('renderer_variant')!r} "
                f"does not match frozen {plan['renderer_variant']!r}"
            )

        validation = validate_run(split_directory, write_outputs=False)
        coco = export_run_to_coco(split_directory)
        expected_images = int(split_config["frame_count"])
        # How many annotations the split should carry.
        #
        # Milestone 5 and 6 placed a fixed number of objects in every frame, so images times
        # a constant was the right count. Milestone 7 places what the declared composition
        # pattern asks for, which varies frame to frame, and its schema forbids the constant
        # for exactly that reason. The count comes from the same reference implementation of
        # the pattern that the specification is audited against.
        composition_policy = manifest.get("composition_policy") or {}
        if composition_policy:
            spec_path = Path(str(composition_policy.get("dataset_spec", ""))).resolve()
            if not spec_path.is_file():
                raise ValueError(
                    f"{split_name} declares a composition policy but its specification is "
                    f"missing: {spec_path}"
                )
            expected_annotations = load_plan(spec_path).expected_annotations(expected_images)
        else:
            expected_annotations = expected_images * int(plan["objects_per_frame"])
        if len(coco["images"]) != expected_images:
            raise ValueError(
                f"{split_name} has {len(coco['images'])} images; "
                f"expected {expected_images}"
            )
        # The plan counts placements; the export counts labels. They differ by the instances an
        # occluder hid below the visible-pixel floor, which the export reports rather than
        # leaving to be inferred from the shortfall.
        expected_annotations -= int(coco.get("excluded_below_visible_pixel_floor", 0))
        expected_annotations -= int(coco.get("placed_but_not_visible", 0))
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
            "renderer_variant": manifest.get("renderer_variant", "narrow_v1"),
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
        total_unlabelled += int(coco.get("excluded_below_visible_pixel_floor", 0))
        total_unlabelled += int(coco.get("placed_but_not_visible", 0))
        total_generation_ms += float(validation["generation_time_ms"]["total"])
        print(
            f"SYNTHETIC_PREPARED split={split_name} images={len(coco['images'])} "
            f"annotations={len(coco['annotations'])}"
        )

    if total_images != int(plan["total_frames"]):
        raise ValueError("aggregate image count disagrees with frozen split plan")
    # The frozen plan counts placements, so the labels it predicts are the placements minus
    # the ones no occluder left enough of to annotate. Adding them back is what makes this a
    # check on the generator rather than on how crowded the scenes happened to be.
    if total_annotations + total_unlabelled != int(plan["total_annotations_expected"]):
        raise ValueError(
            f"aggregate annotation count disagrees with frozen split plan: "
            f"{total_annotations} labelled plus {total_unlabelled} unlabelled against "
            f"{plan['total_annotations_expected']} placed"
        )

    report = {
        "valid": True,
        "config_sha256": plan["config_sha256"],
        "renderer_variant": plan["renderer_variant"],
        "total_images": total_images,
        "total_annotations": total_annotations,
        "total_placements_without_a_label": total_unlabelled,
        "total_generation_time_ms": round(total_generation_ms, 3),
        "mean_generation_time_ms": round(total_generation_ms / total_images, 3),
        "splits": split_reports,
    }
    report_path = (
        report_path if report_path.is_absolute() else project_root / report_path
    ).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
