# Milestone 7 — dataset and evaluation specification

**Status:** written before any M7 generation or training, as required by the M6 rejection.
**Decision:** all twenty-one YCB-V objects become annotated classes (D-049).
**Machine-readable form:** `Config/SyntheticWorkbench/dataset_spec_m7.json` (schema 2) and
`Config/SyntheticWorkbench/ycbv_object_catalog.json`, enforced by
`synthetic_workbench/dataset_spec.py`.

This document exists because M6 failed for a reason no metric could catch: the training
distribution was never declared in advance, so nothing could detect that it was
inadequate until a detector had already been trained on it and evaluated against real
data.

## 1. What M6 actually proved

The engineering pipeline is sound and the failure is real and attributed. All numbers
below were reproduced independently from the frozen artefacts before this specification
was written; see `EXPERIMENTS.md` E-013 and E-014.

| Measurement | Narrow control v4 | Domain randomized v4 |
|---|---:|---:|
| Real mAP@0.5 (900 images) | 0.528276 | 0.523298 |
| Precision @ score 0.5 | 0.279233 | 0.265620 |
| Recall @ score 0.5 | 0.583445 | 0.587450 |
| Frames with targets that are fully clean | 18 / 825 | 1 / 825 |
| Target-empty frames emitting a detection | 75 / 75 | 75 / 75 |
| False positives landing on a real but **unlabelled** YCB object | **59.3%** | 58.2% |
| False positives landing on nothing annotated | 28.3% | 30.7% |

Three diagnoses follow, and all three are properties of the *data*, not the model:

1. **No name for two-thirds of the scene.** Only five of the twenty-one YCB-V objects
   were classes. The detector fires on the other sixteen and, having no other option,
   labels them with the closest thing it knows. The confusions are shape-plausible:
   pitcher → cracker box (223), tuna can → soup can (221), bleach bottle → mustard
   bottle (182), extra-large clamp → power drill (75).
2. **A cardinality prior.** Precision rises monotonically with the number of true targets
   in the image — 0.182 at one target, 0.227 at two, 0.504 at three, 0.567 at four or
   more — because every training frame contained exactly three targets. The detector
   emits roughly three detections regardless of content, including 3.36 on frames
   containing none of its classes.
3. **One orientation per object.** The M6 sampler wrote
   `FRotator(BaseRotation.Pitch, random yaw, BaseRotation.Roll)`: pitch and roll were
   frozen at the level value for all 1,000 training frames. Every power drill was
   rendered lying the same way and merely spun about the vertical axis. Real drill AP is
   0.131918 and recall 0.2215.

A fourth, quieter finding shaped the evaluation half of this specification: the M6
recall-by-visibility table was confounded by class. Its 25–50% visibility band is 38 of
39 cracker box, the strongest class, which made occluded recall read *higher* than
unoccluded recall. Band metrics are now always reported within class.

## 2. The 21-class decision

All twenty-one YCB-V objects become annotated classes. Identifiers 1–5 keep their
M1–M6 meaning so every frozen dataset, manifest and checkpoint stays interpretable;
6–21 are new. Nothing in a scene is left unannotated.

This attacks diagnosis 1 at its root: the detector can name a pitcher instead of calling
it a cracker box.

### 2.1 The five-class protocol remains the primary metric

This is the part that keeps the experiment honest, and it is not optional.

Predictions carrying one of the sixteen secondary class identifiers are **discarded
before scoring**, and the remaining five-class predictions are evaluated against the
unchanged frozen manifest. Images, ground truth, IoU threshold, score threshold and
metric implementation are all identical to M6, so the delta is attributable to the
training distribution alone.

The hypothesis is therefore sharp and testable:

> Giving the detector names for the other sixteen objects should remove the 1,337 false
> positives that currently land on them, measured on the unchanged five-class protocol.

### 2.2 Why a 21-class metric cannot be the headline

Five YCB-V objects appear in exactly one scene of the twelve, so a scene-disjoint split
can never place them in both populations. Measured coverage:

