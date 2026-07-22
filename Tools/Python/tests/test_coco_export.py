from __future__ import annotations

import unittest

from synthetic_workbench.coco_export import validate_coco_document


class CocoValidationTests(unittest.TestCase):
    def test_accepts_visible_mask_bbox_and_area(self) -> None:
        document = {
            "categories": [{"id": 1, "name": "003_cracker_box"}],
            "images": [{"id": 1, "file_name": "frame_000000_rgb.png", "width": 640, "height": 480}],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [12, 20, 45, 60],
                    "area": 2017,
                    "iscrowd": 0,
                }
            ],
        }
        validate_coco_document(document)

    def test_rejects_unknown_category(self) -> None:
        document = {
            "categories": [{"id": 1, "name": "003_cracker_box"}],
            "images": [{"id": 1, "file_name": "frame_000000_rgb.png", "width": 640, "height": 480}],
            "annotations": [
                {"id": 1, "image_id": 1, "category_id": 9, "bbox": [0, 0, 1, 1], "area": 1}
            ],
        }
        with self.assertRaisesRegex(ValueError, "unknown category"):
            validate_coco_document(document)

    def test_accepts_visibility_audit_fields(self) -> None:
        document = {
            "categories": [{"id": 1, "name": "003_cracker_box"}],
            "images": [{"id": 1, "file_name": "frame_000000_rgb.png", "width": 640, "height": 480}],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [12, 20, 45, 60],
                    "area": 1500,
                    "amodal_area": 2000,
                    "visible_fraction": 0.75,
                    "occlusion_fraction": 0.25,
                    "iscrowd": 0,
                }
            ],
        }
        validate_coco_document(document)


if __name__ == "__main__":
    unittest.main()
