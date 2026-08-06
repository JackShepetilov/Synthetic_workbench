"""Training-time sensor-noise augmentation, fitted to a measured real-versus-rendered gap.

Our renders are essentially noiseless; the real YCB-V photographs are not. The gap is
brightness dependent and strongly channel dependent — the blue-yellow chroma channel is the
worst by a wide margin — so a single Gaussian in RGB would reproduce neither. The amplitude
comes from `Config/SyntheticWorkbench/sensor_noise_m7.json`, which records how it was
measured and which earlier finding it supersedes.

This is an augmentation, not a renderer change: it belongs to the training recipe and is
applied to the training split only.
"""

from __future__ import annotations

import json
from pathlib import Path

import torch

CHANNELS = ("Y", "Cb", "Cr")

# BT.601, the matrix the measurement was made in.
_RGB_TO_YCBCR = torch.tensor(
    [
        [0.299, 0.587, 0.114],
        [-0.168736, -0.331264, 0.5],
        [0.5, -0.418688, -0.081312],
    ],
    dtype=torch.float32,
)
_YCBCR_TO_RGB = torch.tensor(
    [
        [1.0, 0.0, 1.402],
        [1.0, -0.344136, -0.714136],
        [1.0, 1.772, 0.0],
    ],
    dtype=torch.float32,
)


class SensorNoise:
    """Add zero-mean Gaussian noise in YCbCr with a brightness-dependent amplitude.

    The image is a float tensor shaped ``(3, H, W)`` with values in ``[0, 1]``.
    """

    def __init__(self, centres: list[float], deviations: dict[str, list[float]], scale: float = 1.0):
        if scale < 0.0:
            raise ValueError(f"scale must not be negative, got {scale}")
        self.centres = torch.tensor(centres, dtype=torch.float32)
        if self.centres.numel() < 2:
            raise ValueError("at least two brightness bin centres are required to interpolate")
        if not bool(torch.all(self.centres[1:] > self.centres[:-1])):
            raise ValueError("brightness bin centres must be strictly increasing")
        missing = [name for name in CHANNELS if name not in deviations]
        if missing:
            raise ValueError(f"missing standard deviations for {missing}")
        table = []
        for name in CHANNELS:
            values = torch.tensor(deviations[name], dtype=torch.float32)
            if values.numel() != self.centres.numel():
                raise ValueError(
                    f"{name} has {values.numel()} deviations for {self.centres.numel()} bin centres"
                )
            if bool(torch.any(values < 0)):
                raise ValueError(f"{name} carries a negative standard deviation")
            table.append(values)
        self.deviations = torch.stack(table) * scale
        self.scale = scale

    @classmethod
    def from_config(cls, config_path: Path, scale: float = 1.0) -> "SensorNoise":
        document = json.loads(Path(config_path).read_text(encoding="utf-8"))
        centres = [float(value) for value in document["bin_centres"]]
        real = document["measured_real"]
        rendered = document["measured_rendered"]
        gap: dict[str, list[float]] = {}
        for name in CHANNELS:
            pairs = zip(real[name], rendered[name], strict=True)
            gap[name] = [float(max(r * r - o * o, 0.0) ** 0.5) for r, o in pairs]
        return cls(centres, gap, scale=scale)

    def _interpolate(self, channel: int, luma: torch.Tensor) -> torch.Tensor:
        """Piecewise-linear lookup of this channel's deviation at each pixel's luma."""
        centres = self.centres.to(luma.device)
        values = self.deviations[channel].to(luma.device)
        index = torch.bucketize(luma, centres)
        upper = index.clamp(1, centres.numel() - 1)
        lower = upper - 1
        span = centres[upper] - centres[lower]
        weight = ((luma - centres[lower]) / span).clamp(0.0, 1.0)
        return values[lower] + weight * (values[upper] - values[lower])

    def __call__(self, image: torch.Tensor) -> torch.Tensor:
        if image.dim() != 3 or image.shape[0] != 3:
            raise ValueError(f"expected a (3, H, W) image, got {tuple(image.shape)}")
        if self.scale == 0.0:
            return image
        device = image.device
        flat = image.reshape(3, -1) * 255.0
        ycbcr = _RGB_TO_YCBCR.to(device) @ flat
        ycbcr[1:] += 128.0

        luma = ycbcr[0]
        noise = torch.randn_like(ycbcr)
        for channel in range(3):
            noise[channel] *= self._interpolate(channel, luma)
        ycbcr = ycbcr + noise

        ycbcr[1:] -= 128.0
        rgb = _YCBCR_TO_RGB.to(device) @ ycbcr
        return (rgb / 255.0).clamp_(0.0, 1.0).reshape(image.shape)
