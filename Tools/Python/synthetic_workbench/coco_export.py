from __future__ import annotations

import json
from pathlib import Path

from synthetic_workbench.frame_validation import validate_frame_file


def validate_coco_document(document: dict) -> None:
    category_ids = [int(category["id"]) for category in document.get("categories", [])]
    if not category_ids or len(category_ids) != len(set(category_ids)):
        raise ValueError("COCO categories must be non-empty and have unique IDs")
    image_ids = [int(image["id"]) for image in document.get("images", [])]
    if not image_ids or len(image_ids) != len(set(image_ids)):
        raise ValueError("COCO images must be non-empty and have unique IDs")

    allowed_categories = set(category_ids)
    allowed_images = set(image_ids)
    annotation_ids: set[int] = set()
    for annotation in document.get("annotations", []):
        annotation_id = int(annotation["id"])
        if annotation_id in annotation_ids:
            raise ValueError(f"duplicate COCO annotation ID {annotation_id}")
        annotation_ids.add(annotation_id)
        if int(annotation["image_id"]) not in allowed_images:
            raise ValueError(f"annotation {annotation_id} references an unknown image")
        if int(annotation["category_id"]) not in allowed_categories:
            raise ValueError(f"annotation {annotation_id} references an unknown category")
        x, y, width, height = (float(value) for value in annotation["bbox"])
        if x < 0 or y < 0 or width <= 0 or height <= 0:
            raise ValueError(f"annotation {annotation_id} has an invalid bbox")
        if float(annotation["area"]) <= 0:
            raise ValueError(f"annotation {annotation_id} has non-positive visible area")


def export_run_to_coco(run_directory: Path, output_path: Path | None = None) -> dict:
    run_directory = run_directory.resolve()
    manifest_path = run_directory / "run_manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"run manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    categories = [
        {"id": int(category["id"]), "name": str(category["name"]), "supercategory": "ycb"}
        for category in manifest.get("class_catalog", [])
    ]
    categories.sort(key=lambda category: category["id"])
    if not categories:
        raise ValueError("run manifest has no class_catalog")

    images: list[dict] = []
    annotations: list[dict] = []
    annotation_id = 1
    metadata_files = sorted(
        path
        for path in run_directory.glob("frame_*.json")
        if not path.name.endswith("_annotations.json")
    )
    for image_id, metadata_path in enumerate(metadata_files, start=1):
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        result = validate_frame_file(metadata_path, write_outputs=False)
        frame_key = str(metadata["frame_key"])
        images.append(
            {
                "id": image_id,
                "file_name": f"{frame_key}_rgb.png",
                "width": int(metadata["width"]),
                "height": int(metadata["height"]),
                "frame_key": frame_key,
                "seed": int(metadata["seed"]),
            }
        )
        for instance in result["instances"]:
            annotations.append(
                {
                    "id": annotation_id,
                    "image_id": image_id,
                    "category_id": int(instance["class_id"]),
                    "bbox": [int(value) for value in instance["bbox_xywh"]],
                    "area": int(instance["visible_pixel_count"]),
                    "iscrowd": 0,
                    "instance_id": int(instance["instance_id"]),
                }
            )
            annotation_id += 1

    document = {
        "info": {
            "description": "Synthetic Workbench YCB detection smoke dataset",
            "version": "1.0",
            "base_seed": int(manifest["base_seed"]),
        },
        "licenses": [
            {
                "id": 1,
                "name": "YCB Object and Model Set — CC BY 4.0",
                "url": "https://creativecommons.org/licenses/by/4.0/",
            }
        ],
        "images": images,
        "annotations": annotations,
        "categories": categories,
    }
    validate_coco_document(document)
    output_path = output_path or run_directory / "annotations_coco.json"
    output_path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return document
