# Handoff

## Current state — 2026-08-02

Milestone 6 is complete and evidence-backed. The project now measures sim-to-real performance on a frozen 900-image real YCB-V benchmark and compares paired narrow versus domain-randomized synthetic training. The accepted real manifest SHA-256 is `0A7B26268A1C9A0A6F8EC2B52152D97F5A5292C4FC8ED44345DE59E61CF44CDB`; it includes 1,498 target annotations and 75 target-empty images.

The accepted paired datasets are `Saved/SyntheticWorkbench/M6/narrow_control_v4` and `Saved/SyntheticWorkbench/M6/domain_randomized_v4`. Each has 1,000/200/200 images and 4,200 total annotations. Across all 1,400 corresponding frames, common metadata, exact instance masks, and visibility sidecars match; RGB differs in every pair. The cracker-box import was the only Nanite-enabled YCB mesh and caused session-dependent one-pixel mask boundaries. Nanite is now disabled on all five simple YCB meshes, with two independent cold/warm deterministic probes proving the correction.

The narrow checkpoint scores real mAP@0.5 `0.528276`, precision `0.279233`, and recall `0.583445`. Domain randomization v4 scores mAP@0.5 `0.523298`, precision `0.265620`, and recall `0.587450`. The policy therefore does not improve overall real mAP; it helps cracker box and tomato soup can but hurts sugar box and power drill. This measured negative overall result is accepted and documented instead of being tuned away on the real test set.

The next dataset iteration should address the user's cardinality observation: fixed three-object scenes are valid for the completed renderer A/B control but are not adequate deployment coverage. Add deterministic 0–5 object counts, target-empty negative training frames, balanced class exposure, and metrics grouped by target count. Keep this as a new version so the M6 comparison remains reproducible.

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
