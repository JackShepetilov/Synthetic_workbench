from __future__ import annotations

import json
import math
import random
import statistics
import time
from pathlib import Path

import matplotlib
import numpy as np
import torch
from PIL import Image, ImageDraw
from torch.utils.data import DataLoader
from torchvision.models.detection import (
    FasterRCNN_MobileNet_V3_Large_320_FPN_Weights,
    fasterrcnn_mobilenet_v3_large_320_fpn,
)
from torchvision.models.detection.faster_rcnn import FastRCNNPredictor

from synthetic_workbench.class_ids import head_width
from synthetic_workbench.detection_augmentation import CorrelatedSensorNoise, DetectionAugmentation
from synthetic_workbench.sensor_noise import SensorNoise
from synthetic_workbench.coco_detection_dataset import (
    CocoDetectionDataset,
    detection_collate,
)
from synthetic_workbench.detection_metrics import evaluate_detection_records


matplotlib.use("Agg")
from matplotlib import pyplot as plt


MODEL_NAME = "fasterrcnn_mobilenet_v3_large_320_fpn"


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True, warn_only=True)


def build_model(num_classes: int, pretrained: bool) -> torch.nn.Module:
    weights = (
        FasterRCNN_MobileNet_V3_Large_320_FPN_Weights.DEFAULT if pretrained else None
    )
    model = fasterrcnn_mobilenet_v3_large_320_fpn(
        weights=weights,
        weights_backbone=None,
        min_size=320,
        max_size=640,
    )
    input_features = model.roi_heads.box_predictor.cls_score.in_features
    model.roi_heads.box_predictor = FastRCNNPredictor(input_features, num_classes)
    return model


def _loader(
    dataset: CocoDetectionDataset,
    batch_size: int,
    shuffle: bool,
    workers: int,
    seed: int,
) -> DataLoader:
    generator = torch.Generator()
    generator.manual_seed(seed)
    return DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=shuffle,
        num_workers=workers,
        collate_fn=detection_collate,
        pin_memory=torch.cuda.is_available(),
        generator=generator,
    )


def train_one_epoch(
    model: torch.nn.Module,
    loader: DataLoader,
    optimizer: torch.optim.Optimizer,
    scaler: torch.amp.GradScaler,
    device: torch.device,
    epoch: int,
) -> dict:
    model.train()
    losses: list[float] = []
    component_sums: dict[str, float] = {}
    started = time.perf_counter()
    for batch_index, (images, targets) in enumerate(loader, start=1):
        images_device = [image.to(device, non_blocking=True) for image in images]
        targets_device = [
            {key: value.to(device, non_blocking=True) for key, value in target.items()}
            for target in targets
        ]
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast(
            device_type=device.type,
            dtype=torch.float16,
            enabled=device.type == "cuda",
        ):
            loss_document = model(images_device, targets_device)
            loss = sum(loss_document.values())
        if not torch.isfinite(loss):
            raise RuntimeError(f"non-finite training loss at epoch {epoch}, batch {batch_index}")
        scaler.scale(loss).backward()
        scaler.step(optimizer)
        scaler.update()
        losses.append(float(loss.detach().cpu()))
        for name, value in loss_document.items():
            component_sums[name] = component_sums.get(name, 0.0) + float(
                value.detach().cpu()
            )
        if batch_index == 1 or batch_index % 50 == 0 or batch_index == len(loader):
            print(
                f"TRAIN epoch={epoch} batch={batch_index}/{len(loader)} "
                f"loss={losses[-1]:.4f}"
            )
    elapsed = time.perf_counter() - started
    return {
        "mean_loss": statistics.mean(losses),
        "minimum_loss": min(losses),
        "maximum_loss": max(losses),
        "component_mean": {
            name: value / len(losses) for name, value in sorted(component_sums.items())
        },
        "seconds": elapsed,
    }


