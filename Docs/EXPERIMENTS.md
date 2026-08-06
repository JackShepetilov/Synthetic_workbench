# Experiment Log

## E-000 — Environment baseline

**Date:** 2026-07-21
**Status:** Completed inspection; no dataset experiment performed

### Evidence

- `Synthetic_workbench.uproject` exists with `EngineAssociation: 5.8` and a Runtime C++ module.
- Blank generated C++ module files exist under `Source/Synthetic_workbench/`.
- Unreal Editor process is running and the project log identifies UE 5.8 paths.
- Project-local `Plugins/VibeUE/VibeUE.uplugin` exists and targets UE 5.8.
- `.mcp.json` points to `http://127.0.0.1:8000/mcp`.
- Port 8000 is not listening; the current log mounts Toolset Registry and Python but does not mount VibeUE or Model Context Protocol.
- `Content/` contains no project assets at this baseline.
- The workspace was not a Git repository at inspection time.

### Interpretation

The project itself already exists and does not need GUI creation. The immediate blocker to editor automation is enabling/starting the native Unreal MCP stack and VibeUE, not project creation.

## E-000B — VibeUE build and MCP startup

**Date:** 2026-07-21
**Status:** Completed

### Evidence

- Explicitly enabled `ModelContextProtocol`, `EditorToolset`, and `VibeUE` in the `.uproject`.
- `Synthetic_workbenchEditor Win64 Development` build succeeded: 58/58 actions and `UnrealEditor-VibeUE.dll` linked.
- Fresh Editor log mounts all three plugins, starts the VibeUE module, registers 84 skills, and reports 49 discoverable toolsets after Editor Tools initialization.
- The first relaunch did not listen on port 8000 despite a project default for `bAutoStartServer`; the existing per-user config did not contain the new ModelContextProtocol section.

### Response

The required launch script now supplies `-ModelContextProtocolStartServer`. The relaunched Editor listened at `127.0.0.1:8000/mcp`; `execute_python_code`, discovery tools, and VibeUE toolsets were called successfully from that endpoint.

## E-001 — `003_cracker_box` import spike

**Status:** Completed; direct OBJ rejected and normalized FBX accepted

### Source evidence

- Official individual archive: `003_cracker_box_google_16k.tgz`, 11,434,893 bytes.
- SHA-256: `0F084B0212274700D416384B9BC290521257D2B15AB66F68768A6A22806226B6`.
- Source OBJ: 8,194 vertices and 16,384 faces; source bounds are 0.071800 × 0.164036 × 0.213437 metres.

### Direct OBJ result

- UE Interchange created one StaticMesh, one MaterialInstanceConstant, and one Texture2D.
- The material instance's `DiffuseColorMap` references the imported `texture_map` asset.
- UV0 contains 49,152 vertex instances / 16,384 triangles and lies 100% inside the unit square; the exported UV layout is visually coherent.
- Unreal bounds are 0.071800 × 0.164036 × 0.213437 **centimetres**, exactly 100× too small.
- Direct OBJ import is rejected.

### Normalized FBX result

- `Tools/Blender/normalize_ycb.py` imported metres explicitly, set a bottom-centre pivot, preserved one UV map/material, and exported an FBX with explicit units and axes.
- Blender reported 8,194 vertices, 16,384 polygons, and dimensions 0.071800 × 0.164036 × 0.213437 metres.
- Unreal reported bounds `7.180001 × 16.403601 × 21.343700 cm`, with minimum Z at 0 and one material slot.
- VibeUE asset capture and exported UV layout were visually inspected: the object is upright and textured, with coherent UVs and no obvious inverted faces.
- Evidence images are local under `Saved/SyntheticWorkbench/Evidence/`; source and normalized data remain ignored by Git.

## E-002 — Milestone 1 single-frame vertical slice

**Status:** Completed — 2026-07-21

### Implementation

- `ASWCaptureRig` coordinates 640×480 RGB, per-object silhouette captures, exact 24-bit ID composition, and metadata export for one frozen scene state.
- The test scene contains the accepted FBX cracker box, tabletop, fixed camera, key/sky lighting, and a camera-side fill light at intensity 75.
- External Python decodes IDs, derives inclusive `[x, y, width, height]` boxes from visible pixels, writes a diagnostic overlay/annotations file, and validates pairs, dimensions, registry IDs, visibility, and bounds.

### Evidence

- The capture implementation compiled successfully after the exact-ID compositor change (4/4 build actions).
- Final bundle: `frame_000000_rgb.png`, `frame_000000_mask.png`, and `frame_000000.json`, all keyed to seed 12345 and size 640×480.
- Mask pixel colours are exactly `[[0,0,0], [1,0,0]]`; decoded IDs are `[0,1]` with no mixed edge colours.
- Validator passed. Instance 1 has 7,571 visible pixels and bbox `[284,178,72,123]`, fully inside the image.
- Unit test for 24-bit decoding and inclusive bbox dimensions passed.
- Two separate capture calls with seed 12345 produced identical SHA-256 hashes for RGB, mask, and metadata.
- RGB lighting spike: fully clipped-pixel rates were 0.20% at intensity 75, 3.43% at 200, and 29.77% at 500. Intensity 75 was selected after visual inspection.
- The final RGB, overlay, imported asset, UV layout, and a VibeUE viewport capture were visually inspected. Local evidence is under `Saved/SyntheticWorkbench/`.

### Known limitation

The M1 scene is deliberately fixed: the explicit seed is recorded and repeatable but does not yet sample scene parameters. Multi-frame seed-driven randomization and the ten-frame smoke test are the next milestone. The initial photometric choice was later rejected and replaced by E-003.

## E-003 — RGB photometric and cold-start quality correction

**Date:** 2026-07-21  
**Status:** Completed

### Problem

The first accepted RGB used auto exposure and TSR at 71% screen percentage. It looked overexposed and soft. The whole-frame clipping heuristic hid object-local damage. On a cold level load, RGB could also omit the object or render a grey fallback material while the independently generated mask remained correct.

### Accepted capture policy

- `FinalColorLDR`, manual exposure, exposure compensation 0 EV.
- Full target resolution through `bIgnoreScreenPercentage`; temporal AA disabled and spatial FXAA retained.
- Motion blur, depth of field, bloom, lens flare, and eye adaptation disabled.
- Fixed neutral fill: intensity 15, source radius 10 cm, soft source radius 5 cm, attenuation radius 300 cm.
- Registered materials call `EnsureIsComplete`, request full mip residency, wait up to five seconds for streaming, and receive two unrecorded warm-up passes.

### Evidence

- Final C++ build succeeded: 4/4 actions.
- Cold-first generation took 1,931 ms; the immediately repeated warm capture took 46.6 ms.
- Cold-first and repeat RGB, mask, and metadata SHA-256 hashes match exactly.
- Accepted object ROI: luminance p01/p50/p99 `29.506 / 171.243 / 224.643`, white clipping `0%`, black clipping `0%`, Laplacian variance `2419.12`, mask-boundary luminance contrast `42.133`.
- Previous overexposed image is now automatically rejected: white clipping `8.1%` exceeds the 2% gate.
- Grey fallback image is now automatically rejected: Laplacian variance `77.009` is below the 250 gate.
- The accepted RGB, overlay, and VibeUE viewport capture were visually inspected under `Saved/SyntheticWorkbench/Evidence/`.

### Interpretation

Geometric correctness and photometric usefulness require separate validation. Exact masks protect annotations, while ROI clipping, texture sharpness, and mask-boundary contrast protect the ML input. Current thresholds are deliberately conservative for the single textured object and must become scale/class-aware before all five objects are accepted.

## E-004 — RGB blur diagnosis

**Date:** 2026-07-21  
**Status:** Completed

### Diagnosis

- The imported texture is 4096×4096, has LOD bias 0, no maximum-size clamp, and valid UVs; source texture resolution was not the bottleneck.
- The live `RgbCapture` has depth of field explicitly disabled. Its inspected post-process state reports `override_depth_of_field_enabled=True`, `depth_of_field_enabled=False`, focal distance 0, depth-of-field scale 0, post-process blend weight 0, and no Camera or PostProcess actor in the level.
- At the same pose, disabling FXAA increased interior Laplacian variance from `2419.12` to `4355`, proving that the spatial AA pass was the primary avoidable softening stage.
- The original object occupied only `72×123` pixels. Moving the capture rig closer increased visible support to `115×190` pixels; fine package text remains bounded by the required 640×480 output resolution.

### Accepted result

- RGB capture uses native 640×480 rendering with anti-aliasing, temporal accumulation, depth of field, motion blur, bloom, and lens flares disabled.
- Camera pose is `(42, -55, 34) cm`, aimed at `(0, 0, 10) cm`, with 60-degree horizontal FOV.
- Validator passed with bbox `[264,146,115,190]`, 18,383 visible pixels, zero white/black clipping, interior Laplacian variance `1898.029`, and mask-boundary contrast `42.277`.
- An immediate repeat with seed 12345 matched SHA-256 for RGB, mask, and metadata; both Python validation regression tests passed.
- Final RGB and overlay are stored locally under `Saved/SyntheticWorkbench/BlurFix/final_noaa_nofocus/`.

## E-005 — Anti-aliasing correction

**Date:** 2026-07-21  
**Status:** Completed

### Problem and rejected candidate

The no-AA reference preserved texture detail but produced visibly poor geometric edges and a noisy soft shadow. UE's standard TAA smoothed the image and passed validation, but consecutive captures of the same frozen scene produced different RGB SHA-256 hashes because temporal jitter/history remained render state. It was rejected for the deterministic generator baseline.

### Accepted result

- RGB renders internally at 1280×960 with temporal and engine post-process AA disabled.
- Unreal ImageCore downsamples in gamma-correct space with the Cubic Mitchell filter to the required 640×480 PNG.
- The exact instance mask remains a separate unfiltered 640×480 data product.
- Two consecutive seed-12345 bundles matched SHA-256 for RGB, mask, and metadata.
- Both clean bundles passed validation with bbox `[264,146,115,190]`, zero white/black clipping, Laplacian variance `2626.969`, and boundary contrast `36.541`.
- Measured generation time was 244.98 ms for the first capture and 65.11 ms for the warm repeat.

## E-006 — Details-panel operator workflow

**Date:** 2026-07-21
**Status:** Completed

### Implementation

- `ASWCaptureRig` exposes seed/output inputs, no-overwrite and viewport-source toggles, read-only last output/status fields, and seven zero-argument `CallInEditor` actions.
- `Capture + Validate` calls the established synchronized C++ capture and then launches `Tools/Python/validate_frame.py`; no annotation logic is duplicated in Unreal UI code.
- Relative output paths resolve against the project directory. Repeated captures allocate the first unused numeric shot directory.
- Interactive capture synchronizes actor location, rotation, and horizontal FOV from the active level viewport. Pilot/eject buttons use `ULevelEditorSubsystem`.

### Evidence

- UnrealHeaderTool and the initial editor target build passed: 5/5 actions. The viewport-source correction then passed a strict 4/4 rebuild.
- Live Python reflection exposed the capture, validation, folder, viewport-sync, pilot, and stop-piloting methods.
- Invoking the main action with seed 12345 produced RGB, mask, metadata, overlay, and annotations under `Saved/SyntheticWorkbench/OperatorUI/smoke_001`.
- Independent validation passed at 640×480 with IDs `[0,1]`, visible bbox `[264,146,115,190]`, and 18,376 visible instance pixels.
- Two consecutive calls from the same `shot_001` base produced distinct validated `shot_001` and `shot_002` directories.
- In the viewport test, the rig was deliberately displaced before capture. Capture restored it to viewport location `(42,-55,34)`, copied rotation, recorded viewport HFOV `67` in metadata, and passed validation.
- `Pilot Capture Rig` made `SW_M1_CaptureRig` the reported pilot actor; `Stop Piloting` returned the pilot actor to `None`.
- Both Python regression tests passed. Unreal reported the persisted output field as `Saved/SyntheticWorkbench/Manual/shot_001` and no dirty content packages after save.

## E-007 — Deterministic ten-frame smoke test

