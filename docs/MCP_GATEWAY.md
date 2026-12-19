# MCP gateway

Helpers reach decompdecomp's tools through a small Rust program, `gateway/` (`decomp-mcp-gateway`), started and
supervised by `src/decompnet/app/mcp_gateway.py`. It exists so that a busy or stalled app never shows up as
`MCP error -32001: request timed out`: that error made helpers retry and spend tokens while nothing was wrong
with their work.

## What it promises

| Request | Answered within | When the app doesn't answer in time |
|---|---:|---|
| `tools/call` | 45 s | "*tool* is still running … repeat exactly the same call". The call keeps running in the app. |
| `initialize`, `tools/list` | 15 s | The last good answer for that helper (or a minimal handshake on first contact). |
| `ping` | at once | Answered by the gateway. |
| notifications | at once | 202; the app keeps no MCP session behind the gateway, so there is nothing to deliver. |

- **A repeat never runs twice.** A call with the same helper token, tool and arguments (key order ignored; the rest
  of `params`, such as the new `_meta.progressToken` clients send with every request, doesn't count) as one
  still running, or finished but not yet delivered, waits for that run. Once delivered, the same call again is a
  new run. Undelivered results are kept 15 minutes.
- **A release never holds a helper up.** `release_function` (13% of all calls) only ends a claim. When the app
  hasn't answered it within 3 s (`--ack-tools`, `--ack-deadline`), the helper hears "accepted" and goes on while
  the call keeps running in the app. The call is kept in `.decomp/mcp-gateway-journal.jsonl` until the app answers,
  and a gateway that ended first sends it again when it starts. That helper's later calls to the app wait until it
  is recorded, so the next claim never hands back the function just released. The app's own answer (a pushback, a
  refusal) comes at the top of the helper's next tool reply. A gateway too old for the option runs without it.
  A release the gateway can make itself (below, "`release_function` in detail") is answered at once instead.
- **Waiting is free.** Helpers pay for answers, not time: the gateway holds a call open up to its deadline, and
  retries connections that never reached the app (the app restarting) instead of failing at once.
- **Bounded everywhere.** Every wait has a deadline, no lock is held across an await, a helper may have 16 calls
  running and the gateway 256. The deadlines sit under every client's own limit (Claude Code's MCP SDK: 60 s;
  Codex and Kimi: 180 s, set by the app).

## Tools the gateway answers itself

The first step towards serving the tools without the Python app: `gateway/src/native.rs` answers these straight from
the SQLite databases, read-only:
- `get_claims`, `list_functions` and the compact `project_info`;
- `get_assembly`, about 6% of all tool calls. It decodes the app's compressed text and renames automatic labels
  through the project's symbol table, which it keeps until the database's symbol or naming revision moves. It
  restores lost local labels (`draft_asm`), and pages, focuses and hides display columns as the helper's settings
  say;