def evaluate_model(
    model: torch.nn.Module,
    loader: DataLoader,
    class_names: dict[int, str],
    device: torch.device,
    score_threshold: float = 0.5,
    scored_class_ids: set[int] | None = None,
    unfiltered_sink: list[dict] | None = None,
) -> tuple[dict, list[dict]]:
    """Evaluate, optionally scoring only a subset of the classes the model predicts.

    A detector trained on twenty-one classes is evaluated against the frozen five-class real
    manifest, which is the only way the number is comparable with Milestone 6: the images and
    the ground truth stay untouched and the training distribution is the only thing that
    changed. Predictions for the sixteen classes the manifest does not annotate are discarded
    before scoring, because counting them as false positives would penalise the detector for
    finding objects that are genuinely there and simply unlabelled.
    """
    model.eval()
    predictions: list[dict] = []
    # Kept alongside the scored ones so a discarded prediction can be examined later. A
    # detector that names a real banana correctly, has that prediction discarded because the
    # manifest does not annotate bananas, and is then charged a false positive for a weaker
    # mustard box on the same object, is being penalised for knowing more classes than the
    # ground truth - and that is only visible if the discarded predictions are kept.
    unfiltered: list[dict] = unfiltered_sink if unfiltered_sink is not None else []
    ground_truth: list[dict] = []
    latency_ms_per_image: list[float] = []
    with torch.inference_mode():
        for images, targets in loader:
            images_device = [image.to(device, non_blocking=True) for image in images]
            if device.type == "cuda":
                torch.cuda.synchronize()
            started = time.perf_counter()
            outputs = model(images_device)
            if device.type == "cuda":
                torch.cuda.synchronize()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            latency_ms_per_image.extend([elapsed_ms / len(images)] * len(images))
            for output, target in zip(outputs, targets, strict=True):
                boxes = output["boxes"].detach().cpu().tolist()
                labels = output["labels"].detach().cpu().tolist()
                scores = output["scores"].detach().cpu().tolist()
                if scored_class_ids is not None:
                    unfiltered.append(
                        {
                            "image_id": int(target["image_id"]),
                            "boxes": list(boxes),
                            "labels": list(labels),
                            "scores": list(scores),
                        }
                    )
                    kept = [
                        index
                        for index, label in enumerate(labels)
                        if int(label) in scored_class_ids
                    ]
                    boxes = [boxes[index] for index in kept]
                    labels = [labels[index] for index in kept]
                    scores = [scores[index] for index in kept]
                predictions.append(
                    {
                        "image_id": int(target["image_id"]),
                        "boxes": boxes,
                        "labels": labels,
                        "scores": scores,
                    }
                )
                ground_truth.append(
                    {
                        "image_id": int(target["image_id"]),
                        "boxes": target["boxes"].tolist(),
                        "labels": target["labels"].tolist(),
                    }
                )
    metrics = evaluate_detection_records(
        predictions,
        ground_truth,
        class_names,
        iou_threshold=0.5,
        score_threshold=score_threshold,
    )
    sorted_latency = sorted(latency_ms_per_image)
    percentile_index = max(0, math.ceil(0.95 * len(sorted_latency)) - 1)
    metrics["inference_time_ms_per_image"] = {
        "mean": round(statistics.mean(latency_ms_per_image), 3),
        "median": round(statistics.median(latency_ms_per_image), 3),
        "p95": round(sorted_latency[percentile_index], 3),
        "device": str(device),
        "batch_size": loader.batch_size,
    }
    return metrics, predictions


def _metrics_without_curves(metrics: dict) -> dict:
    compact = json.loads(json.dumps(metrics))
    for per_class in compact["per_class"].values():
        per_class.pop("pr_curve", None)
    return compact


def save_training_plot(history: list[dict], output_path: Path) -> None:
    epochs = [item["epoch"] for item in history]
    losses = [item["training"]["mean_loss"] for item in history]
    map50 = [item["validation"]["map50"] for item in history]
    figure, first_axis = plt.subplots(figsize=(8, 4.5))
    second_axis = first_axis.twinx()
    first_axis.plot(epochs, losses, marker="o", color="#d95f02", label="train loss")
    second_axis.plot(epochs, map50, marker="o", color="#1b9e77", label="val mAP@0.5")
    first_axis.set_xlabel("epoch")
    first_axis.set_ylabel("training loss")
    second_axis.set_ylabel("validation mAP@0.5")
    first_axis.grid(alpha=0.25)
    figure.tight_layout()
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def save_ap_plot(metrics: dict, output_path: Path) -> None:
    class_records = list(metrics["per_class"].values())
    names = [record["class_name"] for record in class_records]
    values = [float(record["ap50"] or 0.0) for record in class_records]
    figure, axis = plt.subplots(figsize=(9, 4.5))
    axis.bar(names, values, color="#377eb8")
    axis.set_ylim(0.0, 1.0)
    axis.set_ylabel("AP@0.5")
    axis.tick_params(axis="x", rotation=25)
    axis.grid(axis="y", alpha=0.25)
    figure.tight_layout()
    figure.savefig(output_path, dpi=160)
    plt.close(figure)


