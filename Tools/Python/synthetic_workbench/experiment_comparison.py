from __future__ import annotations

import json
from pathlib import Path

import matplotlib


matplotlib.use("Agg")
from matplotlib import pyplot as plt


def build_real_comparison(narrow: dict, randomized: dict) -> dict:
    for field in ("manifest_sha256", "image_count", "model_name"):
        if narrow.get(field) != randomized.get(field):
            raise ValueError(f"comparison requires identical {field}")
    narrow_metrics = narrow["metrics"]
    randomized_metrics = randomized["metrics"]
    for field in ("iou_threshold", "score_threshold"):
        if narrow_metrics.get(field) != randomized_metrics.get(field):
            raise ValueError(f"comparison requires identical {field}")

    scalar_fields = ("map50", "precision", "recall")
    metrics = {
        field: {
            "narrow": float(narrow_metrics[field]),
            "domain_randomized": float(randomized_metrics[field]),
            "delta": round(
                float(randomized_metrics[field]) - float(narrow_metrics[field]), 6
            ),
        }
        for field in scalar_fields
    }
    per_class: dict[str, dict] = {}
    if set(narrow_metrics["per_class"]) != set(randomized_metrics["per_class"]):
        raise ValueError("comparison requires identical class IDs")
    for class_id, narrow_class in narrow_metrics["per_class"].items():
        randomized_class = randomized_metrics["per_class"][class_id]
        if narrow_class["class_name"] != randomized_class["class_name"]:
            raise ValueError(f"class {class_id} names disagree")
        if int(narrow_class["support"]) != int(randomized_class["support"]):
            raise ValueError(f"class {class_id} support disagrees")
        narrow_ap = float(narrow_class["ap50"] or 0.0)
        randomized_ap = float(randomized_class["ap50"] or 0.0)
        per_class[class_id] = {
            "class_name": narrow_class["class_name"],
            "support": int(narrow_class["support"]),
            "narrow_ap50": narrow_ap,
            "domain_randomized_ap50": randomized_ap,
            "delta_ap50": round(randomized_ap - narrow_ap, 6),
        }

    return {
        "valid": True,
        "manifest_sha256": narrow["manifest_sha256"],
        "image_count": int(narrow["image_count"]),
        "model_name": narrow["model_name"],
        "iou_threshold": float(narrow_metrics["iou_threshold"]),
        "score_threshold": float(narrow_metrics["score_threshold"]),
        "checkpoints": {
            "narrow": narrow["checkpoint_sha256"],
            "domain_randomized": randomized["checkpoint_sha256"],
        },
        "metrics": metrics,
        "per_class": per_class,
    }


def _write_markdown(comparison: dict, path: Path) -> None:
    lines = [
        "# M6 real YCB-V comparison",
        "",
        f"Frozen manifest: `{comparison['manifest_sha256']}` "
        f"({comparison['image_count']} images)",
        "",
        "| Metric | Narrow | Domain randomized | Delta |",
        "|---|---:|---:|---:|",
    ]
    for field, label in (("map50", "mAP@0.5"), ("precision", "Precision"), ("recall", "Recall")):
        record = comparison["metrics"][field]
        lines.append(
            f"| {label} | {record['narrow']:.6f} | "
            f"{record['domain_randomized']:.6f} | {record['delta']:+.6f} |"
        )
    lines.extend(
        [
            "",
            "| Class | Support | Narrow AP@0.5 | Domain AP@0.5 | Delta |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for record in comparison["per_class"].values():
        lines.append(
            f"| {record['class_name']} | {record['support']} | "
            f"{record['narrow_ap50']:.6f} | "
            f"{record['domain_randomized_ap50']:.6f} | "
            f"{record['delta_ap50']:+.6f} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_plot(comparison: dict, path: Path) -> None:
    records = list(comparison["per_class"].values())
    names = [record["class_name"].replace("_", " ") for record in records]
    narrow_values = [record["narrow_ap50"] for record in records]
    domain_values = [record["domain_randomized_ap50"] for record in records]
    y_positions = list(range(len(records)))
    figure, axis = plt.subplots(figsize=(10, 5.5))
    axis.barh([value + 0.18 for value in y_positions], narrow_values, height=0.34, label="narrow")
    axis.barh([value - 0.18 for value in y_positions], domain_values, height=0.34, label="domain randomized")
    axis.set_yticks(y_positions, labels=names)
    axis.set_xlim(0.0, 1.0)
    axis.set_xlabel("AP@0.5 on frozen real YCB-V")
    axis.grid(axis="x", alpha=0.25)
    axis.legend()
    figure.tight_layout()
    figure.savefig(path, dpi=180)
    plt.close(figure)


def compare_real_result_files(
    narrow_path: Path,
    randomized_path: Path,
    output_directory: Path,
) -> dict:
    narrow = json.loads(narrow_path.read_text(encoding="utf-8"))
    randomized = json.loads(randomized_path.read_text(encoding="utf-8"))
    comparison = build_real_comparison(narrow, randomized)
    output_directory.mkdir(parents=True, exist_ok=False)
    (output_directory / "comparison.json").write_text(
        json.dumps(comparison, indent=2), encoding="utf-8"
    )
    _write_markdown(comparison, output_directory / "comparison.md")
    _write_plot(comparison, output_directory / "real_per_class_comparison.png")
    return comparison
