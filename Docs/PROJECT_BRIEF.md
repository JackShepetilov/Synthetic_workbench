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

Milestone 5 is complete. Frozen seeds produced independent narrow-render splits of 1,000 train, 200 validation, and 200 test images with 4,200 validated mask-derived annotations. A COCO-initialized Faster R-CNN MobileNetV3-320-FPN was fine-tuned only on the synthetic train split; its best epoch reached synthetic test mAP@0.5 `1.000`, precision `0.9967`, recall `1.000`, and mean RTX 4050 inference time `14.7 ms/image`. These numbers prove the pipeline and synthetic-domain learnability, not sim-to-real transfer.

Milestone 6 must evaluate the frozen detector on independent real YCB-Video frames, then generate a separately versioned domain-randomized synthetic variant and compare both training regimes without tuning on the real test set.
