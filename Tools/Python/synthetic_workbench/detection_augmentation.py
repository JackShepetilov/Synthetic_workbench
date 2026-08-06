"""Training-time augmentation for detection, geometric as well as photometric.

Until now this project trained on its renders exactly as generated. That is unusual — every
standard detection recipe flips, rescales and jitters — and it costs twice over here,
because the synthetic distribution is narrow by construction and the real one is not.

Two of the four are aimed at measured gaps rather than added by convention:

- **Scale jitter** is the answer to the clamp pair. The two clamps differ from each other
  almost only in size, our large one renders at 0.80 of the real median area and our
  extra-large at 1.25, so real instances of both fall between the sizes the model was
  taught. Matching our sizes to the real ones would be fitting the generator to the
  population it is scored on; making the model scale-robust is not.
- **Correlated noise** follows E-021, where white noise at the measured amplitude cost 0.012
  of mAP overall while gaining the power drill 0.168. Real demosaiced noise is spatially
  correlated, so at equal per-pixel variance it destroys far less fine texture, and the
  classes that lost under white noise are the ones told apart by fine texture.

Boxes are transformed with the image. A geometric augmentation that forgets them produces a
dataset that is wrong rather than varied, so the tests check the boxes, not just the pixels.
"""

from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn.functional as F

from synthetic_workbench.sensor_noise import CHANNELS, SensorNoise


class CorrelatedSensorNoise(SensorNoise):
    """Sensor noise with spatial correlation, at the same per-pixel amplitude.

    White noise puts all of its energy at the highest spatial frequencies, which is exactly
    where fine texture lives. A real sensor's noise is spread by the colour filter array and
    the demosaic, so it is correlated over a couple of pixels. Blurring the field and
    restoring its standard deviation keeps the measured amplitude and moves the energy down.
    """

    def __init__(self, *args, correlation_radius: int = 1, **kwargs):
        super().__init__(*args, **kwargs)
        if correlation_radius < 0:
            raise ValueError(f"correlation_radius must not be negative, got {correlation_radius}")
        self.correlation_radius = correlation_radius

    @classmethod
    def from_config(cls, config_path: Path, scale: float = 1.0, correlation_radius: int = 1):
        document = json.loads(Path(config_path).read_text(encoding="utf-8"))
        centres = [float(value) for value in document["bin_centres"]]
        real = document["measured_real"]
        rendered = document["measured_rendered"]
        gap = {
            name: [
                float(max(r * r - o * o, 0.0) ** 0.5)
                for r, o in zip(real[name], rendered[name], strict=True)
            ]
            for name in CHANNELS
        }
        return cls(centres, gap, scale=scale, correlation_radius=correlation_radius)

    def _field(self, shape: torch.Size, device: torch.device) -> torch.Tensor:
        noise = torch.randn(shape, device=device)
        if self.correlation_radius == 0:
            return noise
        size = 2 * self.correlation_radius + 1
        kernel = torch.ones(1, 1, size, size, device=device) / float(size * size)
        blurred = F.conv2d(noise.unsqueeze(1), kernel, padding=self.correlation_radius).squeeze(1)
        # Blurring divides the standard deviation by the kernel's norm; restore it so the
        # per-pixel amplitude is still the measured one and only its spectrum has changed.
        deviation = blurred.std()
        return blurred / deviation if float(deviation) > 1e-9 else blurred

    def __call__(self, image: torch.Tensor) -> torch.Tensor:
        if image.dim() != 3 or image.shape[0] != 3:
            raise ValueError(f"expected a (3, H, W) image, got {tuple(image.shape)}")
        if self.scale == 0.0:
            return image
        from synthetic_workbench.sensor_noise import _RGB_TO_YCBCR, _YCBCR_TO_RGB

        device = image.device
        flat = image.reshape(3, -1) * 255.0
        ycbcr = _RGB_TO_YCBCR.to(device) @ flat
        ycbcr[1:] += 128.0

        luma = ycbcr[0]
        field = self._field(image.shape, device).reshape(3, -1)
        for channel in range(3):
            field[channel] *= self._interpolate(channel, luma)
        ycbcr = ycbcr + field

        ycbcr[1:] -= 128.0
        rgb = _YCBCR_TO_RGB.to(device) @ ycbcr
        return (rgb / 255.0).clamp_(0.0, 1.0).reshape(image.shape)


