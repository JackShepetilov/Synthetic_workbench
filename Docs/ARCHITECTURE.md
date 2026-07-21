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
