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

The `003_cracker_box` spike rejected direct OBJ scale handling and established the deterministic Blender-to-FBX normalization path. All five selected objects now use that proven path and stable registry IDs.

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

Milestone 4 is complete: the five-class narrow-render generator now produces controlled low/medium/hard occlusion profiles, measures visible versus amodal support, validates a 70% maximum training occlusion and 1,000-pixel minimum, exports audited COCO annotations, and survives a cold Editor restart without mask or background-material fallbacks. Two accepted 50-frame runs from seed `12345` are byte-identical across metadata, RGB, mask, and visibility products. The next milestone creates fixed train/validation/test split manifests and trains the first synthetic-only detector before independent YCB-Video evaluation.
