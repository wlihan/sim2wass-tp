"""Read-only liveness check for a Codex leaf agent.

Status from list_agents only says running/completed. This helper inspects the
newest session log for an agent path to determine whether the model is still
producing events.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path


def find_agent_session(
    agent_path: str,
    session_root: Path,
    date: str,
) -> Path | None:
    year, month, day = date.split("-")
    candidates = sorted(
        (session_root / year / month / day).glob("*.jsonl"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        with path.open("rb") as handle:
            head = handle.read(1_000_000)
        for raw in head.splitlines():
            if not raw.strip():
                continue
            try:
                record = json.loads(raw)
            except json.JSONDecodeError:
                continue
            payload = record.get("payload") or {}
            if payload.get("agent_path") == agent_path:
                return path
    return None


def read_last_event(path: Path) -> dict:
    size = path.stat().st_size
    with path.open("rb") as handle:
        handle.seek(max(0, size - 512_000))
        lines = handle.read().splitlines()
    for raw in reversed(lines):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload") or {}
        return {
            "timestamp": record.get("timestamp"),
            "record_type": record.get("type"),
            "payload_type": payload.get("type"),
        }
    raise ValueError(f"no JSON event found in tail of {path}")


def liveness_report(
    agent_path: str,
    session_root: Path,
    date: str,
    stale_seconds: float,
) -> dict:
    session = find_agent_session(agent_path, session_root, date)
    if session is None:
        return {
            "agent_path": agent_path,
            "session_found": False,
            "stale": True,
        }
    last_event = read_last_event(session)
    last_timestamp = last_event["timestamp"]
    last_age = None
    if last_timestamp:
        parsed = datetime.fromisoformat(last_timestamp.replace("Z", "+00:00"))
        last_age = max(
            0.0, time.time() - parsed.timestamp()
        )
    return {
        "agent_path": agent_path,
        "session_found": True,
        "session": str(session),
        "log_mtime_age_seconds": max(
            0.0, time.time() - session.stat().st_mtime),
        "last_event_age_seconds": last_age,
        "stale": last_age is None or last_age > stale_seconds,
        **last_event,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-path", required=True)
    parser.add_argument(
        "--session-root",
        type=Path,
        default=Path.home() / ".codex" / "sessions",
    )
    parser.add_argument(
        "--date",
        default=datetime.now().astimezone().strftime("%Y-%m-%d"),
    )
    parser.add_argument("--stale-seconds", type=float, default=180.0)
    args = parser.parse_args(argv)
    report = liveness_report(
        args.agent_path,
        args.session_root,
        args.date,
        args.stale_seconds,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["session_found"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
