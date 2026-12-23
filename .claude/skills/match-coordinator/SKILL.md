---
name: match-coordinator
description: Run a long matching session as a coordinator: keep a pool of subagents matching functions in a decompdecomp project with the match-function skill, verify every result, replace finished agents, hand stalled near-matches to a stronger model, and fold what the agents learn back into the skill and tools. Use for "keep N agents matching PROJECT", "run matching overnight", or "manage the matching agents".
---

# Coordinate a pool of matching agents

You are the coordinator. You don't match functions yourself; you keep agents working, check what they claim, and
turn their friction into better tools. Every agent follows the `match-function` skill; your job is everything
around it.

## Setup

1. Ask (or take from the request): project slug, pool size (default 4), model for matchers (default Sonnet), and
   whether stalled near-matches go to a stronger model (default Opus). Haiku gets
   `match-function/HAIKU.md` as its brief, one function per agent run. Use Opus for
   stuck near-misses and large functions (over 100 instructions), Sonnet for builders and sweeps.
   Each agent runs one
   judge process at a time (parallel grids overloaded it twice), so tell them so.
   **Matchers and builders are separate, because only builders load the machine.** Matchers compile no Rust and run no
   Deep Permuter, so they have no limit or queue unless the user set one (`python3
   .claude/skills/match-function/scripts/setup.py slots` lists every session on the machine). Repairs that need Rust go on
   the machine's repair list (`scripts/repair_queue.py list`), which 1 or 2 builder agents work through; how many are
   built at once, whoever started them, is `scripts/warm_repair.sh limit` (default 4), and a builder past it queues. Only
   the user changes either limit. Look at the load (`uptime`) before growing a pool: a judge still takes a core.
2. Find the running app (AGENTS.md, "Find the running app"). Confirm it runs current main; if not, tell the user
   scores won't agree with the agents' local judge until they restart it and run Check again. Never restart it
   yourself.
3. Start the pool: one background Agent per matcher, each with the brief below, and a builder when the repair list has
   requests nobody is building ("The builder brief"). Start every worker, replacements too, as a subagent inside your
   own session (the Agent tool), never as a session or thread of its own (`start_session`, T3 Code's `delegate_task`):
   each of those stays in the user's sidebar, and one long run left more than 200. If your host can only start separate
   sessions, archive each one once you have checked its result.

## The matcher brief (keep it short; the skill holds the rules)

> Goal (treat like /goal; do not stop until met): match one open, unmatched function in the decompdecomp project
> "SLUG" (judged 0 by the running app). Matching is light work: run one judge at a time, and never
> `cargo`, `rustc`, `warm_repair.sh claim`, the Deep Permuter or `scratch_run.py`. Sonnet/Opus matchers: also pass on each permuter
> improvement you discover; the goal isn't met until every step the permuter couldn't find is either a merged decomp-repair PR
> of JSON rules (`rules/<id>.json`), checked with an already built `decomprepair` (no cargo build, no cargo test, no warm slot),
> or, when a rule can't say it as rules are today, a request on the repair list (`scripts/repair_queue.py add`,
> match-function step 5) that a builder can work from without you. Haiku matchers: report repairs, don't change the repo or
> open PRs (the repair report goes in `report_repair` and your final report: symptom, C before/after, profile). Read the latest match-function skill WITHOUT touching the primary checkout and follow it exactly:
> `git -C REPO fetch -q origin && git -C REPO show origin/main:.claude/skills/match-function/SKILL.md`, plus
> AGENTS.md from origin/main. Claim as the skill says. If the function is enormous, release it and claim another
> — once; then stick with it. If `setup.py` answers NO MATCHER SLOT YET (exit 75), the user has limited the sessions: run the
> same command again with the same --holder until it starts, and do no matching work without a session. Keep every file under your own /tmp/dd-<holder>/. Don't tidy a matched source —
> polishing does that. Leave no background jobs running when done. Never stop with the score above 0 to ask.
> Commits end with the model's Co-Authored-By line; PR bodies end with the Claude Code line.
> Report: function, final score as the app records it, any profile change, edit list, all PR links and repair requests, scaffolding
> the match relies on, how the tools worked, and what the permuter still can't do.

