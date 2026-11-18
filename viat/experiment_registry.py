"""运行实验并保存可追溯元数据。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import signal
import subprocess
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        return ""


def _versions() -> dict:
    result = {
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    try:
        import torch
        import torchvision
        result.update({
            "torch": torch.__version__,
            "torchvision": torchvision.__version__,
            "cuda_available": torch.cuda.is_available(),
            "torch_cuda": torch.version.cuda,
        })
        if torch.cuda.is_available():
            result["gpu"] = torch.cuda.get_device_name(0)
    except Exception as exc:
        result["torch_error"] = str(exc)
    return result


def _artifact_hashes(path: Path) -> dict:
    output = {}
    for fp in sorted(path.rglob("*")):
        if not fp.is_file() or fp.name in {"meta.json", "logs.txt"}:
            continue
        output[str(fp.relative_to(path))] = _sha256(fp)
    return output


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="执行并登记一个可复现实验")
    p.add_argument("--id", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--require-clean", action="store_true")
    p.add_argument("command", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        p.error("缺少实验命令，请在 -- 后提供命令")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.id):
        p.error("实验 ID 只能包含字母、数字、点、下划线和连字符")

    exp_dir = ROOT / "experiments" / args.id
    if exp_dir.exists():
        p.error(f"实验目录已存在：{exp_dir}")
    exp_dir.mkdir(parents=True)

    dirty = _git("status", "--porcelain")
    if args.require_clean and dirty:
        p.error("工作区不干净；提交或清理后再运行，或去掉 --require-clean")

    data_registry = ROOT / "reports" / "dataset_registry.json"
    meta = {
        "id": args.id,
        "description": args.description,
        "started_at": datetime.now().astimezone().isoformat(),
        "command": command,
        "command_text": shlex.join(command),
        "cwd": str(Path.cwd()),
        "git_commit": _git("rev-parse", "HEAD"),
        "git_branch": _git("branch", "--show-current"),
        "git_dirty": bool(dirty),
        "git_status_sha256": hashlib.sha256(dirty.encode()).hexdigest(),
        "data_registry_sha256": _sha256(data_registry) if data_registry.exists() else "",
        "environment": _versions(),
        "status": "running",
    }
    (exp_dir / "command.txt").write_text(meta["command_text"] + "\n", encoding="utf-8")
    (exp_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    rc = 1
    status = "failed"
    env = os.environ.copy()
    env.setdefault("PYTHONPATH", str(ROOT))
    with (exp_dir / "logs.txt").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1,
            start_new_session=True,
        )
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                print(line, end="", flush=True)
                log.write(line)
            rc = proc.wait()
            status = "completed" if rc == 0 else "failed"
        except KeyboardInterrupt:
            status = "interrupted"
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
            rc = 130

    meta.update({
        "finished_at": datetime.now().astimezone().isoformat(),
        "return_code": rc,
        "status": status,
        "artifact_sha256": _artifact_hashes(exp_dir),
    })
    (exp_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = (
        f"# {args.id}\n\n"
        f"- 状态：{status}\n"
        f"- 描述：{args.description or '未填写'}\n"
        f"- 命令：`{meta['command_text']}`\n"
        f"- Git：`{meta['git_commit'] or 'unknown'}`"
        f"{'（dirty）' if meta['git_dirty'] else ''}\n"
        f"- 数据登记 SHA256：`{meta['data_registry_sha256'] or 'missing'}`\n"
        f"- 返回码：{rc}\n\n"
        "## 结果摘要\n\n"
        "待填写：指标、证据、不足和下一步。\n"
    )
    (exp_dir / "summary.md").write_text(summary, encoding="utf-8")
    print(f"\n实验记录：{exp_dir}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