**Date:** 2026-07-21
**Status:** Completed

### Implementation

- C++ derives a random-access `frame_seed` from base seed plus frame index and samples bounded object pose, orbit camera/FOV, and fill intensity with a fresh `FRandomStream` per frame.
- Batch capture allocates append-only run directories, restores the pre-run scene through scope-exit guards, writes `frame_000000` through `frame_000009`, and records timings only in `run_manifest.json`.
- External Python validates manifest identity/order, seed derivation, sampled bounds, visibility, all frame bundles, and optional deterministic comparison of metadata/RGB/mask SHA-256 hashes.

### Rejected attempts and diagnosis

- Initial pairs validated individually but some RGB hashes differed while masks matched. Frame metadata also differed by one last decimal because it re-read actor transforms after application; metadata now serializes the sampled values directly.
- Disabling MegaLights, Lumen GI/reflections, AO, and resetting camera-cut state removed hidden renderer features but did not eliminate the repeatable shadow-region difference.
- Pixel localization showed the mismatch outside the visible object bbox in the secondary fill shadow. The fill was `Stationary`, intensity-randomized, and shadow-casting. Making it `Movable` and shadowless removed the state leak; the key retains the single intentional shadow.
- `BuildAndLaunchGame.ps1` and direct `Build.bat` both invoked the machine's failing bundled `dotnet` launcher and produced a GUI exception before a fresh UBT log. They must not be used. Because the final change was `.cpp`-only and existing UHT/build response files were current, MSVC compiled and linked the module directly with exit code 0; the loaded DLL timestamp/content and new metadata fields proved the new binary was active.

### Accepted evidence

- `run_0007` and `run_0008` each contain ten valid synchronized frames at 640x480.
- All 30 deterministic products (10 metadata, 10 RGB, 10 masks) match byte-for-byte across the two runs.
- Visible support ranges from 12,461 to 27,075 pixels; every bbox is in bounds and derived from the exact mask.
- Generation timing: run 7 = 1,396.471 ms total / 139.647 ms mean; run 8 = 1,392.636 ms total / 139.264 ms mean.
- Three representative overlays were visually inspected. The box is textured and sharp, the visible-pixel boxes align, and lighting has one readable shadow without a competing fill shadow.
- Five Python regression tests passed; Python bytecode compilation and `git diff --check` passed.

## E-008 — Five-class multi-object COCO vertical slice

**Date:** 2026-07-21
**Status:** Completed

### Implementation

- Downloaded the official YCB `google_16k` model archives for `004_sugar_box`, `005_tomato_soup_can`, `006_mustard_bottle`, and `035_power_drill`; recorded archive SHA-256 values in the import manifest.
- Reused the accepted Blender normalizer, then imported FBX/material/texture assets idempotently through the active Unreal Editor.
- Extended the capture registry to five stable classes. Each frame deterministically activates three classes and records the active transforms and placement policy.
- Added occlusion-aware per-target silhouette rendering, schema-2 run validation, and COCO export with visible mask boxes and areas.

### Rejected attempts and diagnosis

- The first multi-object compositor wrote every silhouette with the final instance ID. GPU flushing did not change that semantic result.
- A high foreground threshold then produced empty masks, proving the per-pass dynamic material parameter remained at the parent material's low red default.
- Saved white/black material instances initially also inherited the parent because their override checkbox was disabled. Enabling the parameter override through `MaterialInstanceTools` produced correct three-ID masks without another C++ change.
- The original 2% black-clipping rejection was invalid for the black rubber body of the power drill and one dark sugar-box face. Visual evidence plus high median/p99 luminance proved exposure was valid; validation now rejects near-total darkness rather than natural black texture content.

### Accepted evidence

- `run_0014` and `run_0015`: 10/10 frames valid, three objects per frame, observed classes `[1,2,3,4,5]`.
- Deterministic comparison: metadata, RGB, and mask are byte-identical for all ten corresponding frames; zero mismatches.
- `run_0014` timing: 1,221.599 ms total, 122.160 ms mean, 85.525 ms minimum, 266.979 ms maximum.
- COCO export: 10 images, 30 annotations, 5 categories for each run.
- Representative overlays for frames 0 and 2 were visually inspected; boxes tightly follow visible cracker/sugar/soup and drill/mustard/soup masks.
- Eight Python tests pass.

## E-009 — Manual off-screen-object regression

**Date:** 2026-07-21
**Status:** Completed

The user composed a manual frame with five active registry entries but no visible mustard-bottle pixels. The original frame validator stopped before writing an overlay. `shot_007` proved that active scene membership and visible annotation membership must be separate. The corrected validator reports instance 4 in `invisible_instance_ids`, validates and annotates visible IDs 1/2/3/5, and writes the overlay. Batch validation still requires all three sampled objects to be visible. Nine Python regression tests pass, including a synthetic active-but-offscreen case.

## E-010 — Controlled occlusion and narrow-workbench pilot

**Date:** 2026-07-22
**Status:** Completed

### Implementation

- Added three deterministic placement profiles, depth lanes, and per-instance visible/amodal silhouette measurement.
- Added visibility sidecars, exact consistency checks, a 1,000-pixel minimum, a 70% maximum occlusion gate, run histograms, and COCO audit fields.
- Added a saved procedural narrow-render workbench material and standalone compiled white/black mask materials.
- Extended cold-start readiness from labeled objects to all visible scene meshes.
- Quantized serialized vectors/rotators to `1e-6` for semantic byte reproducibility.

### Rejected attempts and diagnosis

- Spacings 7/9 cm produced rare 82–88% occlusion and as few as 375 visible pixels. The images showed small boxes almost completely hidden behind the cracker box.
- Spacings 13/15 cm passed but reduced the distribution to only two 10–35% cases and no hard cases.
- Spacings 10/12 cm produced useful overlap, but frame 44 had 917 pixels, just below the 1,000-pixel gate. Raising only hard spacing to 12.75 cm retained 48.28% occlusion with 1,176 visible pixels.
- Two otherwise identical runs initially differed in every metadata JSON only at `~1e-14` pitch/roll values from quaternion conversion. `1e-6` serialization quantization restored exact hashes while RGB/mask were already identical.
- The workbench asset reference persisted across restart but rendered grey because only labeled-object materials were warmed. Scene-wide material completion made the first cold frame render the intended wood.

### Accepted evidence

- Final DLL SHA-256: `49C25932A951451CA07E4B0A8EC20AF7B5C43053A9C12B2EA7B9BE683DB16C1C`.
- `accepted_cold_001`: valid first capture after restart, three mask peaks at 255, minimum 3,862 visible pixels, and visually confirmed wood surface.
- `accepted_050_a` and `accepted_050_b`: 50/50 valid frames each, 150 visible annotations, five categories, and zero deterministic mismatches across metadata/RGB/mask/visibility.
- Occlusion histogram per run: 137 low, 11 medium, 2 hard, 0 severe; placement frames 17/17/16.
- Generation time: run A 4,205.987 ms total / 84.120 ms mean; run B 4,229.536 ms total / 84.591 ms mean.
- Low, medium (42.89%), and hard (48.28%) overlays were visually inspected on the persisted wood workbench.
- Eleven external Python regression tests pass.

## E-011 — Frozen synthetic splits and first detector baseline

**Date:** 2026-07-25
**Status:** Completed

### Implementation

- Added a versioned split config with base seeds 510001/520001/530001 and collision auditing.
- Added idempotent Unreal batch orchestration, full multi-split validation/COCO export, a torchvision COCO dataset, Faster R-CNN training, direct AP@0.5 metrics, plots, and prediction overlays.
- Added an engine-only safe lifecycle script and exercised three autonomous Editor start/stop cycles.
- Downloaded the official torchvision checkpoint into ignored project-local cache; its SHA-256 is `907EA3F91FF92242BC1BAEA8049276A3E76BCA48CE7560BD268CC029F37977B5`.

### Rejected attempts and diagnosis

- Placement v2 (18/10/12.75 cm) passed the 50-frame M4 pilot but failed at scale: 16 sugar-box instances in medium scenes exceeded 70% occlusion; the worst was 94.52% occluded with 219 visible pixels.
- Placement v3 raised medium spacing to 12.75 cm and removed those failures, but validation frame 149 had 989 visible sugar-box pixels in the hard profile.
- Placement v4 raised only hard spacing to 13.5 cm. All planned seeds then passed with minimum 1,199 pixels and maximum 60.05% occlusion.
- The first report aggregation used the nonexistent key `overlay_path`; the established frame validator returns `overlay`. No dataset regeneration was needed.
- RGB gates at 2% white clipping and 250 Laplacian variance falsely rejected printed cracker-box whites and smooth mustard views. Calibration across 900 pilot objects and 4,200 generated objects justified 4%/100 while keeping the independent boundary gate.
- Running the compile response file from `Engine/Binaries` could not resolve `CoreMinimal.h`. The response file's relative paths prove its intended working directory is `Engine/Source`; compile and link then exited 0.
- Long Unreal Python calls returned MCP transport timeouts after work completed. Completion was never inferred from the timeout response; exact file counts and complete manifests were checked before validation.

### Accepted evidence

- Dataset config SHA-256: `73086563866fb4fba61257e53656ff6cd737db5bccf99e91d8af2de8535b7ba9`.
- `narrow_v3`: 1,000/200/200 images, 4,200 annotations, five classes, full validation and COCO export.
- Generation time: 229,328.374 ms total / 163.806 ms mean.
- Occlusion bands: 4,015 low, 157 medium, 27 hard, one 60.05% sample; none exceeds 70%.
- Sixteen Python regression tests pass.
- Real CUDA batch-4 training step passed at 317 MB peak allocation.
- Best checkpoint: epoch 1, SHA-256 `94493996FDF5267CC9F6C6AF2F29024A0B40A4009A583C4A29A36FBE0F3210F7`.
- Synthetic test: mAP@0.5 1.000, precision 0.996678, recall 1.000, per-class AP@0.5 1.000, 600 TP / 2 FP / 0 FN.
- Inference mean/median/p95: 14.732/14.926/15.795 ms/image on RTX 4050.
- Final Unreal module SHA-256: `BF8EE76005580BB9530C016C16F2D17CF64A03C4A2C2198CD9B3A22C010D9033`.

## E-012 — Frozen real evaluation and paired domain-randomized comparison

**Date:** 2026-08-02
**Status:** Completed

### Implementation

- Froze all 900 official BOP19 YCB-V keyframes from 12 real scenes before inference. The manifest contains 1,498 target annotations and 75 target-empty frames; every evaluation box is recomputed from an official visible-instance mask.
- Built paired `narrow_v1` and `domain_randomized_v4` datasets with identical seeds 510001/520001/530001, 1,000/200/200 images, three active objects, camera/object transforms, instance masks, visibility sidecars, and mask-derived COCO labels.
- Randomized only deterministic photometric formation: white balance/tint, saturation, contrast, gamma, movable fill colour/intensity, and transient table roughness.
- Trained two COCO-initialized Faster R-CNN MobileNetV3-320-FPN detectors with the same seed, optimizer, eight epochs, batch sizes, threshold, and validation-only checkpoint selection.
- Evaluated both frozen checkpoints on the same real manifest without threshold tuning or real-image fine-tuning, then generated representative/failure overlays and a per-class comparison plot.

### Rejected attempts and diagnosis

- Domain v1 scored real mAP@0.5 `0.576122` but used different geometry seeds, so the apparent gain is rejected as confounded.
- Domain v2/v3 and the first v4 full run exposed cold/warm mask-boundary instability. Exact audit localized 24,908 differing train pixels primarily to the cracker box; 161/3,000 object boxes shifted by one pixel.
- Live asset inspection proved only `SM_003_CrackerBox` had Nanite enabled. Disabling it through Unreal's `StaticMeshEditorSubsystem`, saving, cold-reloading, and repeating independent probes restored byte-exact masks. All five accepted YCB meshes now use the same non-Nanite raster path.
- One overlong 1,600-frame Editor session ended with `DXGI_ERROR_DEVICE_RESET`. The incomplete 214-frame run was preserved as rejected evidence. Accepted generation uses bounded sessions with normal MCP save/quit and safe direct restarts.
- Long `execute_python_code` calls can return an MCP 30-second timeout after Unreal completes the synchronous UFunction. Completion is accepted only from complete manifests, file counts, logs, and external validation—not the transport label.