| Absent from calibration | Absent from sealed test |
|---|---|
| pudding box, gelatin box, potted meat can, bowl, wood block | banana, scissors, foam brick |

Eight of twenty-one objects are missing from one population. A 21-class mAP would
therefore average over a different class subset in each population and be comparable to
nothing — including itself.

There is a second reason. Under a 21-class protocol the real benchmark contains **no
target-empty frame at all**: scene 48 holds five objects in every frame, none of them
registered. The gate criterion "false detections per target-empty image", which measures
the single worst M6 behaviour, only exists under the five-class protocol.

21-class AP is therefore reported per population, only over the classes that population
supports, always beside the support count and contributing scene count, and never
averaged across populations.

## 3. Replacement scene distribution

### 3.1 Scene composition

Measured from the real benchmark: frames hold 3 to 6 objects (mean 4.58) and 0 to 4
registered-class objects (mean 1.66).

The declared pattern spans a deliberate **superset** — 2 to 7 total, 0 to 5 primary — so
training covers the deployment distribution rather than fitting it. It is a fixed
20-entry `(total_objects, primary_objects)` pattern assigned by `frame_index % 20`, not
sampled, so the realized distribution equals the declared one exactly and any drift is a
hard failure rather than a plausible fluctuation. Mean total 4.65, mean primary 1.65.

**Ten percent of frames contain zero registered-class objects while still holding two to
seven other YCB objects.** This is the negative that matters. A full table carrying no
target is exactly what real scene 48 is; an empty table corresponds to nothing in the
benchmark.

Non-YCB procedural distractors are now optional rather than required: with all
twenty-one objects annotated, the sixteen secondary classes already supply the hard
negatives M6 lacked.

### 3.2 Object pose

Every class must appear in at least **three declared stable resting orientations**, not
yaw alone. Orientations must be physically plausible and recorded in frame metadata —
this is not a licence for arbitrary three-degree-of-freedom rotation.

### 3.3 Occlusion quotas

| Band | M6 actual | M7 requirement |
|---|---:|---|
| 0–10% | 95.4% | at most 60% |
| 10–35% | 3.8% | at least 20% |
| 35–70% | 0.8% | at least 8% |
| above 70% | 0% | must remain 0% |

Minimum visible support stays at 1000 pixels. M6 satisfied the *gates* while failing to
produce the *distribution*: nothing had ever required crowding to actually occur.

### 3.4 Class exposure and dataset size

Each primary class holds 6.0–8.2% of instances; each secondary class 3.3–4.8%. Every
class must appear in at least four distinct scene sizes.

Primary density is deliberately held near the M6 level of 600 instances per class, so
the five-class comparison is not confounded by having less data per class. At the
declared 3,000 / 600 / 600 split that yields roughly 990 primary and 562 secondary
instances per class. Generation cost is about 4,200 frames at the measured 164 ms per
frame, roughly twelve minutes.

## 4. Evaluation protocol

### 4.1 The real benchmark is split

The 900-image frozen manifest informed M6 diagnosis and can no longer be presented as
untouched. It is split once, by scene, into two populations
(`Config/SyntheticWorkbench/real_split_m7.json`,
`Saved/SyntheticWorkbench/M7/real_split`):

| Population | Scenes | Images | Annotations | Target-empty | Purpose |
|---|---|---:|---:|---:|---|
| calibration | 48*, 50, 51, 54, 56, 57 | 413 | 823 | 38 | diagnosis, threshold selection, slice development |
| sealed test | 48*, 49, 52, 53, 55, 58, 59 | 487 | 675 | 37 | read once, after every choice is frozen |

`*` Scene 48 is the single declared exception to scene-level grouping. It is the only
scene with no annotation of any registered class and therefore holds all 75 target-empty
frames; since false positives on empty frames are the headline failure, both populations
must be able to measure it. It is divided into contiguous halves by frame id —
contiguous rather than interleaved, because interleaved frames of one scene are visually
near-identical.

Both populations cover all five primary classes and contain target-empty frames; the
union reproduces the source manifest exactly. All of this is asserted in code.

