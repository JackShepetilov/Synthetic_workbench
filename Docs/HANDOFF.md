# Handoff

## Current state — 2026-07-21

Milestone 1 plus its RGB-quality correction are complete and evidence-backed. The workspace is a UE 5.8 Blank C++ project with project-local VibeUE/MCP enabled. The required build/relaunch script starts the MCP server, and the live endpoint has successfully executed Unreal Python, API discovery, asset operations, and viewport capture.

Only `003_cracker_box` has been imported, as intended by the spike. Direct OBJ import was rejected because Unreal interpreted metre coordinates as centimetres. The accepted asset comes from the versioned Blender normalizer and has Unreal bounds `7.180001 × 16.403601 × 21.343700 cm`, bottom-centre pivot, texture/material, and coherent UV0.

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

## Next milestone

Implement seed-driven scene parameter sampling and a frame index/output contract, then run a deterministic ten-frame smoke test before importing the other four YCB objects or generating at scale. The smoke test must prove:

1. same config + seed sequence gives identical metadata and masks;
2. frame keys are unique and pair RGB/mask/JSON exactly;
3. sampled camera/object/light parameters stay inside declared bounds;
4. every frame passes the existing validator;
5. generation time is recorded per frame.

## Known limitations

- M1 records an explicit seed but uses a deliberately fixed scene; randomization is not implemented yet.
- Metadata stores camera pose as Unreal location plus pitch/yaw/roll, an extrinsic representation, but does not yet emit a matrix form.
- Exact masks currently cost one silhouette render per object. Profile before scaling object counts.
- RGB quality thresholds are calibrated for the current textured object/scale; make them scale/class-aware before accepting all five YCB classes.
- No COCO dataset, detector training, real YCB-Video evaluation, or domain-randomization comparison has started.
- VibeUE is a separately managed nested repository and is ignored by the parent project. Its required launch script has a local change adding `-ModelContextProtocolStartServer`; decide whether to carry that as a small upstream patch, wrapper, or documented setup step before publishing.
