---
name: match-coordinator
description: Coordinate a pool of Codex subagents matching functions in a decompdecomp project. Verify matches, replace finished workers, hand off stalled near-matches, and turn reusable findings into tested repairs. Use for "keep N agents matching PROJECT", "run matching overnight", or "manage the matching agents".
---

# Coordinate a pool of matching agents

In Codex, use `$match-coordinator PROJECT` and specify a worker count or stopping condition if you have one.
The coordinator dispatches and verifies work. Each matcher follows [match-function](../match-function/SKILL.md).

## Start the pool

1. Resolve the project slug and the running app using AGENTS.md. If the app selection is ambiguous or the app
   is unavailable, resolve that before starting workers. Leave the app and its checkout alone.
2. Use the requested pool size or start with four workers, limited by available subagent slots and machine load.
   Matchers compile no Rust: repairs that need it go on the machine's repair list (`scripts/repair_queue.py`), which a
   separate builder works through under its own limit (`scripts/warm_repair.sh limit`).
   Each worker runs one judge or compile process at a time. Across the pool, allow at most two concurrent
   judge runs, including isolated runs. Have workers request a slot by message before a judge run and
   report when it exits. Grant queued requests as slots free up.
3. Use Codex's subagent controls. Spawn one matcher per slot, using the parent model by default. Use a specific
   model or reasoning effort when requested and available. Keep an open slot for a repair builder or handoff
   when needed. If subagent controls are unavailable, report the blocker.

Give each worker the project slug, primary checkout path, unique holder name, and one function if assigned.
Tell it to read AGENTS.md and the current match-function skill, work in its own scratch directory and claim
through `setup.py`. If a model override starts a worker without inherited context, include these details and
the exact skill path in its initial brief. Claims arbitrate selection when no function is assigned.

Each worker should match one function, confirm the app recorded the result, and pass on any applicable repair
as match-function's step 5 says: a JSON rule first, which the worker merges itself (it needs no cargo build, cargo test or
warm slot), and a request on the repair list for anything that needs Rust or an app change. An explicitly assigned report-only worker instead reports the
exact source change and evidence for a builder. Ask each worker to return the function, start and final
scores, decisive edits, compiler profile changes, scaffolding, remaining repair gaps, PR links, and cleanup status.

## Verify and keep the pool moving

- Use subagent messages for live workers, follow-up tasks to resume idle workers, and the agent wait control
  for reports. Keep a record of which worker holds each function and judge slot. Replace verified finishers
  while the requested session still has eligible work.
- Check every completion with the shared `judge.py diff PROJECT FUNCTION` helper from match-function
  against the selected app. Require a recorded matched status with best score 0. Check that each reported
  PR is merged with `gh pr view`, using the full PR URL when repositories differ.
- If a worker stops early, resume it with the current verdict and next experiment. For a stalled near-match,
  apply match-function's clock and handoff rules. Pass along the remaining diff, saved best, tried edits
  and scores, compiler findings, and claim status. Resume with a fresh worker if no stronger model was
  selected. Tell the user if a usage limit stalls the pool.
- While the repair list has requests nobody is building, run a builder on it (match-function step 5, "Building a queued
  repair"). Put a report-only worker's missing family on the list after checking decomp-repair's registry.
  Use a separate worktree for each change and follow match-function's rule-first workflow, tests, and release
  and pin process. Consolidate duplicate reports and pass confirmed compiler findings to later workers.
- When the requested count or time limit is reached, the user stops the session, or eligible work runs out,
  have workers release remaining claims and run their own `setup.py stop`. Verify cleanup before closing
  workers. Interrupt workers only when needed and reconcile any claims or judge processes they left behind.

Report verified matches with before and after scores, decisive edits, compiler profile changes, scaffolding,
merged repairs, and remaining blockers or gaps. Keep the running app, Deep Permuter, and other sessions'
worktrees and processes undisturbed.