def save_prediction_overlays(
    model: torch.nn.Module,
    dataset: CocoDetectionDataset,
    device: torch.device,
    output_directory: Path,
    score_threshold: float,
    count: int = 12,
) -> None:
    output_directory.mkdir(parents=True, exist_ok=True)
    indices = np.linspace(0, len(dataset) - 1, num=min(count, len(dataset)), dtype=int)
    model.eval()
    with torch.inference_mode():
        for index in indices:
            image_tensor, target = dataset[int(index)]
            output = model([image_tensor.to(device)])[0]
            image = Image.open(dataset.image_path(int(index))).convert("RGB")
            draw = ImageDraw.Draw(image)
            for box, label in zip(
                target["boxes"].tolist(), target["labels"].tolist(), strict=True
            ):
                draw.rectangle(box, outline=(0, 255, 0), width=2)
                draw.text(
                    (box[0], max(0, box[1] - 12)),
                    f"GT {dataset.categories[int(label)]}",
                    fill=(0, 255, 0),
                )
            for box, label, score in zip(
                output["boxes"].detach().cpu().tolist(),
                output["labels"].detach().cpu().tolist(),
                output["scores"].detach().cpu().tolist(),
                strict=True,
            ):
                if score < score_threshold:
                    continue
                draw.rectangle(box, outline=(255, 64, 64), width=2)
                draw.text(
                    (box[0], box[1] + 2),
                    f"P {dataset.categories.get(int(label), label)} {score:.2f}",
                    fill=(255, 64, 64),
                )
            image.save(output_directory / f"prediction_{int(index):06d}.png")


