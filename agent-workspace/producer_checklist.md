# Main-agent checklist

## Before production

- Read `PROJECT_STATE.md`, `state.md`, `plan.md` and `handoff.md`.
- Confirm the task changes only one primary variable.
- Confirm training, validation and test groups are complete wave groups.
- Confirm whether the test set is new, previously viewed or historical.
- Confirm the same visual and persistence baselines are available.

## Production

- Keep one primary evidence path and one reproducibility command.
- Save raw predictions, split/group metadata and summary JSON.
- Do not choose preprocessing, λ, features or thresholds on a viewed test set.
- Do not change success criteria after seeing results.
- Report partial or negative outcomes explicitly.

## Validation

- Run focused tests for new logic.
- Run the complete test suite.
- Recompute headline metrics from raw predictions.
- Run `git diff --check` on edited text/code.
- Check data/cache/truth row and window alignment.

## Completion

- Update `state.md`, `handoff.md` and `PROJECT_STATE.md`.
- List changed code/report/test files.
- State what is supported, partial or rejected.
- State the next experiment only if it follows directly from the result.
- Do not start Planner/Reviewer subagents.
