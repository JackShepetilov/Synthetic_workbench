"""Enforcement of the M7 dataset specification and its pre-declared acceptance gate.

The M6 failure was not caused by a missing metric; it was caused by a training
distribution nobody had to declare in advance. This module makes both halves
checkable:

* `audit_split_against_spec` measures a generated split against the declared
  target-count pattern, occlusion quotas and class exposure, so a generator that
  drifts from its own specification fails loudly instead of quietly producing a
  fourth unusable dataset.
* `evaluate_acceptance_gate` applies the gate to a diagnosis produced by
  `real_diagnostics`. The gate is stored in configuration and is written before
  training, so a result cannot be graded against a bar invented after seeing it.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path


OCCLUSION_BANDS = (
    ("low_0_10", 0.0, 0.10),
    ("medium_10_35", 0.10, 0.35),
    ("hard_35_70", 0.35, 0.70),
    ("severe_70_plus", 0.70, float("inf")),
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def load_dataset_spec(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    if int(document.get("schema_version", -1)) != 2:
        raise ValueError("dataset spec schema_version must be 2")
    if not document.get("written_before_training"):
        raise ValueError(
            "a specification that was not written before training cannot gate a result"
        )
    primary = [int(value) for value in document["primary_class_ids"]]
    secondary = [int(value) for value in document["secondary_class_ids"]]
    if set(primary) & set(secondary):
        raise ValueError("a class cannot be both primary and secondary")
    if primary != [1, 2, 3, 4, 5]:
        raise ValueError(
            "primary class identifiers must stay [1,2,3,4,5] so the frozen five-class "
            "protocol remains comparable"
        )

    distribution = document["scene_distribution"]
    period = int(distribution["pattern_period"])
    pattern = distribution["pattern"]
    if len(pattern) != period:
        raise ValueError(f"pattern has {len(pattern)} entries, expected the period {period}")
    for index, entry in enumerate(pattern):
        total = int(entry["total_objects"])
        primary_count = int(entry["primary_objects"])
        if total < 0 or primary_count < 0:
            raise ValueError(f"pattern entry {index} has a negative count")
        if primary_count > total:
            raise ValueError(
                f"pattern entry {index} asks for {primary_count} primary objects out of "
                f"{total} total"
            )
    declared_empty = float(distribution["primary_empty_frame_fraction"])
    observed_empty = sum(1 for entry in pattern if int(entry["primary_objects"]) == 0) / period
    if abs(observed_empty - declared_empty) > 1e-9:
        raise ValueError(
            "primary_empty_frame_fraction disagrees with the pattern"
        )

    pose = document["object_pose"]
    if int(pose["minimum_orientations_per_class"]) < 2:
        raise ValueError("object pose requirement must ask for more than one orientation")

    exposure = document["class_exposure"]
    for tier in ("primary_share_per_class", "secondary_share_per_class"):
        bounds = exposure[tier]
        if float(bounds["minimum"]) > float(bounds["maximum"]):
            raise ValueError(f"{tier} bounds are inverted")
    gate = document["acceptance_gate"]
    if not gate.get("criteria"):
        raise ValueError("the acceptance gate must declare at least one criterion")
    for name, rule in gate["criteria"].items():
        if "minimum" not in rule and "maximum" not in rule:
            raise ValueError(f"gate criterion {name} declares neither minimum nor maximum")
    return document


def _band_of(occlusion: float) -> str:
    for name, low, high in OCCLUSION_BANDS:
        if low <= occlusion < high:
            return name
    return OCCLUSION_BANDS[-1][0]


def audit_split_against_spec(coco_path: Path, spec: dict) -> dict:
    """Measure one generated split against the declared distribution."""
    document = json.loads(coco_path.read_text(encoding="utf-8"))
    images = document["images"]
    annotations = document["annotations"]
    if not images:
        raise ValueError(f"split contains no images: {coco_path}")

    primary_ids = {int(value) for value in spec["primary_class_ids"]}
    secondary_ids = {int(value) for value in spec["secondary_class_ids"]}
    total_per_image: Counter[int] = Counter()
    primary_per_image: Counter[int] = Counter()
    for annotation in annotations:
        image_id = int(annotation["image_id"])
        total_per_image[image_id] += 1
        if int(annotation["category_id"]) in primary_ids:
            primary_per_image[image_id] += 1

    observed_pairs: Counter[tuple[int, int]] = Counter()
    for image in images:
        image_id = int(image["id"])
        observed_pairs[
            (total_per_image.get(image_id, 0), primary_per_image.get(image_id, 0))
        ] += 1

    distribution = spec["scene_distribution"]
    period = int(distribution["pattern_period"])
    expected_pairs: Counter[tuple[int, int]] = Counter(
        (int(entry["total_objects"]), int(entry["primary_objects"]))
        for entry in distribution["pattern"]
    )
    expected_share = {pair: count / period for pair, count in expected_pairs.items()}
    observed_share = {
        pair: observed_pairs.get(pair, 0) / len(images) for pair in expected_share
    }
    unexpected = {
        pair: count for pair, count in observed_pairs.items() if pair not in expected_share
    }

    bands: Counter[str] = Counter()
    minimum_visible = None
    minimum_visible_fraction = None
    for annotation in annotations:
        if "occlusion_fraction" not in annotation:
            raise ValueError(
                f"annotation {annotation.get('id')} lacks occlusion_fraction; "
                "the split predates measured visibility and cannot be audited"
            )
        bands[_band_of(float(annotation["occlusion_fraction"]))] += 1
        area = int(annotation["area"])
        minimum_visible = area if minimum_visible is None else min(minimum_visible, area)
        amodal = int(annotation.get("amodal_area", 0))
        if amodal > 0:
            fraction = area / amodal
            minimum_visible_fraction = (
                fraction if minimum_visible_fraction is None
                else min(minimum_visible_fraction, fraction)
            )

    total_annotations = len(annotations)
    band_share = {
        name: bands.get(name, 0) / total_annotations if total_annotations else 0.0
        for name, _, _ in OCCLUSION_BANDS
    }

    class_counts: Counter[int] = Counter(int(a["category_id"]) for a in annotations)
    class_share = {
        str(class_id): count / total_annotations if total_annotations else 0.0
        for class_id, count in sorted(class_counts.items())
    }
    totals_seen_per_class: dict[str, set[int]] = {}
    for annotation in annotations:
        key = str(int(annotation["category_id"]))
        totals_seen_per_class.setdefault(key, set()).add(
            total_per_image[int(annotation["image_id"])]
        )

    failures: list[str] = []
    for pair, share in sorted(expected_share.items()):
        observed = observed_share[pair]
        if abs(observed - share) > 1e-6:
            failures.append(
                f"frames with {pair[0]} objects of which {pair[1]} primary have share "
                f"{observed:.6f}, declared {share:.6f}"
            )
    if unexpected:
        failures.append(
            "frames with undeclared (total, primary) composition: "
            f"{ {f'{t}/{p}': c for (t, p), c in sorted(unexpected.items())} }"
        )

    for name, rule in spec["occlusion_quotas"]["bands"].items():
        share = band_share.get(name, 0.0)
        if "minimum_share" in rule and share < float(rule["minimum_share"]) - 1e-9:
            failures.append(
                f"occlusion band {name} share {share:.6f} is below the required "
                f"{float(rule['minimum_share']):.6f}"
            )
        if "maximum_share" in rule and share > float(rule["maximum_share"]) + 1e-9:
            failures.append(
                f"occlusion band {name} share {share:.6f} exceeds the allowed "
                f"{float(rule['maximum_share']):.6f}"
            )
    # One floor, on visible support in pixels, because that is the quantity that decides
    # whether a label can be learned from. The fractional floor that sat beside it was a
    # restatement of the 70% occlusion ceiling, and D-060 replaced that ceiling with the
    # severe_70_plus share quota above - keeping the restatement would have reimposed by the
    # back door the rule the measurement removed.
    floor = spec["occlusion_quotas"]["visibility_floor"]
    absolute_floor = int(floor["absolute_minimum_visible_pixels"])
    if minimum_visible is not None and minimum_visible < absolute_floor:
        failures.append(
            f"minimum visible support {minimum_visible} is below the absolute floor "
            f"{absolute_floor}"
        )

    exposure = spec["class_exposure"]
    minimum_totals = int(exposure["minimum_distinct_total_counts_per_class"])
    declared_classes = primary_ids | secondary_ids
    for class_id in sorted(declared_classes):
        key = str(class_id)
        if key not in class_share:
            failures.append(f"class {class_id} is declared but never appears in the split")
            continue
        tier = "primary" if class_id in primary_ids else "secondary"
        bounds = exposure[f"{tier}_share_per_class"]
        share = class_share[key]
        if share < float(bounds["minimum"]) - 1e-9:
            failures.append(
                f"{tier} class {class_id} share {share:.6f} is below the declared minimum "
                f"{float(bounds['minimum']):.6f}"
            )
        if share > float(bounds["maximum"]) + 1e-9:
            failures.append(
                f"{tier} class {class_id} share {share:.6f} exceeds the declared maximum "
                f"{float(bounds['maximum']):.6f}"
            )
        distinct = len(totals_seen_per_class.get(key, set()))
        if distinct < minimum_totals:
            failures.append(
                f"class {class_id} appears in only {distinct} distinct scene sizes, "
                f"at least {minimum_totals} required"
            )
    undeclared = sorted(int(key) for key in class_share if int(key) not in declared_classes)
    if undeclared:
        failures.append(f"split contains undeclared class identifiers: {undeclared}")

    return {
        "split": str(coco_path.resolve()),
        "images": len(images),
        "annotations": total_annotations,
        "composition_share": {
            f"{total}/{primary}": round(observed_share[(total, primary)], 6)
            for total, primary in sorted(expected_share)
        },
        "composition_expected_share": {
            f"{total}/{primary}": round(share, 6)
            for (total, primary), share in sorted(expected_share.items())
        },
        "occlusion_band_share": {name: round(value, 6) for name, value in band_share.items()},
        "minimum_visible_pixels": minimum_visible,
        "minimum_visible_fraction": (
            round(minimum_visible_fraction, 6) if minimum_visible_fraction is not None else None
        ),
        "class_share": {key: round(value, 6) for key, value in class_share.items()},
        "valid": not failures,
        "failures": failures,
    }


def _criterion_value(diagnosis: dict, name: str) -> float:
    aggregate = diagnosis["aggregate"]
    slices = diagnosis["slices"]
    if name in ("map50", "precision", "recall"):
        return float(aggregate[name])
    if name == "minimum_per_class_ap50":
        values = [
            float(record["ap50"])
            for record in aggregate["per_class"].values()
            if record["ap50"] is not None
        ]
        if not values:
            raise ValueError("no per-class AP is available")
        return min(values)
    if name == "false_detections_per_target_empty_image":
        return float(slices["target_empty"]["false_detections_per_image"])
    if name == "clean_frame_rate":
        census = diagnosis["frame_quality_census"]
        with_targets = int(census["frames_with_targets"])
        if not with_targets:
            raise ValueError("no target-bearing frames in the diagnosis")
        return int(census["clean_success"]) / with_targets
    if name == "background_share_of_false_positives":
        return float(
            slices["false_positive_taxonomy"]["categories"]["background"][
                "share_of_false_positives"
            ]
        )
    raise ValueError(f"unknown gate criterion: {name}")


def evaluate_acceptance_gate(diagnosis: dict, spec: dict) -> dict:
    """Apply the pre-declared gate to a diagnosis; report every criterion."""
    gate = spec["acceptance_gate"]
    if abs(float(diagnosis["iou_threshold"]) - float(gate["iou_threshold"])) > 1e-9:
        raise ValueError("diagnosis IoU threshold differs from the gate")
    if abs(float(diagnosis["score_threshold"]) - float(gate["score_threshold"])) > 1e-9:
        raise ValueError("diagnosis score threshold differs from the gate")
    expected_manifest = gate.get("calibration_manifest_sha256")
    if expected_manifest and diagnosis["manifest_sha256"].upper() != str(expected_manifest).upper():
        raise ValueError(
            "the gate is declared against the calibration manifest; this diagnosis uses "
            f"{diagnosis['manifest_sha256']}"
        )

    results: dict[str, dict] = {}
    passed = True
    for name, rule in gate["criteria"].items():
        value = _criterion_value(diagnosis, name)
        record: dict = {"value": round(value, 6)}
        satisfied = True
        if "minimum" in rule:
            record["minimum"] = float(rule["minimum"])
            satisfied = satisfied and value >= float(rule["minimum"]) - 1e-9
        if "maximum" in rule:
            record["maximum"] = float(rule["maximum"])
            satisfied = satisfied and value <= float(rule["maximum"]) + 1e-9
        record["passed"] = satisfied
        passed = passed and satisfied
        results[name] = record

    return {
        "evaluated_on": gate["evaluated_on"],
        "policy": gate["policy"],
        "manifest_sha256": diagnosis["manifest_sha256"],
        "predictions_sha256": diagnosis["predictions_sha256"],
        "passed": passed,
        "criteria": results,
        "failed_criteria": [name for name, record in results.items() if not record["passed"]],
    }