- `get_context`: the unit's latest header, else the project's, from the compressed header store;
- `guide`. The app sends every topic's text once per platform (`tool_reader.guides`), plus the tools' extended help.
- `search_notes`, `resolve_addresses`, `read_data` and some sections of `get_function` (`gateway/src/native/more.rs`):
  `draft`, `matched` and `history` (pages read from an offset included); `summary`, an open function's hints included
  (`gateway/src/native/summary.rs`); `quality` and `experiment` of a function nothing
  was saved for. They read the project's database and the catalog's agent names, and answer exactly as
  `network.py`, `app/address_lookup.py` and `app/agent_tokens.py` do. What each leaves to the reader and the app:
  - `search_notes`: a query that matches nothing and that Python would quote differently (both quote marks, a
    backslash, non-ASCII), a type other than a string, any other argument.
  - `resolve_addresses`: a name the app's looser lookup finds (a symbol stored as `symbol@unit`, a name kept in a
    function's meta, `Class::method`, a name with parameters or quotes, units), `context_function`, queries that
    aren't printable ASCII or that are outside 1-20 names of 1-200 characters, an address past 64 bits.
  - `get_function`: every other section; `summary` of an open function whose neighbours' level line would be there
    for a compiler the routes' `levels` don't list (the app sends each registry compiler's levels: `tool_reader._levels`),
    or whose settings and records Python would read differently (a profile the settings' order picks, a float score,
    a record only Python's JSON reads, a flag Python's repr would quote another way); `quality` or `experiment` once anything was saved for the function (a
    report, a checkpoint, a planned experiment) or one of its last 20 notes could read as a concern (or isn't ASCII);
    a name that isn't exactly a stored name; arguments of another type. Paging (`start`, `limit`) is the app's own
    arithmetic, by characters.
  - `read_data`: a ROM project's address that lies inside one of its split segments (the app reads the image at that
    segment's offset); the bytes come from the original image file, read as the app reads it. The app describes the
    image (`app/tool_reader.py` `_projects`: file, segments, byte order, the console's RAM). Left to the app: an address
    outside every segment (the loaded images' raw data, unbacked memory and `.bss` have their own messages), a name
    that doesn't resolve, a name or length that isn't plain ASCII or an integer, forks.
- Not native, and why. `file_status` and `standins_for` answer forks only: `file_status` compares the file's data sections
  with the original's (ELF reading, `datadiff`) and reads the link states of the project's build, and `standins_for` builds
  a harness from the original's references; neither is database or plain file reading, and neither exists in Rust.
  For any other project the app says the tool isn't offered. `get_class` (recovering classes from every
  constructor's vtable stores: `classes.py`, 440 lines over the engine's cross-reference and bank scoping),
  `guess_struct` (`structs.py` and `arch/mips_fields.py`: loads and stores through pointers across every function that
  shares a type, then the matched code's declarations)  shares a type, then the matched code's declarations) and `get_boundary_evidence` need MIPS decoding and those
  analyses, none of which exist in Rust yet. The other `get_function` sections (`brief`, `notes`, `declarations`,
  `compiler`, `layouts`, `all`, `candidate`, `warnings`, `work`) are cut from the full brief, which runs about thirty
  analyses (wrapper contracts, return contracts, SDK evidence, compiler preflight, neighbour profiles, source
  checks, the helper's own candidate) after the base text; the `notes` block ends wherever the next of those begins,
  so no section can be answered without all of them. `summary` of an open function needs the neighbours' compiler
  level and the saved closer attempts.

Each reply is exactly what the app's handler gives: the same SQL, Python's number formatting, `json.dumps` and
`splitlines`, and its regular expressions (fancy-regex for the lookarounds). `tests/test_gateway_native.py` and
`tests/test_gateway_native_reads.py` compare the two byte for byte. On a copy of a real project:
- 23 of 23 calls of the first three tools agreed;
- 2,410 of 2,410 `get_assembly`, `get_context` and `guide` calls agreed. That covers every function's default view,
  pages, symbol and mismatch focus, display columns hidden and kept, every unit's header, and every guide topic.
- `get_assembly` took a median of 4.5 ms in the gateway, against 8.9 ms in an idle app.
- On copies of three ROM projects (1,292 to 2,747 functions, up to 28,632 notes), 11,219 of 11,219 calls of
  `search_notes`, `resolve_addresses`, `get_function` and `read_data` agreed byte for byte; the gateway answered 10,301
  of them and declined the rest as described below. Medians in an idle app, gateway against app: `resolve_addresses`
  5.5 ms against 10.0, `get_function` 5.1 against 9.6, `read_data` 4.9 against 9.0, `search_notes` 10 against 15
  (SQLite's scan of the notes decides that one; the gain is that it answers while the app is busy).

- The app sends what only it knows over the gateway's standard input every second, and at once when a handshake
  or investigation starts (`app/tool_reader.py` routes):
  - which project each helper works;
  - the helpers with app-only state;
  - the projects it is rechecking or sharing;
  - each active project's database, and the saved parts of its project_info.

  What it holds in memory is read as each routes message is sent; the parts that need the databases (pairings,
  projects, hidden tools, releases) are rebuilt on a thread of their own at most once a second and sent as last
  built (`tool_reader._cached_parts`). Built on the sending thread, they made a busy app's routes older than 5 s, and
  the gateway then left every call to the app. A helper or project newer than the last parts waits for the next.
- Each call it answers goes back to the app on standard output, so the app keeps the transcript, session budget,
  tool usage and activity (`apply_report`). It doesn't update the helper's advisory last-seen time.
- Whatever it isn't sure of goes on to the reader and then the app:
  - a helper or project the app hasn't described, or routes older than 5 s;
  - a tool the helper's tool settings disable (the app says so);
  - a function named any way but its exact stored name (the app resolves claims, units, addresses and C++ names);
  - `get_assembly`'s default view when the app keeps the helper's last diff of that function (it starts at the
    first mismatch);
  - fork projects, except for the tools of "Forks" below;
  - `project_info(detail=true)`;
  - a missing row, or any database error.
- `claim_function()` with nothing named (12% of all calls), from a claim the app prepared before the helper asked
  (`app/claim_ahead.py`): every 2 s the app picks, for each helper it started, the function that helper's own claim
  would get (the same query, filters and model routing as `Network.claim_row`, from a snapshot, writing nothing;
  never the same function for two helpers) and writes its receipt. The routes carry them (`prepared`). The gateway
  gives one when the helper holds no claim and the function is still open and free, each once, and then sends the
  app `claim_function(function=<it>)` in the background, as a release left behind is sent (journal, the helper's
  later calls to the app wait for it). The app records the claim with all its checks; the receipt says the
  claim_token is being recorded, and `get_claims` has it a moment later. Should the app refuse (another helper took
  the function in the moment between), its answer, with the function it gave instead, comes at the top of the
  helper's next reply: a duplicate is possible for that moment, never silent.
- `claim_function(count=N)` for N up to 4, which is what helpers are told to ask for: the batch prepared with the
  claim (the first function and the small neighbours `Network.claim_many` would add, picked one at a time by the same
  query, kept from the other helpers' prepared claims), given while every function in it is open and free. The app
  records it as `claim_function(function="a, b, c")`: the first by name, its neighbours picked as for any batch. A
  neighbour taken meanwhile makes the app's batch differ, and its answer comes at the top of the next reply.
  A function named, a larger batch, a strategy, a focused helper, forks, rooms, a function a routing comparison
  measures alone and functions only a retry grant opens are claimed by the app.
- Releases and everything that compiles stay with the app. They move once projects have their slim hosted format,
  with the gateway as the only thing that claims. Two simple writes are the gateway's already, below.

## Forks (project mode)

A fork keeps its functions, claims, notes and scores in the same database tables as a ROM project, and its files in a
folder. What its handlers (`app/forkengine.py`) read from those alone, the gateway answers (`native/fork.rs`,
`Project::serves` in `native.rs`); what they read from the project's build (objects, objdiff, the link) or from the engine's
memory stays with the app.

| Tool | For a fork | Why |
|---|---|---|
| `read_file` | native | `ForkEngine.read_file`: the project's folder, read-only |
| `search_code` | native | `ForkEngine.search`: the project's C/C++ sources and headers |
| `list_functions` | native, the fork's own form (`ForkEngine.list_functions`: name, unit, size, best score, by size) | database |
| `get_claims`, compact `project_info`, `search_notes`, `guide` | native, as for a ROM project | the handlers don't branch on the kind |
| `get_function` | `draft`, `matched`, `history`, `summary` (an open function's stub and kept closer-attempt lines included), `quality` and `experiment` of a function nothing was saved for: native | the same database sections; the brief and the rest need the build |
| `add_note`, `upvote_repair_example` | native (`writes.rs`) | the same rows as for a ROM project |
| `get_assembly` | app | `objdiff` reads the unit's target object |
| `read_data` | app | the target objects' data symbols |
| `resolve_addresses` | app | its lookup is built on the ROM project's symbol table, which the gateway reads; a fork's names and addresses aren't checked against it |
| `get_context` | not offered for forks | |
| `file_status`, `standins_for` | app | see "Not native" above |
| `claim_function`, `release_function` | app | the prepared claim and the release hand-off are for ROM projects |

The routes carry `fork_root` for a fork project (its folder), once the project's platform is saved: the engine detects and
saves it on a fork's first use (`ForkEngine.get`), which the app does. A route without it (an older app, a project whose
platform is still unknown) makes the gateway leave every fork tool to the app, as before. An older gateway ignores the field.

`read_file` and `search_code` follow `ForkProject.safe_path`: nothing outside the folder (a path that is absolute,
holds `..` or leaves it by a link goes to the app, as does one under `.git`), and they only read: nothing here writes a
project file (`EDITABLE` and `FORBIDDEN_PARTS` are for `edit_file`, which stays with the app). What they leave to the app:
- `read_file`: a path that isn't plain ASCII or doesn't exist, a file that isn't UTF-8, over 4 MB or with a NUL in its
  first 8 KB, a folder with a name that isn't ASCII or two names that differ by case only, arguments of another type
  (`start="2"`, `true`, a float) or besides `path`, `start`, `count`, `file_path`, `offset`, `limit`.
- `search_code`: a pattern outside the subset where Python's `re` and Rust's `regex` agree (literals, `.`, classes, `|`, groups,
  `* + ?` and `{m,n}` with their lazy forms, `\d \w \s \b` and escaped punctuation; an unbalanced parenthesis or an
  unterminated class, which Python refuses, is searched as text as the app does), so no flags, lookarounds, backreferences or
  possessive quantifiers; a line with non-ASCII text when the pattern holds `\w`, `\s`, `\d` or `\b` (Unicode's
  classes differ); a glob other than literal names, `*`, `?` and one `**`; a link among the files it would walk; a file that
  isn't UTF-8 or is over 16 MB.

On a copy of a real fork project (a public decomp of an N64 game: 910 functions, 191 MB of source), 1,549 of 1,549 calls
agreed byte for byte with the app: 561 `read_file` (every kind of file, ranges, folders), 60 `search_code`, 16
`list_functions` (every status and limit, which has many equal sizes: the order of ties agrees), 900 `get_function`
sections of 150 functions, `get_claims`, `project_info`, `guide`, `search_notes`. Medians, gateway against app, in an idle
app: `read_file` 4.9 ms against 7.7, `search_code` 7.8 against 15.4, `list_functions` 5.1 against 8.3. The gateway
answered 561, 32 and 16 of those, and 852 of the 900 sections. `tests/test_gateway_native_forks.py` compares them on a small
fork fixture.

## Writes the gateway makes itself

`gateway/src/writes.rs` answers `add_note`, `upvote_repair_example`, `report_candidate_issue` and `release_function` (a function the helper no longer holds, and one it holds when the release passes) by writing the project's database, as the
app's handlers do, and reports each call so the app does the rest (`app/gateway_writes.py`).

**Which writes can move.** What each candidate changes, from reading its handler (`tools.py`, `network.py`,
`app/engine/`):

| Tool | Changes | Memory the app keeps | Moves? |
|---|---|---|---|
| `add_note` | `notes` (a row, or the helper's session note appended to) and an `events` row, one transaction | none: nothing caches notes (the revision triggers don't cover them, every reader runs its SQL); the saved folder is published by the autosave, which finds a new note through the `progress_dirty` triggers; a running recheck is told of a foreground change (`Progress.foreground_changed`) | yes |
| `upvote_repair_example` | one `repair_example_votes` row | none | yes |
| `report_candidate_issue` | one JSON value under `settings` (`candidate-quality:<function id>`, the newest four records) and the `investigation` event the dispatcher adds afterwards | none: `records()` reads the setting each time; `session_followups.investigation_completed` is only that event; the claim-stall resume belongs to the user's review, not to the report | yes |
| `report_repair` | classifies a captured example; reads `_pending_repair_classifications`, a per-helper memory | yes | no |
| `report_data_region`, `suggest_boundary` | advisory records, and the investigators' completion in memory (`investigation_completed`) | yes | no |
| `share_knowledge` | `knowledge` rows with agreement between models, saved-folder marks, and room sharing | proposals and rooms | no |
| `suggest` | the project's suggestions, applied at once when proven or agreed | applies compiler changes | no |
| `edit_context`, `rename_symbol`, `set_global_type` | headers and names everywhere, every judged match rechecked, saved files published, `_syms`/`_generation` caches dropped | yes | no |
| `release_function`, helper holds no claim on the function | the app's receipts (two `release-receipts:` settings) and the findings as a note | none | yes, see below |
| `release_function` of a held function | the claim row, the abandon count, the findings, `note` and `release` events and three receipts (database); the stall record, quality capture, review observation, range check and CPU repair job (the app's, from a record the gateway writes in the same transaction) | the repair job queue and the review state | yes, when the app published that the push-back passes or the helper asks with `move_on`; see below |
| `release_and_continue` of an automatically assigned helper's one held function | as `release_function` of a held function, without its last line (the assignment says what comes next), then the next assignment: the claim row, its `claim` event and a wait that is over, in the same transaction, with the receipt `claim_ahead` prepared and the claim's own token; the session's assignment count (the app's, from the same record) | the session budget | yes, for the helpers `gateway_writes.continuing` publishes (a session with room by a margin, no wait for work cached), the next function still open and free and given up fewer than `ESCALATE_AFTER` times; a session that ends, a wait, a fork are the app's |
| `release_and_continue` | the same, and the next function's brief | yes | no |

**How a write stays consistent with the app.** Both tools are database-only, so the gateway writes the same rows and
hears nothing from the app about them except on its routes:
- **The app's transaction rules.** One connection per database, with the app's SQL functions registered (as for every
  gateway write), an exclusive `flock` on `<database>.writer.lock` first (`deep_records::Gate`, as `writer_gate.py`)
  and `BEGIN IMMEDIATE`: a Python writer waiting for the gate never meets a gateway transaction. The wait is bounded
  (3 s for the lock, 3 s of SQLite's busy timeout); past that the call is left to the app, which waits as it always did.
- **Exactly once.** The app answers a call only if nothing was written. A call that has waited 10 s for a thread is
  cancelled before it starts (`PENDING` to `CANCELLED`, compare-and-swapped); one that has started finishes within its own
  bounds and its result is used. A transaction that fails for any reason (a missing column, a trigger error) rolls back
  and is left to the app.
- **The same rows.** `add_note` copies `agent_notes.save` (the one-copy rule for unmatched functions, the helper's
  session, the measured scores between its tries or since its previous note, the session note it appends to), the
  4,000-character cut, Python's `strip` and the `note` event. The reply is the app's text with the function's stored
  name. `tests/test_gateway_writes.py` compares the reply and every column but the ids and the clock, app against gateway,
  from the same state.
- **Only when the app says so.** The routes carry `writers`: the helpers whose calls the app would run with nothing but
  the handler (`gateway_writes.writers`). Not a focused run, an automatic assignment, an asset, boundary, data or port
  assignment, a pending handshake or a session budget about to rotate. The usual rules for any native answer apply too: a
  fresh route, the tool not disabled for the helper, not a fork the routes haven't described ("Forks"), not a project the app is rechecking or sharing.
- **In order.** A helper whose earlier call is still running in the app (a release left behind) is answered by the app.
- **What the app does for the report.** Each call goes back on standard output with a `write` entry. `apply_report`
  keeps the transcript, session budget, tool usage and activity as for any native answer, and
  `gateway_writes.applied` tells a running recheck of a note (the one thing `_tool_foreground` did after the app's own
  `add_note`). The autosave publishes the new note to the saved folder from the database's dirty mark, as it does for
  notes written by the permuter's child. A gateway without this (an older download) leaves `writers` unread, and a
  gateway given no `writers` by an older app writes nothing.

**`report_candidate_issue` in detail.** The record is written as `json.dumps` writes it (`", "`, `": "`, ASCII
escapes, the app's key order). The records already stored are kept as the text they were written in (the array must be
exactly `json.dumps`'s: else the app answers), the record of the same source hash replaced, the newest four kept. The
candidate is found as the app finds it: the newest 1,000 attempts with a source, a packed one by the SHA-256 it is stored
under (checked to have its payload), the best C by its text or its packed digest; an alternative must be compiled and
scored and differ. A function that isn't open, one the helper holds no claim on, an unknown revision, an issue or reason
the app refuses and a stored value the gateway can't copy exactly are the app's, with its own error text.

**`release_function` in detail.** Two cases are answered by the gateway.

*The helper holds no claim on the function* (a retry of a release that went through, or a claim that lapsed), as the
receipts of `release_receipts.py` define:
- the app's receipt of the same request (SHA-256 of `json.dumps` of the request's notes, `not_c`, `needs`, `move_on`
  and `next_experiment`, keys sorted) is repeated as it was, when the claim token is absent or the one it was made for;
- otherwise "<function> is already released from your claims. [Findings saved. ]Claim another eligible function.",
  with the findings saved as the helper's note (the same code as `add_note`, in the same transaction) and the two
  receipts the app writes (the engine's and the tool's, each keeping the last two).

*The helper holds it, and the release passes.* The app publishes in the routes, per helper and held function
(`gateway_writes.releases`), the claim's progress as `release_function` judges it (compiles, no-better count, move-on
number, the facts it was judged on) and `ready`: whether the push-back rules that need only the database let the release
through (the move-on count reached, the hand-off clock, an earlier push-back after a compile). The gateway reads those
facts again inside its transaction (the claim's start, the helper's attempts since it, the function's best score, size
and abandon count, the lease token) and releases only if nothing moved and the release is `ready` or `move_on`; a
ROM function whose compile can't help (an open boundary report waits for the user: `_rom_release_exempt`) is published as ready with `exempt`, and the gateway reads the project's boundary reports again in its transaction (a report closed meanwhile is the app's); a fork's release of a held function is answered too, by the same rules: its `release_exempt` (the unit has no source file, or the identical twin is hand-written assembly) is read from the build and the twins index, which the gateway can't, so the route (at most about five seconds old) is trusted for that one fact while everything in the database is read again. A fork's release that would first put the best source back in its file (the latest attempt scored worse than the best, `ForkEngine.release`) is the app's, a fork's release with no claim held is the app's, and the range check the ROM release ends with doesn't exist for forks (the app skips it when it applies a gateway release of a fork). In the
transaction the gateway does what `Network.release` does to the database: deletes the claim, adds one abandon, saves the
findings (with the app's "Released without compiling it once" prefix when it never compiled), adds the `note` and
`release` events and writes the three receipts (tool, engine, release) of the claim that ended. It also writes one
record, `gateway-release:<helper>:<function>:<lease>`, in `settings`, with everything the app needs for the rest.
- **The reply** is the engine's, with one change: the repair job it queues has no id the gateway could know, so the line
  reads "CPU handoff queued: bounded repair trials on the saved C, no AI tokens. Further proposals remain for the deep
  pass." (the app's own wording, "CPU handoff queued: job N. Up to X repair trials / Y seconds, ...", remains for a
  release the app makes; the queue-full, already-queued and deep-pass-running variants are no longer told to the helper).
  The receipts hold the gateway's text, so a retry repeats it.
- **The app's part** (`gateway_writes.apply`): the stall record (`claim_stalls.released`), the candidate-quality capture,
  the review observation, then (after the transaction) the range check and the CPU repair job with the plateau setting
  the app judged. It runs once: the record is deleted in the transaction of the database effects, so whichever of the
  gateway's report, the helper's next call to the app, or the routes' sweep after a restart gets there first applies it
  and the others find nothing; an application that fails rolls back and keeps the record (three tries, then it is
  dropped with a log line). The review facts are read when the app applies the record, a moment after the release
  rather than inside it.
- **The next-claim hold.** While a record of the helper's is not applied the gateway answers none of its calls itself
  (no prepared claim, no native read or write, no reader) and the app answers, which applies the record first
  (`gateway_writes.settle`, before each tool call). The record in the database is the acknowledgement: no routes message
  can be lost, and a gateway or app restart finds the same state. The helper's other calls running in the app
  (`in_flight`) also make the release the app's, as a compile of the same function must finish first.
- **Replay.** Calls the gateway leaves to the app keep the journal and replay of before. A release the gateway made and
  whose journal entry survived a crash is sent again and answered from the receipts it wrote.
- **Counted:** `/health` has `releases: {by_gateway, left_to_app}`, the `release_function` calls the gateway released itself and the ones it reached and left to the app (a call held back while a record is unapplied isn't counted).
- **Declined to the app:** a function not published (or with other facts), `not_c`, `needs`, `start_from`,
  `next_experiment`, `move_on` without findings, the bookkeeping notes of `add_note`, a claim token that isn't the
  lease's, any receipt of the same request or (with no token) any receipt at all, a reply over 4,096 characters, a
  project the app is rechecking or sharing, a fork.
`release_and_continue` returns the next function's brief and stays with the app.

**What they decline** (left to the app, nothing written): `add_note` with an empty or blank text or one holding a NUL,
the deep permuter's `Deep permuter:` summary (it replaces its predecessor) and the bookkeeping notes
`search_notes.boilerplate` drops, a missing, blank or loosely named function (anything but the exact stored name), any
other argument, a type other than a string, a score among the function's attempts that isn't an integer; for a project
the app shares in a room, the gateway never answers. `upvote_repair_example` with an ID the app refuses (not a positive
integer), an example that doesn't exist or is dismissed, any argument besides `id`.

On copies of two real ROM projects' databases (58 MB with 796 notes; 885 MB with 6,960 notes and 861 helper
sessions, 140 of the 150 new notes in an open session), 300 of 300 notes written by the gateway equalled what the app's
own SQL (`agent_notes.save` and the event) wrote to a second copy, ids and scores included: median 5 ms, in the gateway.
On copies of two real ROM projects' databases (the larger 2 GB), 51 of 51 and 178 of 178 `release_function` calls of a held function (0, 2 or 9 compiles since the claim, with and without findings, `move_on` or ready) were answered natively and equalled the app's own receipts decorators, `agent_notes.save` and statements on another copy (claims, abandon counts, notes, events and receipts identical), median 6 ms; the same with no claim
held, with and without findings, answered exactly as the app's real receipts decorator and `agent_notes.save` did
on another copy (receipts, notes and events identical): median 5.7 ms.

### compile_and_diff misses

A helper's compile of a function it holds waited, on a busy app, a median 14 s for the app's interpreter, although
the native judge scores it in milliseconds. The gateway now answers the commonest result itself: a **plain miss**, a
candidate that compiles and links cleanly and scores worse than the saved best and the claim's best
(`gateway/src/compiles.rs`, `app/gateway_compiles.py`).

- The app keeps a judge plan for each function a writer helper holds (`deep_judge_plan.prepare`, the plan its own
  native screening uses) on a thread of its own, with a stamp of what it was made from: the read revisions of the
  headers, names, targets and compiler rows, the project's config and the function's row. It publishes them in the
  routes as `compiles`. A helper with a try limit (`max_tries`) or a project the native judge can't take gets none.
- The gateway re-reads the claim, the function, the stamp and the claim's compiles, compiles and scores the candidate
  with the plan, then, behind the app's writer admission in one transaction: extends the claim as the app does, and
  writes the attempt as a pending effect (`gateway-release:<agent>:!compile:<function>:<time>` in `settings`). It
  reports the call, and the app records the attempt from it (`net._record` with the diff rows, `keep_diff`, the
  candidate revision) and deletes the effect (`gateway_writes._apply_compile`). An effect the report missed is applied
  by the same sweep as a release's.
- The reply is shorter than the app's: the continuation state, score and percent, the saved best, the first 12 rows
  that differ, the move-on count (the app's `stall_note`, which the record then agrees with) and the revision. It says
  that compiler warnings, each difference's C line and repair hints are left out (`last_diff`, `try_local_repairs`).

**What it declines** (left to the app, nothing written): an improvement or a tie with the best (only the app can tell
a new diff from an old one), an exact match, a compile error, a link problem, a source already compiled for the
function (also one that differs only in indentation), a near-match (best at most 50), the move-on point, the hand-off
clock, a stamp, claim or count that moved since the routes, a source holding the function's old name, a NUL or a line
break other than `\n`, a repair note or category, a list of functions, and any database error. `/health` counts the
declines by reason (`compiles_declined`).

## Read-only tools in their own process

`src/decompnet/app/tool_reader.py` supervises `tool_reader_worker.py`, a small Python process (about 90 MB) that opens the same databases
and answers a few read-only tools with the app's own handlers (`READER_TOOLS`: get_claims, list_functions,
project_info, get_function's database sections, ...), and `get_function(section="brief")` of a function the helper doesn't hold (`tool_reader_worker.brief_check`). It has its own interpreter lock, so these calls don't wait
for the app's saves, sweeps and other helpers' compiles, and they answer while the app is stalled. On a copy of a
real project, with the app's process kept busy, get_function / get_claims / list_functions took 17 ms (median)
from the reader and 357 ms in the app, and its answers to 155 real calls were identical to the app's.

- The gateway sends those tools there first (`--reader`, `--read-tools`) and to the app when the reader declines,
  isn't running, fails or takes over 20 s. A read changes nothing, so asking the app after is safe.
- It answers only as the app would, and declines otherwise:
  - tools whose output comes from what the app keeps in memory (last diffs, search evidence, the helper's
    selected candidate, compile warnings);
  - helpers with app-only state: a pending connection handshake, an asset or boundary investigation, a used-up
    session budget;
  - projects the app is rechecking or sharing in a room;
  - any unexpected error.
- The app sends it that state every second, and at once when a handshake or investigation starts.
- It never synchronizes saved progress folders. It reads what the app has put in the database, and drops its own
  symbol caches when the database's revisions say the app renamed, split or imported something.
- Its databases open with `store.ATTACH_ONLY`: no schema upgrade, checkpoint or ANALYZE, and no writer gate. It
  leaves the app's leases, project moves and repair analyses alone.
- For each call it serves it reports back, and the app keeps the transcript, session budget, tool usage and
  project activity as for its own calls.
- Its log is `.decomp/logs/tool-reader.log`. It starts in the background with the app and again if it ends.
  `DECOMP_TOOL_READER=0` turns it off; it never runs without the gateway.
- In a source checkout, edits to `tool_reader_worker.py` give in-flight reads up to five seconds to finish and
  then start the replacement on the same port. The gateway can fall back to the app during the handoff.
  Source updates confined to worker code take this path even with local file watching disabled. The app keeps
  agent sessions, claims and transcript state throughout the update.

## The window's pages

The app's own window loads its pages through the gateway too, on a second listener (`--window-listen`,
`gateway/src/window.rs`). A per-thread CPU report of an app at work put the window's request threads at about 14% of
its CPU, all of it under the interpreter lock the background work holds, so busy work made the pages slow.

- **Everything goes to the app unchanged**: method, path, query, headers (the user agent with the window's secret,
  cookies) and bodies, streamed both ways, so a whole game disc uploads and `/api/stream`'s server-sent events arrive
  as they're sent. The app has no websockets. Only connection-level headers are dropped.
- **Host and origin.** The listener answers only requests naming it (`127.0.0.1` or `localhost`, its port), as the app
  does against DNS rebinding, and names the app's address to the app, so the app's own host check passes. An `Origin`
  naming the listener becomes the app's; any other goes on as it came, for the app to refuse. A redirect to the app's
  address comes back naming the listener, so the window stays on its page.
- **A few reads go to the reader first** (`--window-reads`, from `app/window_reads.py`): GETs only, and the reader
  answers with the app's own handlers, so the answers are the app's by construction
  (`tests/test_window_reads.py` compares them byte for byte). When it declines (any status but 200 with
  `x-decomp-reader`), isn't running, fails or takes over 10 s (`--window-reader-limit`), the app answers. Nothing
  else ever goes to the reader, and nothing goes to the app twice.
- **The routes.** Each answers from the databases alone, nothing the app keeps in memory or writes:
  - `/api/stats`: the overview's leaderboard, every few seconds while a project is open;
  - `/api/knowledge` (GET): what agents learned;
  - `/api/attempt-history`: the function drawer's candidates;
  - `/api/projects?brief=1`: project names for the pickers.

  Left with the app, and why: `/api/map` (rooms' remote claims and running searches, a per-process delta cache,
  snapshots it writes), `/api/mapcolumns` (builds the compiler map), `/api/live` (helper sessions), `/api/stream`
  (a live stream), `/api/state` and the full `/api/projects` (jobs, helpers, saved-progress errors), `/api/project`
  (saves the last open project, warms briefs), `/api/function` (running searches), `/api/port-readiness` (the Play
  build's job). ROADMAP.md, "The window's pages answered outside the app's process", has what's next.
- **The reader checks what the app's guard checks**, and declines whatever it can't check the same way: the host,
  the window's per-launch secret in the user agent (given to the reader in its environment, never on its command
  line), no `Origin`, no runtime update being prepared (the app refuses every page then), and a project the app isn't
  rechecking or sharing. A browser signed in to `decomp serve` carries a session cookie only the app knows, so it
  goes to the app. Routes older than 5 s, a missing project or any error: declined. For a project's page it tells
  the app the project was viewed, as the app's own route would (`project_activity`).
- **The window's address.** The window uses the listener while the gateway says it runs there
  (`Gateway.window_url`, asked when the window opens), else the app's own address: a missing gateway, one that
  failed, `DECOMP_WINDOW_GATEWAY=0`, or a downloaded gateway too old for `--window-listen` (it exits 2 on the option;
  the app starts it again without the window's options, for the helpers). The listener's port is kept in
  `.decomp/window-gateway.port`: the page's origin, and what it keeps in the browser's storage, stays the same.
  `decomp serve` has no window and no window listener.
- **Deadlines.** The reader's whole answer within `--window-reader-limit`; the app's response head within
  `--upstream-limit` (an hour: uploads are read whole before the app answers). A body then streams for as long as
  the app sends it and ends when either side closes. A down app is a 502 with a sentence the page shows.
- `GET /health` on the MCP port reports the window listener's port and counters (`window`).
  `tests/test_window_gateway.py` drives the built gateway: forwarding, host checks, bodies only to the app, the
  reader first and the fallbacks, streaming, redirects, restarts on the same ports.

## How it fits

- The app picks the gateway's port once and keeps it in `.decomp/mcp-gateway.port`, so helpers connected by hand
  keep a working address. Helper settings get the gateway's address (`server.build(mcp_url=…)`).
- Behind the gateway the app's `/mcp` runs stateless with JSON replies (no tool uses an MCP session), so the app
  and the gateway can each restart without breaking the other.
- The app holds the gateway's standard input; when the app ends for any reason the gateway sees end-of-file and
  ends too. If the gateway ends while the app runs, the app starts it again on the same port.
- Its log is `.decomp/logs/mcp-gateway.log`; `GET /health` on the gateway's port reports counters, and under
  `tools` how long helpers waited for each tool's replies (calls, mean and longest, over 10 s, "still running").
  `declined` says why the gateway left calls of its own tools to the app: `by_reason`, counted by tool and reason
  ("get_claims: routes too old", "project_info: the tool's answer needs the app", ...), and `routes_age_s`, how old
  its routes are now.
- Where a slow call's time went in the app: every call of a second or more is kept with its phases (the wait for a
  thread in its lane, SQL and the writer's lock, the build, the candidate lock, saved progress) in
  `.decomp/logs/slow-tool-calls.log`; `python -m decompnet.app.tool_latency <that file>` sums it up per tool
  (`app/tool_latency.py`). It is what decides whether compiles should move out of the app's process.
- Inside the app, tool calls have thread lanes of their own (`tools.QUICK_TOOLS` and the rest), apart from the
  window's, so a burst of compiles can't make `guide` or `get_claims` wait.

## Building, installing and turning it off

```sh
cd gateway && cargo build --release   # a checkout finds gateway/target/release/decomp-mcp-gateway
uv run pytest -q tests/test_mcp_gateway.py tests/test_mcp_gateway_install.py tests/test_tool_reader.py tests/test_gateway_native.py tests/test_gateway_native_forks.py tests/test_gateway_writes.py \
  tests/test_window_gateway.py tests/test_window_reads.py && (cd gateway && cargo test)
```

- For worktree tests unrelated to the gateway, set `DECOMP_BUILD_GATEWAY=0` for `uv sync`. A checkout or worktree
  without a build can use a downloaded copy. The release profile (thin LTO, one
  codegen unit) takes minutes of every core, and several worktrees building it at once slow down everything else on
  the machine, including the user's running app.
- Iterating on the gateway, share one target folder between worktrees for `cargo test` and `cargo check`
  (`CARGO_TARGET_DIR=~/.cache/decomp-gateway-target cargo test`): dependencies build once. Don't use it for the
  `--release` build the app runs: the app looks in this checkout's `gateway/target/release/`, so a shared folder
  would hand one branch's gateway to another.
- Every package carries it: the macOS app, the Linux .deb/.rpm/AppImage and the Windows setup and portable ZIP run
  `packaging/build_gateway.py` before building the wheel, which puts it in `decompnet/bin/`, and their smoke tests
  fail without it (`DECOMP_BUILD_GATEWAY=0` packages without it). Linux builds link it statically with musl,
  Windows with a static C runtime.
- Every release also carries `decomp-mcp-gateway-<platform>` and its `.sha256` (macOS arm64 and x86_64, Linux
  x86_64, Windows x86_64). An install from source (`site/public/install.sh`, `uv tool install`) has no Rust build:
  `decomp setup`, which the installer and every update run, downloads the one for this computer and checks it
  against its checksum. Startup checks the latest published checksum and refreshes the cached executable when it can run the app's Rust
  judge. The app warns when it has to use an older build.
- Editable Git checkouts build the gateway during `uv sync` when Cargo is available. Startup prefers a current
  checkout build. Use `uv sync --reinstall-package decompnet` after installing Cargo or recovering from a failed build.
- If the gateway is unavailable or fails to launch, decompdecomp reports the error before starting its server
  or helpers. Use a packaged build or point `DECOMP_MCP_GATEWAY=<path>` at a compatible executable.
  Set `DECOMP_MCP_GATEWAY=0` to explicitly use the app's own MCP endpoint. The test suite uses that opt-out
  (`tests/conftest.py`) and exercises the Rust gateway separately (`tests/test_mcp_gateway.py`).


## Desktop N64 judging

The local attempt worker starts the gateway executable in `desktop-judge` mode when it needs to link an
standard N64 ROM candidate, check USO overlay text, or produce MIPS instruction diff rows. This private
stdin/stdout process uses the same Rust linkers, overlay reader and instruction comparison as shared-queue
workers. The standard ROM linker loads the active
image from the local project and refreshes the snapshot when the image, overlay data, layout or symbols change.
Compilation, claims and attempt recording stay with the desktop. The worker falls back to Python when the
gateway is unavailable, the input requires a different linker, or the instruction decoder is incompatible.

The USO linker works from the target text and validated loader relocation metadata. It checks the emitted ELF
against the loader's bindings, including local calls, constructor entry markers, explicit data bindings,
constant pools and jump tables. Shared-queue workers negotiate the same linker. Cartridge parsing and export
remain in the app.

Direct N64 checks and standalone export tools also use the Rust judge. They reuse local processes and use
the project snapshot where available. Export checks with their own reviewed image mappings supply reads
through the private pipe. The Rust data judge checks standalone definitions and their pointers using the same
read interface. A cartridge rebuild validates its saved placement against the original cartridge,
then asks the Rust USO linker for the linked bytes and exact verdict before replacing the text.

On a copy of a real project database with 43 stored records (885 MB), 150 `report_candidate_issue` calls (packed
sources, 20- and 64-digit revisions, linked alternatives, non-ASCII and quoted reasons) gave the app's reply in 149
cases and were refused by both in the other; the settings and events of the two copies were identical afterwards. Median
6 ms.
