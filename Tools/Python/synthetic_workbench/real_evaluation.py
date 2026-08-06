from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch.utils.data import Dataset
from torchvision.transforms.functional import pil_to_tensor

from synthetic_workbench.class_ids import validate_dense_class_ids


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def load_real_evaluation_config(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    if int(document.get("schema_version", -1)) != 1:
        raise ValueError("real evaluation config schema_version must be 1")
    classes = document.get("classes", [])
    class_ids = [int(item["class_id"]) for item in classes]
    source_ids = [int(item["ycbv_object_id"]) for item in classes]
    validate_dense_class_ids(class_ids, "real evaluation config")
    if len(set(source_ids)) != len(source_ids):
        raise ValueError("YCB-V source object IDs must be unique")
    selection = document.get("selection", {})
    if selection.get("policy") != "all_unique_images_in_official_target_list":
        raise ValueError("unsupported real-image selection policy")
    if selection.get("annotation_authority") != "visible_instance_mask":
        raise ValueError("visible instance masks must remain annotation authority")
    evaluation = document.get("evaluation", {})
    if float(evaluation.get("iou_threshold", -1)) != 0.5:
        raise ValueError("Milestone 6 freezes IoU threshold at 0.5")
    if float(evaluation.get("score_threshold", -1)) != 0.5:
        raise ValueError("Milestone 6 freezes score threshold at 0.5")
    return document


def _visible_mask_measurements(mask_path: Path) -> tuple[list[int], int]:
    pixels = np.asarray(Image.open(mask_path).convert("L")) > 0
    rows, columns = np.nonzero(pixels)
    if len(columns) == 0:
        raise ValueError(f"visible target mask is empty: {mask_path}")
    minimum_x = int(columns.min())
    maximum_x = int(columns.max())
    minimum_y = int(rows.min())
    maximum_y = int(rows.max())
    return [
        minimum_x,
        minimum_y,
        maximum_x - minimum_x + 1,
        maximum_y - minimum_y + 1,
    ], int(pixels.sum())


def _read_json(path: Path) -> dict | list:
    if not path.is_file():
        raise ValueError(f"required YCB-V file is missing: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def build_real_manifest(dataset_root: Path, config_path: Path) -> dict:
    dataset_root = dataset_root.resolve()
    config = load_real_evaluation_config(config_path)
    target_path = dataset_root / str(config["selection"]["target_list"])
    targets = _read_json(target_path)
    selected_images = sorted(
        {(int(item["scene_id"]), int(item["im_id"])) for item in targets}
    )
    expected_images = int(config["selection"]["expected_image_count"])
    expected_scenes = int(config["selection"]["expected_scene_count"])
    if len(selected_images) != expected_images:
        raise ValueError(
            f"official target list has {len(selected_images)} images, expected {expected_images}"
        )
    if len({scene_id for scene_id, _ in selected_images}) != expected_scenes:
        raise ValueError("official target list scene count changed")

    target_source_ids_by_image: dict[tuple[int, int], Counter[int]] = defaultdict(Counter)
    for item in targets:
        target_source_ids_by_image[(int(item["scene_id"]), int(item["im_id"]))][
            int(item["obj_id"])
        ] = int(item["inst_count"])

    source_to_class = {
        int(item["ycbv_object_id"]): int(item["class_id"])
        for item in config["classes"]
    }
    categories = [
        {
            "id": int(item["class_id"]),
            "name": str(item["class_name"]),
            "ycbv_object_id": int(item["ycbv_object_id"]),
        }
        for item in config["classes"]
    ]
    images: list[dict] = []
    annotations: list[dict] = []
    support: Counter[int] = Counter()
    target_empty_images = 0
    visibility_fractions: list[float] = []
    visible_pixel_counts: list[int] = []
    area_cross_check_deltas: Counter[int] = Counter()
    next_annotation_id = 1
    scene_cache: dict[int, tuple[dict, dict]] = {}

    for scene_id, frame_id in selected_images:
        scene_key = f"{scene_id:06d}"
        frame_key = str(frame_id)
        scene_directory = dataset_root / "test" / scene_key
        if scene_id not in scene_cache:
            scene_cache[scene_id] = (
                _read_json(scene_directory / "scene_gt.json"),
                _read_json(scene_directory / "scene_gt_info.json"),
            )
        scene_gt, scene_info = scene_cache[scene_id]
        if frame_key not in scene_gt or frame_key not in scene_info:
            raise ValueError(f"missing scene ground truth for {scene_key}/{frame_id:06d}")
        instances = scene_gt[frame_key]
        infos = scene_info[frame_key]
        if len(instances) != len(infos):
            raise ValueError(f"ground-truth/info length mismatch for {scene_key}/{frame_id:06d}")

        rgb_relative = Path("test") / scene_key / "rgb" / f"{frame_id:06d}.png"
        rgb_path = dataset_root / rgb_relative
        if not rgb_path.is_file():
            raise ValueError(f"RGB image is missing: {rgb_path}")
        with Image.open(rgb_path) as image:
            width, height = image.size
        if (width, height) != (640, 480):
            raise ValueError(f"unexpected RGB dimensions {width}x{height}: {rgb_path}")
        packed_image_id = scene_id * 1_000_000 + frame_id
        image_annotation_count = 0
        observed_source_counts: Counter[int] = Counter()

        for instance_index, (instance, info) in enumerate(zip(instances, infos, strict=True)):
            source_object_id = int(instance["obj_id"])
            if source_object_id not in source_to_class:
                continue
            if source_object_id not in target_source_ids_by_image[(scene_id, frame_id)]:
                continue
            class_id = source_to_class[source_object_id]
            mask_relative = (
                Path("test")
                / scene_key
                / "mask_visib"
                / f"{frame_id:06d}_{instance_index:06d}.png"
            )
            mask_box, visible_pixels = _visible_mask_measurements(dataset_root / mask_relative)
            listed_box = [int(value) for value in info["bbox_visib"]]
            listed_box_as_pixel_counts = [
                listed_box[0],
                listed_box[1],
                listed_box[2] + 1,
                listed_box[3] + 1,
            ]
            if mask_box != listed_box_as_pixel_counts:
                raise ValueError(
                    f"visible-mask bbox {mask_box} disagrees with converted bbox_visib "
                    f"{listed_box_as_pixel_counts} (source {listed_box}) "
                    f"for {scene_key}/{frame_id:06d} instance {instance_index}"
                )
            listed_pixels = int(info["px_count_visib"])
            pixel_count_delta = visible_pixels - listed_pixels
            pixel_count_tolerance = int(
                config["selection"].get("listed_pixel_count_tolerance", 0)
            )
            if abs(pixel_count_delta) > pixel_count_tolerance:
                raise ValueError(
                    f"visible-mask area {visible_pixels} disagrees with px_count_visib "
                    f"{listed_pixels} for {scene_key}/{frame_id:06d} instance {instance_index}"
                )
            area_cross_check_deltas[pixel_count_delta] += 1
            visibility = float(info["visib_fract"])
            annotations.append(
                {
                    "id": next_annotation_id,
                    "image_id": packed_image_id,
                    "category_id": class_id,
                    "bbox": mask_box,
                    "bop_bbox_visib_extent": listed_box,
                    "area": visible_pixels,
                    "bop_px_count_visib": listed_pixels,
                    "bop_pixel_count_delta": pixel_count_delta,
                    "iscrowd": 0,
                    "ycbv_object_id": source_object_id,
                    "ycbv_instance_index": instance_index,
                    "visible_mask_file": mask_relative.as_posix(),
                    "visibility_fraction": visibility,
                }
            )
            next_annotation_id += 1
            image_annotation_count += 1
            support[class_id] += 1
            observed_source_counts[source_object_id] += 1
            visibility_fractions.append(visibility)
            visible_pixel_counts.append(visible_pixels)

        for source_object_id, expected_count in target_source_ids_by_image[
            (scene_id, frame_id)
        ].items():
            if source_object_id in source_to_class:
                observed = observed_source_counts[source_object_id]
                if observed != expected_count:
                    raise ValueError(
                        f"target instance count mismatch for object {source_object_id} in "
                        f"{scene_key}/{frame_id:06d}: {observed} != {expected_count}"
                    )
        if image_annotation_count == 0:
            target_empty_images += 1
        images.append(
            {
                "id": packed_image_id,
                "scene_id": scene_id,
                "frame_id": frame_id,
                "file_name": rgb_relative.as_posix(),
                "width": width,
                "height": height,
            }
        )

    declared_class_ids = sorted(int(item["class_id"]) for item in config["classes"])
    if sorted(support) != declared_class_ids:
        raise ValueError(
            f"real test does not cover every declared class: {sorted(support)} "
            f"!= {declared_class_ids}"
        )
    return {
        "schema_version": 1,
        "dataset_name": str(config["dataset_name"]),
        "selection_protocol": config["selection"],
        "evaluation_protocol": config["evaluation"],
        "source": {
            "source_page": str(config["source_page"]),
            "license": str(config["license"]),
            "target_list_sha256": sha256_file(target_path),
            "archives": config["archives"],
            "config_sha256": sha256_file(config_path),
        },
        "categories": categories,
        "images": images,
        "annotations": annotations,
        "statistics": {
            "image_count": len(images),
            "scene_count": len({item["scene_id"] for item in images}),
            "annotation_count": len(annotations),
            "target_empty_image_count": target_empty_images,
            "per_class_support": {
                str(class_id): support[class_id] for class_id in sorted(support)
            },
            "minimum_visible_pixels": min(visible_pixel_counts),
            "maximum_visible_pixels": max(visible_pixel_counts),
            "minimum_visibility_fraction": min(visibility_fractions),
            "maximum_visibility_fraction": max(visibility_fractions),
            "bop_pixel_count_cross_check": {
                str(delta): count
                for delta, count in sorted(area_cross_check_deltas.items())
            },
        },
    }


def write_real_manifest(dataset_root: Path, config_path: Path, output_path: Path) -> dict:
    document = build_real_manifest(dataset_root, config_path)
    serialized = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if output_path.exists():
        existing = output_path.read_text(encoding="utf-8")
        if existing != serialized:
            raise ValueError(f"refusing to overwrite a different frozen manifest: {output_path}")
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(serialized, encoding="utf-8")
    return {
        "manifest": str(output_path.resolve()),
        "manifest_sha256": sha256_file(output_path),
        "statistics": document["statistics"],
    }


class RealManifestDetectionDataset(Dataset):
    def __init__(
        self,
        dataset_root: Path,
        manifest_path: Path,
        expected_class_ids: list[int] | None = None,
    ) -> None:
        self.dataset_root = dataset_root.resolve()
        self.manifest_path = manifest_path.resolve()
        document = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        if int(document.get("schema_version", -1)) != 1:
            raise ValueError("real manifest schema_version must be 1")
        self.images = sorted(document["images"], key=lambda item: int(item["id"]))
        self.categories = {
            int(item["id"]): str(item["name"]) for item in document["categories"]
        }
        self.class_ids = validate_dense_class_ids(
            self.categories, "real detector dataset", expected_class_ids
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
        return self.dataset_root / str(self.images[index]["file_name"])

    def __getitem__(self, index: int) -> tuple[torch.Tensor, dict[str, torch.Tensor]]:
        image_record = self.images[index]
        image = Image.open(self.image_path(index)).convert("RGB")
        image_tensor = pil_to_tensor(image).float().div_(255.0)
        boxes: list[list[float]] = []
        labels: list[int] = []
        areas: list[float] = []
        for annotation in self.annotations_by_image[int(image_record["id"])]:
            x, y, width, height = (float(value) for value in annotation["bbox"])
            boxes.append([x, y, x + width, y + height])
            labels.append(int(annotation["category_id"]))
            areas.append(float(annotation["area"]))
        return image_tensor, {
            "boxes": torch.tensor(boxes, dtype=torch.float32).reshape(-1, 4),
            "labels": torch.tensor(labels, dtype=torch.int64),
            "image_id": torch.tensor(int(image_record["id"]), dtype=torch.int64),
            "area": torch.tensor(areas, dtype=torch.float32),
            "iscrowd": torch.zeros(len(boxes), dtype=torch.int64),
        }
