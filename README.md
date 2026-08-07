**English** · [Русский](README.ru.md)

# Synthetic Workbench

**A detector that has never seen a real photograph, evaluated on real photographs.**

Twenty-one YCB objects are rendered in Unreal Engine with exact instance masks and fully
automatic annotation. A Faster R-CNN is trained on those renders alone — no real image, no
hand-drawn box — and then measured against real BOP YCB-V camera frames.

![Predictions on real photographs](Docs/images/real_predictions_clean.png)

Green boxes are the detector's output on real images it was never trained on. Confidence is
printed on each. These three frames are the best case: 58 of 450 real frames come out with no
error at all. The honest spread is further down.

---

## Result

**mAP@0.5 = 0.804, precision 0.737, recall 0.814** over the sixteen classes measurable on the
real calibration split. Of 2,175 real object instances, 78.8% are found and named correctly,
13.4% are not detected, and 7.8% are found under the wrong label.

![Per-class average precision](Docs/images/per_class_ap.png)

Ten classes are at or above 0.87 and eleven above 0.84. The remaining deficit is concentrated: **scissors, the two
clamps and the drill account for 69% of it**, and they share a property — thin, sparse objects
whose YCB scans carry almost no interior texture. Measured, our renders reproduce about 0.51 of
the real interior detail and for the worst objects about 0.1, and that detail is not in the source
scans, so no amount of rendering work recovers it.

The two clamps also differ from each other almost only in size, which makes them the hardest
distinction in the set.

### Not only the good frames

![Best, typical and worst frames](Docs/images/real_predictions.png)

Green is correct, amber is a missed object, red is a wrong label. The right-hand panel is the
single worst frame of the 450. It is included because a showcase that only shows successes is
how this project previously misled itself — see `Docs/DECISIONS.md`, D-046.

---

## How it works

```
YCB source scans
  → Blender normalizer          metre/Z-up OBJ to centimetre-correct FBX, bottom-centre pivot
  → Unreal scene                21 registered objects, randomized surfaces, backdrops, clutter
  → C++ capture rig             RGB + exact instance mask + metadata, deterministic from a seed
  → COCO export                 boxes and areas from visible mask pixels, never from geometry
  → torchvision Faster R-CNN    COCO-initialised, fine-tuned on synthetic frames only
  → evaluation                  frozen real BOP YCB-V manifest, calibration/sealed split
```

![Synthetic frames and their instance masks](Docs/images/synthetic_samples.png)

Every annotation comes from the mask, so a box is only ever drawn around pixels the camera
actually sees. Occlusion, visibility fraction and amodal area are recorded per instance, and a
frame whose object falls below the visibility floor is rejected rather than labelled.

---

## What the numbers went through

![Progression across runs](Docs/images/progression.png)

Each step is one change that was **written down with its prediction and its falsification
condition before it was run**. Several of those predictions turned out to be wrong, and
`Docs/EXPERIMENTS.md` records which and why — that file is the honest part of this repository.

A few things that are unusual enough to point at:

- **The noise floor was measured.** Two trainings on byte-identical data with the same seed
  differ by 0.004 mAP and 0.025 per-class AP. Every comparison in this project is read against
  that, and several earlier conclusions did not survive it (E-020).
- **A change that improved the score was rejected.** Merging the two clamps into one class buys
  0.033 mAP; the merged class still scores 0.670 at recall 0.433, so the gain came from averaging
  over one bad class instead of two rather than from anything working better (D-071).
- **The sealed real population has never been read.** The 900-frame real benchmark was split once
  into a calibration half, which diagnosis and tuning may use, and a sealed half, which has not
  been opened at any point.
- **Bugs were found by disbelieving results, not by tests passing.** A material override rendered
  one object neutral grey and cost it its entire accuracy; a centroid computed from a convex hull
  put a can's centre of mass outside the can. Both are written up in `Docs/DECISIONS.md`.

---

## Reproducing

Requires Unreal Engine 5.8, Python 3.14 and a CUDA GPU. The real evaluation set is the public
BOP YCB-V test split.

```powershell
$env:PYTHONPATH = (Resolve-Path Tools\Python).Path

# generate the synthetic dataset (drives the Editor in Editor-sized chunks)
py -3 Tools\Python\generate_m7_dataset.py --config Config\SyntheticWorkbench\dataset_splits_m7.json --project-root .

# validate every frame and export COCO
py -3 Tools\Python\prepare_synthetic_dataset.py --config Config\SyntheticWorkbench\dataset_splits_m7.json --project-root . --report Saved\SyntheticWorkbench\M7\dataset_report.json

# train
py -3 Tools\Python\train_detector.py --train ...\train --validation ...\validation --test ...\test --output ...\detector --augment --sensor-noise Config\SyntheticWorkbench\sensor_noise_m7.json

# evaluate on real photographs
py -3 Tools\Python\evaluate_real_detector.py --project-root . --manifest ...\calibration_manifest_21class.json --output ...\on_real --checkpoint ...\best_detector.pt --checkpoint-sha256 <sha>
```

Tests: `cd Tools\Python; py -3 -m unittest discover -s tests` — 184 of them.

---

## Limitations

Stated here rather than left to be discovered:

- **One architecture.** Faster R-CNN MobileNetV3-320-FPN throughout, never varied. On held-out
  synthetic frames every class scores above 0.96, so the architecture is not what limits the real
  result — but nothing here shows what a different one would do.
- **The evaluation protocol is self-defined.** The class set, the split and mAP@0.5 are this
  project's choices, justified in `Docs/DECISIONS.md` D-066, and are not the BOP challenge metric.
  Numbers here are not directly comparable to published BOP results.
- **One scene.** A single table and one camera regime against varied backdrops, where the real
  data spans twelve rooms.
- **Objects are placed geometrically, not dropped with physics.** Real scenes stack: 16.6% of real
  objects have their box more than half covered by another's, against 8.9% of ours after the work
  described in D-073. Physics is the right answer and is deferred, with reasons.
- **Training is not bitwise reproducible.** The installed CUDA ROI Align backward kernel is not
  deterministic; datasets are byte-reproducible, checkpoints are not.

---

## Repository map

| path | what is in it |
|---|---|
| `Source/Synthetic_workbench/` | the C++ capture rig: sampling, placement, masks, metadata |
| `Tools/Python/synthetic_workbench/` | dataset preparation, metrics, evaluation, augmentation |
| `Tools/Blender/normalize_ycb.py` | the versioned scan normalizer |
| `Tools/Unreal/` | Editor lifecycle, the C++-only build path, chunked generation |
| `Config/SyntheticWorkbench/` | every declared distribution: composition, poses, lighting, surfaces |
| `Docs/EXPERIMENTS.md` | every experiment, declared before it ran and reported after |
| `Docs/DECISIONS.md` | every decision and the measurement behind it, including the rejected ones |
| `Docs/LEARNING_LOG.md` | what went wrong and what it taught |

Generated products live under `Saved/SyntheticWorkbench/` and are not tracked.

The figures above are built by `Tools/Python/make_showcase_figures.py` from the frozen evaluation
artefacts, so every frame identifier in a caption can be opened and checked.

---

## Licence

Code, tooling and documentation: MIT, see `LICENSE`.

The YCB object models and textures in `Data/` and `Content/SyntheticWorkbench/YCB/` are not
mine. They are the Yale-CMU-Berkeley Object and Model Set under CC BY 4.0, and `NOTICE`
carries the attribution they require. The real evaluation photographs are from the BOP
YCB-V test split and are not redistributed here at all.