**Known limitation.** Cracker box, mustard bottle and power drill each occur in only one
sealed-test scene, so their sealed per-class AP rests on a single scene. Mustard bottle
appears in only two scenes across the entire benchmark. Sealed per-class results must be
reported with the contributing scene count beside them.

### 4.2 Why the split matters more than it looks

The same rejected checkpoint scores mAP@0.5 `0.528` on the full 900 images and `0.657`
on the calibration population. Population composition moves the headline metric by 0.13
without any change to the model. A single aggregate number on a self-selected population
is not evidence.

## 5. Acceptance gate

Declared before training. Evaluated on the **calibration** population under the
**five-class protocol** at IoU 0.5 and score 0.5. Every criterion must hold.

| Criterion | Bar | Rejected M6 baseline |
|---|---|---:|
| mAP@0.5 | ≥ 0.60 | 0.657 — passes |
| Precision | ≥ 0.60 | 0.333 — fails |
| Recall | ≥ 0.55 | 0.599 — passes |
| Worst per-class AP@0.5 | ≥ 0.30 | 0.209 — fails |
| False detections per target-empty frame | ≤ 0.50 | 3.447 — fails |
| Clean-frame rate among target-bearing frames | ≥ 0.35 | 0.008 — fails |
| Background share of false positives | ≤ 0.50 | 0.698 — fails |

Reported alongside but not gating: 21-class metrics per population with their supported
class list, false-positive provenance, expected calibration error per class, duplicate
and fragment share, recall by visibility within class, and precision and recall grouped
by target count.

**Policy.** Failing the gate means the milestone is reported as failed. The thresholds
are not renegotiated after seeing results. The sealed population is read once afterwards
and its numbers are reported whatever they are — the gate is not re-applied to justify
suppressing an unflattering sealed result.

The gate was validated by pointing it at the known-bad M6 checkpoint: it fails five of
seven criteria and exits non-zero. A gate that has never rejected anything is not a gate.

Note the shape of that result. The single metric a portfolio would normally quote — mAP —
*passes*. Four of the five failures are visible only through the diagnostic slices. This
is the entire argument for building them before retraining.

The dataset audit was validated the same way against the M6 training split, which fails
on composition (all 1,000 frames are 3 objects / 3 primary), three occlusion bands, all
five primary class shares, scene-size diversity, and the sixteen declared classes that
never appear.

## 6. Overlay group naming

The superseded `representative` folder was selected by uniform manifest index with no
quality criterion, and contained one clean frame out of 24. Groups are now named after
the rule that selected them, each frame carries its TP/FP/FN, and each group records the
size of the population it was drawn from:

`uniform_sample`, `clean_success`, `mixed`, `target_empty_false_positive`,
`worst_failure`.

A frame-quality census over the whole benchmark is emitted beside the groups, so no
folder can imply a success rate the data does not support.

## 7. Order of work

1. ~~Reproduce the M6 rejection evidence independently.~~ Done, E-013.
2. ~~Build the diagnostic slices and honest overlay groups.~~ Done.
3. ~~Split the real benchmark and freeze both populations.~~ Done.
4. ~~Measure where false positives actually land and how poses were sampled.~~ Done, E-014.
5. ~~Write this specification and validate the gate and dataset audit against known-bad inputs.~~ Done.
6. Import the sixteen additional YCB meshes through the versioned Blender normalizer and extend the object registry to twenty-one entries — **requires the Unreal Editor**.
7. Generalize the five hard-coded `[1,2,3,4,5]` class checks in `coco_detection_dataset.py`, `real_evaluation.py`, `dataset_splits.py` and the training head width.
8. Implement the M7 scene sampler in C++ behind the declared composition, pose and occlusion quotas.
9. Generate, promote through the dataset audit, and train.
10. Evaluate on calibration under the five-class protocol, apply the gate, and only then read the sealed population once.

Steps 1–5 are complete and are all external Python. Step 6 is the first step that needs
the engine; step 7 can be done without it.
