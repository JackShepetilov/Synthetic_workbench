# Learning Log

## 2026-07-21 — Milestone 1 kickoff

### What we are building

A single-frame vertical slice that proves capture synchronization and annotation correctness before adding randomization or scale.

### Data flow to be defended in an interview

The seed creates scene parameters. Unreal freezes one scene state and emits RGB, an exact integer-ID mask, and metadata for the same frame key. External Python treats the mask as measured visibility, derives the box, renders an overlay, and validates the whole frame bundle.

### Why this architecture

- Synchronization is easier to test when capture is coordinated at one boundary.
- Exact ID masks are machine-readable facts; overlays and boxes are disposable derived views.
- Keeping conversion/validation outside Unreal makes failures reproducible without reopening the editor.

### New concept: visible support versus geometric projection

A projected mesh bounding box describes where the full 3D object could appear. A mask-derived box describes the support of the actually visible pixels after occlusion and clipping. Object detection ground truth should match the latter.

### Success proof

The same frame key and seed appear in all products; dimensions and IDs agree; the derived box is in bounds and tightly encloses the instance pixels; an overlay visually aligns; an automated validator exits successfully.

### Exercise after completion

Given a validated frame, change only the explicit seed and predict which metadata fields are allowed to change and which schema/identity fields must remain invariant. Then verify the prediction against the two JSON files.

## 2026-07-21 — Milestone 1 completed

### Three files/functions to understand

1. `ASWCaptureRig::CaptureFrame` in `SWCaptureRig.cpp` is the synchronization boundary. It emits RGB, renders one silhouette per object, composes exact IDs, and only then writes the matching metadata.
2. `validate_frame` in `frame_validation.py` enforces the frame contract and creates derived annotations/overlay without changing the source products.
3. `visible_box` converts discrete visible mask support to COCO-style `[x,y,w,h]`; the `+1` on width and height is required because both extrema are included pixels.

### Central invariant

For one frame key, every nonzero decoded mask ID occurs exactly in the metadata registry, and every registered visible object has an in-bounds box derived only from pixels carrying its ID. RGB, mask, and metadata are immutable source products; overlay and annotations are reproducible derivatives.

### Configuration entry point

For M1, inspect `SW_M1_CaptureRig` in `/Game/SyntheticWorkbench/Levels/L_M1_Capture`: image size 640×480, horizontal FOV 60 degrees, mask base material, and the capture-object registry. The call boundary supplies explicit seed `12345` and output directory.

### Failure mode: a visually plausible mask is not an ID mask

The first material-colour render looked like a silhouette but contained grey values 30–35 instead of integer ID 1. Tonemapping/gamma/render-path transformations had changed data values. Disabling visual effects was not sufficient evidence. The accepted design renders only a binary silhouette and writes the integer bytes after readback, then proves the unique RGB set with the validator.

### Exercise

Add a second cube actor behind the cracker box with `instance_id=2` and a distinct `class_id`. Predict the allowed mask colours and how partial occlusion changes each mask-derived bbox. Keep the change local; the validator should pass without modifying its decoding logic.

## 2026-07-21 — RGB quality checkpoint completed

### Three files/functions to understand

1. `ASWCaptureRig::ASWCaptureRig` defines the reference camera policy: manual exposure, native resolution, no anti-aliasing, and disabled temporal/cinematic effects.
2. `ASWCaptureRig::CaptureFrame` makes material shader completion and texture residency explicit preconditions before it records RGB.
3. `rgb_quality_metrics` measures clipping, luminance, interior Laplacian variance, and RGB/mask boundary contrast only on the visible object support.

### Central invariant

A valid mask is not enough: every recorded RGB object must also be present, textured, unclipped, and spatially aligned with that mask. Cold-start and warm-repeat captures for the same frozen state must be byte-identical.

### Configuration entry point

The fixed capture policy lives in the C++ rig constructor. Scene lighting remains inspectable in `/Game/SyntheticWorkbench/Levels/L_M1_Capture`; the accepted fill light has intensity 15, source radius 10 cm, soft source radius 5 cm, and neutral colour.

### Failure mode: asynchronous readiness masquerades as valid data

Immediately after loading the level, the mask rendered correctly while RGB first omitted the object and later showed a grey fallback shader. Repeating captures eventually appeared to fix it, which is dangerous because it makes data quality depend on timing. The accepted solution blocks on shader completion and streaming, then records only after deterministic warm-up passes. The validator independently rejects missing edges, overexposure, and low texture sharpness.

### Exercise

Temporarily remove `EnsureIsComplete`, restart the Editor, and predict the sequence of boundary contrast and Laplacian variance across the first three captures. Do not commit the change; use it to explain why a warm-up must be a declared pipeline stage rather than an arbitrary sleep.

## 2026-07-21 — Blur diagnosis checkpoint

### Three files/functions to understand

1. `ASWCaptureRig::ASWCaptureRig` is the authoritative lens/render policy: both the depth-of-field show flag and the post-process DOF switch are disabled.
2. `ASWCaptureRig::WriteMetadata` records that policy with every frame, so focus and AA state can be audited without opening Unreal.
3. `rgb_quality_metrics` measures sharpness only inside the visible mask, preventing the high-contrast background from hiding a soft object.

### Central invariant

The captured RGB must contain no unrecorded image-forming effect: focus, exposure, AA, and blur policy are explicit, stable, and serialized beside the frame.

### Configuration entry point

The fixed lens policy is in the C++ rig constructor; camera pose and 60-degree FOV are inspectable on `SW_M1_CaptureRig` in `/Game/SyntheticWorkbench/Levels/L_M1_Capture`.

### Failure mode: mistaking insufficient pixels for optical defocus

At `72×123` object pixels, small printed letters cannot be reconstructed regardless of texture source resolution. DOF inspection proved focus was off; an FXAA A/B isolated avoidable filtering, and increasing projected object size addressed the sampling limit.

### Exercise

Capture the same frozen scene at three camera distances and plot text-ROI sharpness against bbox height. Keep all render settings unchanged so projected pixel support is the only independent variable.

## 2026-07-21 — Anti-aliasing correction completed

### Three files/functions to understand

1. `EnsureRenderTargets` allocates RGB at twice the requested width and height while keeping the mask at native resolution.
2. `SaveRenderTarget` performs the only RGB resize, using ImageCore's gamma-correct Cubic Mitchell filter before PNG export.
3. `WriteMetadata` records internal render dimensions, supersample factor, filter policy, and the absence of temporal accumulation.

### Central invariant

Anti-aliasing may change RGB appearance but must never filter the integer-ID mask or make output depend on previous frames.

### Configuration entry point

`RgbSupersampleFactor` in `SWCaptureRig.cpp` controls internal spatial sampling. Public `ImageWidth` and `ImageHeight` remain the dataset output contract.

### Failure mode: temporal history becomes hidden state

TAA produced a visually good image, but identical capture calls generated different RGB bytes because the renderer retained temporal state and jitter. A deterministic seed cannot reproduce state that is not included in the sample contract. Spatial supersampling makes every output a pure function of the current frozen scene.

### Exercise

Compare supersample factors 1 and 2 on ten fixed scenes. Report edge quality and generation time, then justify whether 2× remains worthwhile for bulk generation.

## 2026-07-21 — Operator interface checkpoint

### Three files/functions to understand

1. The zero-argument `CallInEditor` functions in `SWCaptureRig.h` define the editor-facing commands that Unreal turns into Details-panel buttons.
2. `ASWCaptureRig::ResolveOperatorOutputDirectory` allocates a new shot directory without changing the fixed single-frame key inside it.
3. `ASWCaptureRig::SyncCaptureRigToEditorViewport` copies the active editor camera transform and FOV at the capture boundary; pilot mode is a composition aid, not a second camera state.

### Central invariant

The UI may start and report the pipeline, but it must not own a second implementation of capture, mask-to-box, or validation logic. An operator capture must also be append-only by default and must serialize the same camera state that the user composed in the active viewport.

### Configuration entry point

Select `SW_M1_CaptureRig` in `/Game/SyntheticWorkbench/Levels/L_M1_Capture`. Under **Synthetic Workbench > Operator**, leave `Create New Shot Directory` and `Use Editor Viewport For Capture` enabled. `Pilot Capture Rig` enters the view, `Capture + Validate` records it, and the read-only last-output/status fields identify the result.

### Failure mode: a convenient button hides an unreproducible path

The first UI version exposed a directory but reused it, so fixed `frame_000000` files were silently overwritten. The corrected resolver treats an existing directory as immutable and allocates its next numeric sibling. A separate camera failure is using a rig transform that differs from the viewport; synchronization now happens immediately before capture, and FOV is included.

### Exercise

Enter pilot mode, compose two noticeably different views, and press **Capture + Validate** after each. Verify that two different shot directories exist, then compare their metadata camera transforms and mask-derived boxes. Class ID, instance ID, image size, and rendering policy should remain invariant.

## 2026-07-21 — Milestone 2 deterministic batch completed

### Three files/functions to understand

1. `ASWCaptureRig::DeriveFrameSeed` and `SampleFrame` make each sample a pure random-access function of base seed, frame index, and declared bounds.
2. `ASWCaptureRig::CaptureBatch` is the run transaction: apply sample, emit indexed products, time the operation, append the manifest, and restore the editor scene even on failure.
3. `validate_run` / `compare_deterministic_outputs` in `run_validation.py` enforce the run contract and distinguish deterministic source hashes from operational timing.

### Central invariant

For a fixed configuration, `base_seed`, and `frame_index`, the sampled scene state and synchronized RGB/mask/metadata products are identical regardless of prior frames or prior batch runs. Timing and run-directory identity may differ but never enter the deterministic frame products.

### Configuration entry point

Select `SW_M1_CaptureRig` and open **Synthetic Workbench > Batch**. The main inputs are `Batch Base Seed`, `Batch Frame Count`, append-only `Batch Output Directory`, `Batch Light Actor`, and the bounded `Batch Randomization` struct. Use **Generate + Validate Batch** for the complete path.

### Failure mode: a seeded renderer can still contain hidden state

The seed correctly reproduced object/camera/light samples and masks, yet RGB differed in a secondary shadow because a stationary shadow-casting fill retained renderer cache state. A seed only controls variables included in the model; it cannot control unrecorded temporal caches. Pixel-localizing the difference, then making the randomized fill movable and shadowless, restored the pure-function contract.

### Exercise

Change only `camera_distance_max_cm` from 78 to 82 and run two ten-frame batches with the same base seed. First predict which frame hashes must still agree across the pair and which hashes must differ from the accepted run. Verify the prediction, then restore 78; do not change the seed function.

## 2026-07-21 — Milestone 3 multi-object COCO slice completed

### Three files/functions to understand

1. `ASWCaptureRig::CaptureFrameIndexed` renders synchronized RGB plus one depth-aware binary silhouette per active object, then composes exact IDs after readback.
2. `validate_run` in `run_validation.py` enforces schema-2 class catalog, frame order, active-object count, class/instance consistency, coverage, and deterministic source hashes.
3. `build_coco_document` in `coco_export.py` converts visible ID support into COCO images/categories/annotations without using mesh-projected bounds.

### Central invariant

For every frame, the nonzero mask IDs equal the active metadata instances; each ID owns only its visible, depth-tested pixels. COCO bbox and area are deterministic functions of those pixels, and stable class IDs come from the versioned registry rather than actor enumeration order.

### Configuration entry point

`Config/SyntheticWorkbench/ycb_objects.json` owns source/model identity and stable IDs. `SW_M1_CaptureRig` in `/Game/SyntheticWorkbench/Levels/L_M1_Capture` owns the live actor registry and batch seed/count. `BatchBaseSeed=12345` and ten frames reproduce the accepted smoke series.

### Failure mode: a correct-looking silhouette can carry the wrong instance identity

The first multi-object mask visibly contained three shapes, but every pixel decoded as the last ID. The render loop had not proven that target/occluder material state reached the shader. Saved material instances with explicit enabled overrides made target white and occluders black while retaining depth, after which exact IDs were composed on the CPU. The lesson is to inspect decoded unique IDs, not just the visible silhouette.

### Exercise

Temporarily move the mustard bottle so it occludes part of the soup can in one fixed frame. Predict which COCO fields change for the soup can (`bbox`, `area`, or both), run capture and validation, and explain why the occluder's pixels must not appear under the soup-can ID. Restore the level afterward.

### Exercise result: active versus visible

The user's variant placed the mustard bottle completely outside visible support. This exposed an overly strict validator assumption: metadata described five active actors, while only IDs 1/2/3/5 existed in the mask. The corrected contract keeps the mustard transform in metadata, records ID 4 as invisible, and emits no bbox for it. Manual capture accepts this; the automated smoke gate still requires every deliberately sampled object to exceed its visibility minimum.

## 2026-07-22 — Milestone 4 controlled occlusion completed

### Three files/functions to understand

1. `ASWCaptureRig::ApplyFrameSample` maps `frame_index % 3` to deterministic lateral/depth placement profiles; it creates overlap without physics or shared tabletop footprints.
2. `ASWCaptureRig::CaptureFrameIndexed` performs visible and amodal silhouette passes, composes exact IDs, and warms every visible scene material before recording RGB.
3. `validate_run` in `run_validation.py` checks sidecar/mask equality, minimum visible support, maximum occlusion, profile coverage, and deterministic products; `coco_export.py` carries the audit fields into annotations.

### Central invariant

For each instance, `0 <= visible_pixel_count <= amodal_pixel_count`, the visible count exactly equals that ID's mask support, and bbox/COCO area remain functions only of visible mask pixels. A background material may have no annotation, but its rendered pixels must still be ready and reproducible.

### Configuration entry point

The batch seed and frame count remain on `SW_M1_CaptureRig`. The current three-profile spacings are explicit C++ constants in `ApplyFrameSample`: 18/10/12.75 cm laterally with 0/27/32 cm depth lanes. This is honest technical debt until header/UHT builds are safe enough to expose a preset Data Asset.

### Failure mode: a valid label can accompany a bad training image

A mask can be exact while a target is 88% hidden or the background renders through a grey fallback shader. The first failure needs visible/amodal measurement and a rejection threshold; the second needs scene-wide material readiness plus visual inspection. Annotation correctness alone does not prove useful RGB.

### Exercise

Using the accepted visibility sidecars, plot occlusion histograms separately for low, medium, and hard profiles. Predict how changing only hard lateral spacing from 12.75 to 13.5 cm changes the hard-band count and minimum visible pixels; do not change the generator until the prediction is written down.

## 2026-07-25 — Milestone 5 frozen splits and detector baseline completed

### Three files/functions to understand

1. `dataset_splits.py::load_and_validate_split_config` freezes split identity, rejects duplicate outputs, and audits every derived frame seed for collisions.
2. `prepare_m5_dataset.py` is the promotion gate from raw Unreal runs to training inputs: full validation first, then COCO export and an aggregate evidence report.
3. `detector_training.py::train_detector` owns the ML experiment boundary: synthetic train optimization, validation-only checkpoint selection, one held-out synthetic test, timing, plots, and overlays.

### Central invariant

No frame may cross split boundaries, and no raw run may enter the DataLoader until RGB/mask/metadata/visibility validation and mask-derived COCO export pass. Test data may measure a frozen choice but may not influence that choice.

### Configuration entry point

`Config/SyntheticWorkbench/dataset_splits_m5.json` owns split seeds, counts, output paths, renderer variant, and stable class IDs. Training hyperparameters are explicit CLI arguments to `Tools/Python/train_detector.py`; the accepted run uses seed 550001, eight epochs, batch size 4, SGD learning rate 0.0025, and score threshold 0.5.

### Failure mode: a small pilot hides tail risk

The 50-frame M4 run suggested spacing 10 cm was safe, but 1,400 planned frames exposed 16 near-disappearing sugar boxes. Validation at scale is not bureaucracy: it samples the distribution tail. Versioned outputs and a fixed gate let the generator be tuned without silently mixing rejected and accepted frames.

The previous exercise prediction was tested directly. Raising hard spacing from 12.75 to 13.5 cm changed the failing validation sample from 989 to 1,199 visible pixels while keeping useful hard/medium overlap; maximum accepted occlusion is 60.05%.

### Exercise

Without retraining, load `test_predictions.json` and sweep the score threshold from 0.30 to 0.90. Plot precision and recall, choose a threshold for a hypothetical warehouse system where missed detections cost five times more than false alarms, and justify the choice. Do not inspect or tune on real YCB-Video frames yet.

## 2026-08-02 — Milestone 6 sim-to-real experiment completed

### Three files/functions to understand

1. `real_evaluation.py::prepare_real_manifest` freezes the real-image population and rebuilds target boxes from official visible masks before any checkpoint is evaluated.
2. `paired_renderer_audit.py::audit_paired_renderers` proves the narrow/domain experiment shares seeds, camera/object state, exact masks, visibility, and common metadata while requiring every RGB pair to differ.
3. `checkpoint_evaluation.py::evaluate_checkpoint_on_manifest` loads one frozen checkpoint, performs inference on the unchanged manifest, computes AP@0.5/precision/recall/per-class AP and timing, and writes representative plus failure-ranked overlays.

### Central invariant

The renderer comparison may change recorded RGB formation only. For each paired frame, geometry, camera, class/instance identity, visible mask support, visibility measurements, and mask-derived detection targets are identical. The real manifest and score threshold are frozen before either accepted checkpoint is inspected.

### Configuration entry points

`dataset_splits_m6_narrow_control.json` and `dataset_splits_m6_domain.json` own paired synthetic identities; `real_evaluation_m6.json` owns the real class mapping, thresholds, batch size, and overlay counts. Training hyperparameters remain explicit CLI inputs to `train_detector.py`.

### Failure mode: a visually negligible raster difference can confound an A/B dataset

The cracker box was the only Nanite-enabled mesh. Its clustered raster path shifted thin silhouette boundaries across cold sessions, changing 510/1,000 train masks and 161 detection boxes by one pixel even though transforms matched. A ten-frame warm smoke hid the problem. Full pair auditing, per-instance localization, live Nanite inspection, asset save, and cold-restart repetition were needed to prove the fix. The lesson is that semantic equality of seeds is not evidence of label equality; compare the final labels themselves.

### What the real result means

Photometric randomization v4 is not uniformly useful. It improves soup-can and cracker-box AP but reduces sugar-box and drill AP, leaving overall mAP slightly below narrow. This suggests targeted factor ablations and broader scene/cardinality coverage are more valuable than simply widening every photometric range.

### Exercise

Design—but do not yet implement—a deterministic object-count schedule for 1,000 training frames covering 0–5 targets. Specify the percentage for each count, how empty frames contribute no COCO annotations, how class exposure stays balanced, and which metrics you would report by target count. Keep the schedule independent from the renderer randomization stream.

## 2026-08-02 — Diagnosing a rejected result instead of retrying it

### Three files/functions to understand

1. `evaluation_slices.py::analyze_detections` performs one matching pass and every slice
   is derived from it, so the taxonomy, the confusion matrix, the band recalls and the
   aggregate metric cannot disagree with each other by construction.
2. `real_diagnostics.py::build_overlay_groups` selects example frames by an explicit
   named rule and stores TP/FP/FN beside each one; `frame_quality_census` publishes the
   whole-benchmark distribution so no folder can imply a success rate.
3. `dataset_spec.py::evaluate_acceptance_gate` applies a gate that lives in configuration
   and was written before training, and refuses a diagnosis computed on any population
   other than the one the gate names.

### Central invariant

A result may only be graded against criteria that existed before it did, and a rejection
may only be acted on after being reproduced from the frozen artefacts. Diagnostic
products never modify source products: the manifest, the predictions, and the checkpoints
are read-only inputs to every tool added here.

### Configuration entry point

`Config/SyntheticWorkbench/dataset_spec_m7.json` owns the target-count quota, the
target-empty fraction, distractor requirements, occlusion band quotas, class exposure,
and the acceptance gate. `Config/SyntheticWorkbench/real_split_m7.json` owns the scene
assignment for the calibration and sealed real populations. Both are validated by code
rather than trusted.

### Failure mode: a metric can be right and still be the wrong question

Every number M6 reported was correct. mAP@0.5 `0.528`, precision `0.279`, recall `0.583`
all reproduce exactly. What they could not say is *why*, and one of them actively
misleads: on the calibration half the same rejected checkpoint scores mAP `0.657`, above
the bar later declared for M7. Only the slices show that 78% of its false positives
overlap nothing annotated, that precision climbs from 0.18 to 0.57 purely with the number
of true targets present, and that 18 of 825 target-bearing frames are clean. The training
distribution contained no non-target object and never varied cardinality; the detector
learned exactly that, and no amount of tuning on the model would have found it.

A second, quieter version of the same failure appeared inside the new tooling: recall by
visibility looked *better* under occlusion until the band was broken down by class and
turned out to be 38/39 cracker box. A slice that is not conditioned on the confounder is
just another aggregate.

### Exercise

Take `Saved/SyntheticWorkbench/M6/diagnosis/narrow_control_v4/per_frame.json` and, without
retraining, sweep the score threshold from 0.30 to 0.90. For each threshold plot precision,
recall, and false detections per target-empty frame. Predict first, in writing, whether any
threshold satisfies the M7 gate criteria for precision and target-empty behaviour
simultaneously; then verify. Explain what the answer implies about whether the M6 failure
is a calibration problem or a data problem — and note that this sweep must be run on the
calibration population only, because using the sealed population for it would burn the one
untouched measurement M7 has left.

## 2026-08-05 — A dead class can hide behind a respectable average precision

### Three files/functions to understand

- `Content/SyntheticWorkbench/Materials/YCBObjects/MI_YCB_061_FoamBrick` — the material
  instance that carried a `Desaturation = 1.0` override no decision record proposed.
- `Tools/Python/synthetic_workbench/detection_metrics.py` — where `ap50` and
  `recall_at_score_threshold` are computed side by side, and where reading one without the
  other goes wrong.
- `Tools/Python/synthetic_workbench/chunked_generation.py` — the plan and merge that turn
  Editor-sized chunks back into a split, and the refusal that stops a re-run emptying it.

### Central invariant

An average precision is computed over the whole score-ordered list of detections. A class
whose every detection sits below the operating threshold still has an AP, and it can be a
respectable one, because AP asks how well the detections are *ordered* and not whether any
of them would ever be emitted. `recall_at_score_threshold` asks the second question. When
the two disagree — AP 0.403 with a recall of 0.000 — the class is not underperforming, it
is dead, and comparing its AP against another run's AP compares two orderings of nothing.

### Failure mode: an appearance hypothesis for a defect that was not in the appearance model

The foam brick's AP fell from 0.403 to 0.012 between two runs, and the explanation on
record was the exposure correction made in the same step: dimming a dark, flat scan takes
the contrast it has. The reasoning was plausible, the class was genuinely the flattest scan
in the set, and the next experiment had already been specified — put object exposure back
to 1.1–1.2 of real and measure this one class.

Three measurements over frozen artefacts, none of them needing the engine, ended it. The
brick was localised in 71 of 75 real frames and correctly labelled in none, so detection
was not failing. Its rendered luminance was 34.7 against a real 29.1, so it was not too
dark. Its rendered chroma was 0.013 against 0.768 in its own source texture, a ratio of
0.02 where every other class of twenty-one lies between 0.63 and 1.39 — it was rendering
grey. The cause was one material parameter, written the morning of the previous run, and
the run before that had scored the class at AP 0.785 with a recall of 0.600.

The general shape is worth keeping: **an explanation that fits the direction of a change is
not evidence about its cause**, and the cheapest test of an appearance hypothesis is to
measure the appearance rather than to re-render under a different one. A per-class audit of
rendered pixels against the source texture costs one pass over data that already exists.

### Exercise

Take any two consecutive detector runs in `Saved/SyntheticWorkbench/M7/` and, for every
class, print `ap50` beside `recall_at_score_threshold` for both. Predict in writing which
classes will show a large AP difference with recall at or near zero on both sides — that is,
which apparent regressions are movements of a dead class — before you look. Then check
whether the conclusions recorded in `EXPERIMENTS.md` for those runs depend on any of them.
