# Decision Log

## D-001 — YCB for paired synthetic and real evidence

**Status:** Accepted — 2026-07-21

Use YCB models for simulation and independent YCB-Video frames for real evaluation. This keeps object identity aligned while preserving a genuine render-to-camera domain gap.

## D-002 — One-object import spike before batch import

**Status:** Accepted — 2026-07-21

Test `003_cracker_box/google_16k/textured.obj` first. Direct OBJ import is accepted only with evidence for material/texture, UVs, normals, pivot, orientation, and physical bounding-box size. Otherwise use a scripted Blender-to-FBX normalization path.

## D-003 — Masks are annotation source of truth

**Status:** Accepted — 2026-07-21

Compute detection boxes from visible instance-mask pixels, not projected mesh bounds. This naturally reflects occlusion and image clipping and keeps COCO annotations auditable.

## D-004 — Separate editor automation from dataset analytics

**Status:** Accepted — 2026-07-21

Unreal Python handles editor setup/orchestration; external Python handles validation, conversion, ML, and analysis. Unreal Python is editor-only, while the data tooling must run independently and be easy to test.

## D-005 — Prove one frame, then ten, then scale

**Status:** Accepted — 2026-07-21

Do not start bulk generation or training until a single synchronized frame passes automated validation and visual inspection, followed by a deterministic ten-frame smoke test.

## D-006 — Explicit project-local MCP/VibeUE enablement

**Status:** Accepted — 2026-07-21

Declare `ModelContextProtocol`, `EditorToolset`, and the project-local `VibeUE` plugin explicitly in the `.uproject`. Keep the endpoint defaults (`/mcp`, port 8000, tool-search mode) in project config and launch the Editor with UE 5.8's `-ModelContextProtocolStartServer` flag from the required project build/relaunch script. The flag is explicit and reproducible even when an existing per-user Editor preferences file does not merge a new project default.

## D-007 — Reject direct YCB OBJ import; normalize with Blender FBX

**Status:** Accepted — 2026-07-21

The UE 5.8 Interchange OBJ import preserved source coordinate values as centimetres, producing a mesh exactly 100× too small. Normalize YCB's metre/Z-up OBJ through a headless Blender 5.0 script, place the pivot at bottom-centre for deterministic tabletop placement, and export FBX with explicit unit/axis metadata. Keep the original archive and normalized outputs outside Git; version the normalizer.

## D-008 — Compose exact instance IDs after silhouette readback

**Status:** Accepted — 2026-07-21

Render one unlit, non-antialiased white silhouette per registered object, threshold that readback, and CPU-compose the object's 24-bit integer ID into the final PNG. A direct colour render produced grey edge/interior values because the render path still transformed the requested low byte value. CPU composition makes the stored mask an exact data product: every pixel is either background ID 0 or a registry ID. The cost is one mask capture per object; this is acceptable for the small MVP and must be profiled before scaling object counts.

## D-009 — Fixed native-resolution RGB baseline

**Status:** Superseded by D-011 — 2026-07-21

The narrow-rendering baseline uses manual exposure, native target resolution, no anti-aliasing, and no temporal accumulation, motion blur, depth of field, bloom, or lens flare. The initial FXAA choice was rejected after A/B inspection: it reduced measured object sharpness from 4355 to 2419 at the same pose. Do not inherit Editor scalability or auto exposure. Anti-aliasing and optical degradation belong in explicit domain-randomization variants, not in the sharp reference renderer.

## D-010 — Treat material and streaming readiness as capture preconditions

**Status:** Accepted — 2026-07-21

Before recording RGB, synchronously complete registered material shader maps, request full texture mip residency, wait for streaming, and execute two unrecorded render passes. Abort on streaming timeout. A cold level load otherwise produced first a missing object and then a grey fallback material while the exact mask remained valid. The one-time cold cost is preferable to silently corrupting training images.

## D-011 — Deterministic 2× spatial supersampling for RGB

**Status:** Accepted — 2026-07-21

Render RGB at 1280×960 with engine AA disabled, then gamma-correct downsample with Unreal ImageCore's Cubic Mitchell filter to the required 640×480 output. Keep the instance mask at native 640×480 with no filtering. This removes the jagged/noisy no-AA shadow without introducing TAA history or ghosting. A TAA spike was visually acceptable but rejected because two identical capture calls produced different RGB hashes even after a camera-cut history reset.

## D-012 — Thin Details-panel operator surface

**Status:** Accepted — 2026-07-21

