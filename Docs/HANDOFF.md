# Handoff

## Current state — 2026-07-21

Milestone 1 is complete and evidence-backed. The workspace is a UE 5.8 Blank C++ project with project-local VibeUE/MCP enabled. The required build/relaunch script starts the MCP server, and the live endpoint has successfully executed Unreal Python, API discovery, asset operations, and viewport capture.

Only `003_cracker_box` has been imported, as intended by the spike. Direct OBJ import was rejected because Unreal interpreted metre coordinates as centimetres. The accepted asset comes from the versioned Blender normalizer and has Unreal bounds `7.180001 × 16.403601 × 21.343700 cm`, bottom-centre pivot, texture/material, and coherent UV0.

The level `/Game/SyntheticWorkbench/Levels/L_M1_Capture` contains the accepted object, tabletop, lighting, and `SW_M1_CaptureRig`. The C++ rig emits synchronized RGB, exact instance-ID mask, and metadata. External Python validates the bundle, computes a visible-pixel bbox, and writes annotations plus overlay.

## Accepted M1 evidence

- Build passed after the final C++ mask-compositor change.
- Seed 12345 produced a 640×480 RGB/mask/JSON bundle.
- Mask RGB values are exactly background `[0,0,0]` and instance 1 `[1,0,0]`.
- Validator passed: bbox `[284,178,72,123]`, 7,571 visible pixels, IDs `[0,1]`.
- Two separate captures with the same seed produced matching RGB, mask, and JSON SHA-256 hashes.
- Unit test passed; RGB, overlay, mesh/UV evidence, and VibeUE viewport capture were visually inspected.
- Generated evidence lives under ignored `Saved/SyntheticWorkbench/`.

## Important files

- `Source/Synthetic_workbench/SWCaptureRig.h/.cpp` — capture contract and metadata.
- `Tools/Blender/normalize_ycb.py` — reproducible metre/Z-up OBJ to centimetre-correct FBX normalization.
- `Tools/Python/synthetic_workbench/frame_validation.py` — exact ID decoding, mask-to-box, validation, overlay.
- `Tools/Python/validate_frame.py` and `Tools/Python/tests/` — CLI and regression test.
- `Docs/DECISIONS.md`, `Docs/EXPERIMENTS.md`, `Docs/LEARNING_LOG.md` — rationale, evidence, and interview-facing lessons.

## Reproduce the local validation

From the project root:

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
- No COCO dataset, detector training, real YCB-Video evaluation, or domain-randomization comparison has started.
- VibeUE is a separately managed nested repository and is ignored by the parent project. Its required launch script has a local change adding `-ModelContextProtocolStartServer`; decide whether to carry that as a small upstream patch, wrapper, or documented setup step before publishing.
