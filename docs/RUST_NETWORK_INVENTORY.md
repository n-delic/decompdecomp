# The Network layer: inventory for a Rust port

The app's shared state (claims, attempts, notes, events, agents, project and function rows, contexts, rooms) is written by one Python
layer: `Network` (`network.py`), its `Store` (`store.py`) and the engine mixins (`app/engine/*.py`). This document says what that layer
is made of, who uses it, what the Rust gateway already does with the same tables, what a second process writing them risks, and how a
port could be sliced. The numbers come from `tools/network_inventory.py` (AST, not guesses); the per-method table is
`docs/network_inventory_table.md` (regenerate: `python tools/network_inventory.py --table docs/network_inventory_table.md`).
What was traced by hand is marked **(by hand)**.

## How the inventory was made, and what it cannot see

For each of the 397 methods of the twelve classes below the tool measures: size; the tables its SQL strings read or write; the locks and
transactions it takes; the in-process state it keeps; whether it reaches the host's compiler, ROM or subprocesses; the app modules it
imports and uses; and who calls it (rooms, agents' tools, the GUI, the deep search, sweeps, internal). A method inherits what the `self.`
methods it calls need (a fixed point), so `claim_row` is judged by everything it reaches.

Limits: it follows `self.` calls, not calls through other objects (`manager.snapshot()`, `link.apply(...)`); SQL assembled from pieces at
run time (an f-string table name) is missed; a table touched only inside another module's function shows as "other app module", not as a
table. `class` is a heuristic: read the "why" and "other app modules" columns, not just the letter.

Classes: **a** pure database logic (SQL and rules, portable against the same schema); **b** needs the host's compiler, ROM, judge or
subprocesses; **c** needs in-process threads and locks; **d** database logic plus b and/or c; **p** pure computation with no database
(formatting, ranking, accessors).

## Size

| owner | a | b | c | d | p | methods | lines |
|---|---|---|---|---|---|---|---|
| Network | 70 (1,318) | 10 (145) | - | 20 (683) | 24 (206) | 124 | 2,352 |
| Store | 1 (24) | - | 11 (132) | 5 (344) | 9 (189) | 26 | 689 |
| Core | 15 (265) | - | - | 4 (163) | 8 (53) | 27 | 481 |
| JudgeMixin | 13 (263) | 1 (11) | - | 16 (436) | 7 (27) | 37 | 737 |
| EditMixin | 13 (282) | - | - | 8 (538) | 2 (55) | 23 | 875 |
| ImportMixin | - | 1 (19) | - | 7 (751) | 3 (15) | 11 | 785 |
| RoomMixin | 17 (259) | - | - | 2 (111) | 1 (8) | 20 | 378 |
| BriefMixin | 12 (266) | 1 (13) | - | 18 (653) | 9 (51) | 40 | 983 |
| AutopilotMixin | 1 (10) | - | 2 (22) | 6 (540) | 3 (19) | 12 | 591 |
| CompilerMixin | 5 (39) | 7 (116) | - | 23 (1141) | 4 (36) | 39 | 1,332 |
| GuiMixin | 15 (328) | 1 (15) | - | 13 (426) | 3 (20) | 32 | 789 |
| LayoutMixin | 2 (47) | - | - | 3 (87) | 1 (15) | 6 | 149 |
| **all** | **164 (3,101)** | **21 (319)** | **13 (154)** | **125 (5,873)** | **74 (694)** | **397** | **10,141** |

(count, lines). The honest reading: **164 methods are "database only" by class, but only 48 of those reach no other app module at all,
and only 41 (495 lines) also keep no process cache.** The pure-database core that could move without dragging anything with it is about
five percent of the layer. Most "a" methods call into `project`, `hostenv`, `symbols`, `consoles`, `rom`, `focused_agents`,
`metadata_rows`, `common`, `claim_stalls`, `data_regions`, ... (the tool's "other app modules" column). A port is therefore a port of
those modules' relevant parts too, or a callback into Python for them.

The largest methods are all class d: `ImportMixin._import_split` 568 lines, `CompilerMixin._survey_compilers` 320, `Store._initialize`
255 (the schema), `EditMixin._find_missed_functions_pass` 247, `AutopilotMixin._autopilot_one_work` 237, `BriefMixin._draft_plan` 195,
`CompilerMixin._apply_compiler_config` 194, `EditMixin._rename_symbols` 169. Of the shared-state operations proper, the biggest are
`claim_row` 127 (class a, 14 other modules), `_record` 126 (d), `_attempt_unlimited` 119 (d).

## Who calls what

Methods with at least one caller in each area (a method can have callers in several): internal (other engine code) 283, other app
modules 188, GUI 120, agents' tools 99, deep search 78, rooms 65, sweeps 17.

**The room host and guest** (`collab.py`, `room_matches.py`, `room_reconcile.py`, `forkroom.py`, `routes/rooms.py`, `room_membership.py`,
`deep_room.py`) call **41 methods of the layer**: 26 class a, 8 class d, 6 class p, 1 class b; 896 lines of their own bodies. The ones
that carry weight: `claim_row` (127), `edit_context` (66, d: compiles the header), `nothing_to_claim` (62), `overview` (58, d),
`rename_symbol` (56, d), `split_function` (50), `apply_remote_layout` (46, d), `add_note` (26), `import_rom` (25, d: compiles),
`remove_project` (23), `apply_remote_note`/`_named`, `apply_remote_match`/`_named`, `apply_remote_best`, `apply_reported_best` (6, d:
calls the judge), `attempt` (5, d: the host compiles the accepted attempt on its own ROM), `authenticate`, `local_agent`, `remote_event`,
`set_selection`/`selection`, `cfg`, `project_row` (34 uses!), `project_store` (35 uses), `_function` (9 uses).

Two of those are heavier than they look. `project_row(slug)` with its default `sync=True` also synchronizes the project's saved-progress
folder and can raise the manifest-validation error the benchmark found; `project_store` is class p (an accessor) but every caller depends
on the per-project store objects living in the Python process.

## Tables: who writes what

Counted from SQL text. "family" = the Network/Store/engine files; "other" = every other Python module that also writes the table.
"gateway" = the Rust gateway's SQL in the app's schema, test fixtures and `hosted.rs` excluded (`hosted.rs` is a different feature with
its own tables that happen to share names such as `claims` and `notes`).

| table | family methods that write it | other Python modules that write it | gateway |
|---|---|---|---|
| functions | 30 | 41 | writes (the deep search's best score and source) |
| projects | 16 | 19 | reads |
| claims | 15 | 18 | reads |
| context_versions | 6 | 9 | - |
| symbols | 9 | 9 | reads |
| notes | 6 | 5 | - |
| agents | 6 | 3 | reads |
| attempts | 3 | 3 | reads |
| events | 2 | 1 | reads |
| waits | 2 | 1 | - |
| settings | 3 | 60 | writes (deep records) |
| cross_game_attempts | 2 | 8 | writes (write_queue) |
| reuse_trials, twin_misses, repair_input_effects, deep_permutation_passes | - | - | write (deep search records) |

The gateway **writes none of `claims`, `agents`, `events`, `notes`, `attempts`, `projects`, `context_versions`, `waits`** in the app's
schema; it only reads them (window reads, the deep search's function lookup). It already does take the app's cross-process writer
admission (an exclusive `flock` on `<database>.writer.lock`, `deep_records.rs` `Gate`, mirroring `writer_gate.py`) and registers the
app's SQL functions (`payload_digest`, `payload_pack`, `unhex`, `sql_functions.rs`) that the schema's triggers call.

`claims` shows the shape of the problem. 15 methods in the layer write it (in 6 files of the layer), and **18 other Python modules** also insert, update or
delete in it (`permuter_claims`, `permute`, `deep_source_recovery`, `room_membership`, `agent_shutdown`, `permuter_worker`, `twins`,
`room_matches`, `collab`, `source_queue`, `saves`, `draft_regeneration`, `candidate_rechecks`, `readable`, `match_reconciliation`,
`progress`, `local_claims`, `forkengine`, `rooms`). A Rust `claim_row` would be one writer among 24 modules writing one table; the rules that keep
claims consistent live partly in those other writers.

## The claim path, traced **(by hand)**

`claim_row` (127 lines, class a by the tool) is not self-contained. It calls: `_project`, `focus_target` (reads the in-process
`_agent_focus` dict that `app/focused_agents.py` maintains), `sdk_functions`, `claim_stalls.blocked` / `.grants` / `.consume`,
`data_regions.blocked`, `local_claims.expiry_ids`, `_claim_plan` (43 lines) and `_claim_pick`, `routing_experiment.available/start`
(a claim-routing experiment with its own tables `claim_routing_samples`, `claim_routing_focus`, `claim_routing_experiments`),
`model_checks.tried`, `check_attempt_limit`, `selection` (the agent's selection filters, table `agent_selection`),
`ensure_agent_active`, `_expire_claims` (which calls `permuter_claims.clear`), `_open_claim` (insert + an `events` row, which bumps the
in-memory generation counters), and `_agent_name`. The tool lists 14 app modules reached. The transaction deliberately reads a
snapshot first and re-checks under the writer ("on a game with 48,000 claim events it took 60-900 ms"): the semantics are tuned.

## Process model and its risks

The gateway is a separate process the app starts (`app/mcp_gateway.py`, `docs/MCP_GATEWAY.md`); it ends when the app does and is
restarted if it dies. Precedents for the app calling a sibling process:

- the **reader** (`app/tool_reader.py`, `window_reads.py`): answers only requests "whose answer comes from the databases alone: nothing
  the app keeps in memory ... and nothing it writes", and **declines anything else so the app answers** (its own rule, the right one for
  this port);
- **`deep-lanes`** (`gateway/src/deep_lanes.rs`): one long-lived process the app talks to over a JSON-lines pipe, with `shutdown` on
  end of input; it answers frontier picks and weights in-process;
- the gateway's MCP path: every wait has a deadline, a stalled call answers "still running", the app can restart without the gateway
  breaking.

A network interface for the layer should be a third process of this kind (a long-lived JSON-lines service, or the existing gateway's
local listener) with: a **per-call deadline of a few seconds** (the guest already uses 5 s for `claim`/`release`/`best`), a **Python
fallback for every operation** (the gateway being absent, old, restarting or slow must never fail a claim), and no operation that the
Python side cannot also do.

Risks, each measured or read in the code:

1. **Many writers, one gate.** Python's `Store.tx()` takes the writer gate (`writer_gate.py`, `flock` on `<db>.writer.lock`) and then a
   SQLite transaction; the gateway's deep records already take the same lock. Any new Rust writer must take it, with the same wait and
   no-replay rules (`tx` runs a body exactly once). Raw writers keep SQLite's busy timeout. This is solved for `deep_records.rs`; the
   port reuses that `Gate`.
2. **In-process invalidation counters that the database does not carry.** `_event` bumps `self._generation[project]` (compile results of
   the project stop standing for a repeat of the same source) and `self._rename_generation[project]` (polishing's guard) for the
   `GENERATION_EVENTS` kinds (`context`, `source`, `rename`, `compiler`, `split`, `files`, `sync`, `link`, `import`, ...). These are
   plain dicts in the Python process. **If a Rust writer records such an event, the Python process never learns of it**, so a cached
   compile verdict could be reused after a rename or a header edit. Any port of `_event` must either keep these counters
   derivable from the database (e.g. the highest events id of those kinds per project) or send the bump back to Python. This is the
   most dangerous hidden coupling found.
3. **Other process caches** (the tool's "process caches" column; 10 methods use `__dict__.setdefault` memos, others `_function_owners`,
   `_fork_slugs` (kept for `FORK_SLUG_SECONDS`=10 s), `_selection_cooling`, `_machine_pending`, `_agent_focus`, `_project_files`):
   all would go stale if another process changes the rows beneath them. The app already has cross-process revision tables for reads
   (`history_revisions`, `read_revisions`, bumped by triggers), which the reader uses to drop its caches; the layer's own caches
   mostly don't use them.
4. **Threads and locks held in the process** (`_attempt_locks`, `_compiled_lock`, `_draft_locks`, `_rename_locks`,
   `_context_trial_locks`, `_readers_lock`, `_compiler_comparison_locks`): 13 methods are class c and 26 touch `threading`. They
   serialize work *inside* the app; a Rust operation does not take them. Fine for pure row operations, wrong for anything that must not
   overlap a compile of the same function.
5. **Latency.** A Python-to-Rust call is a pipe round trip (cheap next to a claim's transaction, not measured here) but `claim_row` is called
   on every agent turn and takes the writer for its transaction; the deadline and fallback above bound the damage, not the logic drift.
6. **Two implementations of one rule.** The failure mode of the whole project: a claim rule changed in Python and not in Rust. The
   guard is differential tests on identical databases (below) and, longer term, making Rust the only implementation of a slice.

## What the gateway already does for these methods

Nothing for the layer's own operations: the gateway reads `claims`, `agents`, `events`, `attempts`, `projects`, `functions`,
`symbols`, `agent_selection` for window reads and the deep search; it writes `functions` (best source and score by the deep search),
`settings`, `reuse_trials`, `twin_misses`, `cross_game_attempts`, `repair_input_effects`, `deep_permutation_passes`. `hosted.rs`
implements claims, attempts-reporting, notes, users and tokens for **its own** project files; its rules are a deliberately simpler
variant (it never compiles; one atomic update claims), so it is a source of ideas and of an axum server skeleton, not of the app's
semantics.

## Proposed slicing

Order by value over risk. Every slice: a Rust module in the gateway against the app's existing tables, a local service the Python
`Network` calls with a deadline and a Python fallback (`DECOMP_RUST_NETWORK=on|off`, default off until verified), and differential tests
that replay recorded operation sequences through both implementations on identical scratch databases and require identical resulting
rows and return values (the approach of `tests/test_deep_records.py` and the SQL-function golden files), including two writers at once.

0. **Prerequisites (no behaviour change).** (a) Make the invalidation counters (`_generation`, `_rename_generation`) derivable from the
   database, so a second writer cannot leave them stale; (b) route every direct `claims` writer in the 18 other modules through one
   Python function (`claims.py`) so the rules have one home before there are two; (c) a JSON-lines `network-service` subcommand skeleton
   with the writer `Gate`, the app's SQL functions, deadlines and `shutdown`, modelled on `deep-lanes`. Size: small, but (a) and (b) touch
   many files. This is the real first slice.
1. **Agents' registry and authentication** (`register_agent`, `authenticate`, `local_agent`, `_remote_agent`: 60 lines, table `agents`,
   no soft caches; `authenticate` and `register_agent` reach `release_receipts`). Lowest risk, little value on its own; it proves the
   service, the deadline and the fallback.
2. **Notes and events** (`add_note`, `apply_remote_note`/`_named`, `remote_event`, `_event`, `search_notes`, 91 lines, tables `notes`,
   `events`, `agents`). Needs slice 0(a) first because `_event` is where the counters live.
3. **Claims** (`claim_row`, `nothing_to_claim`, `_claim_plan`, `_claim_pick`, `_open_claim`, `_expire_claims`, `release`,
   `release_local_claims`, `release_stopped`, `still_holding`, `check_attempt_limit`, `selection`/`set_selection`/`validate_selection`
   (69), plus the parts of `claim_stalls`, `data_regions`, `local_claims`, `model_checks`, `routing_experiment`, `permuter_claims` it
   uses): 483 lines in the layer plus up to 584 in those six modules (`claim_stalls` 231, `data_regions` 117, `routing_experiment` 106,
   `permuter_claims` 64, `local_claims` 35, `model_checks` 31). **Higher risk than it looks**: 24 modules writing `claims`,
   the in-memory `_agent_focus`, the claim-routing experiment tables, and the tuned snapshot-then-recheck transaction.
4. **Membership and links** (`link_project`, `apply_remote_layout`, `apply_remote_context`, `apply_remote_match(_named)`,
   `apply_remote_best`, `_room_info`, `joined`, 121 lines). Needs the room protocol (`docs/RUST_ROOMS.md`).
5. **Best-score application and match recording** (`apply_reported_best`, `_record` 126, `_replace_match`, `_release_matched_claim`,
   `keep_matching_history`, `on_match`; 161 lines): `_record` is class d (steering and compiler context), so the deterministic part (rows)
   and the host-bound part (verify on the ROM) must be split first.
6. **Attempts and verdict application** (`attempt`, `_attempt_unlimited` 119, `_verify_saved_match`, `_saved_match_verdict`; 184 lines): class d;
   compile on the host. Only the recording half moves; verification uses the gateway's judge where it covers the console (ROM-mode MIPS
   and GBA) and calls the app's judge otherwise.
7. **Project edits** (`edit_context` 66, `rename_symbol` 56, `split_function` 50, `import_rom` 25; 197 lines): class d, they compile; last.

The room host in Rust (`docs/RUST_ROOMS.md` stages 2 and 3) needs slices 1 to 6 for what its routes call; slices 1 and 2 alone would
not let a Rust host answer `claim`.

## What was and was not done in this change

Part 1 (this inventory and its tool, `tools/network_inventory.py`, test `tests/test_network_inventory.py`) is landed.
**Part 2 (the claims slice) was deliberately not started**: claims are slice 3, not slice 1 as first assumed. The evidence is above:
`claim_row` reaches 14 other app modules and an in-memory focus dict; 24 modules write `claims`; the invalidation counters make a
second writer unsafe until slice 0(a) is done. Slice 0 should come first.

## Unknowns

- How many of the 18 other modules' `claims` writes duplicate rules (expiry, release receipts) that `Network` also applies, and how many
  encode rules found nowhere else. Needs reading each, which this inventory did not do.
- The cost of replacing `_generation` with a database-derived counter on the hot compile path (it is read on every compile).
- Whether `project_row`'s saved-progress sync can run in a second process at all (it validates and writes the project's progress files).
- Windows: the gateway's writer `Gate` is a no-op off Unix (SQLite's own lock stands alone), while `writer_gate.py` has its own
  behaviour there.
- The tool's blind spots (above): sizes and classes are measurements of the source, not of what runs.