### Accepted dataset evidence

- Narrow config SHA-256: `188E37A6627684030927B131D0E7CF1C3656E85E14C208812111A03CFF619799`.
- Domain config SHA-256: `3C203E96D196AC708C56D2B16CF30EE40DB3CEC73DEFEDFD5461787CFCC533B9`.
- Each renderer contains 1,000/200/200 images and 3,000/600/600 annotations across five classes.
- Pair audits: 1,400/1,400 common metadata matches, exact mask matches, and exact visibility matches; RGB differs in 1,400/1,400 pairs.
- Narrow generation: 134,564.961 ms total / 96.118 ms mean. Domain generation: 126,184.844 ms total / 90.132 ms mean.
- Two independent 10-frame post-fix cold/warm runs are byte-identical within each renderer and exact across paired masks.

### Training and real evaluation evidence

- Narrow checkpoint SHA-256 `B769607704E139F02111C81C398914E5D1473DEAF57919B7BFA78FF0266E23D8`; best epoch 1; synthetic test mAP@0.5 `1.000`, precision `0.996678`, recall `1.000`.
- Domain checkpoint SHA-256 `BD934509C5FEBAFCD4C9D182B016B1C148FDFBB6F974AE6EC1A5A975F4DBDF2F`; best epoch 6; synthetic test mAP@0.5 `1.000`, precision `0.998336`, recall `1.000`.
- Frozen real manifest SHA-256: `0A7B26268A1C9A0A6F8EC2B52152D97F5A5292C4FC8ED44345DE59E61CF44CDB`.
- Narrow real: mAP@0.5 `0.528276`, precision `0.279233`, recall `0.583445`, 874 TP / 2,256 FP / 624 FN, mean inference `14.089 ms/image`.
- Domain real: mAP@0.5 `0.523298`, precision `0.265620`, recall `0.587450`, 880 TP / 2,433 FP / 618 FN, mean inference `13.888 ms/image`.
- Domain deltas: mAP `-0.004978`, precision `-0.013613`, recall `+0.004005`. Per-class AP deltas: cracker `+0.025611`, sugar `-0.110452`, soup `+0.094506`, mustard `-0.002078`, drill `-0.032478`.
- Visual inspection confirms the measured domain gap: real mugs/cans/tools receive confident wrong YCB labels, especially under clutter, noise, and overexposure. The comparison plot correctly reflects mixed per-class effects.
- CUDA warns that ROI Align backward has no deterministic implementation in this build. Seed, data order, initialization, and budget are controlled, but training is not claimed byte-deterministic.

## E-013 — Independent reproduction of the M6 rejection, failure attribution, and the M7 gate

**Date:** 2026-08-02
**Status:** Completed; no Unreal session used

### Independent reproduction (prerequisite, not a formality)

A throwaway script re-implemented IoU, greedy score-ordered matching, and all-points
interpolated AP without importing `detection_metrics`, then recomputed everything from
`real_bop19/manifest.json` and the stored `real_predictions.json`.

- Narrow: mAP@0.5 `0.528276`, precision `0.279233`, recall `0.583445`, 874 TP / 2,256 FP / 624 FN. All five per-class AP values match to six decimals.
- Domain v4: mAP@0.5 `0.523298`, precision `0.265620`, recall `0.587450`, 880 TP / 2,433 FP / 618 FN. All five per-class AP values match.
- Overlay audit: the `representative` group's 24 frames give 1 clean / 14 mixed / 9 failed and aggregate `22 TP / 62 FP / 18 FN` over 40 ground-truth objects and 84 predictions. Its recorded selection rule is `uniform_manifest_index`.
- The two user-inspected frames reproduce exactly: `scene_000051_frame_001528` is `1 TP / 4 FP / 1 FN`, `scene_000058_frame_000603` is `0 TP / 4 FP / 1 FN`, and `scene_000050_frame_001263` is `3 TP / 2 FP / 1 FN`.
- Target-empty behaviour reproduces: 75/75 frames emit a detection, 252 false detections, 3.36 per empty image.
- Training distribution reproduces: 2,862 / 114 / 24 annotations in the low / medium / hard occlusion bands, exactly 95.4% low, all 1,000 train frames carry exactly three targets, zero target-empty frames, and per-class support is exactly 600 each.

Every claim in the handoff rejection is therefore established, not assumed.

### New attribution obtained from the diagnostic slices

- False-positive cause, narrow: `background` 1,752, `wrong_class` 254, `fragment` 223, `duplicate` 27. Background is 77.7% — the detector fires on objects it was never shown and never taught to reject.
- Precision by ground-truth target count, narrow: 0 targets `0.0000` (252 FP over 75 frames), 1 target `0.1823`, 2 targets `0.2269`, 3 targets `0.5042`, 4+ targets `0.5672`. Predictions per image stay near three regardless of content. This is the cardinality prior, measured rather than asserted.
- Frame-quality census, narrow: of 825 target-bearing frames only **18** are fully clean; 585 are mixed and 222 contain no true positive. Domain v4 is worse at **1** clean frame.
- Recall by annotated visibility is confounded by class and was corrected: the 25–50% band reads recall `0.9744` only because 38 of its 39 instances are cracker box; the 0–25% band is 21 tomato soup cans from one scene. Per-class breakdown is now part of the band result.

### Real benchmark split

`Config/SyntheticWorkbench/real_split_m7.json` splits the frozen 900 images by scene into
413 calibration and 487 sealed images. Both cover all five classes and contain
target-empty frames; the union reproduces the source manifest exactly; image identifiers
are disjoint. Calibration manifest SHA-256 `072D1FA29EBFF6D2EF2B7ACFF0C325DE1A448AF4CCE6C50308030AD44237C853`,
sealed SHA-256 `0C3D40205203069FC6B917FC0863EDE9C2374BA49D9BB019C9CD0667EE4A513C`,
plan SHA-256 `56D9B7AA298C5EE5F1655D6062C9D33DD066B31AB7E39BAA920742118506D2F4`.

Scene 48 is the declared exception, split into contiguous halves by frame id because it
holds all 75 target-empty frames and both populations must be able to measure them.

### The gate was validated by rejecting a known-bad model

On the calibration population the narrow checkpoint scores mAP@0.5 `0.657241`, precision
`0.333108`, recall `0.599028`, worst-class AP `0.209268`, 3.4474 false detections per
target-empty frame, clean-frame rate `0.008`, and background share `0.698075`.

The pre-declared gate fails five of seven criteria and the CLI exits non-zero. **mAP and
recall pass.** The one number a portfolio would normally quote is the number that would
have admitted a model already known to be unusable — and it is 0.13 higher on the
calibration half than on the full set purely because of population composition.

The dataset audit was validated the same way: the M6 training split fails against
`dataset_spec_m7.json` on fourteen named counts covering all six target-count quotas,
three occlusion bands, and all five classes.

### Evidence

- `Saved/SyntheticWorkbench/M6/diagnosis/narrow_control_v4` and `.../domain_randomized_v4` — full diagnosis, per-frame table, and five honestly named overlay groups (60 and 49 overlays rendered).
- `Saved/SyntheticWorkbench/M7/real_split` — both frozen sub-manifests and the plan.
- `Saved/SyntheticWorkbench/M7/diagnosis/narrow_control_v4_calibration` — calibration diagnosis and `gate.json`.
- `Docs/M7_SPECIFICATION.md` — the specification and gate, written before any M7 generation.
- 81 external Python regression tests pass; all new modules byte-compile; `git diff --check` is clean.

### Not done, and why

No Unreal work was attempted. The M7 scene sampler, distractor placement, and generation
all require the Editor, which is closed and whose MCP endpoint is offline. The handoff
explicitly requires turning the findings into tests and a specification first; that is
what this experiment covers.

## E-014 — Where the false positives land, and how poses were sampled

**Date:** 2026-08-02
**Status:** Completed; no Unreal session used

### Question

E-013 established that 1,752 of 2,256 narrow false positives are `background` — they
overlap nothing annotated. But the frozen manifest annotates five of the twenty-one
YCB-V objects, so "background" cannot distinguish a detection on an empty table from a
detection on a real pitcher that was never labelled. That distinction decides whether the
fix is more classes, unlabelled hard negatives, or more background variety.

BOP ships ground truth for all twenty-one objects in these scenes. `false_positive_provenance.py`
reads it and separates the two.

### Result

| Where the false positive lands | Narrow | Domain v4 |
|---|---:|---:|
| On a real but **unlabelled** YCB object | 1,337 (59.3%) | 1,415 (58.2%) |
| On nothing annotated at all | 638 (28.3%) | 747 (30.7%) |
| On one of the five registered objects (duplicate / fragment / wrong class) | 281 (12.5%) | 271 (11.1%) |

The confusions are shape-plausible rather than random, which is the strongest evidence
that the detector is a competent shape generalizer with no permitted way to abstain:

| Real object | Predicted as | Narrow count |
|---|---|---:|
| `019_pitcher_base` | 003_cracker_box | 223 |
| `007_tuna_fish_can` | 005_tomato_soup_can | 221 |
| `021_bleach_cleanser` | 006_mustard_bottle | 182 |
| `002_master_chef_can` | 005_tomato_soup_can | 135 |
| `052_extra_large_clamp` | 035_power_drill | 75 |
| `011_banana` | 035_power_drill | 45 |

The four objects attracting the most false detections are `002_master_chef_can` (254),
`007_tuna_fish_can` (232), `019_pitcher_base` (229) and `021_bleach_cleanser` (226).

### Pose sampling

Source inspection of `SWCaptureRig.cpp` shows the sampler writes

```
Sample.ObjectRotation = FRotator(BaseObjectRotation.Pitch,
                                 Stream.FRandRange(YawMin, YawMax),
                                 BaseObjectRotation.Roll);
```

Only yaw varies. Pitch and roll are frozen at the level's base value, so across all
1,000 training frames every object is rendered in a single resting orientation and merely
spun about the vertical axis. This is a direct, unglamorous explanation for real power
drill AP `0.131918` and recall `0.2215`: in real YCB-V the drill stands, lies on its side,
and points at the camera.

### Real-benchmark structure measured for the M7 design

| Protocol | Objects per frame | Mean | Frames with zero |
|---|---|---:|---:|
| Five-class (frozen manifest) | 0–4 | 1.66 | 75 (8.3%) |
| All twenty-one objects | 3–6 | 4.58 | **0** |

Scene 48 carries exactly five objects in every frame, none of them registered. Under a
21-class protocol the benchmark therefore contains no target-empty frame at all, which is
why the five-class protocol has to remain the gating one.

Per-object coverage across the frozen split shows that a full 21-class evaluation is
structurally impossible: five objects appear in exactly one scene of the twelve, so a
scene-disjoint split can never place them in both populations. Eight of twenty-one are
absent from one population — pudding box, gelatin box, potted meat can, bowl and wood
block have no calibration support; banana, scissors and foam brick have no sealed support.

### Consequence

The measurement reorders the M7 priorities. Registering all twenty-one objects as classes
addresses 59.3% of the false positives directly; scene-size variety addresses the
cardinality prior; pose variety addresses the recall failures; further photometric
randomization addresses nothing, since `domain_randomized_v4` already varied white
balance, saturation, contrast, gamma, fill colour and table roughness for a measured
mAP change of `-0.004978`.

### Evidence

- `Saved/SyntheticWorkbench/M6/diagnosis/narrow_control_v4/false_positive_provenance.json`
- `Saved/SyntheticWorkbench/M6/diagnosis/domain_randomized_v4/false_positive_provenance.json`
- `Config/SyntheticWorkbench/ycbv_object_catalog.json` — the 21-object catalog; its five
  pre-M7 assignments cross-check against `real_evaluation_m6.json`.
- Nine regression tests cover the provenance module, including that a detection on an
  unlabelled object is not reported as background and that a detection on empty space is.

