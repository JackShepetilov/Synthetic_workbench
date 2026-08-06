from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import torch
from PIL import Image
from torch.utils.data import Dataset
from torchvision.transforms.functional import pil_to_tensor

from synthetic_workbench.class_ids import validate_dense_class_ids


class CocoDetectionDataset(Dataset):
    def __init__(
        self,
        split_directory: Path,
        expected_class_ids: list[int] | None = None,
        image_augmentation: Callable[[torch.Tensor], torch.Tensor] | None = None,
        sample_augmentation: Callable[
            [torch.Tensor, dict[str, torch.Tensor]], tuple[torch.Tensor, dict[str, torch.Tensor]]
        ] | None = None,
    ) -> None:
        # `image_augmentation` is photometric only and cannot move a box.
        # `sample_augmentation` sees the target too, so geometric transforms belong there
        # and are responsible for carrying the boxes with the pixels.
        self.image_augmentation = image_augmentation
        self.sample_augmentation = sample_augmentation
        self.split_directory = split_directory.resolve()
        annotation_path = self.split_directory / "annotations_coco.json"
        if not annotation_path.is_file():
            raise ValueError(f"COCO annotations not found: {annotation_path}")
        document = json.loads(annotation_path.read_text(encoding="utf-8"))
        self.images = sorted(document["images"], key=lambda item: int(item["id"]))
        self.categories = {
            int(item["id"]): str(item["name"]) for item in document["categories"]
        }
        self.class_ids = validate_dense_class_ids(
            self.categories, f"detector dataset {self.split_directory.name}", expected_class_ids
        )
        annotations_by_image: dict[int, list[dict]] = {
            int(image["id"]): [] for image in self.images
        }
        for annotation in document["annotations"]:
            annotations_by_image[int(annotation["image_id"])].append(annotation)
        self.annotations_by_image = annotations_by_image

    def __len__(self) -> int:
        return len(self.images)

    def image_path(self, index: int) -> Path:
        return self.split_directory / str(self.images[index]["file_name"])

    def __getitem__(self, index: int) -> tuple[torch.Tensor, dict[str, torch.Tensor]]:
        image_record = self.images[index]
        image = Image.open(self.image_path(index)).convert("RGB")
        image_tensor = pil_to_tensor(image).float().div_(255.0)
        if self.image_augmentation is not None:
            image_tensor = self.image_augmentation(image_tensor)

        boxes: list[list[float]] = []
        labels: list[int] = []
        areas: list[float] = []
        crowds: list[int] = []
        for annotation in self.annotations_by_image[int(image_record["id"])]:
            x, y, width, height = (float(value) for value in annotation["bbox"])
            boxes.append([x, y, x + width, y + height])
            labels.append(int(annotation["category_id"]))
            areas.append(float(annotation["area"]))
            crowds.append(int(annotation.get("iscrowd", 0)))

        target = {
            "boxes": torch.tensor(boxes, dtype=torch.float32).reshape(-1, 4),
            "labels": torch.tensor(labels, dtype=torch.int64),
            "image_id": torch.tensor(int(image_record["id"]), dtype=torch.int64),
            "area": torch.tensor(areas, dtype=torch.float32),
            "iscrowd": torch.tensor(crowds, dtype=torch.int64),
        }
        if self.sample_augmentation is not None:
            image_tensor, target = self.sample_augmentation(image_tensor, target)
        return image_tensor, target


def detection_collate(
    batch: list[tuple[torch.Tensor, dict[str, torch.Tensor]]],
) -> tuple[tuple[torch.Tensor, ...], tuple[dict[str, torch.Tensor], ...]]:
    images, targets = zip(*batch, strict=True)
    return images, targets
