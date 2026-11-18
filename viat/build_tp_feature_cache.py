"""Build 60-frame temporal and scale feature caches for selected runs."""

from __future__ import annotations

import argparse
import glob
from pathlib import Path

from .config import ViAtConfig
from .dataset import load_run
from .scale_features import load_or_build_scale
from .temporal_features import load_or_build


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="+", required=True)
    parser.add_argument("--image-size", type=int, default=192)
    parser.add_argument("--sequence-length", type=int, default=60)
    parser.add_argument("--stride", type=int, default=32)
    parser.add_argument("--fit", choices=["crop", "squash"], default="crop")
    parser.add_argument("--cam", default="cam0")
    parser.add_argument("--crop-bottom", type=float, default=0.0)
    parser.add_argument("--cache-dir", default="cache")
    args = parser.parse_args(argv)

    dirs = sorted({
        path for pattern in args.runs for path in glob.glob(pattern)
        if (Path(path) / "manifest.json").exists()
    })
    if not dirs:
        raise SystemExit("no run directories found")
    cfg = ViAtConfig(
        image_size=args.image_size,
        sequence_length=args.sequence_length,
        stride=args.stride,
        fit=args.fit,
        cam=args.cam,
        crop_bottom=args.crop_bottom,
        cache_dir=args.cache_dir,
        cache_frames=False,
    )
    for index, directory in enumerate(dirs, start=1):
        run = load_run(directory, cfg)
        temporal = load_or_build(
            run.path,
            run.frames,
            run.dt,
            args.image_size,
            args.sequence_length,
            args.stride,
            args.crop_bottom,
            args.cam,
            args.cache_dir,
        )
        scale = load_or_build_scale(
            run,
            args.image_size,
            args.sequence_length,
            args.stride,
            args.fit,
            args.cache_dir,
        )
        if temporal.shape[1] != 273 or scale.shape[1] != 37:
            raise ValueError(
                f"{run.name}: unexpected feature shapes "
                f"{temporal.shape} {scale.shape}")
        if len(temporal) != len(scale):
            raise ValueError(f"{run.name}: window count mismatch")
        print(
            f"[{index}/{len(dirs)}] {run.name} "
            f"windows={len(temporal)} temporal={temporal.shape} "
            f"scale={scale.shape}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