Expose zero-argument `BlueprintCallable, CallInEditor` wrappers and operator fields directly on `ASWCaptureRig`. This gives the user a discoverable no-console workflow beside the actor while keeping capture, validation, and file contracts in their existing C++ and external Python owners. Defer an Editor Utility Widget until the workflow needs batch progress, preset management, or richer results browsing; building that now would add a second UI asset and more state without improving M1 correctness.

## D-013 — Never overwrite an operator capture by default

**Status:** Accepted — 2026-07-21

Treat `Operator Output Directory` as the first candidate shot path. If it already exists, preserve it and allocate the first unused numeric sibling (`shot_001`, `shot_002`, ...). Keep an explicit opt-out toggle for controlled overwrite experiments, but default it on. The directory, rather than fixed `frame_000000`, is the unique unit for the current single-frame workflow.

## D-014 — Active viewport is the interactive camera source

**Status:** Accepted — 2026-07-21

For interactive capture, copy location and rotation from `UUnrealEditorSubsystem` and horizontal FOV from `ULevelEditorSubsystem` immediately before rendering. `PilotLevelActor` provides live composition through the rig, but final synchronization is still repeated at the capture boundary. Editor-only dependencies are conditional on `Target.bBuildEditor`; the core `CaptureFrame` API remains independent of editor UI and available to automation.

## D-015 — Random-access frame seeds

**Status:** Accepted — 2026-07-21

Derive each `frame_seed` from `(base_seed, frame_index)` with a fixed integer-mixing function, then initialize a fresh `FRandomStream` for that frame. Do not consume one mutable RNG across the run. A frame can therefore be reproduced or regenerated independently, and adding work to an earlier frame cannot shift every later sample.

## D-016 — Separate deterministic products from operational timing

**Status:** Accepted — 2026-07-21

Keep per-frame and aggregate generation times in `run_manifest.json`, not in frame metadata. RGB, mask, and per-frame JSON are deterministic source products; wall-clock time is useful evidence but cannot be byte-identical across runs. The comparison tool ignores run identity/timing and hashes only the deterministic contract.

## D-017 — Kinematic bounded randomization before physics

**Status:** Accepted — 2026-07-21

The ten-frame gate samples one object's XY/yaw, an orbit camera pose/FOV, and fill-light intensity inside declared bounds. Physics scatter is deferred until this simpler transform path is proven. This isolates seed, synchronization, export, and validation failures from Chaos solver state.

## D-018 — One shadow-casting key; shadowless randomized fill

**Status:** Accepted — 2026-07-21

Use the directional key light as the single readable shadow source. The randomized point fill is `Movable` and does not cast shadows. A stationary shadow-casting fill leaked cached shadow state between otherwise identical batches; disabling its secondary shadow made all RGB hashes repeatable and also removed an undesirable double-shadow studio setup. Capture-specific post processing disables MegaLights, dynamic GI, Lumen reflections, and AO so the narrow baseline does not inherit stochastic or temporal project rendering state.

## D-019 — Versioned five-class YCB registry

**Status:** Accepted — 2026-07-21

Keep source identity, expected physical dimensions, normalized FBX path, Unreal destination, and stable class/instance IDs in `Config/SyntheticWorkbench/ycb_objects.json`. Import through the idempotent Unreal Python script. The registry is configuration evidence; class IDs must not depend on actor discovery order.

## D-020 — Rotating three-object kinematic smoke policy

**Status:** Accepted — 2026-07-21

Activate three of five registered objects per frame, rotate the start index by frame, and place them in deterministic lateral slots with bounded jitter and yaw. This guarantees all-class coverage in ten frames while keeping visibility failures attributable. Heavy occlusion and physics are separate later experiments.

## D-021 — Compiled white target and black depth occluder materials

**Status:** Accepted — 2026-07-21

For each active instance, render all active meshes at native mask resolution: the target uses a saved white material instance and other meshes use a saved black material instance so they still write depth. Threshold only true white pixels, then CPU-compose the exact 24-bit ID. Saved material instances were selected over per-pass dynamic parameter overrides after the latter stayed at the parent default in rendered proxies.

## D-022 — Exposure validation must permit naturally black products

**Status:** Accepted — 2026-07-21

Report near-black fraction, but do not reject an object merely because more than 2% of its texture is black. Reject only near-total darkness or a low 99th-percentile luminance, while retaining clipping, sharpness, and boundary checks. This distinguishes an underexposed frame from valid black rubber on `035_power_drill`.

## D-023 — COCO boxes and areas derive from visible mask support

