from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "agent-workspace"


class AgentWorkspaceTest(unittest.TestCase):
    def test_required_single_agent_files_exist(self):
        for name in (
            "README.md",
            "task.md",
            "state.md",
            "plan.md",
            "handoff.md",
            "producer_checklist.md",
        ):
            self.assertTrue((WORKSPACE / name).is_file(), name)

    def test_retired_agent_orchestration_files_are_removed(self):
        for name in (
            "planner_prompt.md",
            "reviewer_prompt.md",
            "orchestrator_prompt.md",
            "models.toml",
            "check_agent_liveness.py",
            "review.md",
        ):
            self.assertFalse((WORKSPACE / name).exists(), name)

    def test_workflow_disables_agent_relay(self):
        readme = (WORKSPACE / "README.md").read_text(encoding="utf-8")
        self.assertIn("不再启动 Planner 或 Reviewer", readme)
        self.assertIn("单一主代理", readme)
        self.assertIn("视觉为主", readme)
        self.assertIn("IMU/heave", readme)

    def test_state_records_single_agent_scope(self):
        state = (WORKSPACE / "state.md").read_text(encoding="utf-8")
        self.assertIn("Workflow: `SINGLE_AGENT`", state)
        self.assertIn("Planner: `DISABLED`", state)
        self.assertIn("Reviewer subagents: `DISABLED`", state)
        self.assertIn("VISUAL_PRIMARY_IMU_AUXILIARY", state)

    def test_plan_freezes_hybrid_candidate_for_blind_test(self):
        plan = (WORKSPACE / "plan.md").read_text(encoding="utf-8")
        self.assertIn("T018", plan)
        self.assertIn("combined", plan)
        self.assertIn("全新 seed", plan)
        self.assertIn("HYBRID_BLIND_SUPPORTED", plan)


if __name__ == "__main__":
    unittest.main()
