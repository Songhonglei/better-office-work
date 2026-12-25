"""Local, optional AnimeVideo v3 worker. Read a BGR crop sequence and keep every frame."""

import argparse
from pathlib import Path

import numpy as np


def restore(source, output, weights, device="auto"):
    import torch
    from torch import nn
    from torch.nn import functional as F

    inputs = np.load(source, mmap_mode="r", allow_pickle=False)
    if inputs.ndim != 4 or inputs.dtype != np.uint8 or inputs.shape[3] != 3:
        raise ValueError("Expected uint8 BGR frames (N,H,W,3)")
    count, height, width, _ = inputs.shape
    if count < 1 or min(height, width) <= 12:
        raise ValueError("Empty or too small for reflected padding")
    if output.exists():
        raise FileExistsError(output)
    if device == "auto":
        device = (
            "cuda"
            if torch.cuda.is_available()
            else ("mps" if torch.backends.mps.is_available() else "cpu")
        )
    dtype = torch.float32 if device == "cpu" else torch.float16
    state = torch.load(weights, map_location="cpu", weights_only=True)["params"]
    layers = []
    for j in range(17):
        layers.extend([nn.Conv2d(64 if j else 3, 64, 3, padding=1), nn.PReLU(64)])
    layers.append(nn.Conv2d(64, 48, 3, padding=1))
    net = nn.Sequential(*layers)
    net.load_state_dict({k.removeprefix("body."): v for k, v in state.items()})
    net.eval().to(device=device, dtype=dtype)
    # Publish only complete arrays. Never reuse an output from another crop.
    import tempfile

    with tempfile.TemporaryDirectory(dir=output.parent) as td, torch.inference_mode():
        tmp = Path(td) / "result.npy"
        result = np.lib.format.open_memmap(
            tmp, mode="w+", dtype=np.uint8, shape=(count, height * 4, width * 4, 3)
        )
        for i in range(count):
            rgb = torch.from_numpy(inputs[i, :, :, ::-1].copy()).permute(2, 0, 1)[None]
            x = F.pad(rgb.to(device, dtype) / 255, (12,) * 4, mode="reflect")
            y = F.pixel_shuffle(net(x), 4) + F.interpolate(
                x, scale_factor=4, mode="nearest"
            )
            y = (y[0, :, 48:-48, 48:-48].clamp(0, 1) * 255).round().byte()
            result[i] = y.permute(1, 2, 0).cpu().numpy()[:, :, ::-1]
        result.flush()
        del result
        output.hardlink_to(tmp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "output", "weights"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument(
        "--device", choices=("auto", "cpu", "mps", "cuda"), default="auto"
    )
    restore(**vars(parser.parse_args()))
