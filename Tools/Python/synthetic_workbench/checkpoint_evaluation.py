from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw
from torch.utils.data import DataLoader

from synthetic_workbench.coco_detection_dataset import detection_collate
from synthetic_workbench.detection_metrics import per_image_detection_errors
from synthetic_workbench.detector_training import (
    MODEL_NAME,
    build_model,
    evaluate_model,
    save_ap_plot,
    seed_everything,
)
from synthetic_workbench.real_evaluation import (
    RealManifestDetectionDataset,
    load_real_evaluation_config,
    sha256_file,
)


def _compact_metrics(metrics: dict) -> dict:
    compact = json.loads(json.dumps(metrics))
    for class_record in compact["per_class"].values():
        class_record.pop("pr_curve", None)
    return compact


def _target_record(target: dict[str, torch.Tensor]) -> dict:
    return {
        "image_id": int(target["image_id"]),
        "boxes": target["boxes"].tolist(),
        "labels": target["labels"].tolist(),
    }


def _draw_label(draw: ImageDraw.ImageDraw, point: tuple[float, float], text: str, color: tuple[int, int, int]) -> None:
    x, y = point
    bounds = draw.textbbox((x, y), text)
    draw.rectangle(bounds, fill=(0, 0, 0))
    draw.text((x, y), text, fill=color)


def _save_overlay(
    dataset: RealManifestDetectionDataset,
    index: int,
    prediction: dict,
    output_path: Path,
    score_threshold: float,
) -> None:
    _, target = dataset[index]
    image = Image.open(dataset.image_path(index)).convert("RGB")
    draw = ImageDraw.Draw(image)
    for box, label in zip(target["boxes"].tolist(), target["labels"].tolist(), strict=True):
        draw.rectangle(box, outline=(0, 255, 0), width=3)
        _draw_label(
            draw,
            (box[0], max(0, box[1] - 12)),
            f"GT {dataset.categories[int(label)]}",
            (0, 255, 0),
        )
    for box, label, score in zip(
        prediction["boxes"], prediction["labels"], prediction["scores"], strict=True
    ):
        if float(score) < score_threshold:
            continue
        draw.rectangle(box, outline=(255, 64, 64), width=3)
        _draw_label(
            draw,
            (box[0], min(image.height - 12, box[1] + 2)),
            f"P {dataset.categories.get(int(label), label)} {float(score):.2f}",
            (255, 64, 64),
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)


