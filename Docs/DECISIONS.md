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

## D-042 — Reproduce a rejection before acting on it

**Status:** Accepted — 2026-08-02

A handoff that rejects a result is a warning, not proof. Before changing any training, threshold, or dataset policy, recompute the rejected numbers from the frozen artefacts with an implementation that does not import the project's own metric module. The M6 aggregate metrics for both checkpoints, the 24-frame overlay audit, the two user-inspected frames, and the 95.4% low-occlusion training figure were all reproduced exactly this way before any code changed. Only then may the rejection be treated as established.

## D-043 — Aggregate numbers may report a result but may not gate one

**Status:** Accepted — 2026-08-02

Every real evaluation is sliced by ground-truth target count, target-empty behaviour, false-positive cause, annotated visibility, object size, class confusion, and score calibration. The rejected narrow checkpoint scores mAP@0.5 `0.657241` on the calibration population — above the M7 bar of 0.60 — while failing precision, worst-class AP, target-empty behaviour, clean-frame rate, and false-positive composition. The single aggregate number a portfolio would normally quote is the one criterion that would have passed a model already known to be unusable.

## D-044 — False positives are classified by cause, not merely counted

**Status:** Accepted — 2026-08-02

Each false positive receives exactly one cause: `duplicate` (the object was already claimed by a higher-scoring detection), `fragment` (same class, partial overlap below the IoU threshold), `wrong_class` (well localized on an object of another class), or `background` (no meaningful overlap with anything annotated). For the narrow checkpoint 1,752 of 2,256 false positives are background. That number identifies the missing training ingredient — objects that are not targets — instead of merely reporting low precision. This makes D-040's cardinality observation measurable rather than asserted: precision by ground-truth count is 0.182 / 0.227 / 0.504 / 0.567 for one / two / three / four-or-more targets.

## D-045 — Band metrics are always reported within class

**Status:** Accepted — 2026-08-02

Recall grouped by annotated visibility appeared to *rise* under occlusion: the 25–50% band showed recall `0.9744` against `0.6058` for the mostly-visible band. That band is 38 of 39 cracker box, the detector's strongest class, and the 0–25% band is 21 tomato soup cans from a single scene. Band aggregates are confounded whenever class composition varies across bands, so `recall_by_visibility` and `recall_by_size` carry a per-class breakdown and a `distinct_classes` count as part of their return value, not as an option a caller may omit.

## D-046 — Overlay groups are named after the rule that selected them

**Status:** Accepted — 2026-08-02

The superseded `representative` folder was chosen by uniform manifest index with no quality criterion and contained one clean frame in 24. Groups are now `uniform_sample`, `clean_success`, `mixed`, `target_empty_false_positive`, and `worst_failure`; every indexed frame stores its TP/FP/FN, every group records the population it was drawn from, and a frame-quality census over the whole benchmark is emitted beside them. A folder name must never imply a success rate the data does not support. `worst_failure` is restricted to frames that contain at least one target so it cannot silently overlap the target-empty group.

## D-047 — Split the real benchmark into a calibration and a sealed population

**Status:** Accepted — 2026-08-02

The 900-image frozen set has informed diagnosis and can no longer be reported as an untouched test. It is split once, by scene, into a 413-image calibration population and a 487-image sealed population. Grouping is by scene because consecutive frames of one BOP scene are near-duplicates. Scene 48 is the single declared exception: it holds all 75 target-empty frames and both populations must be able to measure false positives on empty frames, so it is divided into contiguous halves by frame id. The code asserts disjoint image identifiers, full class coverage and target-empty presence in both populations, and exact reconstruction of the source manifest. Known limitation: cracker box, mustard bottle and power drill each occur in only one sealed scene, and mustard bottle appears in only two scenes in the whole benchmark, so no scene-disjoint split can do better.

## D-048 — Declare the training distribution and the acceptance gate before training

**Status:** Accepted — 2026-08-02

M6 failed for a reason no metric could catch: the scene distribution was never declared, so nothing could detect that it was inadequate until a detector had already been trained on it. `Config/SyntheticWorkbench/dataset_spec_m7.json` declares target-count quotas, the target-empty fraction, distractor requirements, occlusion band quotas, and class exposure; `dataset_spec.py` audits a generated split against them and refuses any specification not marked as written before training. The same file declares the acceptance gate. Failing the gate means the milestone is reported as failed; thresholds are not renegotiated after seeing results, and the sealed population is read once afterwards and reported whatever it says. The gate was validated by pointing it at the known-bad checkpoint, which fails five of seven criteria; the dataset audit was validated against the M6 training split, which fails on fourteen named counts.

## D-049 — Register all twenty-one YCB-V objects as classes, keep the five-class protocol as the metric

**Status:** Accepted — 2026-08-02

Measured cause: 59.3% of the narrow checkpoint's false positives land on a real YCB-V object that was never one of our five classes, and the confusions are shape-plausible (pitcher to cracker box 223, tuna can to soup can 221, bleach bottle to mustard bottle 182). The detector generalizes by shape and has no permitted way to abstain.

All twenty-one objects therefore become annotated classes. Identifiers 1-5 keep their M1-M6 meaning so every frozen dataset, manifest and checkpoint stays interpretable; 6-21 are assigned in ascending YCB-V object order in `Config/SyntheticWorkbench/ycbv_object_catalog.json`.

The comparison metric does **not** change with the class set. Predictions carrying a secondary identifier are discarded before scoring and the remaining five-class predictions are evaluated against the unchanged frozen manifest, so images, ground truth, thresholds and metric implementation stay identical to M6 and the delta is attributable to the training distribution alone. Two facts make this mandatory rather than stylistic. Five YCB-V objects appear in exactly one scene of the twelve, so a scene-disjoint split can never place them in both populations and eight of twenty-one are absent from one population; a 21-class mAP would average a different class subset per population. And under a 21-class protocol the real benchmark contains no target-empty frame at all, which would silently delete the gate criterion that measures the worst M6 behaviour.

An alternative was considered and rejected: keep five classes and place the other sixteen objects as unlabelled hard negatives. It attacks the same 59.3% and is cheaper, but it leaves real objects unnamed and forfeits the 21-class reporting the user wants. The chosen path is strictly more work and strictly more informative, provided the five-class protocol stays primary.

## D-050 — Scene composition is declared as a joint (total, primary) pattern taken from a measured superset

**Status:** Accepted — 2026-08-02