## E-015 — M7 scene composition, placement tuning, and a repair pass that never ran

**Date:** 2026-08-03
**Status:** Composition accepted; occlusion quotas met except one instance; traced repair rejected

### Composition: two implementations agree

`composition_plan.py` is a readable Python reference for the declared `(total, primary)`
pattern and the class assignment; `SWCaptureRig.cpp` implements the same thing in the
generator. Across **twenty pilot runs** the realized composition matched the reference
frame for frame, class for class, with zero mismatches. 60 frames produce exactly 279
instances, three full periods of 93.

Balance is exact rather than statistical because classes are issued from one continuous
cyclic walk, and random access survives because the walk position is computed in closed
form from the periodic pattern: `cursor(i) = (i / period) * per_period + prefix[i % period]`.
Over 3,000 train frames each primary class receives exactly 990 instances and secondary
classes differ by at most one.

### Placement: what actually moved the numbers

| Change | 0–10% ≤0.60 | 10–35% ≥0.20 | 35–70% ≥0.08 | >70% =0 |
|---|---:|---:|---:|---:|
| single row, as in M6 | 0.466 | 0.194 | 0.183 | 0.158 |
| deeper rows | 0.509 | 0.172 | 0.186 | 0.133 |
| **grid ordered by measured height** | 0.599 | 0.233 | 0.129 | 0.039 |
| staggered rows | 0.624 | 0.237 | 0.108 | 0.032 |
| raised camera | 0.717 | 0.161 | 0.090 | 0.032 |
| **tighter lateral spacing 11/8/5.5 cm** | **0.430** | **0.330** | **0.237** | **0.004** |

Two findings drove this. A single row does not scale: M6's per-rank depth offset reached
66 cm at seven objects and pushed an object behind a camera standing 62–78 cm away, which
produced `Amodal silhouette is black for instance 4`. And spacing cannot fix burial at
this camera elevation — about 20 degrees, at which a 21 cm object occludes roughly 58 cm
behind it while the depth budget that keeps a scene in frame is 28 cm. Ordering objects
by their measured post-rotation height, shortest to the front row, is what removed most
total occlusions; row stagger was measured and rejected because it traded 0.7 points of
severe occlusion for breaking the 0–10% ceiling.

### The traced repair pass: rejected

A placement-time repair was built to guarantee the severe band. First it predicted
occlusion from projected bounding boxes. That could not converge: a box is not a
silhouette, its error is roughly ±0.1, and the corridor between the 0.60 low-band ceiling
and the 0.70 occlusion ceiling is also 0.1. Tuning the threshold oscillated across four
attempts — 0.55, 0.78, 0.74 — fixing one wall while breaking the other.

It was then rebuilt on ray casts against the mesh triangles, which is the same definition
the capture uses. A probe confirmed the approach was sound in principle: a complex trace
returned `face_index 5900` of the 16,384-triangle cracker box, so per-triangle collision
is genuinely available.

**The rebuilt pass never executed.** Diagnostic logging showed `amodal_samples = 0` for
every object in every frame: no ray ever hit its target. A direct trace from the camera to
an object's bounds centre, with no screen mathematics involved, also missed, through both
`ActorLineTraceSingle` and `UWorld::LineTraceSingleByChannel`. Flushing deferred component
transform updates did not change it. The same query issued from editor Python succeeds.

This matters beyond the bug: **the band improvements had been attributed to the repair and
were actually produced by the lateral spacing change.** The numbers were real and the
explanation was wrong. Only the log caught it — the metrics themselves looked like
success. The pass was removed rather than left disabled, because dead code that looks
functional is what made the wrong change look effective. Removing it reproduced the
distribution bit for bit and cut generation from 174.7 to 113.78 ms per frame.

### Accepted state

- Occlusion bands: 0.430 / 0.330 / 0.237, all inside quota with margin.
- One instance of 279 (0.36%) exceeds the 70% ceiling at 0.7754 and is **not** resolved.
- Absolute visibility floor passes at 240 pixels; the relative floor fails on that same
  instance, which is the same constraint stated twice rather than a second defect.
- Generation cost 113.78 ms per frame; 4,200 frames is about eight minutes.
- Editor shutdown crashes in `UnrealEditor-StaticMeshEditor.dll` with an access violation
  after the save is confirmed. Not project code; likely related to changing Nanite
  settings through the mesh editor subsystem. No data loss observed.

### Not done

The remaining instance needs either a working placement-time measurement or an explicit,
recorded decision to accept a small severe share. The quota in
`dataset_spec_m7.json` is deliberately left at zero so the failure stays visible.

## E-016 — M7 backdrop photograph batch

**Date:** 2026-08-03
**Status:** Completed; no Unreal session used

Generated the twenty ordinary-interior backdrop photographs specified by the then-current
earlier version of `Data/Source/Textures/Backdrops/BRIEF.md`, with one built-in
image-generation call per scene. Every accepted image was visually checked for people,
the twenty-one forbidden YCB-V object classes, text overlays, logos, watermarks, and
room-scale framing. The brief was later revised to preserve these twenty and request a
separate foreground-free batch; see E-017.

The generator returned exact 4:3, 24-bit RGB sources at 1448×1086. The accepted sources
were resampled once with high-quality bicubic filtering to the required 1536×1152 and
written as `backdrop_01.png` through `backdrop_20.png`. Read-back validation confirms all
twenty files are 1536×1152 `Format24bppRgb` PNGs with no alpha channel.

Two scene-12 generations were rejected because their pinned papers contained visible
generated writing. A targeted edit blanked every paper, binder label, and book surface
without changing the room, framing, or lighting; only that corrected result was promoted.
The first local resize invocation also failed before creating any destination file because
the Windows bitmap constructor received the pixel-format argument incorrectly. The
corrected constructor completed all twenty outputs, after which the full batch passed
read-back validation.

Accepted local evidence:
`Data/Source/Textures/Backdrops/backdrop_01.png` through
`Data/Source/Textures/Backdrops/backdrop_20.png`.

## E-017 — Foreground-free M7 backdrop extension

**Date:** 2026-08-04
**Status:** Completed; no Unreal session used

Re-read the revised `Data/Source/Textures/Backdrops/BRIEF.md` and generated the eight new
straight-on wall photographs it requests. Existing `backdrop_01.png` through
`backdrop_20.png` were not regenerated or rewritten; their SHA-256 hashes were captured
before the operation and matched afterwards.

The accepted `backdrop_21.png` through `backdrop_28.png` contain no desk, table, counter,
worktop, bench, or floor. The wall, shelving, cabinetry, pinboard, blinds, or roller
shutter continues to the bottom edge in every frame. Each image was also checked for
people, the twenty-one forbidden YCB-V classes, text, logos, watermarks, and wall-scale
framing.

The first versions of scenes 21 and 25 were rejected because binder and instrument panels
contained generated pseudo-writing. Targeted edits blanked those labels while preserving
composition, lighting, and the foreground-free lower edge; only the corrected results were
promoted. The built-in generator returned exact 4:3, 24-bit RGB sources at 1448×1086.
They were resampled once with high-quality bicubic filtering, and read-back validation
confirms all eight deliverables are 1536×1152 `Format24bppRgb` PNGs with no alpha.

Accepted local evidence:
`Data/Source/Textures/Backdrops/backdrop_21.png` through
`Data/Source/Textures/Backdrops/backdrop_28.png`.

## Remaining measured gaps after the M7 corrections — 2026-08-05

Recorded after D-062, D-063 and D-064, measured on a 40-frame probe against the real
calibration split. These are what is still different, in the order the numbers say matters.

| quantity | real | ours | note |
|---|---|---|---|
| object area, five scored classes | 17,386 px | 16,399 px | 0.94 after D-064; was 0.34 |
| frame luminance p10 / p50 / p90 | 7.0 / 61.2 / 197.3 | 6.4 / 73.0 / 205.4 | after D-063 |
| frame saturation | 0.516 | 0.344 | **not addressed** |
| object luminance ratio, median over 14 classes | 1.00 | 0.97 | after D-062 |
| interior detail after removing brightness, median | 1.00 | 0.51 | scan-limited, see D-061 |
| tabletop dark / light square | 64.4 / 219.6 | 68.6 / 208.2 | after D-063 |
| background band, share below 40 | 52.8% | 44.1% | after D-063 |

**Saturation is the largest untouched one.** Our frames are two thirds as saturated as the real
photographs. It was found late, it needs a scene-wide change and therefore a fourth full
regeneration, and unlike object scale there is no argument from first principles that it costs
a detector anything. It is left measured and open rather than guessed at.

**The detail deficit is not fixable from here.** After dividing out brightness our objects carry
about half the real high-frequency content, and for the two worst - the foam brick and the
pitcher base - it is a tenth. The YCB scans of those objects measure 1 and 10 in Laplacian
variance across the unwrap against 93 for the cracker box; the detail is not in the source.
Sensor noise was the expected remedy and was withdrawn on measurement: on flat tiles the real
images are *cleaner* than ours, 0.08 grey levels against 0.63.

## E-015 — The 21-class detector on the real calibration split, before and after the render corrections

**Date:** 2026-08-05. Both detectors trained identically: 3,000 synthetic frames, 8 epochs, the same seed and schedule. The only difference is the dataset they were trained on.

| | v1 | v2 | gate |
|---|---|---|---|
| mAP@0.5 | 0.662 | **0.823** | ≥ 0.60 pass |
| precision | 0.503 | **0.669** | ≥ 0.60 pass |
| recall | 0.572 | **0.780** | ≥ 0.55 pass |
| minimum per-class AP@0.5 | 0.159 | **0.458** | ≥ 0.30 pass |
| false detections per target-empty image | 1.526 | **0.421** | ≤ 0.50 pass |
| clean frame rate | 0.096 | 0.309 | ≥ 0.35 **fail** |
| background share of false positives | 0.606 | 0.726 | ≤ 0.50 **fail** |

Per class, AP@0.5: power drill 0.159 → **0.458**, tomato soup can 0.477 → **0.843**, mustard bottle 0.859 → **1.000**, sugar box 0.966 → **0.998**, cracker box 0.850 → 0.815. On held-out synthetic frames v2 scores 0.985 mAP@0.5, against 0.964 for v1.

**What changed between them** is D-062, D-063 and D-064: eight object tints measured against the real photographs, the tabletop and backdrop re-derived from distributions rather than means, and the camera set to the real 33.4-degree field of view. The largest of those is the camera — it moved object scale from 0.34 of the real pixel area to 0.94, and no amount of appearance work substitutes for it.

**The two criteria that still fail are both about background**, and the false-positive provenance says why. Of 318 false positives, **53.5% now land where nothing is annotated at all** — up from 27.7% of 465 — while detections on real but unlabelled objects fell from 234 to 105 and the banana-charged-as-mustard confusion from 133 to 41. The detector got much better at the objects and no better at the background.

That is a training-distribution gap with a clear cause: our scenes hold five to seven YCB objects on a table in front of a photographic backdrop, and the real scenes are cluttered rooms with boxes, chairs and shelves. **This is the measurement task #20 was waiting for** — non-YCB props are needed, and the number that says so is that a majority of what remains wrong is the detector firing on background it was never shown.

The sealed test population has not been read.

## E-016 — The detector on all twenty-one classes, real calibration split

**Date:** 2026-08-05. Same checkpoint as E-015 (`detector_v2`), trained on 3,000 synthetic frames with entirely automatic annotation. Evaluated against `calibration_manifest_21class.json`: 450 real images, 2,175 annotations, built from BOP's own ground truth. See D-066.

**mAP@0.5 0.706, precision 0.608, recall 0.652** over the sixteen classes present, against 0.823 / 0.669 / 0.780 when only five were scored. The five-class figure was flattered: those are the objects the renderer reproduces best and the ones the composition pattern places nearly twice as often.

