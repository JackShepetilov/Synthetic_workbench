# Architecture

## Data flow

```text
explicit seed + config
        |
        v
UE deterministic scene controller
        |
        +--> object registry: class_id, instance_id, asset identity
        +--> sampled scene/camera/light/object parameters
        |
        v
synchronized capture rig at one settled frame
        |
        +--> RGB render target ----------> frame_NNNNNN_rgb.png
        +--> ID render target -----------> frame_NNNNNN_mask.png
        +--> camera + scene snapshot ----> frame_NNNNNN.json
                                              |
                                              v
external Python validator + mask-to-box
        |
        +--> visible bbox + pixel counts
        +--> diagnostic overlay
        +--> later: COCO dataset
```

## Responsibility boundaries

### Unreal C++

- Stable runtime data types and object registry
- Explicit seed ownership and deterministic scene state
- Capture coordination and frame metadata
- Render-target readback/export when editor scripting is not sufficiently reliable
- Per-object silhouette readback and exact 24-bit ID composition; rendered colour is never trusted as stored annotation data
- Fixed RGB photometric policy plus explicit material/shader/streaming readiness before the recorded pass

### Unreal Python (editor-only)

- Idempotent asset/level setup
- Import spike automation
- Batch orchestration and smoke-test entrypoint
- Visual/editor verification helpers

### External Python

- Lossless mask decoding and visible-pixel bounding boxes
- Pair/shape/ID/bounds/metadata validation
- Object-ROI photometric gates: clipping, texture sharpness, and RGB/mask boundary contrast
- COCO export, training, evaluation, plots, and overlays

### Blueprint/Data Assets

- Inspectable configuration and visual debugging only
- No hidden core dataset or annotation logic

### Editor operator surface

- `ASWCaptureRig` exposes a thin Details-panel interface through zero-argument `CallInEditor` wrappers.
- The panel owns only operator inputs, append-only shot allocation, editor-viewport synchronization, action dispatch, and status display.
- Both interactive buttons and future batch automation call the same C++ capture and external Python validation boundaries.

## Milestone 1 contract

For a frame key `F`, the RGB, mask, and JSON must all describe the same frozen world state. The mask stores exact integer instance IDs; background is ID 0. A visible box is computed from pixels for a single instance as:

```text
x_min = min(x where mask[y,x] == instance_id)
y_min = min(y where mask[y,x] == instance_id)
x_max = max(x where mask[y,x] == instance_id)
y_max = max(y where mask[y,x] == instance_id)
COCO width  = x_max - x_min + 1
COCO height = y_max - y_min + 1
```

Inclusive pixel extrema avoid the one-pixel error common when converting a discrete mask to COCO's `[x, y, width, height]` representation.

## Central invariant

One explicit seed and one frame key produce a mutually consistent RGB image, lossless instance mask, metadata snapshot, and all derived annotations. Derived annotations never become a second source of truth.

## Milestone 2 batch contract

```text
base_seed + frame_index + bounded config
                 |
                 v
        deterministic frame_seed
                 |
                 v
 fresh per-frame RNG -> object pose + camera/FOV + fill intensity
                 |
                 v
 synchronized frame_NNNNNN RGB + mask + JSON
                 |
                 +--> frame validation / visible bbox / overlay
                 |
                 +--> run_manifest timing (operational, non-deterministic)
```

The batch is random-access rather than stream-random: frame 7 does not depend on how many RNG calls frames 0–6 consumed. A deterministic run comparison hashes per-frame metadata, RGB, and mask; it deliberately excludes run keys, wall-clock timings, validation reports, annotations, and overlays.

For the accepted narrow-render baseline, the capture rig disables temporal/stochastic lighting features and uses a shadowless movable randomized fill plus one shadow-casting key. This keeps lighting variation visible while preserving a single readable and reproducible shadow.

## Milestone 4 controlled-occlusion contract

```text
frame_index % 3
      |
      +--> low / medium / hard placement profile
      |
      v
visible target pass + black depth occluders
      |
      +--> visible_pixel_count
      |
amodal target-only pass
      |
      +--> amodal_pixel_count
      |
      v
occlusion = 1 - visible / amodal
      |
      +--> exact visibility sidecar
      +--> run-level quality gates and histogram
      +--> COCO visibility audit fields
```

The RGB frame remains the model input, the exact instance mask remains the annotation authority, and `frame_NNNNNN_visibility.json` is an audit product. It may reject an unusable sample but never replaces visible-mask bbox or area. The M5 accepted lateral spacings are 18 cm (low), 12.75 cm (medium), and 13.5 cm (hard), with deterministic depth lanes.

Before the first recorded RGB pass, the capture rig completes and streams materials for every visible mesh in the world, not only registered YCB objects. Background appearance is part of the model input distribution even though background meshes have no annotations.

Transform arrays are serialized at `1e-6` precision. This is far below meaningful scene/camera precision and removes non-semantic quaternion-to-rotator noise around `1e-14` from the byte-reproducibility contract.

## Milestone 5 dataset and detector contract

```text
versioned split config + three base seeds
                  |
                  v
      disjoint deterministic frame seeds
                  |
                  v
 Unreal RGB/mask/metadata/visibility runs
                  |
                  v
 full external validation -> COCO per split
                  |
        +---------+----------+
        |                    |
      train               validation
        |                    |
        +--> optimize --> select best checkpoint
                                  |
                                  v
                         one final synthetic test
```

`dataset_splits_m5.json` is frozen before training and its canonical SHA-256 is copied into the dataset report. Train, validation, and test output paths and every derived frame seed must be unique. A complete Unreal manifest is necessary but not sufficient: only `prepare_m5_dataset.py` can promote a run to training input after full pixel validation and COCO export.

`CocoDetectionDataset` maps COCO `[x,y,width,height]` back to torchvision `[x1,y1,x2,y2]` tensors without inventing new annotations. `detector_training.py` replaces the ready-made detector head with six outputs, trains on synthetic train only, selects by validation mAP@0.5, and evaluates test once. `detection_metrics.py` performs auditable per-class greedy IoU matching and interpolated AP at IoU 0.5 without requiring `pycocotools`.

GPU training seeds and input order are fixed, but torchvision's CUDA ROI Align backward has no deterministic implementation. Dataset generation remains byte-deterministic; training is reproducible at the experiment/configuration level, not promised bit-for-bit.
