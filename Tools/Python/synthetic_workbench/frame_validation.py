from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class VisibleInstance:
    instance_id: int
    class_id: int
    class_name: str
    bbox_xywh: tuple[int, int, int, int]
    visible_pixel_count: int


def decode_instance_ids(mask_rgb: np.ndarray) -> np.ndarray:
    if mask_rgb.ndim != 3 or mask_rgb.shape[2] != 3:
        raise ValueError(f"mask must have RGB shape HxWx3, got {mask_rgb.shape}")
    values = mask_rgb.astype(np.uint32)
    return values[..., 0] | (values[..., 1] << 8) | (values[..., 2] << 16)


def visible_box(id_map: np.ndarray, instance_id: int) -> tuple[tuple[int, int, int, int], int]:
    ys, xs = np.nonzero(id_map == instance_id)
    if xs.size == 0:
        raise ValueError(f"instance {instance_id} has no visible pixels")
    x_min, x_max = int(xs.min()), int(xs.max())
    y_min, y_max = int(ys.min()), int(ys.max())
    return (x_min, y_min, x_max - x_min + 1, y_max - y_min + 1), int(xs.size)


def validate_frame(frame_directory: Path, write_outputs: bool = True) -> dict:
    metadata_files = sorted(frame_directory.glob("frame_*.json"))
    metadata_files = [path for path in metadata_files if not path.name.endswith("_annotations.json")]
    if len(metadata_files) != 1:
        raise ValueError(f"expected exactly one frame metadata JSON, found {len(metadata_files)}")
    metadata_path = metadata_files[0]
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    frame_key = metadata["frame_key"]
    rgb_path = frame_directory / f"{frame_key}_rgb.png"
    mask_path = frame_directory / f"{frame_key}_mask.png"
    if not rgb_path.is_file() or not mask_path.is_file():
        raise ValueError("RGB/mask pair is incomplete")

    rgb_image = Image.open(rgb_path).convert("RGB")
    mask_image = Image.open(mask_path).convert("RGB")
    expected_size = (int(metadata["width"]), int(metadata["height"]))
    if rgb_image.size != expected_size or mask_image.size != expected_size:
        raise ValueError(
            f"dimension mismatch: metadata={expected_size}, rgb={rgb_image.size}, mask={mask_image.size}"
        )

    mask_rgb = np.asarray(mask_image)
    id_map = decode_instance_ids(mask_rgb)
    objects = metadata.get("objects", [])
    object_by_id = {int(obj["instance_id"]): obj for obj in objects}
    if len(object_by_id) != len(objects):
        raise ValueError("instance IDs must be unique within a frame")
    if any(instance_id <= 0 or instance_id > 0xFFFFFF for instance_id in object_by_id):
        raise ValueError("instance IDs must lie in [1, 16777215]")

    present_ids = {int(value) for value in np.unique(id_map)}
    allowed_ids = {0, *object_by_id.keys()}
    unexpected_ids = sorted(present_ids - allowed_ids)
    if unexpected_ids:
        raise ValueError(f"mask contains IDs absent from metadata: {unexpected_ids[:20]}")

    visible_instances: list[VisibleInstance] = []
    width, height = expected_size
    for instance_id, obj in sorted(object_by_id.items()):
        bbox, pixel_count = visible_box(id_map, instance_id)
        x, y, box_width, box_height = bbox
        if x < 0 or y < 0 or x + box_width > width or y + box_height > height:
            raise ValueError(f"instance {instance_id} bbox is outside the image: {bbox}")
        visible_instances.append(
            VisibleInstance(
                instance_id=instance_id,
                class_id=int(obj["class_id"]),
                class_name=str(obj["class_name"]),
                bbox_xywh=bbox,
                visible_pixel_count=pixel_count,
            )
        )

    overlay_path = frame_directory / f"{frame_key}_overlay.png"
    annotations_path = frame_directory / f"{frame_key}_annotations.json"
    if write_outputs:
        overlay = rgb_image.copy()
        draw = ImageDraw.Draw(overlay)
        for item in visible_instances:
            x, y, box_width, box_height = item.bbox_xywh
            draw.rectangle((x, y, x + box_width - 1, y + box_height - 1), outline=(0, 255, 0), width=2)
            draw.text((x, max(0, y - 12)), f"{item.class_name} id={item.instance_id}", fill=(0, 255, 0))
        overlay.save(overlay_path)
        annotations_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "frame_key": frame_key,
                    "instances": [asdict(item) for item in visible_instances],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    return {
        "valid": True,
        "frame_key": frame_key,
        "seed": int(metadata["seed"]),
        "size": list(expected_size),
        "present_ids": sorted(present_ids),
        "instances": [asdict(item) for item in visible_instances],
        "overlay": str(overlay_path),
        "annotations": str(annotations_path),
    }