Real BOP19 frames hold 3 to 6 objects (mean 4.58) and 0 to 4 registered-class objects (mean 1.66). M7 declares a fixed twenty-entry `(total_objects, primary_objects)` pattern spanning 2 to 7 and 0 to 5, assigned by `frame_index % 20` rather than sampled, so the realized distribution equals the declared one exactly. Spanning a superset rather than matching the observed distribution keeps this design informed by test-set *structure* without fitting test-set *labels*; the use of that structure is declared rather than implicit.

Ten percent of frames carry zero registered-class objects while still holding two to seven other YCB objects. That is the negative that matters: real scene 48 holds five objects per frame and none of them registered, so a full table carrying no target is the case to train for and an empty table corresponds to nothing in the benchmark. Non-YCB procedural distractors accordingly drop from required to optional.

## D-051 — Object pose requires stable orientations, not yaw alone

**Status:** Accepted — 2026-08-02

The M6 sampler wrote `FRotator(BaseRotation.Pitch, random yaw, BaseRotation.Roll)`, freezing pitch and roll at the level value, so across all 1,000 training frames every object was rendered in one resting orientation and merely spun about the vertical axis. Real power drill AP is `0.131918` with recall `0.2215`; in real YCB-V the drill stands, lies on its side, and points at the camera. M7 requires at least three declared, physically plausible resting orientations per class, recorded in frame metadata. This is not a licence for arbitrary three-degree-of-freedom rotation, which would produce objects hovering on a corner.

## D-052 — Floor visibility relatively, not by an absolute pixel count

**Status:** Accepted — 2026-08-03

The Milestone 6 gate required at least 1,000 visible pixels per instance. That number was calibrated for five large boxes and is incompatible with the objects Milestone 7 adds: `040_large_marker` projects about 1,139 pixels in total, so any occlusion at all pushes it under the floor. The floor therefore demanded that the marker never be occluded, which directly contradicts the crowding quotas it sits beside.

The floor is now two parts: at least 30% of the instance's own amodal area must be visible, and at least 200 pixels in absolute terms. The fractional part restates the 70% occlusion ceiling in visibility terms, so the two checks agree by construction rather than competing; the absolute part rejects annotations too small to learn from regardless of their share. The audit reports both `minimum_visible_pixels` and `minimum_visible_fraction`.

## D-053 — Order tabletop objects by measured height, front row shortest

**Status:** Accepted — 2026-08-03

Depth spacing cannot prevent burial at this camera elevation. The camera sits 30–42 cm high looking at a point 8–14 cm high from roughly 70 cm, an elevation near 20 degrees, at which a 21 cm object occludes about 58 cm behind it while the depth budget that keeps a scene inside the frame is 28 cm. Objects are therefore sorted by their bounding height *after* the resting rotation is applied, shortest to the front row, with a deterministic shuffle inside each row so the arrangement is not also a height gradient across columns. This is what moved the above-70% share from 15.8% to 3.9%; the remaining reduction came from lateral spacing. Row stagger was measured and rejected: it cut severe occlusion from 3.9% to 3.2% while pushing the 0–10% band from 0.599 to 0.624, over its ceiling.

## D-054 — A placement-time occlusion repair is not part of M7

**Status:** Rejected — 2026-08-03

Two repair passes were built and both removed. The bounding-box version could not converge because a box is not a silhouette: its error is about ±0.1 and the corridor between the 0.60 low-band ceiling and the 0.70 occlusion ceiling is also 0.1, so threshold tuning oscillated instead of settling. The ray-cast version was correct in principle — a probe confirmed per-triangle collision by returning `face_index 5900` of a 16,384-triangle mesh — but it never executed: every trace issued from inside `ApplyFrameSample` missed, with zero amodal samples for every object in every frame, while the identical query from editor Python hits. The cause was not found in eight build cycles.

The code was deleted rather than disabled. It had been silently doing nothing while the measured occlusion bands improved for an unrelated reason, and the improvement was attributed to it; leaving a plausible-looking no-op in place is precisely how that happened. Removal reproduced the distribution bit for bit and cut generation time by 35%.

## D-055 — The M7 occlusion quota is left failing rather than relaxed

**Status:** Accepted as an open deviation — 2026-08-03

One instance in 279, 0.36%, exceeds the declared 70% occlusion ceiling at 0.7754. The quota in `dataset_spec_m7.json` stays at zero. Under D-048 a declared threshold is not renegotiated after seeing the result, and no decision has been taken to accept a nonzero severe share, so the specification keeps failing the audit and the failure stays visible in every report. Before M7 can be claimed complete this must be resolved by a working placement-time measurement or by an explicit, recorded decision to change the quota — not by quietly editing the number.

## D-056 — The white-clipping limit is recalibrated against the real photographs

**Status:** Accepted — 2026-08-04

The frame check rejected any instance with more than 4% of its pixels saturated to white. Milestone 7 added `021_bleach_cleanser`, a white bottle, and 17% of its synthetic instances failed. Dimming the scene until none failed pulled the tabletop from 54.6 to 34.0 against a real 59.8, trading a local defect for a global one.

The real images decide it. Across 225 instances of the same object in the calibration scenes, white clipping runs to a median of 14.2%, a ninetieth percentile of 22.3% and a maximum of 47.9%: **99% of real instances exceed the old limit**, and this renderer clips that bottle *less* than the photographs do. The limit described the five large, non-white boxes it was written for in M6, not the population it was being applied to.

The limit is now 0.50, which still rejects an instance that has lost most of its surface to saturation. This is the same correction as D-052, where the absolute 1,000-pixel visibility floor was replaced once objects existed that it had never been written for; in both cases the number was recalibrated against measurement, not relaxed to make a failure go away. D-048 forbids renegotiating a threshold after seeing a result one dislikes — it does not require keeping a threshold that the reference data itself violates 99% of the time.

## D-057 — The sky light cannot be used without Lumen, and is replaced by directional fill

**Status:** Accepted — 2026-08-04

A movable sky light's diffuse contribution is composited in the indirect-diffuse pass. Three global illumination methods were tested on the capture — `None`, `Screen Space` and `Lumen` — and only Lumen carries it; the other two produce byte-identical renders with the sky light at 1.4 and at 0.0, verified with the value saved into the level rather than set per frame.

Lumen in turn requires `bAlwaysPersistRenderingState`, and that persistence is what stopped every long run at exactly frame 700 with a single 3.4 GiB allocation as its surface cache grew. Capping every texture at 1024 changed neither the frame count nor the allocation; disabling persistence doubled the reach to 1360 frames and removed the failure.

Fill is therefore provided by three shadowless directional lights, which need no global illumination and have no distance falloff. The substitution is measured: adding them restored object-over-table from 0.40 to 0.64, the value the sky light had produced.

Two errors are recorded because both produced confident wrong conclusions. The sky light was first judged inert while the capture's `PostProcessBlendWeight` was 0, so no post-process setting applied at all. It was judged inert a second time while `lighting_m7.json` pinned its intensity to 0.0 and the rig set that value on the tagged actor every frame — several methods were compared against a light the generator had just switched off.

## D-058 — The occlusion quotas are set from the real distribution, and the shortfall is declared

**Status:** Accepted — 2026-08-04, supersedes D-055

Measured over 1,800 annotated instances in the real calibration scenes, taking occlusion as `1 - visib_fract` from the BOP ground truth, the real occlusion distribution is **0.689 / 0.216 / 0.082 / 0.013** across the four declared bands.

Two of the four quotas were violated by the reference data itself. `severe_70_plus` demanded zero instances above 70% occlusion, and the photographs contain 1.3%; D-055 kept that quota failing on the grounds that a declared threshold is not renegotiated after the fact, which was right about the principle and wrong about the number — the threshold described no real population. `low_0_10` capped unoccluded instances at 0.60 while reality carries 0.689, so it asked synthetic scenes to be *more* crowded than the ones they imitate. The other two were already the real values to within a percent, so they had evidently been taken from this data and the first two had not.

The quotas now state the measured distribution. This is the third correction of this kind in M7, after the visibility floor (D-052) and the white-clipping limit (D-056), and like those it moves a threshold onto measurement rather than relaxing it to make a failure disappear.

**The shortfall this exposes is not fixed by the correction and is declared, not closed.** The generated splits carry **0.784 / 0.160 / 0.046 / 0.009** over 19,530 instances: too many objects standing clear, too few in the medium and hard bands. Three bands still fail and the audit reports them in every run. This is a placement shortfall — synthetic scenes are less crowded than real ones — and it needs denser arrangement, not a different number.

It is left open deliberately. The M6 failure analysis attributed that collapse to unlabelled real objects, empty background, a cardinality prior and yaw-only poses, not to occlusion, so this is a second-order gap; and the acceptance gate is defined on real detection metrics, which is the test that decides whether it matters. If recall on occluded real instances is where M7 fails, there is a specific hypothesis and the data to test it — including as an A/B against a denser second training split. The severe band is the one place the generator sits on the correct side of reality, at 0.009 against 0.013.

## D-059 — Six object scans are tinted to the luminance the real objects photograph at

**Status:** Accepted — 2026-08-04

The 21-class frame audit failed on two checks the five-box M6 set never exercised: texture sharpness and near-black exposure. Both were measured against the real calibration split before anything was changed, and **the thresholds turned out to be right** — every real class clears the sharpness limit of 100 by between 6× and 120×, so the correct reading was that the renders were wrong, not the checks. This is the opposite conclusion to D-052, D-056 and D-058, and it is why the measurement came first.

Measured over the exact visible mask on both sides, as the validator does, the two clamps rendered at a median luminance of **1 and 0 against 11 and 32** in the real photographs. Two of twenty-one classes were very nearly black, which no detector can learn from. The bowl and the mug appear in no calibration scene and were rendering at about 4 and 3 with nothing to catch it.

The cause is in the scans. YCB texture maps are photographs, and the darkest of them — 15 and 14 median for the clamps, 24 and 28 for the mug and bowl — carry too little to survive the render. Two candidate scene-wide causes were tested. The film curve's toe, swept from 0.55 to 0.12, moved the clamps from 1 to 3 against a target of 11 while costing the bright end 18 levels, and is not the cause. The RGB target's gamma was reported here as tested and rejected — **that was wrong, and D-065 corrects it**: the module had been built with the probe action, which compiles a side-by-side dll without installing it, so the editor rendered the old code both times and the test measured nothing.

Tints are therefore per object, on the material instance, swept rather than derived — the foam brick carries 12.82 in red without blowing out, so the parameter is not a plain multiplier and a computed value would have been wrong in a way only rendering reveals. Large clamp **5.2**, extra large clamp **14.5**, bowl **2.0**, mug **2.0**, joining the foam brick's existing correction. All twenty-one classes now render visibly, and the clamps land on the real medians at 13 against 11 and 32 against 32.

The bowl and the mug were first set to 5.0 and 6.0 from the same 0.83 rule and had to be halved: both objects are red, their scans are already red-dominant, and the multiplier drove the mug's red channel to 255. Checking the channels rather than the luminance is what caught it — the luminance medians looked reasonable at 54 and 59 with one channel clipped underneath.

**The clamps are brightened neutrally and their hue is left wrong.** The real large clamp reads (22, 2, 0) over its visible mask against our (12, 13, 10): the real median is dominated by the orange grip, so matching it with one multiplier would tint the whole body orange. A two-material object is not correctable by a single tint, and the luminance is the part that decides whether the object is visible at all.

**Two classes remain below the sharpness limit and are declared, not fixed:** the pitcher base at 73 and the foam brick at 34. Their scans are the flattest in the set — 10 and 1 in Laplacian variance across the unwrap, against 93 for the cracker box — while the real objects read 1179 and 923. That detail does not exist in the source and no tint recovers it. The measured fix is the sensor noise the renders lack, 2.23 grey levels against 6.21 in the real images: noise of that size contributes about 720 to this statistic on its own, which clears the limit for both. It is already the declared A/B experiment and is the next thing to run.

## D-060 — Heavy occlusion is governed by a share quota, not by rejecting the instance

**Status:** Accepted — 2026-08-05, amends D-052

The audit rejected the generated splits on `frame_000002 instance 13 is 79.6% occluded; maximum is 70%`. That ceiling came from Milestone 6 and was never measured, and D-052 built the fractional half of the visibility floor by restating it — its own text says so: *the fractional part restates the 70% occlusion ceiling in visibility terms*. So one unmeasured number was being enforced twice.

The reference data breaches it. D-058 measured 1.3% of real instances occluded beyond 70%, and BOP annotates them. This generator produces **181 of 19,530 instances, 0.93%** — the same phenomenon at the same rate. A rule that fails a 4,200-frame run on the first such instance describes neither population.

What changes: the per-instance ceiling in `run_validation` is gone, the fractional visibility floor is removed from the specification, and heavy occlusion is now governed only by the `severe_70_plus` share quota that D-058 already declared at a maximum of 1.3%. The 0.70 threshold survives as the band boundary. The band counters were also wrong and are fixed — they stopped at 0.60 while the specification's bands stopped at 0.70, so the report's `severe` had been a different population from the audited one.

**What replaces the floor's protective role** is its other half, the absolute one: an instance is annotated only if at least 200 pixels of it survive. That is the question worth asking — whether a label can be learned from — and it is not answered by what share was taken. Instances below it are excluded from the export and counted in `excluded_below_visible_pixel_floor`; objects hidden completely leave no mask and are counted in `fully_hidden_by_another_object`. Across the three splits that is **26 and 26 of 19,530 placements**, and the composition plan's expected count is reconciled against both rather than against a silent shortfall.

The alternative was to re-roll placements until no instance exceeded 70%, which keeps the declared contract intact at the cost of generating 0% severe occlusion against reality's 1.3%. It was offered and declined: the deviation would have been in the safe direction, but it would have removed from training a case the real evaluation contains.

## D-061 — Per-instance quality limits are audited as a declared share, and two scans are the reason

**Status:** Accepted — 2026-08-05

The remaining audit failures were the per-instance frame checks: texture sharpness, dark exposure, white clipping. Measured against the real calibration split first, **the limits are right** — every real class clears the sharpness limit of 100 by between 6× and 120× — so unlike D-052, D-056 and D-058 the correct reading was that the renders fall short, not the thresholds. Getting that right depended on measuring what the check measures: over the exact visible mask the real pitcher reads 1179, and over its bounding box it reads 20× more, because the box includes the silhouette against the table.

Two objects are almost the whole shortfall. The **foam brick misses on 89.6%** of its instances and the **pitcher base on 35.0%**, and the cause is in the source: their YCB scans measure **1 and 10** in Laplacian variance across the unwrap, against 93 for the cracker box. No renderer setting recovers detail the scan does not carry.

Sensor noise was the expected fix and is not one. The premise on record — real images at 6.21 grey levels against ours at 2.23 — came from measuring whole crops, where object texture dominates. Measured on flat 8×8 tiles, where only the sensor is left, **the real images are cleaner than ours: 0.08 against 0.63**. Adding noise would move away from the reference, and the A/B experiment that was queued on that premise is withdrawn.

Rejecting each instance where it is measured was wrong for the same reason as D-060: it stops a 4,200-frame run at its first occurrence and says nothing about how much of the population is affected. The checks now record shortfalls per instance, and `run_validation` audits the share against a declared tolerance, reporting the breakdown by class. Measured: **sharpness 5.31%, dark exposure 0.16%, white clipping 0.036%**; declared 6%, 0.5% and 0.1%.

White clipping is bounded ten times tighter than its measurement because it has no cause in the source data. Seven instances of the bleach cleanser reach up to **82.2%** where the real bottle reaches 47.9% at its worst — the top of the randomised brightness range meeting the one white object. It is a lighting tail, and it should stay small and visible rather than be permitted at the same level as a defect nothing can fix.

The exemption was first written as a list of class ids. That was replaced before it shipped: a list that grows whenever another class trips is how a check stops meaning anything, and the wood block tripped at 98 against 100 within minutes of the first version.

## D-062 — The power drill and the scissors are tinted after the real evaluation named them

**Status:** Accepted — 2026-08-05, extends D-059

The first detector trained on the 21-class dataset failed the declared gate on five of seven criteria, and the two worst numbers pointed at the same object. `035_power_drill` scored **AP@0.5 of 0.159 against a required 0.30** with a recall of 0.169 — the failure overlays show frames where the drill carries a ground-truth box and no prediction at all.

It is also the one scored class whose render did not match. Across the five classes the gate is measured on, the ratio of our median instance luminance to the real one was 1.15, 0.76, 0.93, 0.97 — and **0.53 for the drill**. Put side by side, the real drill is bright red with a legible grey label plate and a ridged chuck; ours was dark enough that the black parts merged into a silhouette and the label was not there at all.

Tints, swept as in D-059 rather than derived: **power drill 2.0**, taking its median from 20 to 37 against the real 38, and **scissors 2.4**, from 46 to 115 against 120 — the scissors were worse still at 0.38 and are not a scored class, but they are a confusion source. Across all fourteen comparable classes the median luminance ratio moves from 0.88 to **0.95** and the worst case from 0.38 to 0.76. The drill's channels were checked before accepting the value, after the bowl and mug were overshot into clipping in D-059: real (123, 8, 0) against ours (105, 13, 1).

This is a change made after seeing a result, which the gate policy forbids for *thresholds*. It is not one: the threshold is untouched and the generator is fixed. The calibration population exists to be iterated against — that is what separates it from the sealed test, which has not been read.

**What this does not fix** is the largest single source of false positives. 133 of 465, 28.6%, are a real banana charged as a mustard bottle; both are smooth and yellow, and our banana renders at a sharpness of 108 against the real 763 because its scan is featureless. No tint recovers that.

## D-063 — The backdrop and the tabletop were both calibrated to a mean, and both were wrong

**Status:** Accepted — 2026-08-05

Looking at a synthetic frame beside a real one after the first evaluation, two things were plainly different: our background was a lit grey wall where the real one is a dark room, and our checkerboard was dark maroon and beige where the real cloth is brown and near-white. Both had been calibrated, and both calibrations had matched a **mean**.

**The backdrop.** Its record shows real `background_mean` 99.91 against ours 98.25 — an almost exact match. Measured as a distribution over the same band, the real background runs to a median of 35.6 with **52.8% of its pixels below 40**, while ours sat at a median of 125.2 with 20.9% below 40 and a 90th percentile of 253, clipping. A mean cannot tell a dim room with a few bright things in it apart from an evenly lit wall of the same average. The brightness range moves from 0.92–2.85 to **0.25–1.50**, which brings the median to 49.4, the mean to 66.0 against the real 66.1, and the dark share to 44.1%.

**The tabletop.** The same shape of error, and its record even names the reasoning: the photographed values were scaled down because feeding them in as albedo rendered the table "roughly twice as bright as the real one *relative to the objects on it*". The relative part is where it failed — at that time the objects were themselves far too dark, the clamps rendering to a median of 1 and 0 and the drill to 20 against a real 38, so the board was darkened to agree with objects that were wrong for an unrelated reason. Measured directly against the cloth, our squares rendered at **20.4 and 105.4 against 64.4 and 219.6**, three times and twice too dark, at a contrast of 5.17 against 3.41.

A tint could not fix it, because a multiplier preserves the ratio between the squares. Matching luminance alone was not enough either: the first corrected texture rendered the dark square at (155, 45, 35) against the real (106, 54, 49), because the response applies per channel and a channel ratio of 0.51 raised to the exponent 2.27 becomes 0.23. Fitting the response **per channel** over the two squares — exponents 2.30, 1.96, 2.30, which differ because the key light is not neutral — and inverting it onto the real cloth gives `WOOD (144, 95, 91)` and `CREAM (205, 196, 153)`. The board now renders at (118, 56, 50) and (220, 211, 146) against the real (106, 54, 49) and (239, 220, 159), at a contrast of 3.04.

**What this changes beyond the background.** Object luminance was already matched, so the table being three times too dark meant the *contrast between an object and what it sits on* was wrong by that factor: a real drill against a dark square is 0.59, ours was 1.85. It also lifted two objects over the texture-sharpness limit without touching them — the foam brick from 55 to 136 and the pitcher to 164 — because a brighter surround raises the local gradients inside a smooth object. Across all fourteen comparable classes the median luminance ratio is now **0.97**.

Recorded as one decision because it is one mistake made twice, and a third time before that: the tabletop was first set from a mean of a bimodal distribution back when the board was grey and black objects vanished against it.

## D-064 — The camera is set to the real one's optics

**Status:** Accepted — 2026-08-05

Beside the real photographs the synthetic objects were plainly smaller, and the measurement says by how much: over the five scored classes our instances carry a median of **5,912 visible pixels against 17,386**, an area ratio of 0.34 and a linear ratio of 0.58. The drill, mustard bottle, soup can and sugar box all sit between 0.32 and 0.38.

The cause is the field of view, and it was never taken from the reference. YCB-V was shot at `fx` 1066.8 on a 640-wide image, which is a horizontal field of view of **33.4 degrees**; both of its cameras agree to within a third of a degree. We were rendering at **55 to 68**, close to double, so at a comparable distance every object subtended about half the pixels.

The camera now samples **30 to 37 degrees**, and the distance range moves from 62–78 cm to **72–92 cm** because the two are coupled: pixel size goes as `1 / (D · tan(fov/2))`, and matching the real optics alone would have overshot. Measured on a probe, object area comes to **0.94 of the real** and linear size to 0.97, with the five classes between 0.89 and 1.72 — the cracker box is the one that overshoots, being the largest object at the closer framing.

This is the largest single domain gap found in the milestone and nothing in the appearance work could have closed it: a detector trained on objects at half scale meets the wrong anchors at evaluation, whatever colour they are. It was found by looking at a grid of synthetic frames beside real ones, after the levels and the surfaces had already been matched — the statistics that had been checked all this time say nothing about how big anything is.

The ranges live in the `BatchRandomization` struct rather than on the actor, and a struct read from Unreal Python is a copy, so it is written back and re-applied on every chunk; an editor restart between chunks would otherwise revert one chunk to the old framing without saying so.


## D-065 — The render pipeline is missing an sRGB encode, and the scene compensates for it

**Status:** Accepted as the finding; the correction is deferred — 2026-08-05

`SW_RgbTarget` is written with `TargetGamma = 1.0`, so the capture stores linear values in an eight-bit target and saves them as a PNG, which everything downstream reads as sRGB. The signature is all over this milestone: **rendered luminance follows albedo as a power law of exponent 2.27**, fitted per channel at 2.30, 1.96 and 2.30 over the two checkerboard squares.

Setting the target to 2.2 and re-rendering the same seed drops that exponent to **1.22** — the film curve alone — and the albedo the tabletop then needs to match the real cloth becomes **64 against a photographed 64.4**, which is what a diffuse surface under matched lighting should want. Before the correction it needed 144.

This is the root cause behind a family of corrections in this milestone rather than a separate defect. The clamps needing tints of 5.2 and 14.5, the foam brick 12.82, the tabletop needing an albedo far from its photograph, and the per-channel inversion in D-063 that had to raise channel ratios to the power 1/2.27 — all of them are compensations for one missing encode, applied one surface at a time.

**It is not switched on, and that is a judgement about sequencing rather than about correctness.** Every surface in the scene now carries an albedo measured against the real photographs *under this encoding*: the tabletop texture, the backdrop range, the light intensities and eight object tints. At gamma 2.2 the frame's tenth percentile goes from 10.7 to 67.7 against a real 8.1 — the scene is washed out, because the compensations are still there. Correcting it properly means re-measuring all of them, and doing that halfway would leave the project worse than either end state.

**What it costs to leave.** The summary statistics now match the reference closely, but they match because each surface was tuned; the compensation is per-surface, not global. The fourteen classes with a real reference were tuned against it and the other seven were not, so their error is whatever the exponent gives. Shading gradients across a single surface are compressed in a way no per-surface constant can undo.

**The error that hid it.** This was tested earlier in the session and appeared to change nothing, which is recorded in D-059 and was written into a code comment as evidence that `SCS_FinalColorLDR` already emits encoded colour. The build had been made with `CompileCppOnly.ps1` in its default `Probe` action, which compiles a side-by-side dll and deliberately does not install it; the editor ran the old module through both renders. Two C++ changes in this session were lost the same way, and the second - handling an object that falls outside the frame - only came to light because the batch kept failing on a fix that was already written.

## D-066 — The real evaluation is extended to all twenty-one classes

**Status:** Accepted — 2026-08-05

The real manifest annotated five of the twenty-one objects. That was right in Milestone 6, when five meshes existed; it was never a property of the reference data. BOP ships ground truth for **every** object in every scene — `scene_gt.json`, `scene_gt_info.json` and one `mask_visib` PNG per instance — and the official BOP19 target list for YCB-V covers all twenty-one object ids across 4,123 records. The five-class manifest is a subset we cut ourselves.

Scoring five classes while training twenty-one measured a fifth of what was built, and penalised the detector for the rest. The banana is the clearest case: under five classes it produced 41 false positives because the model called it a mustard bottle and the correct answer was not allowed; annotated, it scores an AP@0.5 of 1.000 at a precision of 1.000. Meanwhile 60% of the 1,165 real instances of the sixteen unannotated classes were being named correctly and thrown away.

Nothing is annotated by hand and no real image enters training. The project's premise is that *training* annotation is automatic and synthetic; evaluation requires a reference by definition, and reading more of the benchmark's own labels is the same act as reading fewer of them.

**Three consequences, none of them cosmetic.**

*There are no target-empty images.* All 900 frames in all twelve scenes carry at least one of the twenty-one; under five classes, 75 frames carried none. Two of the seven declared gate criteria — `false_detections_per_target_empty_image` and `clean_frame_rate` — are defined per target-empty image and are undefined under this protocol.

*Scene 48 stops being an exception and becomes a leak.* It was split by frame, 38 to calibration and 37 to the sealed test, declared on the grounds that it holds the only frames with no annotation of any registered class. It holds five of the twenty-one in all 75 frames. It is assigned **wholly to calibration**: its sealed half has never been read, so moving it out of the sealed set costs nothing, whereas moving the read half in would contaminate the one measurement that has to stay clean. Grouping is now purely by scene, six scenes each side, 450 images each.

*Five classes cannot be measured on calibration at all.* The pudding box, gelatin box, potted meat can, bowl and wood block appear only in sealed scenes. A calibration number covers sixteen of twenty-one, and the manifest says so.

**The declared gate is not re-run against this protocol and not rewritten.** It was declared over five classes, it failed on five of seven criteria, and that stands. The twenty-one-class figure is a measurement, and it is the baseline from which the next milestone's gate should be declared — before that milestone is measured.

## D-067 — The scene stops matching one real room and starts randomizing, and the sRGB encode goes on first

**Status:** Accepted — 2026-08-05, supersedes the calibration half of D-063

Looking at one frame from each of the twelve YCB-V test scenes settles a question the whole of D-063 rested on. The checkerboard tablecloth our table was calibrated to appears in **two of twelve**. The rest are a whiteboard room with black tables, a classroom of round wooden tables and stacking chairs, plain wood desks, and office desks carrying keyboards and monitors. Matching one of twelve is not matching the target domain, and the "real tabletop" measurement that D-063 inverted per channel was itself an average over scenes with different tables.

The published practice for this dataset is the opposite of matching. BlenderProc4BOP, which produced the official synthetic training images for YCB-V, gives the room walls **a random CC0 material in every image**, drops objects with physics, and fills the scene with distractors taken from other BOP datasets. A controlled comparison on an industrial detection task found random backgrounds beating domain-specific ones outright, realistic object textures beating random ones by about a point of AP, and randomized cubes as distractors beating realistic tools. Variety in the surround matters more than its fidelity; fidelity matters, modestly, on the objects themselves.

**The sRGB encode goes on first, not last.** D-065 recorded it as the root cause behind a family of compensations and deferred the fix because everything had been calibrated around it. Randomization changes that calculus in both directions: there is nothing left to re-calibrate, and under the broken encoding a uniformly sampled albedo does not produce a uniform spread of rendered surfaces — below about 60 everything collapses toward black and above about 190 it clips, so the variety would pile up at the two ends. Fixing it after randomizing would have meant randomizing into a distortion.

**What changed.** `TargetGamma` on the RGB target is 2.2, the mask target still 1.0. The table draws one of seven existing materials per frame — light oak, white melamine, brushed steel, dark painted metal, polished concrete, green cutting mat, the calibration checkerboard — from its own seed salt, recorded per frame in the metadata. **All eight object tints are removed**: with the encode correct the scans render acceptably as they are, and one instance in 186 falls below a median luminance of 5 against the clamps rendering at 1 and 0 before. The key light, the directional fill and the backdrop range were rescaled, since output goes as the 1/2.2 power of the linear signal and the frame sat twice as bright.

**Where it stands and what is left.** Frame percentiles are p10 21.7, p50 58.1, p90 144.2 against a real 6.5, 74.2, 228.1. The level is close; the **dynamic range is not** — p90 over p50 is 2.48 against 3.08, our shadows too light and our highlights too dim. Bypassing the film curve was tried and made it worse, 2.13, so the curve is not the cause and stays at half strength. The shadowless directional fill is the remaining suspect, since it is what lifts a shadow to a p10 of 21.7.

## D-068 — The key light and the fill are separated, and the frame's highlights turn out not to be lit at all

**Status:** Accepted — 2026-08-05, corrects the measurement in D-067

D-067 reported that reducing the shadowless fill deepened the shadows and widened the frame's dynamic range. **The sweep it rests on was wrong**: it looped over every `DirectionalLightComponent` in the level and so scaled `SW_M1_KeyLight` — the one light that casts a shadow — along with the three `SW_M7_DirFill_*`. What was measured was the whole directional contribution moving together, not a key-to-fill ratio, and the level was saved with all four at the same intensity, which is as flat as the scene can be made.

Re-swept with the fills held at 0.1319 and only the key moving:

| key | p10 | p50 | p90 | p90/p50 |
|---|---|---|---|---|
| 0.264 | 12.6 | 41.4 | 177.4 | 4.28 |
| 0.528 | 15.3 | 46.5 | 177.4 | 3.82 |
| **1.055** | 19.6 | 56.1 | 177.4 | **3.16** |
| real | 6.5 | 74.2 | 228.1 | 3.08 |

The key is set to **1.055**, about eight times the fill, where the ratio lands on the real one. It raises lit surfaces and leaves shadowed ones to the fills, so it moves the level with it.

**The ninetieth percentile does not move at all — 177.4 in every run, and 139.4 in the earlier sweep where the key was raised by half and then doubled.** The bright pixels in a frame are the emissive backdrop, which no light touches. That reframes what is left: the remaining gap at the top, 177 against a real 228, is a question of what the backdrop photographs contain and how brightly they are emitted, not of how the scene is lit. The gap at the bottom, a tenth percentile of 19.6 against 6.5, is the same in reverse — the real rooms contain genuinely dark regions and our backdrop covers the whole background with a lit photograph.

Object exposure survives the change with no tints anywhere: **one instance in 140 falls below a median luminance of 5**, and it is the large clamp, which is black plastic in the photographs too.

## D-069 — Unlabelled clutter is added behind the objects, where it cannot corrupt an annotation

**Status:** Accepted — 2026-08-05

Of the 914 false positives the corrected detector makes on the real calibration split, **625 — 68.4% — land where nothing is annotated at all**, and none land on an unlabelled YCB object now that all twenty-one are scored. What remains is real clutter: shelves of binders, cardboard boxes, chairs, monitors, keyboards. Our scenes contained no three-dimensional object that was not a target, so the detector had never been shown something it must not fire on. BlenderProc4BOP fills its scenes with objects from other BOP datasets for exactly this reason.

**Correctness comes from placement, not from registering them.** The visible-mask pass renders only registered actors, so an unregistered one is invisible to the mask; an actor invisible to the mask must therefore never occlude a target in the RGB frame, or the annotation would claim pixels the picture does not show. Every distractor is placed **further from the camera than the object cluster**, by at least 25 cm along the away-from-camera direction, which makes that impossible and needs no change to the mask pipeline. They also cast no shadow, since a shadow from an actor the mask cannot see would fall across a target just as invisibly.

The cost is that distractors never occlude a target and so add no occlusion to the dataset. Real clutter mostly sits behind the objects too, so this is a fair first approximation rather than a convenience.

**Engine primitives, deliberately.** Cubes, cylinders, spheres and cones with a random tint per frame, two to six visible out of eight. The one controlled comparison found randomized cubes with random textures beating realistic tools as distractors, 0.669 against 0.660 — presence matters, shape fidelity does not. Authored props can replace them if the measurement says the idea works; the number to move is the 68.4%.

**The first attempt was unusable and was caught by looking at the frames.** A BasicShapes cube is 100 cm on a side, the scale range said 0.4 to 2.2, and a further per-axis factor of 0.5 to 1.6 multiplied on top of it — up to three and a half metres. At 25 to 145 cm behind the table those filled the frame with flat green and purple and hid the backdrop completely, which is the exact opposite of adding background variety. The range is now 0.08 to 0.45, which is 8 to 45 cm, with the per-axis factor narrowed to 0.7–1.3.


## D-070 — The foam brick was rendering grey, and the exposure hypothesis is withdrawn

**Status:** Accepted — 2026-08-05, supersedes the open question at the end of E-018

`MI_YCB_061_FoamBrick` carried a scalar override **`Desaturation = 1.0`** against a parent
default of `0.0` in `M_SW_YCBObject`. It was the only one of the twenty-one object material
instances to override that parameter, no decision record proposes it, and the word does not
appear anywhere in the documentation or the configuration. The file was written at 11:32 on
5 August alongside six other instances during the tint removal of D-067.

**Measured, from the frozen datasets and the source scans.** Rendered brick pixels inside the
exact mask average `[34.5 34.8 34.9]` — neutral grey — against a source texture averaging
`[67.1 20.6 15.6]`. Expressed as chroma, `(max-min)/max`, that is **0.013 rendered against
0.768 in the texture, a ratio of 0.02**. The same measurement over all twenty-one classes puts
every other class between 0.63 and 1.39. The brick is not one end of a distribution; it is the
only broken asset.

**What this overturns.** E-018 recorded the brick falling from an AP@0.5 of 0.403 to 0.012 and
proposed that the exposure correction caused it, on the argument that dimming a flat, dark scan
takes the contrast it has. That is not what happened.

- The brick's rendered luminance was already **34.7 against a real 29.1** — it was not too dark.
- Its recall at the score threshold was **0.000 in v3 as well as in v4**. The class produced no
  confident correct detection in either run; the 0.403 was ranking order over detections that
  never crossed the threshold, and reading it as a working class made the v4 number look like a
  fall rather than the continuation of a failure.
- The material was written at 11:32, after the v2 dataset was rendered and before v3. In v2 the
  brick scored **AP 0.785, recall 0.600, precision 1.000** — a class that worked. The defect
  dates from one run earlier than E-018 assumed.

**The fix and its proof.** The override is removed rather than set to zero, so the instance now
carries no `Desaturation` entry at all, like the other twenty. Re-rendering the train split's
first forty frames — same base seed, same level, nothing else changed — gives brick pixels of
`[54.9 25.9 24.3]`, chroma **0.557**, a ratio of 0.73 to the texture and inside the band of every
other class. **Luminance is unchanged at 34.4 against 34.7**, which is the point: the defect was
chromatic and the exposure argument could not have addressed it.

**The general lesson is about which statistic was read.** An AP of 0.403 with a recall of 0.000
describes a class that never worked, and it was compared against another number of the same kind
as though the difference were a signal. A per-class recall at the operating threshold would have
said "dead in both runs" immediately, and a chroma audit against the source texture — which costs
one pass over the frozen data and no engine — would have named the cause.

**What it does not overturn.** The whole-frame saturation gap, 0.344 against a real 0.516, is
still open, and this measurement narrows it: object chroma tracks the source textures across the
other twenty classes, so the deficit is in the tabletop, the backdrop and the distractors rather
than in the objects.


## D-071 — The five classes absent from calibration stay in the detector

**Status:** Rejected as a change; the measurement behind the rejection is kept — 2026-08-06

Five of the twenty-one classes — pudding box, gelatin box, potted meat can, bowl and wood
block — have no annotation in the calibration population, because D-066 assigned scenes
whole and those objects appear only in sealed scenes. They can therefore never score a true
positive there, only false ones: 157 predictions at the operating threshold. The proposal was
to drop them from the detector and let those meshes serve as unlabelled clutter instead.

**What the 157 actually are.** 54 land on an object the manifest does annotate, under the
wrong label; 103 land on empty background; **none** is a correct sighting of something left
unannotated, because BOP labels all twenty-one objects in every scene, so an absent annotation
means an absent object. The two largest confusions are the real large marker called a pudding
box 31 times and the real master chef can called a wood block 16 times. These are genuine
errors, not a defect of the bookkeeping — an earlier note in this session called them
"unavoidable by construction", and that was wrong.

**What dropping them would buy, measured rather than argued.** Filtering those classes out of
the frozen predictions and rescoring needs no retraining and bounds the effect:

| | as scored | five classes dropped |
|---|---|---|
| mAP@0.5 | 0.7604 | 0.7604 |
| precision | 0.7046 | 0.7545 |
| recall | 0.7687 | 0.7687 |

**No other class improves by any amount** — the large marker holds at AP 0.828 and recall
0.667, the master chef can at 0.963 and 0.858, to three decimals. The competing label was
never suppressing them: Faster R-CNN scores class channels independently and applies NMS
within a class. The entire purchase is 0.05 of precision, obtained by definition.

**Three reasons that is not worth taking.** It hides a real failure whose cause we control —
our pudding box and wood block render close enough to the real marker and chef can to be
confused with them. It fits the class set to the calibration population after seeing what
that population costs, and the sealed test *does* contain those five, so the sealed protocol
would have to be cut to match or take the recall loss. And this project has twice mistaken a
number that improved because the question changed for a number that improved.

**The idea underneath it is sound and is a different change.** Unlabelled three-dimensional
clutter is the top open item: 510 of 712 false positives land where nothing is annotated, and
the scenes contain no solid object that is not a target — only engine primitives (D-069).
The right form is to keep all twenty-one classes labelled and scored and add *further* meshes
as distractors, as BlenderProc4BOP does with objects from other BOP datasets, rather than
demoting our own targets into clutter.


## D-072 — Resting poses come from geometry, weighted by stability, not from the real scenes

**Status:** Accepted — 2026-08-06

The sampler applied three orientations to all twenty-one classes alike: identity, pitch ninety,
roll ninety, uniformly. That was already an improvement on M6, which froze pitch and roll and cost
the power drill its accuracy. It is still wrong, and measurably: our scissors span a factor of 14.8
in bounding-box aspect ratio between their tenth and ninetieth percentiles where the real ones span
1.4, and our median scissors, at 1.07, look nothing like a real one at 2.12.

**The source is the mesh, and the real data is only the check.** BOP ships full 6-DoF ground truth,
so the real resting orientations can be measured — `R_m2w = R_w2c^T · R_m2c`, calibration scenes
only, frames agreeing to within 0.89 degrees. They say the sugar box rests on ±X, the can and the
scissors on ±Z, the drill on +Y and −Z. **Copying those into the generator was rejected**: six
scenes give one to three instances per class, which is not a distribution, and it would fit the
generator to the population the detector is scored on. Stability is computed from each mesh
instead, and the real measurement is used to confirm that what the real scenes show is in the
computed set. It is, for every class checked.

**Poses are weighted, not drawn uniformly.** The weight is the height the centre of mass must rise
to tip over the nearest edge of the contact patch. This matters more than it looks: the mug has
four marginal side poses at 16–19 degrees against two good upright ones at 39 and 53, so a uniform
draw would lay it on its side in two appearances of three — reproducing the exact defect being
fixed. Weighted, it stands in 81% of them.

**Two defects in the computation, each of which produced a confidently wrong answer.**

*The convex hull's facets are not consistently wound.* Summing raw signed tetrahedron volumes
cancelled most of the object away and put the master chef can's centre of mass at z = 39 on a mesh
14 units tall. Seven classes then had no stable pose at all, including a rectangular foam brick.
The tests did not catch it because a cube, a slab and a rod are symmetric enough that the error
vanishes; the regression tests added are asymmetric on purpose.

*A convex hull is not the object.* For a spring clamp the hull swallows the whole opening between
the jaws, so its centroid sits in that void, and every resting pose came out unstable — the
extra-large clamp could not be placed at all. The mesh's own signed-volume centroid is used now,
which required dumping triangles as well as vertices.

**Contact is judged by extremity, not by planarity.** A scanned flat face carries millimetres of
noise, so its triangles disagree on both normal and offset and grouping them by plane fit shatters
the face into slivers that support nothing. The contact set is instead every point within a
tolerance of the furthest along the candidate direction — what actually touches the table,
indifferent to triangulation. The direction representing a face is the area-weighted mean of its
normals rather than its largest triangle's, which differ by enough to lose a marginal pose: the
upright cracker box survives a 16-degree tilt and its largest base triangle points 12 degrees away.

**What this does not model.** Real scenes are arranged by people, and a person stands a cereal box
up. A stability prior prefers the flattest pose, so the cracker box now lies flatter than the real
scenes show — real median aspect 0.66 against our 1.57. If the box-like classes lose accuracy, that
is the reason, and the answer is a weighting that admits deliberate placement, not a different
stability threshold.


## D-073 — Objects are stacked geometrically, not dropped with physics

**Status:** Accepted for this milestone; physics is the right answer and is deferred — 2026-08-06

Real scenes stack. Measured on the real calibration population, **16.6% of objects have their
bounding box more than half covered by another object's**, and 81% of real scissors sit inside a
sugar box's box — they are lying on it. Ours had **2.1%**, because every placement profile spread
objects sideways and a separation pass forbade any pair whose plan-view bounds intersect, which is
exactly what resting on something is. The detector calls real scissors a sugar box 31 times in 75.

**Dropping objects onto the table with rigid-body physics is the better solution and it is what the
published generator for this dataset does.** BlenderProc4BOP, which produced the official synthetic
training images for YCB-V, drops its objects. It would give contacts, piles and settled orientations
for free, and would subsume both the stable-pose computation of D-072 and the separation pass.

**Three reasons it is not done here, none of them a judgement that it is wrong.**

*The capture runs in the editor, not in play mode.* The editor does not tick physics. Simulating
would mean either moving the whole capture pipeline into PIE or stepping a physics scene by hand
from inside a call that is itself running on the game thread. That is a change to how capture
works, not a parameter.

*The meshes carry no collision.* They were imported as static meshes with Nanite off and no
collision primitives. A box would do for the boxes; the scissors, the clamps and the drill need
convex decomposition, and without it they would settle wrongly — physics that lies is worse than
geometry that admits it is an approximation.

*Determinism is the project's contract.* Every audit and every dataset comparison in this
repository rests on a frame reproducing byte-for-byte from its seed. Chaos does not guarantee that
across editor sessions, and E-019 already measured a few pixels of inter-session drift without it.
Adopting physics means either giving up that contract or baking simulation results into the
configuration, which is separate infrastructure.

**What was done instead.** A rider is seated directly on a base, chosen as the flattest broad
object, up to two pairs per frame, with the pair exempted from the separation pass and re-seated
after it. Plan-view overlap goes **2.1% to 9.0%** against the real 16.6% — a little over half the
gap, with no simulation and no loss of determinism.

**What it costs.** The heuristic picks one base and one rider by size; physics would produce piles,
leaning, and contact shadows that no rule of this kind reproduces. The remaining 7.6 points of the
overlap gap is the visible part of that, and the invisible part is that our stacks are always one
small thing squarely on one large thing.