class DetectionAugmentation:
    """Flip, scale jitter, colour jitter and sensor noise, applied to image and boxes."""

    def __init__(
        self,
        horizontal_flip_probability: float = 0.5,
        scale_range: tuple[float, float] = (0.75, 1.35),
        brightness: float = 0.2,
        contrast: float = 0.2,
        saturation: float = 0.25,
        sensor_noise: SensorNoise | None = None,
        minimum_box_side: float = 4.0,
    ) -> None:
        if not 0.0 <= horizontal_flip_probability <= 1.0:
            raise ValueError("flip probability must lie between zero and one")
        if scale_range[0] <= 0.0 or scale_range[1] < scale_range[0]:
            raise ValueError(f"scale range is not usable: {scale_range}")
        self.horizontal_flip_probability = horizontal_flip_probability
        self.scale_range = scale_range
        self.brightness = brightness
        self.contrast = contrast
        self.saturation = saturation
        self.sensor_noise = sensor_noise
        self.minimum_box_side = minimum_box_side

    def _photometric(self, image: torch.Tensor) -> torch.Tensor:
        if self.brightness > 0:
            image = image * (1.0 + (torch.rand(1).item() * 2 - 1) * self.brightness)
        if self.contrast > 0:
            factor = 1.0 + (torch.rand(1).item() * 2 - 1) * self.contrast
            mean = image.mean()
            image = (image - mean) * factor + mean
        if self.saturation > 0:
            factor = 1.0 + (torch.rand(1).item() * 2 - 1) * self.saturation
            grey = (0.299 * image[0] + 0.587 * image[1] + 0.114 * image[2]).unsqueeze(0)
            image = (image - grey) * factor + grey
        return image.clamp_(0.0, 1.0)

    def _scale(self, image: torch.Tensor, boxes: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """Resize about the image centre, then crop or pad back to the original size."""
        factor = float(torch.empty(1).uniform_(*self.scale_range).item())
        if abs(factor - 1.0) < 1e-3:
            return image, boxes
        _, height, width = image.shape
        new_height, new_width = max(1, int(round(height * factor))), max(1, int(round(width * factor)))
        resized = F.interpolate(
            image.unsqueeze(0), size=(new_height, new_width), mode="bilinear", align_corners=False
        ).squeeze(0)
        moved = boxes * factor

        canvas = torch.zeros_like(image)
        if factor > 1.0:
            top = (new_height - height) // 2
            left = (new_width - width) // 2
            canvas = resized[:, top : top + height, left : left + width]
            moved = moved - torch.tensor([left, top, left, top], dtype=moved.dtype)
        else:
            top = (height - new_height) // 2
            left = (width - new_width) // 2
            canvas[:, top : top + new_height, left : left + new_width] = resized
            moved = moved + torch.tensor([left, top, left, top], dtype=moved.dtype)
        moved[:, 0::2] = moved[:, 0::2].clamp(0, width)
        moved[:, 1::2] = moved[:, 1::2].clamp(0, height)
        return canvas, moved

    def __call__(
        self, image: torch.Tensor, target: dict[str, torch.Tensor]
    ) -> tuple[torch.Tensor, dict[str, torch.Tensor]]:
        boxes = target["boxes"].clone()
        _, height, width = image.shape

        if torch.rand(1).item() < self.horizontal_flip_probability:
            image = torch.flip(image, dims=[2])
            if boxes.numel():
                flipped = boxes.clone()
                flipped[:, 0] = width - boxes[:, 2]
                flipped[:, 2] = width - boxes[:, 0]
                boxes = flipped

        image, boxes = self._scale(image, boxes)
        image = self._photometric(image)
        if self.sensor_noise is not None:
            image = self.sensor_noise(image)

        # A box that the crop reduced to a sliver is not a usable label any more.
        if boxes.numel():
            keep = ((boxes[:, 2] - boxes[:, 0]) >= self.minimum_box_side) & (
                (boxes[:, 3] - boxes[:, 1]) >= self.minimum_box_side
            )
        else:
            keep = torch.zeros(0, dtype=torch.bool)

        out = dict(target)
        out["boxes"] = boxes[keep]
        for field in ("labels", "area", "iscrowd"):
            if field in target and target[field].numel() == keep.numel():
                out[field] = target[field][keep]
        if "area" in out and out["boxes"].numel():
            out["area"] = (out["boxes"][:, 2] - out["boxes"][:, 0]) * (
                out["boxes"][:, 3] - out["boxes"][:, 1]
            )
        return image, out
