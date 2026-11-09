"""为已导出的 sim2wass run 建立 128/192/224 像素 memmap 缓存。"""

from __future__ import annotations

import argparse
import glob
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .dataset import build_frame_cache


def _worker(args):
    run_dir, image_size, fit, crop_bottom, cam, cache_dir, force = args
    import cv2
    cv2.setNumThreads(1)
    frame, stats = build_frame_cache(
        run_dir, image_size, fit, crop_bottom, cam, cache_dir, force=force)
    return str(run_dir), str(frame), str(stats)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="建立 sim2wass 缩略图缓存")
    p.add_argument("--runs", nargs="+", default=None,
                   help="run 目录或 glob；不填则扫描数据根目录")
    p.add_argument("--dataset-root", default="/media/lyh/新加卷/sim2wass_datasets")
    p.add_argument("--image-size", type=int, default=192)
    p.add_argument("--fit", choices=["crop", "squash"], default="crop")
    p.add_argument("--crop-bottom", type=float, default=0.0)
    p.add_argument("--cam", default="cam0")
    p.add_argument("--cache-dir", default="cache")
    p.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1))
    p.add_argument("--force", action="store_true")
    args = p.parse_args(argv)

    patterns = args.runs or [str(Path(args.dataset_root) / "*")]
    dirs = sorted({
        d for pat in patterns for d in glob.glob(pat)
        if (Path(d) / "manifest.json").exists()
        and (Path(d) / "input" / args.cam).is_dir()
    })
    if not dirs:
        print("没有找到可缓存的 run。")
        return 2

    jobs = [
        (d, args.image_size, args.fit, args.crop_bottom, args.cam,
         args.cache_dir, args.force)
        for d in dirs
    ]
    print(f"缓存 {len(jobs)} 个 run -> {args.image_size}px，workers={args.workers}")
    failed = 0
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(_worker, job): job[0] for job in jobs}
        for i, fut in enumerate(as_completed(futures), start=1):
            run_dir = futures[fut]
            try:
                _, frame, _ = fut.result()
                size_mb = Path(frame).stat().st_size / 2**20
                print(f"[{i}/{len(jobs)}] {Path(run_dir).name}  {size_mb:.1f} MB")
            except Exception as exc:
                failed += 1
                print(f"[{i}/{len(jobs)}] 失败 {Path(run_dir).name}: {exc}")
    print(f"完成：成功 {len(jobs) - failed}，失败 {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
