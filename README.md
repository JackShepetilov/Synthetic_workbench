**English** · [Русский](README.ru.md)

# Synthetic Workbench

**A detector that has never seen a real photograph, evaluated on real photographs.**

Twenty-one YCB objects are rendered in Unreal Engine with exact instance masks and fully
automatic annotation. A Faster R-CNN is trained on those renders alone — no real image, no
hand-drawn box — and then measured against real BOP YCB-V camera frames.

![Predictions on real photographs](Docs/images/real_predictions_clean.png)

Green boxes are the detector's output on real images it was never trained on, with the
confidence printed on each. These are the best case; the honest spread is further down.

---

## Result

**mAP@0.5 = 0.804, precision 0.737, recall 0.814** over the sixteen classes measurable on the
real calibration split. Of 2,175 real object instances, 78.8% are found and named correctly,
13.4% are not detected, and 7.8% are found under the wrong label.

![Per-class average precision](Docs/images/per_class_ap.png)

Ten classes are at or above 0.87. **Scissors, both clamps and the drill account for 69% of the
remaining deficit**, and the reason is different for each — it is written beside its bar. The extra
large clamp is found almost every time and then called "large clamp"; the other three are mostly
not detected at all.

Two causes sit behind that. The first is pose, and it is fixable. The meshes are the right size —
they match their published dimensions to six decimal places — but we lay the drill and the large
clamp flat, because lying flat is the most stable pose and that is how the placement chooses. The
real photographs show them standing and propped against other things, so the same object covers a
different part of the frame. Dropping objects with physics instead of placing them is what would
close this.

The second is not fixable here. These objects are thin, and their YCB scans carry little interior
texture — about half the real amount, and a tenth for the worst of them. That detail is absent from
the source data, so no rendering work recovers it.

### Not only the good frames

![Best, typical and worst frames](Docs/images/real_predictions.png)

Green is correct, amber is a missed object, red is a wrong label.

The right-hand panel is the worst frame in the set, and it fails in three distinct ways rather
than one. The tuna can and the master chef can are found at 1.00 and 0.93. The mug is detected but
called a foam brick — two small red-brown objects that look alike at this scale. Two sugar boxes are
reported on the left edge, where there is no sugar box: they sit on the whiteboard covered in
coloured marker and on the edge of a red folder below it. A flat pale surface with coloured print
on it is what a labelled box looks like, and this detector was never shown a wall it should refuse. Both
clamps are missed, the failure the chart above already names.

Nothing in that frame is unusual for the failure modes listed here; it is the frame where all of
them happen at once.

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

- **One scene.** A single table and one camera regime against varied backdrops, where the real
  data spans twelve rooms.
- **Objects are placed geometrically, not dropped with physics.** Real scenes stack: 16.6% of real
  objects have their box more than half covered by another's, against 8.9% of ours after the work
 . Physics would be the better answer and is not done here.
- **Training is not bitwise reproducible.** The installed CUDA ROI Align backward kernel is not
  deterministic; datasets are byte-reproducible, checkpoints are not.

---

## What I would do next

If this were commissioned work and the client wanted the number higher, this is the order I would
work in. It is ordered by what the measurements say would pay off, not by what is interesting.

**1. Drop the objects with physics instead of placing them.** Real scenes stack: 16.6% of real
objects have their box more than half covered by another object, against 8.9% here. The same
decision explains two of the four weak classes. Poses are currently chosen by stability, so flat
objects end up lying flat, while the real drill and large clamp stand propped against other things.
Physics closes both gaps at once. Cost: engine work, and the dataset stops being reproducible byte
for byte.

**2. Turn reflections on for the metal objects.** Our scissors measure 85 in luminance against 152
for the real ones. Steel reflects the room, and reflections are currently disabled to keep capture
deterministic. Enabling them for a few materials is a smaller change than it sounds.

**3. Re-weight poses per class from the calibration data.** Median width over height is 2.0 for our
large clamp against 0.8 for real ones, and 1.8 against 1.0 for the drill. One training run, no
engine work. This is what the calibration half of the benchmark exists for.

**4. Model the sensor noise as correlated rather than white.** The real photographs carry 15 to 26
times our chroma noise. Added as white noise it cost accuracy overall but gained the power drill
0.168, the largest single-class move measured here. Correlated noise at the same amplitude takes
less fine texture with it. One training run.

**5. More scenes.** One table and one camera regime here, twelve different rooms in the real data.

**6. Add real labelled images.** If the goal is accuracy rather than a demonstration that synthetic
data alone can do it, a few hundred labelled real frames would beat everything above. The point of
a synthetic pipeline is to need less real data, not none.

---

## Repository map

| path | what is in it |
|---|---|
| `Source/Synthetic_workbench/` | the C++ capture rig: sampling, placement, masks, metadata |
| `Tools/Python/synthetic_workbench/` | dataset preparation, metrics, evaluation, augmentation |
| `Tools/Blender/normalize_ycb.py` | the versioned scan normalizer |
| `Tools/Unreal/` | Editor lifecycle, the C++-only build path, chunked generation |
| `Config/SyntheticWorkbench/` | every declared distribution: composition, poses, lighting, surfaces |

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