| class | annotated | AP@0.5 | recall | precision |
|---|---|---|---|---|
| 019_pitcher_base | 75 | 1.000 | 1.000 | 0.974 |
| 011_banana | 150 | 1.000 | 0.667 | 1.000 |
| 007_tuna_fish_can | 75 | 1.000 | 0.853 | 1.000 |
| 006_mustard_bottle | 75 | 1.000 | 1.000 | 0.636 |
| 004_sugar_box | 150 | 0.998 | 0.993 | 0.805 |
| 002_master_chef_can | 225 | 0.988 | 0.800 | 1.000 |
| 021_bleach_cleanser | 225 | 0.944 | 0.951 | 0.911 |
| 005_tomato_soup_can | 225 | 0.835 | 0.822 | 0.764 |
| 003_cracker_box | 150 | 0.815 | 1.000 | 0.464 |
| 061_foam_brick | 75 | 0.785 | 0.600 | 1.000 |
| 051_large_clamp | 150 | 0.715 | 0.400 | 0.909 |
| 040_large_marker | 75 | 0.635 | 0.200 | 1.000 |
| 035_power_drill | 225 | 0.448 | 0.369 | 0.847 |
| 037_scissors | 75 | 0.057 | 0.147 | 0.262 |
| 025_mug | 75 | 0.043 | 0.067 | 0.027 |
| 052_extra_large_clamp | 150 | 0.029 | 0.040 | 0.040 |

**The result the project set out to demonstrate is in the top rows.** The pitcher, the tuna can and the master chef can score 1.000, 1.000 and 0.988 on real photographs, having been seen only in our renders, labelled only by the generator.

**The failures are specific, not diffuse.** Four classes carry the loss: both clamps, the mug and the scissors, with the drill behind them. They are small, thin or dark, the two clamps differ from each other almost only in size, and the mug and bowl were tinted without a real reference because the scenes that contain them were outside the old five-class calibration set. That reference exists now.

**One imbalance is no longer justified.** The composition pattern places the five former primary classes about 987 times each in the training split against 560 for the other sixteen — a design from when only five were scored. All twenty-one are scored now.

## E-017 — The randomization change, declared before it is measured

**Date:** 2026-08-05. Written before the run finishes, so the comparison is fixed in advance.

**What is being tested.** Whether randomizing the surround beats matching it, on this dataset. The literature says it should: BlenderProc4BOP gives the room walls a random material in every image and fills the scene with distractors, and a controlled comparison found varied backgrounds beating domain-specific ones outright while object-texture realism was worth about a point of AP.

**What changed since E-016**, all three in one change-set:

1. The sRGB encode is on (D-065, D-067). Rendered luminance followed albedo as a power law of exponent 2.27; it is now 1.22. **All eight object tints are removed** — the scans render acceptably unaided, with one instance in 140 below a median luminance of 5.
2. The tabletop draws one of seven materials per frame instead of the one calibrated checkerboard, which appears in two of the twelve real scenes (D-067).
3. Two to six unlabelled primitives per frame, 8–45 cm, random tint, always behind the object cluster so they cannot occlude a target (D-069).

Lighting was re-derived with the key and fill separated (D-068): key 1.055 against fill 0.1319 puts the frame's p90/p50 at 3.16 against a real 3.08.

**Class balance is deliberately not changed in this run.** The five former primary classes still appear about 987 times against 560 for the other sixteen. Mixing that with the randomization change would leave neither attributable.

**The comparison.** Against E-016: **mAP@0.5 0.706** on the 21-class real protocol, precision 0.608, recall 0.652; and of 914 false positives, **68.4% landing where nothing is annotated**. That last number is the one the change is aimed at — it is what clutter and background variety are supposed to reduce. The five-class figures (0.823 / 0.669 / 0.780) are carried alongside for continuity with M6 and are expected to be flattered by the same over-representation as before.

**What would falsify the direction.** If the background share of false positives does not fall, then neither varied surfaces nor unlabelled primitives address what the detector is actually firing on, and authored props modelled on the real clutter would not either — the next move would have to be something else entirely.

## E-017 outcome — randomization works, and the metric declared for it was the wrong one

**Date:** 2026-08-05. Same training recipe as E-016, 3,000 synthetic frames, 8 epochs.

| real, 21-class protocol | E-016 | E-017 |
|---|---|---|
| mAP@0.5 | 0.706 | **0.738** |
| precision | 0.608 | **0.691** |
| recall | 0.652 | 0.644 |
| false positives | 914 | **625** |
| of those, on unannotated background | 625 (68.4%) | **406 (65.0%)** |

| real, five-class protocol | E-016 | E-017 |
|---|---|---|
| mAP@0.5 | 0.823 | **0.887** |
| precision | 0.669 | **0.827** |
| recall | 0.780 | 0.751 |

**False positives fell by a third**, from 914 to 625, and those landing on background fell by the same third, 625 to 406. Precision rose 14% on the 21-class protocol and 24% on the five-class one. Recall gave up a point.

**The falsification criterion declared in advance was the wrong statistic, and saying so matters more than the result.** E-017 said the direction fails if the *share* of false positives landing on background does not fall. It fell 3.4 points, 68.4 to 65.0 — read literally, a near-miss. But the share is a ratio, and every category of false positive improved together, so it could hardly move. The quantity that answers the question is the count: 625 background false positives became 406. A share is the wrong instrument for measuring whether a category shrank when the denominator is shrinking too.

**What is not attributable.** Three changes went in together — the sRGB encode with all eight object tints removed, seven randomized tabletop materials, and unlabelled primitives — plus a lighting correction forced mid-run. Which of them carries the gain is unknown. The literature's own ablation puts background variety well ahead of distractors, so that is the prior, not a finding of this run.

**One error cost an hour and was caught by the audit, not by me.** The scene was scaled down until the frame's percentiles matched the photographs, but a frame is mostly emissive backdrop that no light touches: the statistic being matched barely moved while object luminance fell to 0.51 of real from 0.97. The audit caught it as texture sharpness failing on 35.4% of instances against 9.4%. Lights are for objects, backdrop brightness is for background — independent controls, conflated. After the correction, object luminance sits at 1.26 and the audit passes with sharpness at 9.1%.

**The frame is still brighter overall than the real photographs** — p10 55.9 against 6.5 — because correct object exposure requires light and that light also falls on the table. Closing it means lowering the backdrop separately, which is the next cheap experiment rather than a mid-run adjustment.

## E-018 — Correct object exposure and balanced classes: recall up, the foam brick gone

**Date:** 2026-08-05. Same recipe again, 3,000 frames, 8 epochs. Two changes together: object luminance corrected from 1.26 of real to 0.96 (with a per-frame tabletop tint of 0.30–0.75 added, since the table rendered 3.03× the real tables while the objects on it sat at 1.26), and the composition pattern rebalanced from 33 primary placements per period against 60 secondary to 22 against 71 — 4.40 per primary class against 4.44 per secondary, where it had been 990 annotations against 560.

| real, 21-class | E-017 | E-018 |
|---|---|---|
| mAP@0.5 | 0.738 | 0.712 |
| precision | 0.691 | 0.690 |
| recall | 0.644 | **0.733** |
| true positives | 1400 | **1595** |
| false negatives | 775 | **580** |
| false positives | 625 | 716 |

| real, five-class | E-017 | E-018 |
|---|---|---|
| precision | 0.827 | **0.877** |
| recall | 0.751 | **0.797** |
| false positives | 129 | **92** |

**The per-class deltas say what the totals hide.**

| class | E-017 | E-018 | delta |
|---|---|---|---|
| 051_large_clamp | 0.726 | **0.917** | +0.190 |
| 052_extra_large_clamp | 0.238 | **0.331** | +0.093 |
| 040_large_marker | 0.939 | 0.819 | −0.120 |
| 037_scissors | 0.107 | 0.002 | −0.105 |
| **061_foam_brick** | **0.403** | **0.012** | **−0.391** |

**The foam brick collapsed to nothing, and the cause is the exposure correction rather than the class balance.** It is the darkest and flattest scan in the set — a Laplacian variance of 1 across its unwrap against 93 for the cracker box — and dimming the objects by a quarter to put their median luminance on the real one takes what little local contrast it had. The texture-sharpness shortfall rose from 9.1% to 18.5% in the same step.

That is worth stating as a principle: **matching an object's median luminance to the real one and making it detectable are not the same requirement**, and for a dark, featureless scan they pull in opposite directions. Every exposure decision in this milestone has been argued from distribution matching; this is the first evidence that the criterion itself is incomplete.

**The class balance did not demonstrate its case.** The tier that gained data lost more than the tier that lost it: mean AP delta −0.033 across the sixteen secondary classes against −0.012 across the five primary. Both clamps gained substantially, which is what the balance was supposed to do, and the brick, marker and scissors more than cancelled it. With two changes in one run the attribution is not clean, and the per-class pattern points at exposure.

**What to do next, and it is one clean experiment:** put object exposure back to about 1.1–1.2 of real, change nothing else, and measure the foam brick alone. A fall from 0.403 to 0.012 is too large to leave unexplained, and it is the only variable that can be moved on its own.

## E-019 — The brick material fix, declared before it is measured

**Date:** 2026-08-05. Written before the dataset is regenerated, so the comparison is fixed in
advance and the failure conditions are not chosen after seeing the result.

**What is being tested.** One change against v4: the `Desaturation = 1.0` override is removed
from `MI_YCB_061_FoamBrick` (D-070). Nothing else moves — same level, same seeds, same
composition pattern, same lighting, same camera, same training recipe of 3,000 frames and eight
epochs. The exposure experiment E-018 proposed is **not** run, because the premise it rested on
does not survive measurement.

**What is predicted, and what would falsify it.**

1. `061_foam_brick` recovers to roughly its v2 level — an AP@0.5 near 0.785 with a non-zero
   recall at the operating threshold. **A recall that stays at 0.000 falsifies the diagnosis**:
   it would mean the class fails for a reason chroma does not explain, and the next move would be
   the localisation question rather than appearance.
2. Nothing else changes materially. One class in twenty-one is repaired, so 21-class mAP@0.5
   should rise by roughly 0.03–0.04 and no other class should move outside run-to-run noise. **A
   broad shift would mean the run is not the controlled comparison it claims to be.**
3. The five-class protocol should be unchanged within noise. The brick is not one of the five.

**What it also re-tests, without being designed for it.** E-018 concluded that the class balance
"did not demonstrate its case", on a mean AP delta of −0.033 across the sixteen secondary classes
against −0.012 across the five primary. The brick's −0.391 is one of those sixteen and was a bug,
not a consequence of the balance. The same statistic recomputed here says whether that conclusion
survives its removal.

**Baseline being compared against**, v4 on the real calibration split, 21-class protocol:
mAP@0.5 0.712, precision 0.690, recall 0.733, 1,595 TP / 716 FP / 580 FN; five-class precision
0.877, recall 0.797.

**A second measurement is recorded here because it reframes what is left.** Splitting each real
class into "no proposal at IoU ≥ 0.5" against "proposal found, wrong label" separates two
failures that the aggregate hides:

| class | GT | localised | correctly labelled | top confusions |
|---|---|---|---|---|
| 061_foam_brick | 75 | 71 | 0 | mug 39, pudding box 26 |
| 040_large_marker | 75 | 74 | 47 | pudding box 27 |
| 052_extra_large_clamp | 150 | 142 | 103 | bowl 22, large clamp 12 |
| 037_scissors | 75 | 26 | 3 | sugar box 15 |
| 025_mug | 75 | **12** | 9 | — |

Only the mug is a detection failure. The brick, the marker and the extra-large clamp are found
and named wrongly, and the classes they are confused with are the ones absent from the
calibration population, so nothing penalises the model for preferring them. That is a different
problem from the background false positives the milestone has been working on, and it is not
addressed by this run.

## E-019 outcome — the brick recovers, and it takes a second conclusion with it

**Date:** 2026-08-06. `detector_v5`, SHA-256
`04DC855830D222E96A1DA15AA8E9A3D9488C34B8A7E965733B98C8EFB9BDC9A2`, same recipe as v4:
3,000 frames, 8 epochs, seed 550001, best epoch 7.

