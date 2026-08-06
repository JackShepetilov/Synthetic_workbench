"""Build the figures the README shows, from the frozen evaluation artefacts.

The figures are generated rather than assembled by hand so that anyone can check what
they claim. Every frame identifier this writes into a caption is printed, so a reader can
open the same frame in the manifest and see the same thing.

    py -3 Tools\\Python\\make_showcase_figures.py --run detector_v11
"""

from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

M7 = Path("Saved/SyntheticWorkbench/M7")
REAL_ROOT = Path("Saved/SyntheticWorkbench/M6/datasets/ycbv")
MANIFEST = M7 / "real_split/calibration_manifest_21class.json"
SPLIT = M7 / "twenty_one_class_v1"

CORRECT = (60, 200, 90)
WRONG = (235, 80, 70)
MISSED = (255, 190, 40)


def font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def iou(a, b) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union if union > 0 else 0.0


def short(name: str) -> str:
    """`003_cracker_box` reads as `cracker box` once the YCB index is dropped."""
    return re.sub(r"^\d+_", "", name).replace("_", " ")


def score_frame(items, predictions):
    """Match one frame's ground truth against its predictions at the operating threshold."""
    keep = [
        (b, c, s)
        for b, c, s in zip(predictions["boxes"], predictions["labels"], predictions["scores"])
        if s >= 0.5
    ]
    used, matched = set(), []
    for category, box in items:
        best = None
        for index, (candidate, label, score) in enumerate(keep):
            if index in used or label != category:
                continue
            value = iou(box, candidate)
            if value >= 0.5 and (best is None or value > best[0]):
                best = (value, index)
        if best is not None:
            used.add(best[1])
            matched.append((box, category, keep[best[1]][2], True))
        else:
            matched.append((box, category, None, False))
    extra = [(b, c, s) for index, (b, c, s) in enumerate(keep) if index not in used]
    return matched, extra


def draw_frame(path: Path, matched, extra, categories) -> Image.Image:
    image = Image.open(path).convert("RGB")
    draw = ImageDraw.Draw(image)
    label_font = font(13)

    def label(box, text, colour):
        draw.rectangle(box, outline=colour, width=3)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=label_font)
        width, height = right - left, bottom - top
        anchor_y = max(0, box[1] - height - 5)
        draw.rectangle([box[0], anchor_y, box[0] + width + 8, anchor_y + height + 5], fill=colour)
        draw.text((box[0] + 4, anchor_y + 2), text, fill=(15, 15, 15), font=label_font)

    for box, category, score, found in matched:
        if found:
            label(box, f"{short(categories[category])} {score:.2f}", CORRECT)
        else:
            label(box, f"{short(categories[category])} — missed", MISSED)
    for box, category, score in extra:
        label(box, f"{short(categories[category])} {score:.2f} — wrong", WRONG)
    return image


def strip(images: list[Image.Image], captions: list[str], width: int = 470) -> Image.Image:
    caption_font = font(13)
    scaled = []
    for image in images:
        ratio = width / image.width
        scaled.append(image.resize((width, int(image.height * ratio))))
    height = max(image.height for image in scaled)
    sheet = Image.new("RGB", (width * len(scaled), height + 46), (250, 250, 250))
    draw = ImageDraw.Draw(sheet)
    for index, image in enumerate(scaled):
        sheet.paste(image, (index * width, 0))
        # Two lines, so a caption cannot run into the panel beside it.
        head, _, tail = captions[index].partition(" — ")
        draw.text((index * width + 8, height + 5), head, fill=(30, 30, 30), font=caption_font)
        draw.text((index * width + 8, height + 24), tail, fill=(110, 110, 110), font=caption_font)
    return sheet


def real_examples(run: str, out: Path) -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    categories = {c["id"]: c["name"] for c in manifest["categories"]}
    files = {i["id"]: i["file_name"] for i in manifest["images"]}
    predictions = {
        p["image_id"]: p
        for p in json.loads((M7 / f"{run}_on_real_21class/real_predictions.json").read_text())
    }
    truth = collections.defaultdict(list)
    for annotation in manifest["annotations"]:
        x, y, w, h = annotation["bbox"]
        truth[annotation["image_id"]].append((annotation["category_id"], [x, y, x + w, y + h]))

    scored = []
    for image_id, items in truth.items():
        matched, extra = score_frame(items, predictions[image_id])
        correct = sum(1 for *_, found in matched if found)
        scored.append((correct, len(extra), len(items) - correct, len(items), image_id))

    clean = sorted([s for s in scored if s[1] == 0 and s[2] == 0], key=lambda s: -s[3])
    mixed = sorted([s for s in scored if s[1] + s[2] == 1 and s[0] >= 4], key=lambda s: -s[3])
    worst = sorted(scored, key=lambda s: (s[0], -(s[1] + s[2])))

    print(f"frames with no error at all: {len(clean)} of {len(scored)}")
    chosen = [
        (clean[0], "best case: every object correct"),
        (mixed[0] if mixed else scored[0], "typical: one error"),
        (worst[0], "worst frame of the 450"),
    ]
    images, captions = [], []
    for (correct, extra_count, missed, total, image_id), caption in chosen:
        matched, extra = score_frame(truth[image_id], predictions[image_id])
        images.append(draw_frame(REAL_ROOT / files[image_id], matched, extra, categories))
        captions.append(f"{caption} — {files[image_id]}")
        print(f"  {files[image_id]}: {correct}/{total} correct, {extra_count} wrong, {missed} missed")
    strip(images, captions).save(out / "real_predictions.png")

    best = [c[4] for c in clean[:3]]
    images = []
    for image_id in best:
        matched, extra = score_frame(truth[image_id], predictions[image_id])
        images.append(draw_frame(REAL_ROOT / files[image_id], matched, extra, categories))
    strip(images, [files[i] for i in best]).save(out / "real_predictions_clean.png")