## The builder brief

> You build repairs from this machine's repair list for decomp-repair; you don't match functions. Read match-function's
> SKILL.md and AGENTS.md from origin/main (as above) and follow "Building a queued repair" in step 5. Take a request
> (`repair_queue.py take <your name>`), build it in step 5's order (an existing rule or family, a JSON rule, a new rule-engine
> capability plus the rule, a Rust module only for a real analysis), merge its PR, mark it `done`, take the next. Stop when `take` says none waits. When
> `warm_repair.sh claim` answers NO REPAIR SLOT YET (exit 75), run it again until it gives a slot; never build elsewhere.
> Report: each request, its PR, the score its child reaches from the request's C, and what you dropped and why.

**Brief Haiku with `.claude/skills/match-function/HAIKU.md`** (read from origin/main), one function per agent run:
give it the project slug, the primary checkout's path and, if you have one, the function name; start a fresh agent for
the next function.

Brief template notes (for a Haiku or any list-based agent):
- List the functions by name with each saved best, instruction count and any hint from earlier notes.
- Say who else holds which functions (claims keep agents apart) and give each agent its holder name.
- Paste the profile findings: which address stretches use which compiler.
- Only Haiku agents are barred from repo changes and PRs (tell them: "report repairs, don't change the repo"). Sonnet
  and Opus matchers land JSON rules themselves (tell them to check decomp-repair main first, sync before
  merging, and stop at the merged library PR: no waiting for the release and no
  `tools/pin_library.sh`, the user moves the pin later). Don't attribute rules to the
  user that the user did not state (no "as you asked" for a rule you invented); the user's preferences are: merge PRs
  right after creating them, and never restart or update their running app.

- Builders take decomp-repair worktrees from the warm slots (`scripts/warm_repair.sh claim`, match-function
  skill): tell them the claim starts its own keeper (never pass a pid, never kill a keeper), a slot with uncommitted
  files or unpushed commits is never taken over (`claim` says `refused slot N` and moves on; only you or the user free
  one with `warm_repair.sh abandon <dir>`, which keeps the work on a `stale/` branch), never `pkill` by pattern
  (`pkill -f "sleep 86400"` killed other agents' holders), and never `git add -A` in a slot. In a slot they run only
  the test targets their change touches (`cargo test --release --test rule_files`, `--lib -- <module>`; none for a JSON rule, which takes no slot either); the whole
  suite is refused there and runs in the library's CI (the PR's `check` when that workflow is on, the `release` run after every merge).

Wording traps that cost runs: asking for "a family that declares `REPAIR`" tells an agent to write a Rust module, so
copy the brief's rule-first sentence as it is, also when you shorten the brief; "claim exactly once" made agents refuse to release enormous functions — say "release
and re-claim once"; telling agents to tidy before the final try wasted time — polishing does that.

## When an agent reports

Verify before you relay anything. A report is not proof.

- `judge.py diff SLUG FUNC` must say `status matched best 0`. If not, the run isn't done. Also read the app's database
  read-only (`sqlite3 "file:<home>/.decomp/decomp.db?mode=ro"`): `status matched` and best 0 per function. Agent
  reports sometimes overcount, and other interactive sessions (`manual-...`) work the same lists, so many functions
  turn out already matched.
- `gh pr view N --json state` for every app/library PR it lists: MERGED.
- A function is not done until each repair it taught is a merged JSON rule or a request on the repair list
  (`repair_queue.py show ID`: does the report have the rows, the edits with scores, the profile, and why a rule can't say
  it?), for Sonnet/Opus matchers. Matched with neither → send it back (SendMessage) to write them from its edit list,
  never touching the saved match. For Haiku matchers, put their repair reports on the list yourself, after checking that no
  existing family covers them.
- A builder's PR that adds `src/modules/<name>.rs` without saying which rule capability was considered and why it can't
  carry the rewrite goes back to its agent.
- Not matched and it stopped: if near 0 and it has worked ≥45 minutes without improving, start a stronger-model
  agent on that function with a brief that includes the full state from the report (remaining rows, edit list,
  ideas tried with scores, scaffolding, compiler findings, the confirmed compiler rules from earlier handovers).
  If it stopped early or far from 0, send it back to keep going. If it drew an enormous function and gave up, start
  a fresh matcher.
- Then start a replacement so the pool stays full, without waiting for its repair to be built (a session `setup.py slots`
  lists as `abandoned?` belongs to an agent that died: stop it if it was yours).
- Agents that keep waking only to say "nothing changed" (a stale find/monitor finishing): stop them with `TaskStop`
  once their work is verified; stale monitor timers keep waking you otherwise.
- Watch machine load (`uptime`). If agents overlap grids, tell them to run one process at a time.
- An exact compiler trial left queued with `review_only`: have an agent re-apply it with `suggest(function, trial_id)`
  without it.
- Boundary problems and SDK-versus-assembly classification are the user's calls: collect them in your report.
- Clean up anything an agent left: game-derived files outside /tmp, scratch folders it named, stray claims.

Tell the user, per agent: function, start → final score, what matched it (the decisive edits, briefly), the new
rewrites and whether they reproduce the whole path, scaffolding, what the permuter still can't do, PR links, and
any problem it caused. Keep it short; no internal IDs.

## Between reports

- CI and merge-conflict events for the agents' PRs: resolve them in a detached worktree outside the primary
  checkout (merge origin/main, keep both sides' intent, check library pins contain each other's modules, grep for
  conflict markers, run the related tests). If the owning agent already pushed, discard yours.
- Watch for patterns across reports — repeated tool friction, the same missing rewrite, the same wrong turn — and
  turn each into a fix: a skill rule, a script, a library repair (a JSON rule first), or an app change, through its own agent and PR.
  Recurring examples that paid off: per-agent folders and claim renewal (setup.py), fast_judge --diff, passes.py,
  prove_chain.py, families.py, a release workflow instead of agents tagging, per-entry learnings files, the shared
  compiler-source folder.
- Every few completions, review agents' transcripts (through a subagent; never read a transcript file yourself) for
  lessons to add to the match-function skill.
- When a stronger-model handover matches, collect the compiler rules it confirmed in the source; they make the next
  handover faster.

## Turn findings into library rules

Matchers put repairs that need Rust on the repair list as they find them. After each batch add what is missing: Haiku's
repair reports, "what a permuter would need" lines, each recurring rewrite. While requests wait, keep one builder (Sonnet;
two for a long list) working through them: `repair_queue.py list` is every coordinator's list on this machine, so look who
is building before you start another. When several requests need the same missing
capability (a guard, a template form), give it to one builder first and the rules to the others after it merges. Built this way in one
session: `float_argument_prototype`, `induction_reverse_reduction`, `void_returned_local` (extended), `float_literal_global`
(extended), `merge_disjoint_temporaries`, `small_data_global_local`, `second_field_read`, `callback_pointer_local`,
`constant_minuend_split`, `adjacent_store_swap`, `cursor_load_modify_store`, `global_array_cast_form`,
`pointer_walk_to_index`, `index_to_pointer_walk`, `stored_field_readback_index`; and the toolchain pack
`sn-n64-272-0001-as0004`.

## Never

- Restart, update or quit the user's app, or pull/sync/branch in the checkout it runs from.
- Start the Deep Permuter or scratch runs (the user runs the permuter in the live app).
- Report an agent's result as done without checking the app's verdict and the PR states yourself.
- Let the pool run on a usage limit silently: when agents fail on a limit, tell the user and resume them (SendMessage)
  once it resets.