def _save_overlay_sets(
    dataset: RealManifestDetectionDataset,
    predictions: list[dict],
    output_directory: Path,
    score_threshold: float,
    iou_threshold: float,
    representative_count: int,
    failure_count: int,
) -> dict:
    prediction_by_id = {int(item["image_id"]): item for item in predictions}
    representative_indices = np.linspace(
        0, len(dataset) - 1, num=min(representative_count, len(dataset)), dtype=int
    ).tolist()
    failure_records: list[dict] = []
    for index in range(len(dataset)):
        _, target = dataset[index]
        image_id = int(target["image_id"])
        errors = per_image_detection_errors(
            prediction_by_id[image_id],
            _target_record(target),
            sorted(dataset.categories),
            iou_threshold=iou_threshold,
            score_threshold=score_threshold,
        )
        failure_records.append(
            {
                "index": index,
                "image_id": image_id,
                **errors,
                "error_count": errors["false_positives"] + errors["false_negatives"],
            }
        )
    failure_records.sort(
        key=lambda item: (
            -int(item["error_count"]),
            -int(item["false_negatives"]),
            -int(item["false_positives"]),
            int(item["image_id"]),
        )
    )
    selected_failures = [
        item for item in failure_records if int(item["error_count"]) > 0
    ][:failure_count]

    overlay_index: dict[str, list[dict]] = {"representative": [], "failures": []}
    for group, records in (
        (
            "representative",
            [{"index": index, "selection": "uniform_manifest_index"} for index in representative_indices],
        ),
        ("failures", selected_failures),
    ):
        for record in records:
            index = int(record["index"])
            image_record = dataset.images[index]
            image_id = int(image_record["id"])
            file_name = f"scene_{int(image_record['scene_id']):06d}_frame_{int(image_record['frame_id']):06d}.png"
            _save_overlay(
                dataset,
                index,
                prediction_by_id[image_id],
                output_directory / group / file_name,
                score_threshold,
            )
            overlay_index[group].append(
                {
                    **record,
                    "scene_id": int(image_record["scene_id"]),
                    "frame_id": int(image_record["frame_id"]),
                    "overlay": f"{group}/{file_name}",
                }
            )
    (output_directory / "overlay_index.json").write_text(
        json.dumps(overlay_index, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "representative_count": len(overlay_index["representative"]),
        "failure_count": len(overlay_index["failures"]),
    }


def evaluate_checkpoint_on_real(
    project_root: Path,
    config_path: Path,
    manifest_path: Path,
    checkpoint_path: Path,
    output_directory: Path,
    overwrite: bool = False,
    expected_checkpoint_sha256: str | None = None,
) -> dict:
    project_root = project_root.resolve()
    config = load_real_evaluation_config(config_path)
    dataset_root = (project_root / str(config["dataset_root"])).resolve()
    manifest_path = manifest_path.resolve()
    checkpoint_path = checkpoint_path.resolve()
    output_directory = output_directory.resolve()
    summary_path = output_directory / "evaluation_summary.json"
    if summary_path.exists() and not overwrite:
        raise ValueError(
            f"evaluation output already exists; use a new directory or --overwrite: {output_directory}"
        )
    expected_checkpoint_hash = (
        str(expected_checkpoint_sha256).upper()
        if expected_checkpoint_sha256 is not None
        else str(config["accepted_checkpoint"]["sha256"]).upper()
    )
    checkpoint_hash = sha256_file(checkpoint_path)
    if checkpoint_hash != expected_checkpoint_hash:
        raise ValueError(
            f"checkpoint hash mismatch: {checkpoint_hash} != {expected_checkpoint_hash}"
        )
    dataset = RealManifestDetectionDataset(dataset_root, manifest_path)
    evaluation = config["evaluation"]
    score_threshold = float(evaluation["score_threshold"])
    iou_threshold = float(evaluation["iou_threshold"])
    batch_size = int(evaluation["batch_size"])
    workers = int(evaluation["workers"])
    seed_everything(650001)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    checkpoint = torch.load(checkpoint_path, map_location=device, weights_only=False)
    if checkpoint.get("model_name") != MODEL_NAME:
        raise ValueError(f"unsupported checkpoint model: {checkpoint.get('model_name')}")
    checkpoint_classes = {
        int(class_id): str(name) for class_id, name in checkpoint["class_names"].items()
    }
    # The checkpoint may know more classes than the manifest annotates, and the declared
    # protocol says what happens then: the sixteen secondary identifiers are discarded before
    # scoring and the five-class predictions are evaluated against the unchanged manifest. What
    # is not allowed is disagreement about the classes they share - an id meaning one object to
    # the detector and another to the ground truth would score nonsense.
    shared = {
        class_id: name
        for class_id, name in checkpoint_classes.items()
        if class_id in dataset.categories
    }
    if shared != dataset.categories:
        raise ValueError(
            f"checkpoint/real manifest class catalog mismatch: {checkpoint_classes} != {dataset.categories}"
        )
    scored_class_ids = set(dataset.categories)
    discarded_class_ids = sorted(set(checkpoint_classes) - scored_class_ids)
    model = build_model(num_classes=int(checkpoint["num_classes"]), pretrained=False)
    model.load_state_dict(checkpoint["model_state"])
    model.to(device)
    loader = DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=False,
        num_workers=workers,
        collate_fn=detection_collate,
        pin_memory=device.type == "cuda",
    )
    unfiltered_predictions: list[dict] = []
    metrics, predictions = evaluate_model(
        model,
        loader,
        dataset.categories,
        device,
        score_threshold=score_threshold,
        scored_class_ids=scored_class_ids,
        unfiltered_sink=unfiltered_predictions,
    )
    metrics["scoring_protocol"] = {
        "scored_class_ids": sorted(scored_class_ids),
        "discarded_class_ids": discarded_class_ids,
        "note": (
            "Predictions carrying a class the frozen manifest does not annotate are discarded "
            "before scoring, so the metric is over the same five classes, images and ground "
            "truth as Milestone 6."
        ),
    }
    output_directory.mkdir(parents=True, exist_ok=True)
    (output_directory / "real_metrics.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )
    (output_directory / "real_predictions.json").write_text(
        json.dumps(predictions) + "\n", encoding="utf-8"
    )
    save_ap_plot(metrics, output_directory / "real_per_class_ap.png")
    overlay_summary = _save_overlay_sets(
        dataset,
        predictions,
        output_directory / "prediction_overlays",
        score_threshold,
        iou_threshold,
        int(evaluation["representative_overlay_count"]),
        int(evaluation["failure_overlay_count"]),
    )
    summary = {
        "model_name": MODEL_NAME,
        "device": str(device),
        "checkpoint": str(checkpoint_path),
        "checkpoint_sha256": checkpoint_hash,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "image_count": len(dataset),
        "metrics": _compact_metrics(metrics),
        "overlays": overlay_summary,
    }
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary
