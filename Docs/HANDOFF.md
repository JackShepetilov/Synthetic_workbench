> **This is a working log, not the entry point.** It is written for whoever picks the project
> up next and is appended to rather than rewritten, so the top is the oldest state and the
> bottom is the current one. Start at [README.md](../README.md).

# Handoff

## READ FIRST — M6 detector result is rejected (2026-08-02)

This section supersedes every older statement below that calls Milestone 6 "complete", "accepted", or portfolio-ready. The M6 engineering pipeline produced a reproducible real-data evaluation, but the trained detectors failed the practical sim-to-real objective. Do not present their predictions as a successful demonstrator and do not search for a flattering frame to imply otherwise.

### What is still valid

- The frozen 900-image YCB-V/BOP19 manifest, mask-derived real annotations, inference runner, metrics implementation, and overlay renderer are useful evaluation infrastructure.
- The paired narrow/domain synthetic datasets passed their synchronization and label-identity audits. That proves experimental bookkeeping, not detector quality.
- The stored predictions and checkpoints are reproducible failed baselines that can be used for diagnosis and comparison with a replacement dataset policy.

### What is rejected

- Narrow real performance at score/IoU threshold 0.5 is `874 TP / 2,256 FP / 624 FN`, precision `0.279233`, recall `0.583445`, and mAP@0.5 `0.528276`. Roughly 72% of emitted thresholded detections are false positives.
- Domain-randomized v4 is not an improvement: precision `0.265620`, recall `0.587450`, mAP@0.5 `0.523298`. Its visual variation is too weak and too coupled to justify calling it a meaningful domain-randomization success.
- The perfect synthetic-test mAP is evidence that the synthetic held-out split is too similar to training, not evidence of real-world readiness.
- Fixed three-target training created a strong cardinality/background prior. On all 75 target-empty real frames, the narrow detector emitted at least one prediction: 252 false detections total, or 3.36 per empty image.
- The training scenes did not actually teach crowding: 2,862/3,000 train instances (95.4%) are in the 0–10% occlusion band; only 114 are medium and 24 hard. There are no target-empty frames and no non-target distractors.

### Audit of the misleading `representative` folder

`prediction_overlays/representative` is not a set of representative successes. The code selected 24 uniformly spaced manifest indices (`selection: uniform_manifest_index`) without using detection quality. Recomputing IoU/class matching at the frozen 0.5 thresholds gives:

- 1/24 clean frame (`FP=0`, `FN=0`);
- 14/24 mixed frames containing at least one TP and at least one error;
- 9/24 failed frames with zero TP;
- aggregate over these 24 frames: 40 GT objects, 84 predictions, `22 TP / 62 FP / 18 FN`.

The user's two randomly chosen examples are correctly diagnosed as follows:

- `scene_000051_frame_001528.png`: 2 GT, 5 predictions, `1 TP / 4 FP / 1 FN`. The sugar box is found, the soup can is missed, and several unrelated/background objects are assigned target labels.
- `scene_000058_frame_000603.png`: 1 GT, 4 predictions, `0 TP / 4 FP / 1 FN`. The actual sugar box is missed while a cardboard object and several non-target packages/containers receive sugar/cracker labels.

Another inspected frame, `scene_000050_frame_001263.png`, has `3 TP / 2 FP / 1 FN`: one physical drill is split into multiple low-overlap drill hypotheses and a banana is classified as a drill; the soup-can proposal localizes the can at IoU about 0.70 but its class score is only about 0.137, below the 0.5 operating threshold. This is a diagnostic failure example, not a showcase result.

### Required conduct for the next iteration

1. **Done (2026-08-02).** Independently reproduce the aggregate metrics and the 24-frame audit before changing training or thresholds. Every figure reproduced exactly; see E-013.
2. **Done.** Rename future overlay groups by their actual selection rule and quality: `uniform_sample`, `clean_success`, `mixed`, `target_empty_false_positive`, and `worst_failure`. Store TP/FP/FN beside every indexed overlay. Never use "representative" as a synonym for "good".
3. **Done.** Do not tune confidence or NMS on the 900-image frozen real set and then report the same set as an untouched test. It has now influenced diagnosis. The set is split into a 413-image calibration population and a 487-image sealed population; see D-047.
4. **Specified, not yet generated — this is the remaining work.** Replace the synthetic scene distribution before retraining: deterministic 0–5 targets, a declared target-empty fraction, non-target distractors/hard negatives, balanced class exposure, and enforced quotas for adjacency/occlusion rather than incidental overlap. The quotas are declared in `Config/SyntheticWorkbench/dataset_spec_m7.json` and machine-audited; the generator that satisfies them does not exist yet and needs the Editor.
5. **Done.** Add evaluation slices that expose the current failure directly: false positives per target-empty image, metrics by GT object count, duplicate/fragment detections per instance, crowded/occluded recall, confusion by predicted/true class, and per-class calibration curves.
6. **Done.** Gate any future portfolio claim on both aggregate thresholds and a non-cherry-picked visual audit. A plausible starting gate must be written before training; do not invent it after seeing results.

### Exact local evidence

- Frozen manifest: `Saved/SyntheticWorkbench/M6/real_bop19/manifest.json`
- Narrow metrics: `Saved/SyntheticWorkbench/M6/narrow_control_v4_on_real_bop19/evaluation_summary.json`
- Narrow raw predictions: `Saved/SyntheticWorkbench/M6/narrow_control_v4_on_real_bop19/real_predictions.json`
- Overlay selection record: `Saved/SyntheticWorkbench/M6/narrow_control_v4_on_real_bop19/prediction_overlays/overlay_index.json`
- User-inspected overlay directory: `Saved/SyntheticWorkbench/M6/narrow_control_v4_on_real_bop19/prediction_overlays/representative`

### Completed on 2026-08-02 — external Python only, no Unreal session