**The controlled comparison is stronger than a declaration.** The COCO annotations of all
three splits are **byte-identical to v4** — every box, area, instance id and visible fraction —
and the instance masks are byte-identical in every frame checked. RGB differs in all sampled
frames containing a foam brick. It also differs in 8 of 30 frames containing none, by 2 to 33
pixels at a maximum of 6 grey levels; that is inter-session render noise, not a scene change,
and it is the first measurement the project has of how far two Editor sessions drift apart.

| real, 21-class | v4 | v5 |
|---|---|---|
| mAP@0.5 | 0.712 | **0.760** |
| precision | 0.690 | **0.705** |
| recall | 0.733 | **0.769** |
| true positives | 1,595 | **1,672** |
| false positives | 716 | **701** |
| false negatives | 580 | **503** |

**Prediction 1 holds, larger than stated.** `061_foam_brick` goes from AP@0.5 **0.012 to 0.751**
and from a recall at threshold of **0.000 to 0.693**, past its v2 recall of 0.600. Detections are
confident rather than marginal — 0.72 to 0.91 on inspected frames. The class was not weak; it
was grey.

**Prediction 2 holds.** No other class moves outside ±0.04 of AP: the largest are the power drill
at +0.038 and the tuna fish can at −0.015. One class in twenty-one was repaired and the rest sat
still, which is what a single-variable run should look like.

**Prediction 3 is falsified, and the honest reading is that the project cannot yet say why.**
The five-class protocol was expected to be unchanged because the brick is not one of the five.
mAP@0.5 rose 0.876 to 0.882 and recall 0.797 to 0.809, but **precision fell 0.877 to 0.842**, with
false positives rising 92 to 125 — spread thinly across the cracker box, sugar box, soup can and
mustard bottle rather than concentrated anywhere. Retraining changes every weight, and the
installed CUDA ROI Align backward kernel is not deterministic, so **two runs on identical data
would not be identical either**. That variance has never been measured here, which means a move
of this size cannot presently be attributed to the change or to the noise. Measuring it — two
runs, same data, same seed — is cheap and would put a bar on every per-class delta in this
milestone.

**The run also overturns E-018's second conclusion.** E-018 found that rebalancing class exposure
had failed to demonstrate its case, because the sixteen secondary classes lost more mean AP than
the five primary ones gained. The foam brick was one of those sixteen and its −0.391 was a bug.
Recomputed against the same v3 baseline with the defect gone:

| | primary (5) | secondary (16) |
|---|---|---|
| v3 → v4, as E-018 reported | −0.012 | −0.033 |
| v3 → v5, brick defect removed | −0.006 | **+0.035** |

The tier that gained data gained accuracy and the tier that lost data barely moved. **The class
balance did demonstrate its case**; a single broken asset inside the treatment group reversed the
sign of the summary that judged it. That is the same failure as the one D-070 records, one level
up: a per-class defect propagating into a conclusion about a policy.

**What has not changed.** 21-class recall for the mug stays at 0.013 and scissors at 0.000, the
two classes E-019 separated out as localisation rather than labelling failures. Nothing here
addressed them. The sealed test population has still never been read.

## E-020 — The noise floor, measured at last

**Date:** 2026-08-06. `detector_v5_repeat` trains on the byte-identical v5 dataset with the
identical seed, schedule and recipe as `detector_v5`. The only thing that differs between them
is that the installed CUDA ROI Align backward kernel is not deterministic. Every comparison this
milestone has made rests on being able to tell a change from this.

| real, 21-class | v5 | repeat | difference |
|---|---|---|---|
| mAP@0.5 | 0.7604 | 0.7565 | −0.0038 |
| precision | 0.7046 | 0.6941 | −0.0105 |
| recall | 0.7687 | 0.7605 | −0.0083 |
| false positives | 701 | 729 | +28 |

Per-class AP@0.5, absolute difference: **median 0.009, p90 0.025, maximum 0.094**. The maximum is
`052_extra_large_clamp`, which moves 0.332 to 0.237 — a class that barely works is also the least
stable, which is worth remembering before reading anything into its future movements.

**How to use these numbers.** An aggregate mAP difference under about 0.01 says nothing. A
per-class AP difference under about 0.025 says nothing for a working class, and under about 0.10
says nothing for a broken one. Averages over many classes are tighter: the standard error of a
mean over eleven classes at this spread is about 0.01.

**What survives, re-read against the floor.**

- E-019's brick recovery, +0.740, is two orders above the floor. Solid.
- E-017's gain, mAP 0.706 to 0.738, and E-018's loss, 0.738 to 0.712, are both above the
  aggregate floor of 0.004. Solid.
- E-018's class-balance summary — primary −0.012 against secondary −0.033 — is a difference of
  0.021 between two means, which is about two standard errors. It was marginal even before D-070
  showed one of its inputs was a bug. The corrected version, +0.035 against −0.006, is not.
- E-019's five-class precision drop of 0.035 is about three times the aggregate precision floor
  measured here, so it is probably real, but it is the kind of margin that would have been called
  a result with no floor to compare it against.

**What it cost:** one training run, no engine. That it was not measured until the fifth detector
of this milestone is the finding worth carrying forward.

## E-021 — Sensor noise, declared before the result is read

**Date:** 2026-08-06. Written while `detector_v6_noise` is still training and before any of its
numbers have been looked at.

**What is being tested.** The v5 dataset, unchanged and byte-identical, trained with one addition:
zero-mean Gaussian noise in YCbCr whose amplitude is the measured gap between the real photographs
and our renders. Same seed, same schedule, same everything else. It is the cleanest single-variable
comparison available, because not even the images on disk differ.

**The measurement it rests on.** Residual noise in locally flat regions, binned by brightness, per
channel, over forty real and forty rendered frames:

| brightness | Y real / ours | Cb real / ours | Cr real / ours |
|---|---|---|---|
| 0–20 | 2.18 / 0.44 | 3.30 / 0.22 | 1.70 / 0.25 |
| 40–60 | 4.85 / 0.75 | 6.36 / 0.25 | 2.32 / 0.28 |
| 60–100 | 6.32 / 0.80 | 6.78 / 0.26 | 2.39 / 0.27 |
| 150–210 | 6.30 / 0.49 | 7.06 / 0.31 | 2.12 / 0.30 |

Real luma noise is five to thirteen times ours and real Cb noise fifteen to twenty-six times ours.

**This supersedes a recorded finding.** E-014 reported that on flat tiles the real images are
*cleaner* than our renders, 0.08 grey levels against 0.63, and withdrew sensor noise as a remedy on
that basis. That was one number describing a quantity that varies with both brightness and channel,
and per bin and per channel the relation is the opposite in every bin. The flatness test used here
is judged on the median-smoothed luma, which is conservative for the real images: some genuinely
flat regions are rejected because their noise survives the median.

**Predictions, with the noise floor from E-020 as the bar.** Aggregate differences under 0.01 and
per-class differences under 0.025 mean nothing.

1. If matching sensor statistics matters, 21-class mAP@0.5 rises by more than 0.01 from 0.760.
2. The classes that should gain, if any, are the dark ones, whose real appearance is most changed
   by chroma noise. **This is a weak prediction and is stated as such**: the darkest class we have,
   the master chef can, already scores 0.963, and the brightest failing one, the scissors, scores
   0.006. The luminance-to-accuracy relation does not hold across the existing classes, so a gain
   concentrated in dark classes would be evidence and its absence would not be counter-evidence.
3. Synthetic test accuracy should *fall* slightly, because the model is now trained on degraded
   images and tested on clean ones. A synthetic score that rises would suggest the augmentation is
   acting as a regulariser rather than closing a domain gap, which is a different claim.

**What would falsify the direction.** A change in 21-class mAP within ±0.01 of 0.760 means the gap,
though real and large in grey levels, does not cost this detector anything — and the next thing to
try would be the spatial correlation the augmentation does not model, not more amplitude.

## E-021 outcome — sensor noise is real, large, and net harmful at this amplitude

**Date:** 2026-08-06. `detector_v6_noise`, trained on the byte-identical v5 dataset with the
measured noise added to the training split and nothing else changed.

| real, 21-class | v5 | repeat (floor) | + noise |
|---|---|---|---|
| mAP@0.5 | 0.7604 | 0.7565 | **0.7483** |
| precision | 0.7046 | 0.6941 | **0.6623** |
| recall | 0.7687 | 0.7605 | **0.7402** |
| false positives | 701 | 729 | **821** |

**Prediction 1 is falsified in the informative direction.** It was declared that mAP would rise by
more than 0.01 if matching sensor statistics matters. It fell by 0.012 — past the floor, so this is
not nothing; adding white noise at the measured per-pixel amplitude *costs* accuracy.

**Prediction 3 is wrong and worth noting.** Synthetic test accuracy was expected to fall, since the
model now trains on degraded images and is tested on clean ones. It did not move at all: 0.9862 to
0.9860. Whatever the augmentation does, it does not cost the model its own distribution.

**Prediction 2, declared weak, gets no support.** The gains and the losses are both spread across
dark classes.

| class | v5 | + noise | delta |
|---|---|---|---|
| 035_power_drill | 0.594 | **0.763** | **+0.168** |
| 061_foam_brick | 0.751 | 0.780 | +0.029 |
| 002_master_chef_can | 0.963 | 0.983 | +0.020 |
| 051_large_clamp | 0.938 | 0.889 | −0.049 |
| 007_tuna_fish_can | 0.983 | 0.893 | −0.090 |
| 040_large_marker | 0.828 | 0.729 | −0.100 |
| 052_extra_large_clamp | 0.332 | 0.159 | −0.173 |

**The power drill result is the one that should not be thrown away.** +0.168 is the largest
single-class gain this milestone has produced by any means, on a class that has resisted every
previous change, and it is seven times the per-class noise floor. Whatever the augmentation does
for the drill is real.

**A mechanism that fits, stated as a hypothesis.** Real demosaiced sensor noise is spatially
correlated; this augmentation is white. At equal per-pixel variance, white noise destroys far more
fine detail than correlated noise does, because its energy sits entirely at the high spatial
frequencies where texture lives. The classes that lost are the ones that need fine texture to be
told apart — the two clamps differ from each other almost only in size, the marker is a small
object with printed text, the tuna can has a detailed lid. The class that gained is a large,
strongly-shaped object whose real photographs are noise-dominated. That is consistent, and it is
not established.

**What follows.** The augmentation is not adopted. The next form of the question is spatial
correlation, not amplitude: a correlated noise field at the same per-pixel variance would test the
hypothesis directly, and it is a change to one function. Reducing the amplitude instead would only
scale a model that is the wrong shape.

## E-022 — Per-class resting poses, declared before the result is read

**Date:** 2026-08-06. Written while `detector_v7_poses` trains and before any of its numbers exist.

**What changed, and only this.** The sampler drew from three orientations applied to every class
alike. It now draws from each object's own stable resting poses, computed from its mesh, weighted
by the energy needed to tip out of them. Same seeds, same composition, same lighting, same camera,
same training recipe. Two defects found on the way are recorded in the commit and in D-072.

**The geometry is confirmed against the real data, and the confirmation is not the source.** BOP's
own ground truth, calibration scenes only, says the sugar box rests on ±X, the master chef can and
the scissors on ±Z, the drill on +Y and −Z. All appear in the computed sets. That is a check: with
one to three instances per class over six scenes it could not be a distribution, and fitting the
generator to it would be fitting to the evaluation population.

**Measured effect on the rendered distribution**, bounding-box aspect ratio, p90 over p10:

| class | real | before | after |
|---|---|---|---|
| 037_scissors | 1.39 | 14.78 | **4.34** |
| 052_extra_large_clamp | 1.39 | 7.25 | **2.36** |
| 040_large_marker | 2.93 | 21.19 | **8.13** |
| 051_large_clamp | 3.64 | 6.73 | **2.65** |

Mean absolute log ratio of our spread to the real one, over sixteen classes: **0.924 to 0.584**.
Scissors move from a median aspect of 1.07 to 2.25 against a real 2.12.

**Predictions**, against the E-020 floor of 0.01 aggregate and 0.025 per class.

1. 21-class mAP@0.5 rises by more than 0.01 from 0.760.
2. The classes whose silhouette is orientation-dominated gain most: scissors, both clamps, the
   marker. The mug is *not* predicted to recover — its aspect spread barely moved, 1.46 to 1.37,
   because the mug was never the badly-posed class; it is a detection failure and this change does
   not address detection.
