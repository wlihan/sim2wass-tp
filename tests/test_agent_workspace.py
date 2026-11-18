from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "agent-workspace"
FORBIDDEN_LEAF_TOOLS = (
    "spawn_agent",
    "followup_task",
    "send_message",
    "wait_agent",
    "list_agents",
    "interrupt_agent",
)


class AgentWorkspaceTest(unittest.TestCase):
    def test_required_files_exist(self):
        for name in (
            "README.md",
            "task.md",
            "state.md",
            "orchestrator_prompt.md",
            "planner_prompt.md",
            "producer_checklist.md",
            "reviewer_prompt.md",
            "models.toml",
            "check_agent_liveness.py",
        ):
            self.assertTrue((WORKSPACE / name).is_file(), name)

    def test_leaf_prompts_forbid_agent_management(self):
        for name in (
            "planner_prompt.md",
            "reviewer_prompt.md",
        ):
            text = (WORKSPACE / name).read_text(encoding="utf-8")
            self.assertIn("叶子代理", text)
            for tool in FORBIDDEN_LEAF_TOOLS:
                self.assertIn(tool, text, f"{name} must forbid {tool}")

    def test_orchestrator_forbids_full_history_forks(self):
        text = (WORKSPACE / "orchestrator_prompt.md").read_text(
            encoding="utf-8")
        self.assertIn("主代理同时承担 Orchestrator 和 Producer", text)
        self.assertIn("不使用完整父会话历史", text)
        self.assertIn("`wait_agent` 的 120 秒超时只表示", text)
        self.assertIn("最近 180 秒有事件", text)
        self.assertIn("Planner：600 秒", text)
        self.assertIn("Reviewer：900 秒", text)
        self.assertIn("REVIEW_UNVERIFIED", text)

    def test_quality_models_are_configured(self):
        with (WORKSPACE / "models.toml").open("rb") as handle:
            models = tomllib.load(handle)
        self.assertIn("main", models)
        self.assertEqual(models["planner"]["model"], "deepseek-v4-pro")
        self.assertEqual(models["planner"]["reasoning_effort"], "max")
        self.assertEqual(models["reviewer"]["model"], "deepseek-v4-pro")
        self.assertEqual(models["reviewer"]["reasoning_effort"], "max")
        self.assertEqual(models["timeouts"]["stale_heartbeat_seconds"], 180)
        self.assertEqual(models["timeouts"]["planner_hard_limit_seconds"], 600)
        self.assertEqual(models["timeouts"]["reviewer_hard_limit_seconds"], 900)
        self.assertEqual(models["fallback"]["planner_reasoning_effort"], "max")
        self.assertEqual(models["fallback"]["reviewer_reasoning_effort"], "max")

    def test_compact_is_default_and_single_writer(self):
        readme = (WORKSPACE / "README.md").read_text(encoding="utf-8")
        self.assertIn("默认只有一个代码写入者：主代理", readme)
        self.assertIn("`COMPACT`", readme)
        self.assertIn("主代理直接生产", readme)

    def test_liveness_helper_detects_recent_event(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            day = root / "2026" / "11" / "18"
            day.mkdir(parents=True)
            session = day / "rollout-test.jsonl"
            now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            session.write_text(
                "\n".join([
                    json.dumps({
                        "timestamp": now,
                        "type": "session_meta",
                        "payload": {
                            "agent_path": "/root/test_leaf",
                        },
                    }),
                    json.dumps({
                        "timestamp": now,
                        "type": "event_msg",
                        "payload": {"type": "token_count"},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    sys.executable,
                    str(WORKSPACE / "check_agent_liveness.py"),
                    "--agent-path",
                    "/root/test_leaf",
                    "--session-root",
                    str(root),
                    "--date",
                    "2026-11-18",
                    "--stale-seconds",
                    "180",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            report = json.loads(result.stdout)
            self.assertTrue(report["session_found"])
            self.assertFalse(report["stale"])
            self.assertEqual(report["payload_type"], "token_count")


if __name__ == "__main__":
    unittest.main()