def train_detector(
    train_directory: Path,
    validation_directory: Path,
    test_directory: Path,
    output_directory: Path,
    epochs: int,
    batch_size: int,
    evaluation_batch_size: int,
    workers: int,
    learning_rate: float,
    seed: int,
    pretrained: bool,
    score_threshold: float,
    sensor_noise_config: Path | None = None,
    sensor_noise_scale: float = 1.0,
    augment: bool = False,
    noise_correlation_radius: int = 1,
) -> dict:
    if epochs <= 0 or batch_size <= 0 or evaluation_batch_size <= 0:
        raise ValueError("epochs and batch sizes must be positive")
    output_directory.mkdir(parents=True, exist_ok=True)
    seed_everything(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    # Training only. Validation and test stay clean so checkpoint selection is measured
    # against the same images every run of this milestone was measured against.
    augmentation = None
    sample_augmentation = None
    if sensor_noise_config is not None and not augment:
        augmentation = SensorNoise.from_config(sensor_noise_config, scale=sensor_noise_scale)
    if augment:
        noise = (
            CorrelatedSensorNoise.from_config(
                sensor_noise_config,
                scale=sensor_noise_scale,
                correlation_radius=noise_correlation_radius,
            )
            if sensor_noise_config is not None
            else None
        )
        sample_augmentation = DetectionAugmentation(sensor_noise=noise)
    train_dataset = CocoDetectionDataset(
        train_directory,
        image_augmentation=augmentation,
        sample_augmentation=sample_augmentation,
    )
    validation_dataset = CocoDetectionDataset(validation_directory)
    test_dataset = CocoDetectionDataset(test_directory)
    if not (
        train_dataset.categories
        == validation_dataset.categories
        == test_dataset.categories
    ):
        raise ValueError("dataset category catalogs disagree across splits")

    train_loader = _loader(train_dataset, batch_size, True, workers, seed)
    validation_loader = _loader(
        validation_dataset, evaluation_batch_size, False, workers, seed
    )
    test_loader = _loader(test_dataset, evaluation_batch_size, False, workers, seed)
    num_classes = head_width(train_dataset.categories)
    model = build_model(num_classes=num_classes, pretrained=pretrained).to(device)
    optimizer = torch.optim.SGD(
        [parameter for parameter in model.parameters() if parameter.requires_grad],
        lr=learning_rate,
        momentum=0.9,
        weight_decay=0.0005,
    )
    milestone = max(1, math.ceil(epochs * 0.65))
    scheduler = torch.optim.lr_scheduler.MultiStepLR(
        optimizer, milestones=[milestone], gamma=0.1
    )
    scaler = torch.amp.GradScaler(device.type, enabled=device.type == "cuda")
    history: list[dict] = []
    best_map50 = -1.0
    best_epoch = -1
    best_checkpoint = output_directory / "best_detector.pt"

    for epoch in range(1, epochs + 1):
        training = train_one_epoch(model, train_loader, optimizer, scaler, device, epoch)
        validation, _ = evaluate_model(
            model,
            validation_loader,
            validation_dataset.categories,
            device,
            score_threshold,
        )
        compact_validation = _metrics_without_curves(validation)
        history.append(
            {
                "epoch": epoch,
                "learning_rate": optimizer.param_groups[0]["lr"],
                "training": training,
                "validation": compact_validation,
            }
        )
        print(
            f"EPOCH_DONE epoch={epoch} loss={training['mean_loss']:.4f} "
            f"val_map50={validation['map50']:.4f}"
        )
        if float(validation["map50"]) > best_map50:
            best_map50 = float(validation["map50"])
            best_epoch = epoch
            torch.save(
                {
                    "model_name": MODEL_NAME,
                    "num_classes": num_classes,
                    "class_names": train_dataset.categories,
                    "epoch": epoch,
                    "validation_metrics": compact_validation,
                    "model_state": model.state_dict(),
                },
                best_checkpoint,
            )
            (output_directory / "best_validation_metrics.json").write_text(
                json.dumps(validation, indent=2), encoding="utf-8"
            )
        scheduler.step()
        (output_directory / "training_history.json").write_text(
            json.dumps(history, indent=2), encoding="utf-8"
        )
        save_training_plot(history, output_directory / "training_curve.png")

    checkpoint = torch.load(best_checkpoint, map_location=device, weights_only=False)
    model.load_state_dict(checkpoint["model_state"])
    test_metrics, test_predictions = evaluate_model(
        model,
        test_loader,
        test_dataset.categories,
        device,
        score_threshold,
    )
    (output_directory / "test_metrics.json").write_text(
        json.dumps(test_metrics, indent=2), encoding="utf-8"
    )
    (output_directory / "test_predictions.json").write_text(
        json.dumps(test_predictions), encoding="utf-8"
    )
    save_ap_plot(test_metrics, output_directory / "test_per_class_ap.png")
    save_prediction_overlays(
        model,
        test_dataset,
        device,
        output_directory / "prediction_overlays",
        score_threshold,
    )
    summary = {
        "model_name": MODEL_NAME,
        "pretrained_coco_weights": pretrained,
        "detection_augmentation": (
            None
            if sample_augmentation is None
            else {
                "horizontal_flip_probability": sample_augmentation.horizontal_flip_probability,
                "scale_range": list(sample_augmentation.scale_range),
                "brightness": sample_augmentation.brightness,
                "contrast": sample_augmentation.contrast,
                "saturation": sample_augmentation.saturation,
                "noise_correlation_radius": noise_correlation_radius,
            }
        ),
        "sensor_noise_augmentation": (
            None
            if augmentation is None
            else {
                "config": str(sensor_noise_config),
                "scale": sensor_noise_scale,
                "applied_to": "train split only",
            }
        ),
        "device": str(device),
        "seed": seed,
        "epochs": epochs,
        "batch_size": batch_size,
        "evaluation_batch_size": evaluation_batch_size,
        "learning_rate": learning_rate,
        "best_epoch": best_epoch,
        "best_validation_map50": best_map50,
        "test": _metrics_without_curves(test_metrics),
        "split_sizes": {
            "train": len(train_dataset),
            "validation": len(validation_dataset),
            "test": len(test_dataset),
        },
        "checkpoint": str(best_checkpoint.resolve()),
    }
    (output_directory / "training_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary
