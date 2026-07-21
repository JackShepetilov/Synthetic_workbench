# Synthetic Workbench — Project Brief

## Portfolio claim

Synthetic Workbench is a reproducible UE 5.8 to external-Python pipeline that measures whether synthetic tabletop imagery can train an object detector that transfers to independent real YCB-Video frames.

The demonstrator must be short, honest, inspectable, and defensible in an interview. Its value is the measured sim-to-real experiment and engineering discipline, not a custom neural-network architecture.

## Objects

- `003_cracker_box` — import spike and first end-to-end object
- `004_sugar_box`
- `005_tomato_soup_can`
- `006_mustard_bottle`
- `035_power_drill`

Only `003_cracker_box` is imported until direct OBJ import has been checked for UVs, texture, normals, pivot, orientation, and physical bounds. If direct OBJ import is unreliable, normalize deterministically in Blender and export FBX.

## MVP outputs

- Seeded randomized tabletop scenes
- Synchronized 640×480 RGB PNG, lossless instance-ID mask, and per-frame JSON
- Camera intrinsics/extrinsics, object transforms, IDs, and sampled randomization values in metadata
- Visible bounding boxes derived from mask pixels
- COCO object-detection annotations and dataset validation
- Ten-frame deterministic smoke test before bulk generation
- Synthetic-only detector training and independent evaluation on real YCB-Video frames
- Narrow-rendering versus domain-randomization comparison
- mAP@0.5, precision, recall, per-class AP, generation time, and inference time
- English case study and short result video

## Explicitly deferred

Depth, normals, optical flow, 6DoF pose estimation, packaged generation, Unreal NNE inference, complex UI, distributed generation, and custom detector architecture.

## Current milestone

Milestone 2 is complete: a bounded seed-driven scene sampler produces a validated, byte-reproducible ten-frame RGB/mask/metadata run with per-frame timings. The next milestone extends the same contract to the remaining selected YCB assets, multi-object occlusion, and a small validated COCO export before detector training.