3. Box- and can-shaped classes, whose silhouette hardly depends on orientation, move within noise.

**What would falsify the direction.** No gain above 0.01 in aggregate, with the orientation-
dominated classes flat, would mean the aspect-ratio mismatch measured above is not what the
detector was failing on, and the pose work is finished regardless of how much better the
distributions now look.

**A caveat recorded before the result, not after it.** The new distribution overshoots in the other
direction for some classes. The real cracker box has a median aspect of 0.66 — it usually stands —
while ours is now 1.57, lying flat, because the weighting prefers the most stable pose. Real scenes
are arranged by people, who stand a cereal box up; a physical stability prior is not a model of
that. If the aggregate improves but the box-like classes lose, this is the reason, and the fix is a
weighting that admits deliberately-placed poses rather than a different stability threshold.

## E-022 outcome — the poses are right and the weighting is not

**Date:** 2026-08-06. `detector_v7_poses`, SHA-256
`9D18C0D11446A9048DAB2BCDEB09CC83E5E2BEE746E305A3362B40B7CF794507`.

| real, 21-class | v5 | repeat (floor) | poses |
|---|---|---|---|
| mAP@0.5 | 0.7604 | 0.7565 | 0.7568 |
| precision | 0.7046 | 0.6941 | **0.7434** |
| recall | 0.7687 | 0.7605 | **0.6593** |
| true positives | 1672 | 1654 | 1434 |
| false positives | 701 | 729 | **495** |

**Prediction 1 is falsified.** mAP moved −0.0036, inside the noise floor. Precision rose 0.039,
which is above it, and recall fell 0.109, which is far above it: the change trades recall for
precision and leaves the aggregate where it was.

**Prediction 4 was mine and it was wrong, which is the most useful thing here.** It was declared
that the mug would *not* recover, on the grounds that it is a detection failure rather than a pose
failure and its aspect spread barely moved. `025_mug` went from AP **0.002 to 0.331**, and it was
found in 12 of 75 frames before. The mug was not being missed because it is small or dark. It was
being missed because a third of its training appearances had it lying on its side.

| gained | | lost | |
|---|---|---|---|
| 025_mug | **+0.329** | 007_tuna_fish_can | **−0.387** |
| 052_extra_large_clamp | +0.234 | 051_large_clamp | −0.333 |
| 035_power_drill | +0.067 | 011_banana | −0.047 |
| 061_foam_brick | +0.050 | 003_cracker_box | −0.034 |
| 002_master_chef_can | +0.035 | | |

**Predictions 2 and 3 are both half wrong, and the pattern that explains it was written down in
advance as a caveat and then underrated.** The stability weighting treats upside-down as exactly as
likely as right-way-up: the tuna can's two best poses are ±Z at 68 and 68 degrees, so half its
appearances now show the blank metal underside rather than the printed lid. Real objects are placed
by people, right way up. The same argument covers the cracker box, which E-022 predicted, and the
banana. It is the single mechanism behind every loss in the table, and it is not a reason to
abandon per-class poses — it is a missing term in how they are weighted.

**The two clamps swapped rather than both moving.** The extra-large gained 0.234 while the large
lost 0.333. They are the confusable pair — they differ from each other almost only in size — so
this is one decision boundary moving, not two independent results.

**What to change, and it is one number per pose rather than a new idea.** Weight a resting pose by
its toppling energy *and* by whether it presents the object's distinctive face. The cheap form is a
per-class "preferred up axis" taken from the real ground truth already measured for D-072 — used
here as a prior on which of several computed stable poses people actually choose, not as the source
of the poses themselves, which stays geometric. Every class checked has its real axis inside the
computed set, so this is a re-weighting and needs no new geometry.

**Not adopted as it stands.** v5 remains the reference for the next comparison: this run buys
precision at more recall than it is worth, and the fix for the losing half is identified.

## E-023 — The natural-orientation share, declared before its result

**Date:** 2026-08-06. `detector_v8_poses_natural`, declared before training finishes.

**One change against v7.** Half of each class's appearances go to the orientation the mesh is
stored in; toppling energy divides the rest. Nothing else moves. This addresses the single
mechanism E-022 identified behind every one of its losses.

**Two measurements taken on the generated frames before any detector saw them.**

*It fixed what it was aimed at.* The cracker box's median half-height goes from 3.81 cm to
**10.67 cm** — it now stands up, where the stability weighting had it lying on its largest face in
almost every frame. Real cracker boxes have a median bounding-box aspect of 0.66, taller than wide.

*It does not fix the tuna can, and the reason is worth stating.* Median object saturation is
0.195 before and 0.194 after; the half-height is 1.69 cm in both. A tuna can's two ±Z poses are
almost equally stable, 68 degrees against 68, so toppling energy already gave them 0.485 each and
reserving 0.50 for the natural one changes almost nothing: the can still shows its blank underside
in 47% of appearances. **A reserved share only helps a class whose natural pose was previously
under-weighted.** The tuna can's −0.387 in E-022 is therefore predicted to persist, and that
prediction is written here rather than explained afterwards.

**The share is 0.5 and it is not tuned.** The obvious response to the paragraph above is to raise
it until the can behaves, which would be fitting a free parameter to a known failure. The real
ground truth already measured for D-072 gives an anchor instead: over 29 (scene, instance)
observations in the calibration population, **18 are in the mesh's natural orientation — 0.62 with
a standard error of 0.09**, so 0.5 sits 1.3 standard errors away and is not distinguishable from
the empirical value at this sample size. Moving it would be tuning inside the noise of its own
estimate. This is one global scalar informed by the calibration population, declared as such; it is
a far weaker use of that data than copying per-class axes, which D-072 rejected.

**Predictions.**

1. The classes that lost in E-022 through the upside-down mechanism recover: cracker box and
   banana back to within noise of v5.
2. `007_tuna_fish_can` does **not** recover, for the reason above.
3. The classes that gained in E-022 — the mug, the extra-large clamp, the drill — hold their gains,
   since nothing about their weighting has been reversed.
4. Aggregate mAP@0.5 exceeds v5's 0.7604 by more than the 0.01 floor. If it does not, per-class
   resting poses do not pay for themselves on this benchmark, whatever they do to the rendered
   distributions, and the honest conclusion is that the aspect-ratio mismatch was never what the
   detector was failing on.

## E-023 outcome — the poses pay for themselves, and one prediction failed in the useful direction

**Date:** 2026-08-06. `detector_v8_poses_natural`.

| real, 21-class | v5 | v7 stability only | v8 natural share |
|---|---|---|---|
| mAP@0.5 | 0.7604 | 0.7568 | **0.7786** |
| precision | 0.7046 | 0.7434 | **0.7617** |
| recall | 0.7687 | 0.6593 | 0.6524 |
| false positives | 701 | 495 | **444** |

**Prediction 4 holds.** mAP is 0.018 above v5, past the 0.01 floor. Per-class resting poses pay for
themselves, which the stability-only weighting of v7 could not show.

**Prediction 1 holds.** The cracker box returns to 0.994 from 0.950 and the banana to 1.000 from
0.953, both back to v5.

**Prediction 2 is falsified, and the failure is more interesting than the prediction.** It was
declared that `007_tuna_fish_can` would not recover, because its two opposite poses are almost
equally stable and reserving half for the natural one moves its weight from about 0.485 to 0.50.
It recovered completely: 0.597 to **0.992**, above its v5 value. **A weight change of 0.015 cannot
explain a 0.395 change in average precision, so the mechanism proposed in E-022 for that class is
not what was happening.** What did happen is not established. Two candidates worth separating
before either is believed: the third pose, a side rest at 15 degrees, went from 0.03 to 0.03 and
cannot be it; and the class may simply be unstable near a decision boundary, though its run-to-run
spread in E-020 was 0.006. This is left open rather than explained.

**Prediction 3 mostly holds.** The mug keeps and extends its gain, 0.331 to **0.400** against
0.002 at v5; the drill holds at 0.690; the extra-large clamp gives back part of its gain, 0.566 to
0.442, still well above v5's 0.332.

**The one substantial loss, and a hypothesis for it.** `051_large_clamp` falls 0.938 to **0.506**,
and it fell in v7 too, so this is a trend rather than a wobble. Its partner gained. The two clamps
differ from each other almost only in size, and they are the pair the detector has always confused.
The hypothesis is that the old uniform orientations were accidentally carrying discriminative
information for this pair — the same object seen in three arbitrary orientations produces
silhouettes a size-only distinction does not — and putting both clamps in their natural resting
pose makes them *more* alike, not less. If that is right it is a general caution: **matching the
real pose distribution can remove a cue that was doing work, and a pair distinguished only by scale
is where it will show first.**

**Recall is still 0.116 below v5** while precision is 0.057 above it. The detector emits fewer and
better detections. Whether that trade is wanted depends on the use, and for this project's stated
aim — a demonstrator whose predictions can be trusted — the precision is worth more, but it should
be recorded as a trade rather than as an improvement in both directions.

**Adopted as the new baseline for the next comparison.** v8's dataset and checkpoint replace v5 as
the reference, with the large clamp's regression carried as a known open item.

## E-023 correction — the clamp hypothesis was wrong, and merging the pair would hide it

**Date:** 2026-08-06, written the same day as E-023 and correcting it.

E-023 proposed that the large clamp's fall from 0.938 to 0.506 came from the two clamps becoming
*more alike* once both were placed in their natural resting pose, since they differ almost only in
size. **That is not what the predictions show.**

| large clamp, 150 real instances | v5 | v8 |
|---|---|---|
| labelled correctly | 143 | 66 |
| **no confident detection at all** | 5 | **84** |
| labelled extra-large clamp | 2 | **0** |

Not one of the 150 large clamps is called an extra-large clamp in v8. The class is not being
confused; it has stopped being detected. The same is true in the other direction to a lesser
degree: the extra-large clamp goes from 57 undetected to 86.

**What the numbers do support** is a size explanation, and a sharper one. Median rendered area:

| class | real | v5 | v8 | v8 / real |
|---|---|---|---|---|
| 051_large_clamp | 9,214 | 9,446 | **7,376** | 0.80 |
| 052_extra_large_clamp | 10,818 | 12,516 | **13,515** | 1.25 |

The natural resting pose shrank our large clamp by 22% and grew the extra-large one. For a pair
distinguished only by size, that moves the size boundary the model learns away from the real one:
our "large" is now smaller than a real large, and our "extra large" bigger than a real extra large,
so real instances of both fall in the gap between them. That is a concrete and correctable defect,
where "they became more alike" was neither.

**On making the benchmark lenient about this pair.** Merging them was measured on the frozen
predictions rather than argued: 21-class mAP@0.5 goes 0.7604 to 0.7736 at v5 and **0.7786 to
0.8119 at v8**. The merged class scores AP 0.670 at a recall of **0.433** — after merging it is
still the worst class in the set. The gain comes from averaging over one bad class instead of two,
not from anything working better, and it would paper over a detection failure that has nothing to
do with taxonomy.

**Rejected as a primary metric, for the same reason as D-071.** A superclass score is a legitimate
*secondary* diagnostic if it is declared before a run and reported beside the primary, never in
place of it. Introduced now, after a regression, on the pair that caused the regression, it is the
pattern this project has already been burned by three times: the `representative` folder, an
average precision quoted with a recall of zero, and the proposal to drop the five unscoreable
classes. The number would improve because the question changed.

## E-024 — Textured clutter and objects on the tabletop, declared before the result

**Date:** 2026-08-06. Declared before generation finishes and before any detector is trained.

**What is being tested.** Whether the background false positives fall when the distractors stop
being flat-coloured primitives floating behind the table. Two things change together, and they are
deliberately one change because they are one idea — make the non-target content of the frame look
like the non-target content of a real room:

1. Distractors draw one of the six surface materials the tabletop already uses, per frame, instead
   of only a random tint. No new assets.
2. A 40% share of them lies flat *on the tabletop*, with the vertical scale multiplied by 0.12 and
   the tilt held under 4 degrees, so a cube becomes a slab and a cylinder a disc.

**Why those two.** Cropping the confident background false positives shows what the detector fires
on: a printed cardboard box called an extra-large clamp, a wall power outlet called a sugar box,
and a sheet of white paper on a wooden table called a wood block, dozens of times. All box- and
slab-shaped, so no authored mesh is needed. What separated them from our distractors was surface —
print, edges and grain against a flat tint — and position: every distractor so far sat 25 to 145 cm
behind the objects, in the air, and the scene had no analogue of a paper on the table at all.

**D-069's correctness rule is untouched.** Tabletop distractors still sit further from the camera
than the object cluster by the same margin, because the visible-mask pass renders only registered
actors and an actor it cannot see must never occlude a target. Verified in the Editor after a
probe: the tabletop ones sit at z = 0.0 with vertical scales of 0.022 to 0.032, behind the cluster.

**Baseline.** v8: mAP@0.5 0.7786, precision 0.7617, recall 0.6524, 444 false positives, of which
the background share is the quantity this change is aimed at.

**Predictions**, against the E-020 floor.

1. False positives landing where nothing is annotated fall by more than 15% in *count*. E-017
   established that the share is the wrong statistic when every category shrinks together, so the
   count is what is declared.
2. Precision rises by more than 0.01. Recall moves within noise — nothing here changes what a
   target looks like.
3. Per-class AP moves within noise for every class. This change adds non-targets; if a target class
   moves more than 0.025 the run is not the controlled comparison it claims to be.

**What would falsify the direction.** Background false positives flat or up. That would mean
neither surface variety nor tabletop position is what the detector was responding to, and the
remaining untried option is authored props modelled on the specific real clutter — a keyboard, a
monitor, a binder — which is a much larger piece of work and should not be started before this
one has failed.

## E-024 outcome — the clutter works, and not for the declared reason

**Date:** 2026-08-06. `detector_v9_clutter`.

| real, 21-class | v8 | v9 |
|---|---|---|
| mAP@0.5 | 0.7786 | **0.7988** |
| precision | 0.7617 | **0.7791** |
| recall | 0.6524 | **0.6874** |
| false positives | 444 | 424 |

All three move past the E-020 floor, in the same direction. **And the declared mechanism did not
happen.**

**Prediction 1 is falsified.** False positives landing where nothing is annotated were declared to
fall by more than 15% in count. They went **211 to 207** — 1.9%, flat. Textured surfaces and
tabletop position are not what the detector was responding to on background. Worth noting where
that number already stood: at v5 it was 510, and the *pose* change cut it to 211 without being
aimed at it at all.

**Prediction 2 half holds.** Precision rose 0.017, past the floor as predicted. Recall was declared
to move within noise and rose **0.035**, twice the floor. The change was supposed to add things the
detector must not fire on; it instead made the detector find more of what it should.

**Prediction 3 is falsified.** Per-class movement was declared to stay inside noise for every
target class, on the grounds that nothing here changes what a target looks like:

| class | v8 | v9 | delta |
|---|---|---|---|
| 025_mug | 0.400 | **0.676** | +0.277 |
| 052_extra_large_clamp | 0.442 | 0.517 | +0.075 |
| 035_power_drill | 0.690 | 0.745 | +0.054 |
| 037_scissors | 0.009 | 0.040 | +0.031 |
| 061_foam_brick | 0.844 | 0.793 | −0.051 |
| 051_large_clamp | 0.506 | 0.459 | −0.047 |

**So the run is adopted and its stated rationale is not.** Three predictions, one held, and the
thing that improved is not the thing that was aimed at. A plausible reading is that objects sharing
the tabletop with other solid things is a scene property the detector uses — scale, contact
shadows, partial adjacency — rather than a negative example it learns to reject. That is a
hypothesis; the run does not establish it, and the honest summary is that clutter helps for a
reason this milestone has not identified.

**The correctness audit that mattered, run before training.** The mask pass renders only registered
actors, so clutter that occluded a target would make the annotation claim pixels the picture does
not show. Target poses and positions are identical to v8, so occlusion shows up as changed pixels
inside a target's own mask. Over **403 target instances: none changed by more than 2%**, worst case
1.11%, and the instance masks are byte-identical to v8. D-069's rule holds empirically, not just by
construction.

**What this leaves.** Background false positives are 207 and have not moved for two runs. E-024
declared that if they stayed flat, authored props modelled on the specific real clutter would be
the remaining option — but the same run says background is no longer where the loss is. Of the 435
false positives at v9, 213 sit on an annotated object under the wrong label and 207 on background.
**The larger half is now a labelling problem, not a background problem**, which is a different
milestone's work.

## E-025 — Everything at once, declared before the result

**Date:** 2026-08-06. **This run deliberately abandons single-variable discipline**, at the user's
instruction and with the cost stated: if it moves, we will not know which part moved it. The reason
is not scientific, it is that each cycle costs an hour and the project is being brought to a close.
v9 is the fallback and E-020's floor is what separates a real change from noise.

**What goes in, and the measurement behind each.**

1. **Nested placement.** A fourth crowding profile puts objects almost on one line of sight at
   widely separated depths, so a small object appears in front of or on top of a large one.
   Measured: 16.6% of real objects have their box more than half covered by another object's box
   against **2.1%** of ours, and 81% of real scissors sit inside a sugar box's box. The detector
   calls real scissors a sugar box 31 times in 75 — it has never been shown one object on another.
2. **Horizontal flip.** Absent until now, as all augmentation was.
3. **Scale jitter, 0.75 to 1.35.** This is the answer to the clamp pair, and deliberately not the
   obvious one. The two clamps differ almost only in size; ours render at 0.80 and 1.25 of the real
   median area, so real instances of both fall between the sizes the model was taught. **Matching
   our sizes to the real ones would be fitting the generator to the population it is scored on.**
   Making the model scale-robust is not.
4. **Colour jitter**, brightness/contrast/saturation ±0.2–0.25.
5. **Correlated sensor noise.** E-021 measured the amplitude and showed white noise costs 0.012 of
   mAP while gaining the drill 0.168. Real demosaiced noise is correlated, so at equal per-pixel
   variance it takes far less fine texture with it, and the classes that lost under white noise are
   the ones told apart by fine texture. Radius 1, amplitude unchanged.

**What is deliberately left out.** The training set stays at 3,000 frames. Doubling it costs 25
minutes of generation and 40 of training against a lever nobody has measured, while the flip alone
doubles effective variety. And **no per-class size correction for the clamps**, for the reason in 3.

**Two levers measured and closed rather than pulled.** The score threshold: F1 peaks at 0.60 with
0.7374 against 0.7303 at the current 0.50, so the operating point is already near-optimal and worth
0.007. Model capacity: on our own held-out synthetic frames every class scores 0.96–1.00 at recall
0.94–1.00, including scissors at 0.966 and both clamps above 0.98, so a 320-pixel MobileNetV3 is
not what limits this. The gap is the domain, not the architecture.

**Baseline.** v9: mAP@0.5 0.7988, precision 0.7791, recall 0.6874. Of 2,175 real instances, 1,464
are correct, **508 get no proposal at all** and 203 are found under the wrong label. Deficit by
class: scissors 29.8%, large clamp 16.8%, extra-large clamp 15.0%.

**Predictions.**

1. mAP@0.5 rises past 0.81 — more than the floor above v9.
2. Recall rises more than precision. Five of the six changes add variety rather than negative
   examples, and the dominant failure is now non-detection at 23.4% of instances.
3. `037_scissors` stops being labelled sugar box. It is the one class whose failure has a named
   mechanism, and nested placement is aimed at it directly.
4. The clamp pair improves without either class being tuned, because scale jitter widens the size
   range the model accepts rather than moving where our clamps sit inside it.

**What would falsify the bundle.** mAP within noise of 0.7988. With six changes at once, that
would mean either that they cancel or that none of them addresses what is left — and with the
architecture and the threshold both measured and closed, the honest conclusion would be that this
renderer has reached what it can do on this benchmark.

## E-025 outcome — augmentation buys recall, and one of the six changes never applied

**Date:** 2026-08-06. `detector_v10_bundle`.

| real, 21-class | v9 | v10 |
|---|---|---|
| mAP@0.5 | 0.7988 | 0.8059 |
| precision | 0.7791 | 0.7480 |
| recall | 0.6874 | **0.8120** |
| true positives | 1495 | **1766** |
| false negatives | 680 | **409** |

**One of the six changes silently did not happen, and that is the finding to carry.** The nested
crowding profile moved plan-view overlap from 2.1% to **2.4%** against a real 16.6%. Pass three of
the placement forbids any pair whose plan-view bounds intersect — which is exactly what stacking
is — so the profile crowded the objects and the separation pass pushed them straight back apart. It
also explains the generation slowing from 145 to 377 ms per frame: the relaxation was doing 64
rounds of undoing the change. **This should have been checked on the generated frames before
training, not after.** Predictions 1 and 3 were written against a mechanism that was not present.

**Prediction 1 is falsified.** mAP rose 0.0071, inside the 0.01 floor. It is nonetheless the
highest this project has recorded.

**Prediction 2 holds, emphatically.** Recall rose **0.125** and precision fell 0.031. Recall is now
the best of any run including v5's 0.7687, and false negatives fell from 680 to 409. Five of the
six changes add variety rather than negative examples, and the dominant failure was non-detection.

**Prediction 4 half holds.** The extra-large clamp gains 0.130 with no per-class tuning, which is
what scale jitter was for; the large clamp moves 0.013, inside noise.

| gained | | lost | |
|---|---|---|---|
| 052_extra_large_clamp | +0.130 | 035_power_drill | −0.135 |
| 040_large_marker | +0.069 | 025_mug | −0.115 |
| 061_foam_brick | +0.063 | | |
| 021_bleach_cleanser | +0.038 | | |

**The drill and the mug are the two classes the pose work recovered, and they are the two that lose
here.** Both are objects whose identity depends on a distinctive outline at a particular size; both
scale jitter and colour jitter attack exactly that. With six changes at once this is not
attributable, which is the price that was accepted going in.

**Held-out synthetic accuracy rose slightly**, 0.9894 to 0.9907, so none of this is the model
failing to fit its own data.

## E-026 — Stacking, declared before the result

**Date:** 2026-08-06. `detector_v11_final`, declared while it trains. One change against v10: objects
rest on one another, up to two pairs per frame. Same augmentation, same seeds, same recipe.

**Measured on the generated frames before training, which is the lesson E-025 paid for.**

| | v10 | v11 | real |
|---|---|---|---|
| box more than half covered by another's | 2.4% | **8.9%** | 16.6% |
| instances below 90% visible | 12.4% | **26.0%** | — |
| instances below 50% visible | 1.5% | **4.0%** | — |

Rather more than half the overlap gap, and a second effect that was not the aim: real occlusion
doubled. Our distractors cannot occlude a target by construction (D-069), so until now the only
occlusion in the dataset came from targets standing beside each other. Objects resting on one
another produce it naturally.

**Predictions.**

1. `037_scissors` improves past 0.10 from 0.074. It is the class whose failure has a named
   mechanism — 81% of real scissors lie on a sugar box and the detector calls them one — and this
   is the only change that has ever addressed it. **If scissors do not move, the mechanism was
   wrong**, and three probes were spent on a hypothesis that does not hold.
2. mAP@0.5 rises past 0.816, more than the floor above v10's 0.8059.
3. Recall does not fall below 0.79. Stacking hides parts of objects, so some loss is expected;
   more than 0.02 would mean the occlusion it adds costs more than the context it teaches.
4. Classes that never stack — the pitcher, the cleanser, the tall boxes, which are bases rather
   than riders — stay within noise.

**What would falsify the bundle as a whole.** If this lands within noise of v10, then between the
architecture (closed by a synthetic mAP of 0.99), the operating threshold (worth 0.007 of F1) and
three scene changes, this renderer has reached what it can do on this benchmark at this scale, and
the remaining gap is the scan detail measured as source-limited in E-014 plus whatever physics
would add over geometry (D-073).