**Status:** Accepted — 2026-07-21

COCO `bbox` is the inclusive visible-pixel extent `[x,y,width,height]`, and `area` is the count of pixels carrying that instance ID. Category definitions come from the run manifest class catalog. Projected bounds and mesh surface area are never annotation authorities.

## D-024 — Active scene objects are not necessarily visible annotations

**Status:** Accepted — 2026-07-21

Single-frame validation permits active metadata objects that have zero visible mask pixels and reports them in `invisible_instance_ids`; they receive no bbox or COCO annotation. Batch smoke validation remains stricter and requires every deliberately placed active object to be visible above the configured pixel minimum.

## D-025 — Measure occlusion from visible and amodal mask support

**Status:** Accepted — 2026-07-22

For each active instance, record a depth-tested visible silhouette and a target-only amodal silhouette. Define `visible_fraction = visible_pixel_count / amodal_pixel_count` and `occlusion_fraction = 1 - visible_fraction`. Keep bbox and COCO area derived only from visible pixels. This makes overlap measurable without pretending that projected mesh bounds are ground truth.

## D-026 — Bound useful occlusion instead of accepting disappearance

**Status:** Accepted — 2026-07-22

Rotate deterministic low/medium/hard placement profiles with lateral spacings 18/10/12.75 cm and separate depth lanes. Batch validation requires at least 1,000 visible pixels and rejects occlusion above 70%. The accepted 50-frame proof contains 11 medium and 2 hard instances with zero severe samples.

## D-027 — Quantize serialized transforms, not rendered state

**Status:** Accepted — 2026-07-22

Serialize vectors and rotators at `1e-6` precision. Re-reading an identical actor transform can otherwise produce platform math noise around `1e-14`, making every metadata hash differ even when RGB, mask, and scene state are identical. Quantization removes only meaningless representation noise and does not alter the applied transform.

## D-028 — Scene-wide RGB material readiness

**Status:** Accepted — 2026-07-22

Call `EnsureIsComplete`, request mip residency, and dirty render state for materials on every visible scene mesh before warmup and recording. Warming only labeled objects allowed the saved workbench material to render through a grey fallback after cold restart. Background pixels are model inputs and receive the same readiness guarantee as labeled pixels.

## D-029 — Engine-native Editor lifecycle only

**Status:** Accepted — 2026-07-22

Save and close with Unreal MCP (`save_dirty_packages`, then `quit_editor`), verify the MCP endpoint is offline, install a compiled DLL, and launch `UnrealEditor.exe` directly with the quoted `.uproject` path and `-ModelContextProtocolStartServer`. Never enumerate or kill processes. If MCP disappears before shutdown is requested, require a user-confirmed normal close.

## D-030 — Freeze disjoint splits before model evaluation

**Status:** Accepted — 2026-07-25

Keep train/validation/test base seeds, frame counts, and output directories in `dataset_splits_m5.json`. Audit every derived frame seed for cross-split collisions and record the canonical configuration hash. Validation selects checkpoints; test is evaluated once after selection. Real YCB-Video remains outside all M5 tuning.

## D-031 — COCO-initialized ready-made detector as the first baseline

**Status:** Accepted — 2026-07-25

Use torchvision Faster R-CNN MobileNetV3-320-FPN with official COCO weights and replace its classification head with background plus the five stable YCB classes. Fine-tune using synthetic YCB frames only. Describe the result as COCO-initialized synthetic-only fine-tuning so generic real-image pretraining is not hidden.

## D-032 — Direct, auditable AP@0.5 evaluation

**Status:** Accepted — 2026-07-25

Use class-wise greedy score-ordered IoU matching at threshold 0.5, interpolated precision-recall AP, and explicit score-threshold precision/recall. Keep the implementation dependency-light and unit-test perfect predictions plus high-confidence false positives. This first baseline does not claim COCO mAP@[.5:.95].

## D-033 — Calibrate RGB gates across object appearance

**Status:** Accepted — 2026-07-25

Use a 4% all-channel white-clip limit and a 100 interior Laplacian-variance floor plus the independent boundary-contrast gate. A 2% clip limit falsely rejected small printed white regions on the cracker box; a 250 sharpness floor falsely rejected visibly sharp but smooth mustard-bottle views. Quality gates must detect image failure rather than texture identity.

## D-034 — Version placement changes and never mix rejected runs

**Status:** Accepted — 2026-07-25

Large-scale validation exposed failures missed by the 50-frame pilot. Version placement policy and output directory after every spacing change. The M5 accepted policy is v4 with low/medium/hard lateral spacing 18/12.75/13.5 cm. Preserve earlier `narrow`/`narrow_v2` runs as rejected evidence; only `narrow_v3` is training input.

## D-035 — Prove the engine-only lifecycle before relaunch

**Status:** Accepted — 2026-07-25

Stop through Unreal MCP by saving dirty packages and calling `quit_editor`, then require both MCP-offline state and a normal project-log closure. Start only after that proof, directly invoking the quoted `.uproject` with `-ModelContextProtocolStartServer`. Never enumerate or kill processes. For `.cpp`-only builds, run existing MSVC response files from `UE_5.8/Engine/Source`, whose relative include/library paths are authored for that working directory.

## D-036 — Freeze real YCB-V selection before detector inference

**Status:** Accepted — 2026-08-02

Use all 900 official BOP19 YCB-V keyframes across the twelve real test scenes, including 75 frames with no target-class annotation. Build target boxes and areas from BOP visible-instance masks, map only the five fixed Synthetic Workbench classes, and freeze the manifest hash before running any checkpoint. BOP listed boxes and visible-pixel counts are audit references, not annotation authorities.

## D-037 — Domain randomization changes recorded RGB formation, never labels

**Status:** Accepted — 2026-08-02

Keep geometry, camera, exact instance masks, COCO conversion, dataset size, model recipe, and real manifest comparable to the narrow baseline. `domain_randomized_v1` varies only deterministic frame-seed-derived white balance, saturation, contrast, gamma, movable shadowless fill-light colour/intensity, and transient table roughness. Temporal effects, blur, stationary key-light mutation, and unlabeled occluding geometry remain forbidden. Every applied value is serialized in frame metadata.

## D-038 — Isolate both Editor-startup dotnet launch paths

**Status:** Accepted — 2026-08-02

UE 5.8 has two independent startup paths that invoke the broken dotnet host on this machine. `FTurnkeySupportModule::UpdateSdkInfo` is suppressed by `-unattended`; `TargetPlatformManagerModule::LaunchUBTValidatePlatformsProc` separately calls `Build.bat -Mode=ValidatePlatforms` unless engine-owned environment variable `UE_SKIP_UBT_SDK_SETUP=1` is present. Automated GUI launch must run outside the filesystem sandbox with both guards, then reject the session unless the new project log proves no Turnkey detection, no `Launching UnrealBuildTool`, and a valid Zen data path. Keep the exact process handle returned by the launch and terminate only that owned instance if MCP startup fails, so aborting the controller cannot leave a hidden Editor.

## D-039 — Disable Nanite for exact low-poly annotation silhouettes

**Status:** Accepted — 2026-08-02

Keep Nanite disabled on all five low-poly YCB meshes used by the instance-mask renderer. The cracker box was the only Nanite-enabled import and produced session-dependent one-pixel cluster-raster boundaries: 510/1,000 paired train masks differed, primarily on instance 1. Disabling Nanite through `StaticMeshEditorSubsystem`, saving the asset, cold-reloading it, and repeating two independent narrow/domain probes restored byte-exact RGB/mask/metadata repetition and exact narrow/domain masks. Nanite provides no useful geometric benefit for these small source meshes and violates the stronger annotation determinism requirement.

## D-040 — Treat fixed three-object scenes as the controlled baseline, not deployment coverage

**Status:** Accepted limitation — 2026-08-02

Milestone 6 keeps exactly three active targets per synthetic frame so renderer A/B geometry remains tightly controlled. Faster R-CNN does not impose a three-detection output count, but fixed cardinality is still a learnable dataset correlation and provides no target-empty negative training images. The next dataset version should deterministically sample zero through five active targets, include explicit empty frames, balance per-class exposure, and report metrics by target count. Do not mix that geometry-policy change into the completed M6 renderer comparison.

## D-041 — Report domain-randomization v4 as a measured negative overall result

**Status:** Accepted — 2026-08-02

On the frozen 900-image real manifest, domain randomization v4 changes mAP@0.5 from `0.528276` to `0.523298` (`-0.004978`), precision from `0.279233` to `0.265620`, and recall from `0.583445` to `0.587450`. It improves cracker-box and soup-can AP but hurts sugar-box and power-drill AP. Preserve this result without tuning on the real set. The correct conclusion is that this broad photometric policy is not uniformly beneficial; the next experiment should isolate factors and add scene/cardinality diversity rather than intensify all photometric ranges together.
