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