The instruction above ("do not open Unreal or retrain; first turn the findings into
regression tests and a versioned dataset/evaluation specification") was followed to
completion. Nothing was retrained and no Editor session was started.

- **Reproduction.** `E-013` records an independent recomputation of both checkpoints' aggregate metrics, all per-class AP values, the 24-frame overlay audit, the three cited frames, target-empty behaviour, and the 95.4% low-occlusion training figure. All match to six decimals.
- **Attribution.** New slices give the cause, not only the size, of the failure: 1,752 of 2,256 narrow false positives overlap nothing annotated (77.7% `background`); precision by ground-truth target count is 0.182 / 0.227 / 0.504 / 0.567; only 18 of 825 target-bearing frames are fully clean (domain v4: 1).
- **Correction found inside the new tooling.** Recall by visibility was confounded by class — the 25–50% band is 38/39 cracker box. Band metrics now always carry a per-class breakdown (D-045).
- **Real split.** Calibration 413 images / 823 annotations / 38 target-empty; sealed 487 / 675 / 37. Disjointness, full class coverage, target-empty presence, and exact reconstruction of the source manifest are asserted in code.
- **False-positive provenance (E-014).** BOP annotates all twenty-one YCB-V objects; our manifest annotates five, so "background" could not distinguish an empty table from an unlabelled pitcher. Measured: **59.3% of narrow false positives land on a real but unlabelled YCB object**, 28.3% on nothing, 12.5% on our own five. The confusions are shape-plausible (pitcher to cracker box 223, tuna can to soup can 221, bleach bottle to mustard bottle 182).
- **Pose finding (E-014).** The M6 sampler froze pitch and roll and varied yaw only, so every object was rendered in one resting orientation across all 1,000 training frames. This explains real drill AP `0.131918` and recall `0.2215`.
- **Specification and gate.** `Docs/M7_SPECIFICATION.md` plus `Config/SyntheticWorkbench/dataset_spec_m7.json` (schema 2) and `ycbv_object_catalog.json`, written before any M7 generation. The gate was validated by rejecting the known-bad checkpoint (fails 5 of 7 criteria, CLI exits non-zero) and the dataset audit by rejecting the M6 training split.
- **User decision: all twenty-one YCB-V objects become classes** (D-049). The five-class protocol against the frozen manifest stays the primary and gating metric — secondary-class predictions are discarded before scoring — because eight of twenty-one objects are absent from one population and no scene-disjoint split can fix that, and because under a 21-class protocol the real benchmark has no target-empty frame at all.
- 97 external Python regression tests pass; all new modules byte-compile; `git diff --check` is clean.

Nothing above was committed. The user's dirty Unreal assets and the untracked theory
PDF/TeX were not touched.

### M7 progress — 2026-08-03

The engine work is done up to generation. See `EXPERIMENTS.md` E-015 for the full record.

- **21 objects registered.** The sixteen additional YCB meshes were downloaded, normalized through the versioned Blender path, imported, renamed to the `SM_<Number>_<CamelName>` convention, verified against the normalizer report to within `1e-06` cm, and confirmed Nanite-free with one material, one UV channel and one LOD each. `Config/SyntheticWorkbench/ycb_objects.json` is now schema 2 with 21 entries; the five pre-M7 entries are byte-identical to before.
- **Composition is proven.** `composition_plan.py` is a Python reference for the declared pattern; the C++ sampler matched it frame for frame and class for class across twenty pilot runs, zero mismatches.
- **Occlusion bands are met with margin**: 0.430 low, 0.330 medium, 0.237 hard, against quotas of at most 0.60, at least 0.20, at least 0.08.
- **One instance of 279 still exceeds the 70% ceiling** at 0.7754. The quota is deliberately left at zero; see D-055.
- Generation costs 113.78 ms per frame, so the planned 4,200 frames is about eight minutes.
- The visibility floor is now relative (D-052); the absolute part passes at 240 pixels.
- Two placement-time repair passes were built and both removed (D-054). The ray-cast version never executed and its absence changed nothing measurable — the band improvements came from lateral spacing, not from it.

Known engine defect: the Editor crashes during shutdown in `UnrealEditor-StaticMeshEditor.dll` with an access violation, after the dirty-package save is confirmed. `SafeEditorLifecycle.ps1` now proves this case through released file handles and reports `EDITOR_INCOMPLETE_SHUTDOWN_CONFIRMED_BY_RELEASED_FILES` rather than claiming a user confirmed anything.

**Reproducibility note:** adding sixteen objects to the level changed `CaptureObjects.Num()` from 5 to 21, and the pre-M7 placement path selects objects with `FrameIndex % ObjectCount`. The frozen M5 and M6 datasets can therefore no longer be regenerated from the current level; they remain valid as stored artefacts but their reproduction requires the archived level state.

### Where the next agent picks up

The Editor is closed and its MCP endpoint is offline. `Docs/M7_SPECIFICATION.md` §7 lists
the remaining ten steps; steps 1–5 are done.

**Step 7 needs no engine and is the best next task**: generalize the hard-coded
`[1, 2, 3, 4, 5]` class assertions so twenty-one classes are representable. They live in
`coco_detection_dataset.py::CocoDetectionDataset.__init__`,
`real_evaluation.py::load_real_evaluation_config` and
`RealManifestDetectionDataset.__init__`, `dataset_splits.py::load_and_validate_split_config`,
and the fixed `num_classes=6` head width in `detector_training.py::train_detector`. Keep
the five-class protocol expressible, because it remains the gating metric.

**Step 6 is the first that needs the engine**: download and normalize the sixteen
additional YCB meshes through `Tools/Blender/normalize_ycb.py`, record their archive
SHA-256 values, import them idempotently, and extend the object registry to twenty-one
entries following `Config/SyntheticWorkbench/ycbv_object_catalog.json`.

**Step 8** then alters `ApplyFrameSample` for the declared `(total, primary)` composition
pattern and the three-orientation pose requirement, and needs a `.cpp` build through the
proven MSVC response-file path rather than a header or UHT change.

Do not read `Saved/SyntheticWorkbench/M7/real_split/sealed_test_manifest.json` or evaluate
anything against it until an M7 model has passed the calibration gate. That file is the
only untouched real measurement the project has left.

New commands:

```powershell
$env:PYTHONPATH = (Resolve-Path Tools\Python).Path
py -3 Tools\Python\diagnose_real_evaluation.py --manifest Saved\SyntheticWorkbench\M7\real_split\calibration_manifest.json --predictions <run>\real_predictions.json --output <run>\diagnosis --dataset-root Saved\SyntheticWorkbench\M6\datasets\ycbv
py -3 Tools\Python\check_acceptance_gate.py --spec Config\SyntheticWorkbench\dataset_spec_m7.json --diagnosis <run>\diagnosis\diagnosis.json --split <split>\annotations_coco.json
```

## Current state — 2026-08-02

Milestone 6 evaluation infrastructure exists, but its detector result is rejected by the correction above. The project measures sim-to-real performance on a frozen 900-image real YCB-V benchmark and compares paired narrow versus domain-randomized synthetic training. The real manifest SHA-256 is `0A7B26268A1C9A0A6F8EC2B52152D97F5A5292C4FC8ED44345DE59E61CF44CDB`; it includes 1,498 target annotations and 75 target-empty images.

The paired audit datasets are `Saved/SyntheticWorkbench/M6/narrow_control_v4` and `Saved/SyntheticWorkbench/M6/domain_randomized_v4`. Each has 1,000/200/200 images and 4,200 total annotations. Across all 1,400 corresponding frames, common metadata, exact instance masks, and visibility sidecars match; RGB differs in every pair. This validates synchronization only; neither dataset distribution is accepted as sufficient training coverage. The cracker-box import was the only Nanite-enabled YCB mesh and caused session-dependent one-pixel mask boundaries. Nanite is now disabled on all five simple YCB meshes, with two independent cold/warm deterministic probes proving the correction.

The narrow checkpoint scores real mAP@0.5 `0.528276`, precision `0.279233`, and recall `0.583445`. Domain randomization v4 scores mAP@0.5 `0.523298`, precision `0.265620`, and recall `0.587450`. The policy does not improve overall real mAP; it helps cracker box and tomato soup can but hurts sugar box and power drill. Both trained-model results are rejected for the portfolio demonstrator and retained only as failed baselines.

That specification now exists: `Docs/M7_SPECIFICATION.md` and `Config/SyntheticWorkbench/dataset_spec_m7.json`, written before any M7 generation and enforced by `synthetic_workbench/dataset_spec.py`. Fixed three-object scenes remain as historical renderer A/B evidence but are not adequate training coverage. M7 declares deterministic 0–5 object counts, a 10% target-empty fraction, non-target distractors in 60% of frames, enforced crowding quotas, and balanced class exposure with every class appearing at every target count. It is a new version, so the rejected M6 baseline stays reproducible.

The safe Editor lifecycle is now autonomous for normal operation. Startup uses `-unattended` plus child-scoped `UE_SKIP_UBT_SDK_SETUP=1`, rejects Turnkey/UBT/invalid-Zen logs, and never enumerates processes. Normal stop saves through MCP and waits for log closure. After a logged GPU device reset, a restart is allowed only when MCP is offline and both the project log and module DLL are exclusively released.

## Previous state — Milestones 1–5

Milestones 1 through 5 are complete and evidence-backed. Milestone 5 freezes disjoint seed-derived train/validation/test splits, validates and exports them to COCO, trains a ready-made detector externally, and evaluates the selected checkpoint on held-out synthetic test images. The accepted dataset is under `Saved/SyntheticWorkbench/M5/narrow_v3`; the accepted training run is `Saved/SyntheticWorkbench/M5/fasterrcnn_mobilenet_v3_320_narrow_v3`.

The accepted splits contain 1,000/200/200 images and 3,000/600/600 annotations. Split base seeds are 510001/520001/530001 and the split-config SHA-256 is `73086563866fb4fba61257e53656ff6cd737db5bccf99e91d8af2de8535b7ba9`. The final placement policy uses 18/12.75/13.5 cm low/medium/hard lateral spacing with 0/27/32 cm depth lanes. Minimum visible support is 1,199 pixels and maximum occlusion is 60.05%, both inside the fixed 1,000-pixel/70% gates.

The detector is torchvision Faster R-CNN MobileNetV3-320-FPN with official COCO initialization and a new six-output classification head (background plus five YCB classes). It is therefore accurately described as **COCO-initialized, synthetic-only YCB fine-tuning**, not training from random weights. Best checkpoint selection used validation only. Held-out synthetic test results are mAP@0.5 `1.000`, precision `0.996678`, recall `1.000`, 600 TP / 2 FP / 0 FN, per-class AP@0.5 `1.000`, and mean/median/p95 inference `14.732/14.926/15.795 ms/image` on the RTX 4050.

`Tools/Unreal/SafeEditorLifecycle.ps1` is the proven engine-only lifecycle path. It never enumerates or kills processes: stop saves dirty packages and calls `quit_editor`, then proves MCP shutdown and a closed project log; start refuses unless prior shutdown is proven and launches `UnrealEditor.exe` directly with the quoted project path and MCP flag. Three start/stop cycles completed autonomously during M5. `.cpp` compilation uses the existing response files from working directory `UE_5.8/Engine/Source`; using `Engine/Binaries` fails relative include resolution. Final module SHA-256 is `BF8EE76005580BB9530C016C16F2D17CF64A03C4A2C2198CD9B3A22C010D9033`.

The workspace is a UE 5.8 Blank C++ project with project-local VibeUE/MCP enabled. The live endpoint has successfully executed Unreal Python, API discovery, asset operations, capture, and validation.

Milestone 4 adds measured controlled occlusion and the narrow-render workbench baseline. Each active object has visible and amodal pixel support, exact visibility fractions, a sidecar audit, and COCO audit fields. The accepted placement uses low/medium/hard lateral spacings 18/10/12.75 cm. Scene-wide material readiness makes the saved wood surface survive cold restart instead of rendering a grey fallback.

Milestone 3 expands the scene registry to all five selected YCB classes and emits three active objects per frame. The sampler rotates class coverage deterministically, records schema-version-2 class and placement metadata, and produces occlusion-aware exact instance IDs. External Python validates multi-class coverage and exports visible-mask boxes and areas to COCO detection JSON.

Milestone 2 adds a deterministic ten-frame batch contract. `BatchBaseSeed` and `frame_index` derive an independent `frame_seed`; C++ samples object pose, camera orbit/FOV, and fill intensity, captures indexed RGB/mask/JSON products, and writes operational timings to `run_manifest.json`. External Python validates the whole run and compares SHA-256 hashes for deterministic source products. The accepted proof is `run_0007` versus `run_0008`: all 20 frames validate and all 30 compared RGB/mask/metadata products are byte-identical.

All five selected YCB objects are imported through the versioned Blender normalizer. The initial `003_cracker_box` spike rejected direct OBJ import because Unreal interpreted metre coordinates as centimetres; the accepted normalized cracker has bounds `7.180001 × 16.403601 × 21.343700 cm`, bottom-centre pivot, texture/material, coherent UV0, and Nanite disabled for deterministic masks.

The level `/Game/SyntheticWorkbench/Levels/L_M1_Capture` contains the accepted object, tabletop, fixed neutral lighting, and `SW_M1_CaptureRig`. The C++ rig emits synchronized RGB, exact instance-ID mask, and metadata. RGB now uses manual exposure, deterministic 2× spatial supersampling with Cubic Mitchell downsampling, no temporal/cinematic blur, and an explicit shader/texture readiness barrier. External Python validates the bundle, computes a visible-pixel bbox, measures ROI photometric quality, and writes annotations plus overlay.

The selected `SW_M1_CaptureRig` now exposes a small operator surface in **Details > Synthetic Workbench > Operator**. `Create New Shot Directory` is on by default, so repeated captures advance `shot_001`, `shot_002`, and so on instead of overwriting data. `Use Editor Viewport For Capture` is also on by default: capture copies the active level viewport location, rotation, and horizontal FOV immediately before rendering. `Pilot Capture Rig` gives a live camera view; `Stop Piloting` exits it. The panel remains only an orchestration layer and does not duplicate capture or annotation logic.

## Accepted M1 evidence

- Build passed after the final C++ mask-compositor change.
- Seed 12345 produced a 640×480 RGB/mask/JSON bundle.
- Mask RGB values are exactly background `[0,0,0]` and instance 1 `[1,0,0]`.
- Blur-corrected validator passed: bbox `[264,146,115,190]`, 18,383 visible pixels, IDs `[0,1]`.
- Two separate captures with the same seed produced matching RGB, mask, and JSON SHA-256 hashes.
- Unit test passed; RGB, overlay, mesh/UV evidence, and VibeUE viewport capture were visually inspected.
- Generated evidence lives under ignored `Saved/SyntheticWorkbench/`.
- Corrected cold-first RGB: 0% white/black clipping, p50 171.243, p99 224.643, Laplacian variance 2419.12, boundary contrast 42.133.
- Cold-first and immediate repeat bundles match byte-for-byte. Cold-first cost was 1.93 s; warm repeat was 46.6 ms.
- Validator now rejects the old overexposed image and grey fallback material automatically.
- Live lens inspection proves focus is disabled (`depth_of_field_enabled=false`), and the level contains no Camera or PostProcess actor. An A/B identified FXAA and low projected object resolution—not focal distance—as the original softening sources; RGB capture uses the closer accepted camera pose and no temporal/post-process AA.
- The later no-AA shadow was rejected. RGB now renders at 1280×960 and deterministically downsamples to 640×480; TAA was tested and rejected because repeat RGB hashes differed. The accepted supersampled repeat matches RGB/mask/JSON hashes exactly.
- The operator panel's main button was invoked through the live reflected editor API and produced a validated RGB/mask/JSON/overlay/annotations bundle. Its visible Details-panel layout was inspected in the running Editor.

## Important files

- `Source/Synthetic_workbench/SWCaptureRig.h/.cpp` — capture contract and metadata.
- `Tools/Blender/normalize_ycb.py` — reproducible metre/Z-up OBJ to centimetre-correct FBX normalization.
- `Tools/Python/synthetic_workbench/frame_validation.py` — exact ID decoding, mask-to-box, validation, overlay.
- `Tools/Python/validate_frame.py` and `Tools/Python/tests/` — CLI and regression test.
- `Docs/DECISIONS.md`, `Docs/EXPERIMENTS.md`, `Docs/LEARNING_LOG.md` — rationale, evidence, and interview-facing lessons.

## Reproduce the local validation

Without a console, select `SW_M1_CaptureRig` in the Outliner and expand **Synthetic Workbench > Operator**. Press **3. Pilot Capture Rig**, navigate to the desired view, then press **1. Capture + Validate**. Leave both safety toggles enabled. Read `Last Operator Status`; use **7. Open Output Folder** to inspect the exact newly allocated shot directory.

For command-line regression checks, from the project root:

```powershell
py -3 Tools\Python\validate_frame.py Saved\SyntheticWorkbench\M1\seed_00012345
```

Run tests from `Tools/Python`:

```powershell
py -3 -m unittest discover -s tests -v
```

For the accepted batch proof:

```powershell
py -3 Tools\Python\validate_run.py Saved\SyntheticWorkbench\Smoke\run_0007 --compare Saved\SyntheticWorkbench\Smoke\run_0008
```

## Accepted M2 evidence

- Ten independently derived frame seeds from base seed `12345` produced unique `frame_000000` through `frame_000009` products.
- Every frame passed pair, dimensions, ID, bounds, visibility, sampled-range, RGB-quality, and mask-derived bbox validation.
- Independent runs `run_0007` and `run_0008` match SHA-256 for every metadata JSON, RGB PNG, and mask PNG.
- `run_0007` generation time was 1,396.471 ms total / 139.647 ms mean; `run_0008` was 1,392.636 ms total / 139.264 ms mean.
- Visual inspection covered front, rear, near, and far randomized views; overlays align with the visible cracker-box pixels.
- The fill light is `Movable` and does not cast shadows. This preserves intensity randomization while avoiding a second cached shadow; the key light remains the single readable shadow source.
- The capture-specific render policy disables MegaLights, dynamic GI, Lumen reflections, temporal accumulation, motion blur, DOF, bloom, and AO while retaining direct/key/skylight illumination and deterministic 2x spatial supersampling.
- Five external Python regression tests pass.

## Next milestone

Milestone 7 should improve data-distribution coverage without invalidating the completed M6 renderer A/B. Add a new deterministic 0–5 target-count policy with explicit target-empty frames and balanced class exposure, then report real metrics grouped by target count. In parallel, replace the broad photometric bundle with one-factor ablations so the sugar-box/drill regressions can be attributed rather than guessed.

## Known limitations

- M4 placement remains deliberately kinematic. It now measures controlled low/medium/hard overlap, but physics settling and arbitrary clutter are not implemented.
- Metadata stores camera pose as Unreal location plus pitch/yaw/roll, an extrinsic representation, but does not yet emit a matrix form.
- Exact masks currently cost one silhouette render per object. Profile before scaling object counts.
- RGB quality thresholds are calibrated across the current five classes at the present 640x480 scale. A 4% white-clip limit permits small printed white regions; a 100 Laplacian-variance floor plus an independent boundary-contrast gate avoids falsely rejecting smooth mustard-bottle views.
- M6 uses exactly three synthetic targets per frame. This is a controlled renderer baseline, not deployment coverage; it contains no target-empty training frames.
- Domain randomization v4 is a measured negative overall result, not a general proof that randomization is ineffective. Its coupled factors require separate ablations.
- The installed CUDA ROI Align backward kernel is not byte-deterministic; seeds and experiment inputs are controlled, but training checkpoints are not claimed bitwise reproducible.
- The machine's `Build.bat` / bundled-dotnet UBT launcher currently raises a GUI exception before writing a fresh UBT log. Do not use `BuildAndLaunchGame.ps1`, `Build.bat`, or `dotnet UnrealBuildTool.dll` in automation. The final M2 `.cpp` change was compiled and linked with MSVC using existing Unreal response files; header/UHT changes require a safe UBT repair first. See `AGENTS.md`.

## Accepted M3 evidence

- Four additional official YCB `google_16k` archives were normalized through the versioned Blender path and imported through Unreal APIs. Exact centimetre bounds, bottom pivot, UV0, material, and texture checks passed for all five classes.
- `/Game/SyntheticWorkbench/Levels/L_M1_Capture` contains a five-entry registry with stable class/instance IDs 1 through 5.
- `run_0014` and `run_0015` each contain ten valid 640x480 frames with three active objects per frame and complete five-class coverage.
- All 30 deterministic products per run (10 metadata JSON, 10 RGB PNG, 10 mask PNG) match byte-for-byte between the two runs.
- `run_0014` generation time was 1,221.599 ms total / 122.160 ms mean; `run_0015` passed the same Editor-side batch validator.
- COCO export passed for both runs: 10 images, 30 annotations, and 5 categories each. Every bbox and area comes from visible instance-mask pixels.
- Visual inspection covered boxes/cans/bottle and the sideways drill. Overlays align with visible support, and exact masks contain the three expected IDs without filtered boundary colours.
- Eight external Python regression tests pass.
- Manual `shot_007` proves active-but-invisible handling: visible IDs 1/2/3/5 receive boxes, instance 4 is listed in `invisible_instance_ids`, and the overlay is still produced. The stricter batch gate continues to require all sampled active objects to be visible.

Reproduce the M3 proof:

```powershell
py -3 Tools\Python\validate_run.py Saved\SyntheticWorkbench\Smoke\run_0014 --compare Saved\SyntheticWorkbench\Smoke\run_0015
py -3 Tools\Python\export_coco.py Saved\SyntheticWorkbench\Smoke\run_0014
```

## Accepted M4 evidence

- Final module SHA-256: `49C25932A951451CA07E4B0A8EC20AF7B5C43053A9C12B2EA7B9BE683DB16C1C`.
- `Saved/SyntheticWorkbench/M4/accepted_cold_001` is a valid first post-restart frame with three 255-valued silhouettes, minimum 3,862 visible pixels, and visually verified wood.
- `accepted_050_a` and `accepted_050_b` each validate 50 frames / 150 objects / 5 categories.
- Every metadata, RGB, mask, and visibility file is byte-identical between corresponding runs.
- Occlusion bands per run: 137 low, 11 medium, 2 hard, 0 severe. The maximum inspected useful case is 48.28% occluded with 1,176 visible pixels.
- COCO export contains 50 images and 150 annotations with mask-derived boxes/areas plus visibility audit fields.
- Mean generation time is 84.120 ms/frame and 84.591 ms/frame in the two accepted runs.
- Eleven Python tests pass. Representative low/medium/hard overlays were visually inspected.

Reproduce the M4 proof from `Tools/Python`:

```powershell
py -3 -m unittest discover -s tests -v
py -3 validate_run.py ../../Saved/SyntheticWorkbench/M4/accepted_050_a --compare ../../Saved/SyntheticWorkbench/M4/accepted_050_b
```

## Accepted M5 evidence

- Accepted dataset: `Saved/SyntheticWorkbench/M5/narrow_v3`.
- Dataset report: `Saved/SyntheticWorkbench/M5/dataset_report.json`.
- Split sizes: 1,000 train / 200 validation / 200 test; 4,200 total annotations; all five classes have 120 test instances.
- Total recorded generation time: 229.328 s; mean 163.806 ms/frame, including cold/resource-readiness outliers.
- Occlusion bands: 4,015 low, 157 medium, 27 hard, 1 at 60.05%; no sample exceeds the 70% gate.
- Sixteen external Python regression tests pass.
- Accepted training output: `Saved/SyntheticWorkbench/M5/fasterrcnn_mobilenet_v3_320_narrow_v3`.
- Best checkpoint SHA-256: `94493996FDF5267CC9F6C6AF2F29024A0B40A4009A583C4A29A36FBE0F3210F7`; best epoch 1.
- Synthetic test: mAP@0.5 1.000, precision 0.996678, recall 1.000, two false positives, zero false negatives, per-class AP@0.5 1.000.
- Mean/median/p95 inference time: 14.732/14.926/15.795 ms/image on CUDA, evaluation batch size 2.
- Representative dataset overlays, prediction overlays, training curve, and per-class AP plot were visually inspected.

Reproduce the M5 validation and training:

```powershell
$env:PYTHONPATH = (Resolve-Path Tools\Python).Path
py -3 Tools\Python\prepare_m5_splits.py --config Config\SyntheticWorkbench\dataset_splits_m5.json --output Saved\SyntheticWorkbench\M5\split_plan.json
py -3 Tools\Python\prepare_m5_dataset.py --config Config\SyntheticWorkbench\dataset_splits_m5.json --project-root .
py -3 Tools\Python\train_detector.py --train Saved\SyntheticWorkbench\M5\narrow_v3\train --validation Saved\SyntheticWorkbench\M5\narrow_v3\validation --test Saved\SyntheticWorkbench\M5\narrow_v3\test --output Saved\SyntheticWorkbench\M5\fasterrcnn_mobilenet_v3_320_narrow_v3
```

## State at the end of 5 August 2026

**The 21-class dataset is generated, audited and trained, and the detector passes five of the seven declared gate criteria on the real calibration split.** mAP@0.5 0.823, precision 0.669, recall 0.780, minimum per-class AP 0.458. It fails `clean_frame_rate` at 0.309 against 0.35 and `background_share_of_false_positives` at 0.726 against 0.50. Milestone 7 is therefore **not accepted** under its own policy, which says every criterion must hold. The sealed test population has not been read.

The numbers before the day's corrections were 0.662 / 0.503 / 0.572 / 0.159, passing two criteria. E-015 has the comparison; D-062 through D-065 have the reasons.

**Artefacts.** Splits in `Saved/SyntheticWorkbench/M7/twenty_one_class_v1/{train,validation,test}`, 4,200 frames with COCO exports beside them. Checkpoint and metrics in `detector_v2/`, real evaluation in `detector_v2_on_real_calibration/`, gate in `acceptance_gate_v2.json`. The superseded first run is in `detector_v1*` and `train_v1_predrillfix/` and can be deleted; its numbers are in E-015.

**What to do next, in the order the measurements support.**

1. **Non-YCB clutter (task #36).** 53.5% of the remaining false positives land where nothing is annotated, and the failure overlays show the detector calling a cardboard box on a shelf a cracker box. Our scenes have no background objects at all. Both failing criteria are background criteria.
2. **Switch on the sRGB encode and re-calibrate (task #35, D-065).** The capture writes linear values into an eight-bit target, which is why rendered luminance follows albedo with an exponent of 2.27 and why eight object tints, the tabletop texture and the backdrop range all had to be set far from their photographed values. Correcting it is a full re-calibration, so it belongs at the start of a cycle, not the end of one.
3. **Saturation (task #34).** Ours 0.344 against a real 0.516, whole-frame. Cheapest of the three and the weakest argument for mattering.

**Two traps that cost time today, both now guarded.** `CompileCppOnly.ps1` defaults to `-Action Probe`, which compiles a side-by-side dll and does not install it — three C++ changes were tested against the old module, and one wrong conclusion was written into a decision record before it was caught. And the downstream script's merge step used to begin by deleting the split directories; re-running it after a merge emptied all three, because the merge moves rather than copies. It now refuses instead.

## State at the end of 5 August 2026, second entry — supersedes the entry above

The entry above describes `detector_v2` and is now two runs out of date. Current is **`detector_v4`**.

**Where the numbers stand on the real calibration split.** The twenty-one-class protocol is the real one (D-066); the five-class figures are carried only for continuity with Milestone 6 and are flattered by the objects the renderer reproduces best.

| | v2 (E-016) | v3 (E-017) | v4 (E-018) |
|---|---|---|---|
| 21-class mAP@0.5 | 0.706 | **0.738** | 0.712 |
| 21-class precision | 0.608 | 0.691 | 0.690 |
| 21-class recall | 0.652 | 0.644 | **0.733** |
| false positives | 914 | **625** | 716 |
| five-class precision | 0.669 | 0.827 | **0.877** |

The declared M7 gate is five-class, was failed on five of seven criteria at v2, and has not been re-run since; two of its criteria are undefined under the twenty-one-class protocol because no frame there is target-empty. The sealed test population has still never been read.

**What the scene looks like now.** The capture writes sRGB (D-065, D-067) and **no object carries a tint** — the eight that existed were compensations for the missing encode. The tabletop draws one of six materials per frame with a random 0.30–0.75 tint over it; brushed stainless steel was dropped after 11.2% of instances standing on it failed the mask-boundary check against 0.0–0.2% on the others. Two to six unlabelled primitives sit behind the objects each frame, 8–45 cm, never able to occlude a target (D-069). The camera is the real one's optics, 30–37° over 72–92 cm. Key light 0.627 against a fill of 0.0784, roughly eight to one (D-068, then scaled by 0.594 for exposure). Backdrop brightness 0.60–2.40. Classes are balanced, 4.40 primary placements per class against 4.44 secondary.

**The open question, and it is a specific one.** The foam brick fell from an AP of 0.403 to 0.012 in v4, and the cause looks like the exposure correction rather than the class balance: it is the flattest scan in the set and dimming the objects onto the real median took what contrast it had. **Matching median luminance and being detectable are not the same requirement.** The clean next experiment is to put object exposure back to 1.1–1.2 of real, change nothing else, and measure that one class.

**What is still open beyond that**, in the order the measurements support: the frame is brighter than the real photographs at the dark end (p10 ~40 against 6.5) because correct object exposure lights the table too, and the backdrop is the independent control for that; saturation is 0.344 against 0.516; and 65–68% of false positives still land on unannotated background, where authored props modelled on real clutter — keyboards, monitors, boxes — are the untried option.

**Two traps that have each cost an hour.** `CompileCppOnly.ps1` defaults to `-Action Probe`, which builds a side-by-side dll and does **not** install it; three C++ changes were tested against the old module before this was noticed, and one wrong conclusion reached a decision record. And scene edits made from Python live only in the editor's memory — the level must be saved, or a chunked generation reverts them at its first restart.

## State at the end of 6 August 2026 — supersedes both entries above

Current detector is **`detector_v5`**. The exposure experiment the previous entry proposed was
**not run**, because its premise did not survive measurement.

**What was actually wrong with the foam brick.** `MI_YCB_061_FoamBrick` carried a
`Desaturation = 1.0` override against a parent default of 0.0 — the only one of twenty-one object
material instances to override it, proposed by no decision record. The brick rendered neutral
grey, `[34.5 34.8 34.9]`, against a source texture of `[67.1 20.6 15.6]`; as chroma that is 0.013
against 0.768, a ratio of 0.02 where every other class lies between 0.63 and 1.39. Its luminance
was already correct at 34.7 against a real 29.1, so no exposure change could have fixed it. The
override was written at 11:32 on 5 August, after the v2 dataset was rendered and before v3, which
is one run earlier than the previous entry assumed: in v2 the class scored AP 0.785 at recall
0.600, and in **both** v3 and v4 its recall at threshold was 0.000. See D-070 and E-019.

**Where the numbers stand on the real calibration split, 21-class protocol.**

| | v3 | v4 | v5 |
|---|---|---|---|
| mAP@0.5 | 0.738 | 0.712 | **0.760** |
| precision | 0.691 | 0.690 | **0.705** |
| recall | 0.644 | 0.733 | **0.769** |
| false positives | 625 | 716 | **701** |

Five-class, carried for continuity with M6: mAP 0.882, recall 0.809, precision 0.842 — precision
down from v4's 0.877, which is discussed below. `061_foam_brick` is AP 0.751 at recall 0.693.
**The sealed test population has still never been read.**

**The comparison is unusually clean.** v5's COCO annotations are byte-identical to v4's across all
three splits and the masks are byte-identical too; only the brick's pixels differ. Frames with no
brick still differ in 8 cases of 30, by 2 to 33 pixels at up to 6 grey levels, which is the first
measurement of inter-session render drift this project has.

**The one number that moved unexpectedly, and what to do about it.** Five-class precision fell
0.877 to 0.842 (92 false positives to 125) although the brick is not one of the five. Retraining
moves every weight and the installed CUDA ROI Align backward kernel is not deterministic, so two
runs on identical data would differ as well — by an amount nobody here has measured. **The
cheapest next task is to measure it: train twice on the same data with the same seed and record
the spread of per-class AP.** Until that exists, every delta in this milestone smaller than about
0.04 is uninterpretable, including several already written into E-017 and E-018.

**A conclusion that has been reversed.** E-018 judged the class rebalancing a failure because the
sixteen secondary classes lost more mean AP than the five primary. Recomputed with the brick
defect gone, secondary classes gain **+0.035** against primary −0.006. The rebalancing worked; one
broken asset inside the treatment group flipped the sign of the summary that judged it.

**New tooling, because it did not exist in the repository.** Chunked generation and the merge that
follows it were done by hand in previous sessions and were lost with them. They are now
`Tools/Python/synthetic_workbench/chunked_generation.py` and `Tools/Python/generate_m7_dataset.py`,
with ten regression tests. Two things it encodes that cost time to learn:

- The merge **moves** frames rather than copying them, so it refuses to run against a destination
  that already holds frames instead of clearing the way — the trap named in the previous entry.
- Unreal's MCP `execute_python_code` abandons a call after **30 seconds** and returns
  `PYTHON_EXECUTION_TIMEOUT` while the Editor carries on and finishes the batch; a 500-frame chunk
  takes about 80 seconds. The driver waits for the chunk's own manifest, never for the response.
- `SafeEditorLifecycle.ps1 -Action Restart` occasionally fails its own `-unattended` proof under a
  chunked run and terminates the instance it started, which leaves a clean state. The driver
  retries up to three times and reports every attempt.

Regenerate and retrain with:

```powershell
$env:PYTHONPATH = (Resolve-Path Tools\Python).Path
py -3 Tools\Python\generate_m7_dataset.py --config Config\SyntheticWorkbench\dataset_splits_m7.json --project-root . --chunk-size 500 --report Saved\SyntheticWorkbench\M7\generation_report.json
py -3 Tools\Python\prepare_synthetic_dataset.py --config Config\SyntheticWorkbench\dataset_splits_m7.json --project-root . --report Saved\SyntheticWorkbench\M7\dataset_report.json
```

**Artefacts.** v5 splits are in `Saved/SyntheticWorkbench/M7/twenty_one_class_v1/{train,validation,test}`;
the v4 dataset is preserved beside them as `*_v4_prebrickfix`. Checkpoint and metrics in
`detector_v5/`, real evaluations in `detector_v5_on_real_21class/` and
`detector_v5_on_real_calibration/`.

**What to do next, in the order the measurements support.**

1. **Measure run-to-run variance** (above). It is a training run with no engine and it puts a
   significance bar under every comparison this milestone has made.
2. **The mug and the scissors are localisation failures, not labelling ones.** Splitting each real
   class into "no proposal at IoU ≥ 0.5" against "proposal found, wrong label" shows the mug found
   in 12 of 75 frames and the scissors in 26 of 75, while the marker (74/75) and the extra-large
   clamp (142/150) are found and misnamed. Those are two different problems and the milestone has
   been treating them as one.
3. **Non-YCB clutter.** Around two thirds of false positives still land where nothing is annotated,
   and the scenes contain no authored props modelled on real clutter.
4. **Whole-frame saturation, 0.344 against a real 0.516.** The chroma audit narrows this: object
   chroma tracks the source textures on all twenty other classes, so the deficit is in the
   tabletop, backdrop and distractors rather than the objects.

## Work queue status — updated as items complete, 2026-08-06

A scheduled task (`resume-m7-pose-clutter-noise`, fires 05:55 on 6 August) may start a fresh
session to continue this queue. **It must read this block first and skip anything already done.**

| # | item | status | artefacts |
|---|---|---|---|
| 1 | Run-to-run noise floor | **DONE** | `detector_v5_repeat`, `detector_v5_repeat_on_real_21class`, E-020 |
| 2 | Sensor-noise augmentation | **DONE, not adopted** | `detector_v6_noise`, E-021 outcome. mAP 0.760 to 0.748 — past the floor, in the wrong direction |
| 3 | Per-class stable resting poses | **DONE, adopted** | `detector_v8_poses_natural`, E-022 and E-023. mAP 0.7604 to **0.7786**, past the floor |
| 4 | Textured clutter on the tabletop | in progress | code installed, E-024 declared, dataset regenerating |

**Item 1 result, needed by everything after it.** Two trainings on byte-identical data with the
same seed differ by mAP 0.004, precision 0.011, recall 0.008; per-class AP by a median of 0.009,
p90 0.025, maximum 0.094. Nothing below those is a result.

**Item 3 result.** Per-class stable resting poses, weighted by toppling energy with half of each
class's appearances reserved for the orientation the mesh is stored in, raise 21-class mAP@0.5 from
0.7604 to **0.7786** and precision from 0.705 to 0.762, at 0.116 of recall. `025_mug` goes from
**0.002 to 0.400** — it had been effectively undetectable, and the reason turned out to be that a
third of its training appearances had it lying on its side. The foam brick, the drill and the
extra-large clamp all gain.

**The open item it leaves** is `051_large_clamp`, 0.938 down to 0.506. That is *not* confusion with
its partner — not one of its 150 instances is called an extra-large clamp — it is non-detection: 84
of 150 produce no confident proposal against 5 before. The measurable cause is size. Our large
clamp now renders at 0.80 of the real median area and our extra-large one at 1.25, so for a pair
distinguished only by size, real instances of both fall in the gap between what the model was
taught. **Merging the two classes was measured and rejected** (D-071's reasoning; see the E-023
correction): it buys 0.033 of mAP while the merged class still scores AP 0.670 at recall 0.433.

**Item 2 result.** Adding the measured camera noise to the training split costs accuracy overall —
mAP 0.760 to 0.748, precision 0.705 to 0.662 — but produced the largest single-class gain of the
milestone, the power drill from 0.594 to **0.763**, seven times the per-class floor. The likely
reason for the losses is that the augmentation is *white* while real demosaiced noise is spatially
correlated, so at equal per-pixel variance it destroys far more fine texture than the real thing
does; the classes that lost are the ones that need fine texture to be told apart. **The next form
of that question is correlation, not amplitude.** The code is in place behind
`--sensor-noise`, so it costs one training run to retry with a correlated field.

**Item 4, specification, so it does not have to be re-derived.** Cropping the confident background
false positives shows what the detector actually fires on: a printed cardboard box, a wall power
outlet, and a sheet of white paper lying on the table. All box- and slab-shaped, none needing an
authored mesh. Our distractors differ from them in two ways that are both procedural fixes —
they carry a flat random tint where the real clutter is textured, and they are always at least
25 cm behind the object cluster, so the scene has no clutter *on the table* at all, which is what
the paper-called-a-wood-block case is. Reuse the six tabletop materials in
`Config/SyntheticWorkbench/surfaces_m7.json` for the distractors, and add flat objects on the
tabletop. Keep D-069's rule: an actor the mask pass does not render must never occlude a target,
so tabletop clutter must still sit further from the camera than every target.

**Item 3, where it stands.** `Tools/Python/synthetic_workbench/stable_poses.py` computes stable
resting orientations from mesh geometry and is verified against a cube (6 poses), a slab (2), a
rod (4 — the long sides, correctly refusing to stand it on end) and a sphere. What is NOT yet
done: the four oldest classes have no source OBJ on disk (`Data/Source/YCB/003_cracker_box` and
the other three are absent, only their normalized FBX survives), so vertices must be pulled from
the Editor with `unreal.ProceduralMeshLibrary.get_section_from_static_mesh`. Doing it that way for
all twenty-one is better anyway, because it measures the mesh frame the renderer actually uses.
`Config/SyntheticWorkbench/resting_poses_m7.json` currently holds output from the superseded
first attempt and must be regenerated before it is trusted.

The real resting orientations were measured from BOP ground truth for cross-checking, calibration
scenes only: most classes rest on a single axis with a tilt under 8 degrees, and different classes
use different axes — sugar box +X, power drill +Y, mug +Z — which is what the uniform three
orientations in `M7RestingOrientation` get wrong. That measurement is a **check**, not the source:
with one to three instances per class over six scenes it cannot be a distribution, and fitting the
generator to it would be fitting to the calibration population.

## State at the end of 6 August 2026 — supersedes every entry above

Current detector is **`detector_v9_clutter`**. All four items of the 5–6 August queue are done.

| | mAP@0.5 | precision | recall | false positives |
|---|---|---|---|---|
| v5, start of the day | 0.7604 | 0.7046 | 0.7687 | 701 |
| v8, per-class resting poses | 0.7786 | 0.7617 | 0.6524 | 444 |
| **v9, textured and tabletop clutter** | **0.7988** | **0.7791** | 0.6874 | 424 |

Per class against v5: `025_mug` **0.002 → 0.676**, `052_extra_large_clamp` 0.332 → 0.517,
`035_power_drill` 0.594 → 0.745, `061_foam_brick` 0.751 → 0.793. Against it, `051_large_clamp`
0.938 → 0.459. **The sealed test population has still never been read.**

**The measurement that should have existed from the start.** Two trainings on byte-identical data
with the same seed differ by mAP 0.004, precision 0.011, recall 0.008, and per-class AP by a median
of 0.009 with a p90 of 0.025 (E-020). Nothing smaller than that is a result. It cost one training
run and no engine time, and it was not taken until the fifth detector of this milestone.

**Three declared experiments, and what each actually taught.**

- *Sensor noise* (E-021, not adopted). The real photographs carry 5–13× our luma noise and 15–26×
  our Cb noise; E-014's contrary finding was one number over a quantity that varies with brightness
  and channel. Adding it as white noise costs mAP 0.012 but gains the power drill 0.168, the
  largest single-class move of the milestone. The likely reason for the losses is that real
  demosaiced noise is spatially correlated: at equal per-pixel variance, white noise destroys far
  more fine texture, and the classes that lost are those told apart by fine texture. **The next
  form of that question is correlation, not amplitude**, and the code is already behind
  `--sensor-noise`, so it costs one training run.
- *Resting poses* (E-022, E-023, adopted). Weighting by toppling energy alone treats upside-down as
  as likely as right-way-up; reserving half of appearances for the orientation the mesh is stored
  in fixed it. The mug's recovery from 0.002 says its failure was never about size or darkness.
- *Clutter* (E-024, adopted, rationale falsified). Background false positives went 211 to 207 —
  flat, against a declared 15% fall. What improved was detection, not background rejection, and
  **why is not established**.

**Where the remaining error is now.** Of 435 false positives, 213 sit on an annotated object under
the wrong label and 207 on background. The larger half is a labelling problem. Background stopped
being the dominant failure two runs ago, and the pose change — not the clutter change — is what cut
it, from 510 at v5 to 211.

**What to do next, in the order the measurements support.**

1. **The large clamp**, 0.938 → 0.459 and falling across both pose runs. It is *not* confused with
   its partner: not one of its 150 instances is called an extra-large clamp, and 84 of them get no
   confident detection against 5 at v5. The measurable cause is size — our large clamp renders at
   0.80 of the real median area and our extra-large at 1.25, so real instances of both fall in the
   gap between what the model was taught. This is a pose-weighting change for two classes and one
   run. **Merging the pair was measured and rejected**: it buys 0.033 of mAP while the merged class
   still scores AP 0.670 at recall 0.433 (E-023 correction, D-071's reasoning).
2. **Correlated sensor noise**, as above. One training run, no engine.
3. **Recall is 0.081 below v5** while precision is 0.075 above it. If the demonstrator wants both,
   the score threshold is the untouched lever — and it must be swept on the calibration population
   only, never on the sealed one.
4. `037_scissors` at 0.040 and `025_mug` at 0.676 are the two classes still far from the rest.
   Scissors are localised in 26 of 75 frames; that is a detection problem no appearance change has
   touched.
