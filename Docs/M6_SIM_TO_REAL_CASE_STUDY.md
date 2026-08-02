# Synthetic Workbench: Paired Sim-to-Real Object Detection

## Objective

Build an auditable Unreal Engine 5.8 synthetic-data pipeline and measure whether a controlled photometric domain-randomization policy improves detection of five YCB objects in real camera images.

## Pipeline

1. Unreal Engine generates synchronized 640×480 RGB, exact instance-ID masks, visibility measurements, and JSON metadata from explicit seeds.
2. External Python validates every frame and derives COCO bounding boxes only from visible instance-mask pixels.
3. Two paired datasets share the same 1,000/200/200 scene seeds and labels. The narrow renderer uses the fixed workbench look; domain randomization varies white balance, tint, saturation, contrast, gamma, movable fill colour/intensity, and table roughness.
4. Two COCO-initialized Faster R-CNN MobileNetV3-320-FPN models use identical training budgets and validation-only checkpoint selection.
5. Both checkpoints are evaluated without tuning on the same frozen 900-image BOP19 YCB-V manifest.

## Experimental controls

- 1,400 exact paired frames per renderer.
- 1,400/1,400 matching camera/object metadata, instance masks, and visibility sidecars.
- 1,400/1,400 different RGB pairs.
- Stable class IDs for `003_cracker_box`, `004_sugar_box`, `005_tomato_soup_can`, `006_mustard_bottle`, and `035_power_drill`.
- Real manifest frozen before accepted inference: SHA-256 `0A7B26268A1C9A0A6F8EC2B52152D97F5A5292C4FC8ED44345DE59E61CF44CDB`.
- Score threshold 0.5 and IoU threshold 0.5 for both models.

## Results on 900 real YCB-V images

| Metric | Narrow | Domain randomized | Delta |
|---|---:|---:|---:|
| mAP@0.5 | 0.528276 | 0.523298 | -0.004978 |
| Precision | 0.279233 | 0.265620 | -0.013613 |
| Recall | 0.583445 | 0.587450 | +0.004005 |
| Mean inference time | 14.089 ms | 13.888 ms | -0.201 ms |

| Class | Narrow AP@0.5 | Domain AP@0.5 | Delta |
|---|---:|---:|---:|
| 003 cracker box | 0.835658 | 0.861269 | +0.025611 |
| 004 sugar box | 0.349067 | 0.238615 | -0.110452 |
| 005 tomato soup can | 0.366870 | 0.461376 | +0.094506 |
| 006 mustard bottle | 0.957868 | 0.955790 | -0.002078 |
| 035 power drill | 0.131918 | 0.099440 | -0.032478 |

## Engineering finding: exact masks versus Nanite

The first full paired audit found 510/1,000 train masks with thin boundary differences despite identical transforms. Per-instance localization showed that the cracker box caused nearly all changed pixels. Live Unreal inspection found it was the only YCB mesh imported with Nanite enabled. Disabling Nanite on this low-poly annotation mesh, saving it through the Unreal API, and repeating independent cold-start probes restored byte-exact labels. This prevented a visually tiny renderer state difference from becoming a hidden training-label confound.

## Interpretation

This version of broad photometric randomization does not improve overall real mAP. It improves two classes and hurts two others, while slightly trading precision for recall. The result argues for factor-by-factor ablation and distribution design rather than assuming that more randomization is always better.

The real overlays expose the remaining domain gap: the models confidently label visually similar mugs, cans, and tools as YCB targets, especially under clutter, sensor noise, and overexposure. Synthetic test mAP is saturated at 1.0 for both models and therefore does not predict real performance.

## Honest limitations

- Every synthetic frame contains exactly three targets. Faster R-CNN can output any number of detections, but fixed cardinality remains a dataset correlation and provides no target-empty negative training frames.
- The experiment measures AP@0.5 rather than COCO mAP@[.5:.95].
- Training uses generic COCO initialization, so “synthetic-only” describes YCB fine-tuning, not pretraining from random weights.
- CUDA ROI Align backward is not byte-deterministic in the installed build; data, initialization seed, order, and training budget are controlled.
- The project does not yet include depth, normals, optical flow, 6DoF pose estimation, or real-data fine-tuning.

## Next experiment

Create a new paired dataset version with deterministic 0–5 target counts, explicit target-empty frames, balanced class exposure, and metrics stratified by target count. Then ablate photometric factors individually—white balance, illumination colour, tone curve, and surface roughness—while keeping geometry and labels paired.