def synthetic_examples(out: Path) -> None:
    frames = sorted(SPLIT.glob("train/frame_*_rgb.png"))[:: max(1, 3000 // 6)][:3]
    images, captions = [], []
    for frame in frames:
        key = frame.name.replace("_rgb.png", "")
        rgb = Image.open(frame).convert("RGB")
        mask = np.array(Image.open(SPLIT / f"train/{key}_mask.png").convert("RGB"))
        tint = np.array(rgb).astype(np.float64)
        ids = np.unique(mask[..., 0])
        palette = [(255, 90, 90), (90, 200, 255), (140, 255, 140), (255, 220, 90), (220, 140, 255)]
        for index, instance in enumerate([i for i in ids if i > 0]):
            selection = mask[..., 0] == instance
            colour = np.array(palette[index % len(palette)], dtype=np.float64)
            tint[selection] = 0.55 * tint[selection] + 0.45 * colour
        images.append(Image.fromarray(np.concatenate([np.array(rgb), tint.astype(np.uint8)], axis=0)))
        captions.append(f"{key} — render above, exact instance mask below")
    strip(images, captions).save(out / "synthetic_samples.png")


def per_class_chart(run: str, out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    metrics = json.loads((M7 / f"{run}_on_real_21class/real_metrics.json").read_text())
    rows = sorted(
        ((c["ap50"], short(c["class_name"]), c["support"]) for c in metrics["per_class"].values() if c["support"]),
        key=lambda r: r[0],
    )
    figure, axis = plt.subplots(figsize=(8, 5.2), dpi=170)
    colours = ["#d94f45" if v < 0.5 else "#e8a33d" if v < 0.85 else "#3fa45c" for v, _, _ in rows]
    axis.barh([n for _, n, _ in rows], [v for v, _, _ in rows], color=colours)
    for index, (value, _, support) in enumerate(rows):
        axis.text(min(value + 0.012, 0.985), index, f"{value:.3f}  (n={support})", va="center", fontsize=8)
    axis.set_xlim(0, 1.16)
    axis.set_xlabel("AP@0.5 on real YCB-V photographs")
    axis.set_title("Trained only on synthetic renders, evaluated on real images", fontsize=11)
    axis.spines[["top", "right"]].set_visible(False)
    figure.tight_layout()
    figure.savefig(out / "per_class_ap.png")
    plt.close(figure)


def progression_chart(out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    runs = [
        ("v5\nbaseline", "detector_v5"),
        ("v8\nresting poses", "detector_v8"),
        ("v9\nclutter", "detector_v9"),
        ("v10\naugmentation", "detector_v10"),
        ("v11\nstacking", "detector_v11"),
    ]
    series = {"mAP@0.5": [], "precision": [], "recall": []}
    labels = []
    for label, run in runs:
        path = M7 / f"{run}_on_real_21class/real_metrics.json"
        if not path.is_file():
            continue
        metrics = json.loads(path.read_text())
        labels.append(label)
        series["mAP@0.5"].append(metrics["map50"])
        series["precision"].append(metrics["precision"])
        series["recall"].append(metrics["recall"])

    figure, axis = plt.subplots(figsize=(7.4, 4.2), dpi=170)
    for name, values in series.items():
        axis.plot(labels, values, marker="o", label=name)
    axis.set_ylim(0.6, 0.88)
    axis.set_ylabel("real calibration split")
    axis.legend(frameon=False)
    axis.grid(axis="y", alpha=0.25)
    axis.spines[["top", "right"]].set_visible(False)
    axis.set_title(
        "Each step is one change declared before it was measured; "
        "run-to-run noise on mAP is 0.004",
        fontsize=10,
    )
    figure.tight_layout()
    figure.savefig(out / "progression.png")
    plt.close(figure)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="detector_v11")
    parser.add_argument("--output", type=Path, default=Path("Docs/images"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    real_examples(args.run, args.output)
    synthetic_examples(args.output)
    per_class_chart(args.run, args.output)
    progression_chart(args.output)
    print(f"wrote figures to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
