# Agent workflow efficiency

These changes address repeated patterns in recorded app exchanges. They do not modify the
exact-byte ROM judge, imported-project objdiff verdicts, or turn agent reports into proofs.
The transcript sample predates these changes; it is not a performance benchmark of this build.

## Function references copied from claims

Tools accept a claim heading's `project/function` label even when the request already
supplies that same project. Exact stored names are checked first, so path-like names
remain intact. The prefix must match an explicit project; it never redirects a request
to another project. Imported `symbol@unit/path` identities keep their unit suffix, and
plain aliases still require an unambiguous function or the existing held-claim selection.
This resolves names only: claim ownership, candidate revisions and exact judging are unchanged.

## Empty queues

`claim_function` returns a compact `Work availability` JSON receipt when no eligible work is
available and the worker holds no live claim. It includes the work revision, a reason, a
30-second retry interval and counts. `open` includes held functions; these are not disjoint
categories. The app can finish the current conversation at a completed-tool boundary and
wait without another model request. CLI and API startup also stop before starting a provider
request if their preloaded claim finds no work.

Receipts are scoped to the worker/project, build inputs, selection, live claims, pause/grant
records and repair implementation. They expire after 30 seconds. Explicit named claims and
focused workers bypass the receipt cache. A worker holding work is never stopped by this
mechanism. The existing manager eligibility checks remain authoritative.

## Saved and exploratory scores

Successful saved-C diagnostic baselines are shared across workers through the existing
bounded single-flight read cache. Keys include build inputs, the saved-source hash and scoring
revision. Imported build dependencies are hashed too. Shared entries expire after ten seconds
for imported projects; ROM entries last while their input scope and bounded cache entry remain valid. Input changes and source-only edits
invalidate them; transactional callers bypass sharing. Failed probes are not shared verdicts.
Each successful shared hit also publishes independently copied rows in the requesting
worker’s current claim/build scope. `last_diff` can page that evidence after
`get_candidate` without another compile; source/build changes still invalidate it.

Feedback distinguishes the historical saved score, the saved C rechecked with current inputs,
and the exploratory candidate. Older recorded settings remain unavailable when they were never
captured; a fresh saved-C recheck supplies the current comparison instead. A diagnostic never
changes the historical best, records a match, or promotes cached results. Subsequent submissions
still use the ordinary judge. Feedback detects stale tagged outcomes after build changes.

## Mismatch feedback

The existing mismatch summary already normalized proven relocation-rendering differences.
Assembly-focus selection now uses that same view, including an adjacent target anchor for
candidate-only insertions. Compile feedback includes up to five normalized instruction rows
around the first real mismatch, with bounded line lengths. Raw diff and full assembly remain
available through paging; scores, raw rows and byte verdicts remain unchanged.

## Correctness concerns

Release-note capture recognizes phrases such as `wrong C`, `wrong logic` and missing counter
resets. These remain agent hypotheses tied to the current saved revision. An explicit
`Start from <revision>` or corrected-version reference can link a different compiled, scored
alternative from that function's recent history. No alternative is selected merely because
it has a higher score, and no C is automatically labelled correct. Existing structured issue
reporting and user review remain available.

## CPU handoff

After an agent releases compiled work without a dependency or assembly verdict, the existing
deep-permuter pipeline runs as a background job, including its shared local-repair proposal
pools and ordinary judging. It uses the same six-compile,
eight-second allowance as the previous synchronous release repair. The time limit is soft:
generation or one in-flight compile may cross it. No model calls are made.

The app allows one handoff job per function, eight queued/running handoffs and one active CPU
handoff slot. It reloads inputs at dispatch and skips changed, removed or matched functions.
The repair lane acquires its ordinary lease before compiling and disables parallel side searches. A running deep pass owns the
work instead of receiving a duplicate job. Room guests retain host ownership and skip local
handoffs. Jobs publish progress and can be cancelled; shutdown cancels queued/running handoffs.
An update can defer new handoffs without undoing the release. Interrupted queues themselves
are not persisted; saved improvements and ordinary repair trial history remain available to
the next deep pass. A bounded handoff never claims all possible repairs were exhausted.

When the MCP gateway makes the release itself (docs/MCP_GATEWAY.md, "release_function in detail") the helper's reply says "CPU handoff queued: bounded repair trials on the saved C, no AI tokens" without a job id, and the app queues the job from the gateway's record a moment later, under the same rules (one per function, eight queued, a running deep pass owns the work). Nothing tells helpers a job id, and no guide or prompt depends on one.

## Verification

`tests/test_agent_workflow_efficiency.py` covers idle receipts, held work, explicit claims,
pause grants, skipping provider startup, concurrent baseline sharing, source/target changes,
failed probes, stale score comparisons, normalized focus/insertion windows, quality references,
and asynchronous CPU handoff deduplication, input checks and cancellation. All fixtures are
synthetic and use scratch state; no new real-game matches are claimed.

## Transcript review follow-up

Settings → Agent blocker review lists repeated concern reports without compilation. New reports
are scoped to source, header, compiler/build inputs, symbols, callees, target bytes, instructions
and repair implementation hashes. Changed fields are named in the review and the next claim brief.
Three unchanged concern releases without recorded compilation request review. Completed explicit compiler diagnostics count as work even when they create no scored attempt; their per-function timestamps are compared with the claim start. This does not suppress explicit claims, change
eligibility rules, label assembly, or change a match. Acknowledge records that the user reviewed
the current evidence; it does not grant a retry or resume workers.

Earlier notes explicitly reporting no compilation can also appear after three concern reports.
Their historical build scope is unrecorded and shown as such: they are not assertions about the
current candidate. The list is bounded to 200 functions and twelve recent releases/notes per item.

Agents can include `next_experiment` in `release_function`: `revision`, `old`, `new` and an optional
`title`. The revision must match and the old anchor must appear exactly once; unchanged, stale,
ambiguous or oversized proposals are rejected. This stores an untested proposal, without compiling
or changing source. `get_function(section="experiment")` rechecks source and build fingerprints
and supplies current `compile_patch` arguments only while they still fit. The ordinary judge
remains authoritative. Natural-language notes are never automatically converted into edits.

Claim packets retain complete editable C and user instructions. Auxiliary line evidence is bounded
to 900 characters and experiment summaries to 800, with supporting reads on demand. The failed-family
summary and retry context precede the candidate so agents can avoid known ineffective work.

Provider-account cooldowns already persist across restarts and are credential/endpoint scoped for
API workers. CLI limit detection now publishes the wait immediately before session exit handling,
so sibling workers see it before starting another request. The generic exit-code error is not also
emitted for the same quota stop. Already-running workers are not killed.

## Data-region review and independent verification

`report_data_region(function, start, end, reason)` reports a whole suspected data table, with
an exclusive end address. The representative function must be claimed. Its unit and original
image position identify the overlay; equal RAM addresses in other images are unaffected.
Repeated identical reports share one card in Settings → Data region review. The user may
pause new claims, resume them or dismiss the report. Held claims may finish, saved matches
stay matched, and no automatic data/assembly verdict is made. Changed target bytes or
boundaries lift the pause and require fresh evidence. This metadata workflow shares the
ordinary claim path across ROM and imported projects; entries without a known address cannot
form a region. Region changes invalidate cached idle receipts.

Successful structured boundary, data-region and candidate-concern reports count as investigation
outcomes, separately from compilation. An ordinary note, release, failed report or model assertion
does not count. Investigation sessions do not receive the no-compilation failure or automatic
compilation nudge. Recorded matches still require the ordinary byte judge.

Knowledge prompts omit pending proposals already supported by that model. “Verify with another
model” queues the proposal and its cited examples for an existing active, non-focused helper of
a different model, at its next session. It does not create another paid agent, interrupt a current
conversation, or accept the proposal. With no eligible helper, the UI explains how to start one.
Independent reproduction is still required before backing; manual acceptance remains available.

## Prepared compiler evidence and CLI startup

Prepared bundles watch their function's effective compiler profile rather than unrelated ranges,
per-function selectors or boundary/knowledge review metadata. Other configuration and all symbols
remain conservative dependencies. Changed-input errors identify components without exposing source
or symbol values. A symbol/build-file race may trigger one additional complete compile and linked
byte/data verification while the same claim is valid. A changed saved source, header, target,
profile or expired claim needs a fresh explicit proposal; no retry bypasses the final atomic guard.

CLI startup has two checks: the app-only authenticated server preflight, then an actual
`project_info(detail=false)` call by the spawned CLI. No new function brief is handed over before
the second check; mutation and claim tools reject calls until it succeeds. Failed handshakes
reconnect once, then pause. That retry requires another model request, unlike a server preflight
failure. Provider limits, sign-in failures and explicit configuration errors retain their own
handling. A completed handshake is recorded through the existing tool transcript. Existing focused
claims and conversations are retained; the resumed conversation confirms access before continuing.
Room clients send region evidence to their host, whose project controls claims; a client cannot impose a
local pause on the host's queue. The startup availability check also excludes other agents' live claims,
so an entirely busy queue retains the existing wait-without-model-request behavior.

## Address ownership, model IDs and release receipts

`resolve_addresses(queries=[...], context_function="...")` resolves up to 20 symbols or hexadecimal
addresses in one read-only call. Results distinguish registered function entries, interiors with offsets,
registered data, ambiguous overlays and unknown addresses. A unique held original image supplies default
context; an explicit function or `function+offset` keeps its own image. Existing imported-project symbol,
unit and C++ name lookup remains available. Missing address metadata stays unknown; registered extents
are analysis evidence, not a proof that bytes are executable code.

`get_function` and `get_assembly` also accept an unambiguous address or generated data-style alias and
identify the canonical function used for the read. Registered data is not silently converted into code.
Mutation tools retain ordinary canonical-name resolution and lease checks; this does not rename symbols,
change boundaries or weaken matching. Both ROM and imported projects use the shared metadata catalog.

The launcher validates the connector's model ID before preparing a project or creating helpers. Opencode
requires a full provider/model ID. A short model name can resolve only to one exact leaf in already cached
discovery; ambiguity or missing discovery asks the user to select/refresh full IDs. Explicit qualified custom
IDs remain supported. An explicit ProviderModelNotFoundError is a configuration failure, including when it
appears only on stderr: it pauses automatic retries instead of spending the tool-handshake retry. Discovery
is not a paid inference, and launch validation does not run another discovery command.

Completed agent releases save bounded receipts (two replies per agent/function/operation, at most 4096
characters each). Repeated releases reuse the recorded result, without adding notes, abandon counts,
assembly votes or dependency pivots. Push-back guidance is not a completed release. A claim_token in briefs,
get_candidate and continuation responses identifies the lease using its timestamp and recorded claim event,
so consecutive claims remain distinct even when the clock is identical. An old token cannot act on a new
claim. After reclaiming a previously released function, an unversioned tool request either replays its old
result while preserving the new claim, or asks for the current token. Machine releases remain explicit
current-claim operations. Room clients retain and forward the host's lease token, and host transport releases
use the same retry guard. Older room clients without tokens may need an update when releasing a reclaimed
function. An abbreviated historical reply explicitly asks the agent to retrieve current state before acting.

## Candidate-change explanations

Stale-revision errors, get_candidate and compilation continuation responses identify recorded source
provenance: agent, attempt ID, compilation route and measured score reduction when available. Batch selection
and recovery-base selection are described separately from the author of the compiled source. Trial family and
variant are shown only from matching recorded provenance; inherited/mismatched source evidence is not
attributed as a new rewrite. Unrecorded file/draft changes explicitly have no inferred writer. Historical scores
remain historical and every new match still goes through the ordinary judge. These views do not compile,
select another source, or change a claim.


## Responsive connections and claim recovery

Compact `project_info` reads saved configuration and indexed project totals. Full overview, SDK/room facts,
knowledge and compiler suggestions are deferred to `detail=true`; explicit project instructions are retained.
MCP initialization, authenticated tool listing, authentication and transcript persistence run in workers,
not on the HTTP event loop. Metadata and app-only health checks have dedicated capacity independent of
ordinary tool workers. At most two app startup probes run concurrently; busy probes retry without a model
request, using staggered backoff. Per-tool transcript responses include numeric queue, dispatch, SQL-read,
build and pre-dispatch durations. Build duration includes compiler/build-lock waiting; SQL timing covers
Store reads, not all transaction writes. Timings overlap and are not CPU measurements.

Agent `claim_function` reserves ordinary leases and returns saved candidate C and a claim token without
running diagnostic builds, drafting or imported-tree inspection. Same-agent/project claim requests serialize;
unchanged retries return the existing receipt. Supporting assembly, notes and drafts remain available through
`get_assembly` and `get_function(section="brief")`; `get_candidate` explicitly loads baseline evidence.
Preparation is described as deferred, never falsely queued or completed. Low-level claim/UI APIs retain
full briefs. The read-only `get_claims` tool lists up to 20 of the caller's live project claims and tokens;
ownership errors identify held functions and point to this recovery path. No other agent's claims are exposed.

Explicit CLI-reported MCP timeouts/unavailable tools are connection outcomes rather than no-compilation
failures. During connection backoff, saved source and claims remain available; an explicit user stop still
uses ordinary cleanup. A second consecutive CLI-reported connection failure pauses further model retries;
normal paused-worker cleanup releases leases without abandon penalties. Old session replies cannot trigger
a new connection outcome. Generic blockers and provider usage limits retain their existing handling.

`try_compiler(compiler="current")` uses the effective function profile (including overlay selectors), retaining
its flags unless explicit flags are supplied. Imported projects resolve their file's own compiler through the
console adapter and keep their build-owned flag restrictions. Explicit compiler diagnostics rejecting a
requested option are remembered for that pinned compiler ID; repeated diagnostic requests skip that known
invalid flag, without claiming a successful compile or match. Other compiler versions and unrecognized
failures are unaffected. Mismatch-focused assembly reads without a mapped target anchor return an explained,
bounded raw target page; they do not infer a location or run another compile.


## Paused-queue read snapshots

Automatic selection reads lightweight pause records before loading full sources. Records without an exhausted
current or historical count need no fingerprint. A batch shares header contexts, symbol indexes and scope
revision reads while retaining byte-for-byte equivalent per-function signatures. Unchanged ROM decisions use
the existing bounded single-flight read cache, keyed by recorded model/worker identity, input revision, project
configuration, exact pause records and repair-rule digests. Returned IDs are copied; callers cannot mutate the
cached result. Retry/resume edits and source, target, header, symbol or matched-callee changes invalidate the
snapshot. Imported projects recheck external source/build dependencies on every decision rather than caching a
pause behind a time limit. These are scheduling hints only; no scores, compile limits, claims or judge verdicts
are changed.

This addresses observed empty-queue calls with roughly 1,150 database reads and up to 88 seconds of elapsed
work under contention. A synthetic 40-function regression uses 63 reads for a cold complete decision and 11
for an unchanged same-model worker, compared with 360 reads for the individual fingerprints alone. These
query counts do not predict wall time on a user's machine.


Idle receipt revisions also seek pause records through the existing settings primary key. The legacy exact
key and scoped `function-id:` range are separate, disjoint lookups, with a stable final key order. This avoids
cross-scanning unrelated settings for every project function; function 1 cannot consume function 10's scopes.
The complete legacy/model/worker key set and resulting work revision are unchanged. A synthetic 120-function,
5,000-unrelated-setting regression executes about 4,500 SQLite VM instructions instead of 7.4 million. This
follows slow-read logs attributing 12–79 seconds to the previous variable GLOB/OR join under live contention;
synthetic wall times are not a live performance guarantee. No schema migration or extra index is required.

### Include the lease token when handing work off

Recent transcripts showed five first release calls rejected after the same worker
reclaimed a function: agents supplied notes but omitted the claim token already
present in their continuation state. Move-on feedback now provides a release call
with the current function and lease token. Tool instructions ask for that token on
the first call as well as retries. A delayed call with an old token still cannot
release a newer claim; guidance neither acquires nor releases work. Synthetic
regressions execute the suggested arguments across reclaim generations and verify
that other workers cannot obtain a release token through this guidance.

### Repair invalid batch anchors in one response

Two recent independent patch batches failed on missing or ambiguous anchors without
identifying the failing variant. Batch validation now reports every invalid variant
by its one-based position, retains exact occurrence/line diagnostics and includes the
current candidate revision. A rejected explicit batch runs no variants or baseline
build and changes no candidate; valid alternatives are not silently compiled on their
own. Fix each reported anchor against the same starting C and resubmit the batch.

### Reuse discovery fingerprints within a pass

Recent candidate reads took 15–21 seconds and about 1,000–1,200 SQL reads even when
no new build ran. Proposal eligibility and final filtering rebuilt the same
source/build/rule fingerprint for each candidate. They now compute revision scope
once per pass and reuse it for indexed tried-target lookups, as already done for
the durable compiled-source scope. The database lookup still runs for each target;
trial records are not cached. A later discovery pass recomputes the fingerprint,
so changed compiler inputs reopen old trials.

Synthetic 100-proposal filtering needs four scope calculations instead of 103;
generation eligibility needs three instead of 102. Regression tests verify the
same suppressed/remaining proposals, fresh trial records and changed-input
invalidation. These counts do not establish a live wall-time speedup or explain
all observed candidate-read latency. Every submitted candidate still uses the
ordinary judge.

### One copied callee differs from the target

A reused function can have the right structure but still call a donor overlay's
function. The existing overlay alias family only covers the same address under
another name. `target_callee_name` additionally offers a single spelling replacement
when the MIPS target and declared candidate calls differ by exactly one symbol and
have matching static call counts. It rewrites the owned prototype and calls together,
without altering shared headers or guessing among multiple targets. Call-focused
search prioritizes this hypothesis; acceptance remains the ordinary byte judge.

### Imported function symbols in address reads

Several recent `get_function` calls using generated address labels were refused
as data even though a unique matched function owned the address. Their imported
symbol records used `kind=func`; the resolver recognized only `function`. Read-only
ownership now accepts both function-kind spellings. Canonical owners are still
required: an orphan function symbol creates no boundary, overlapping images stay
ambiguous without context, and genuine data/unknown symbols retain their data
classification. No name, claim or match is changed by resolving an address.

### Keep release tokens in compact claim queues

A batch receipt retains the first function's details and lists the rest as a compact
queue. That compaction previously dropped the queued functions' distinct claim
tokens. Recent transcripts show repeated empty, stale or placeholder-token releases
and extra recovery calls. Queue entries now retain each token already present in the
original receipt, without fetching source or performing more database reads. Each
function must be released with its own token. Missing receipt tokens and unchanged
claim replies point to `get_claims` for cheap metadata recovery. No token is guessed,
and stale-generation release guards remain unchanged.

### Separate tool lock acquisition from computation

Recent tool dispatches took over two minutes while recorded SQL reads and compiler
builds accounted for only a small fraction of that time. This does not identify
the cause. MCP transcript timings now include `write_lock_wait_ms` for transaction
writer-lock and candidate-lock registry acquisition, and `candidate_lock_wait_ms`
for per-agent/function attempt serialization. Both are numeric acquisition durations;
time spent doing work while holding the locks is excluded. The lock scopes,
transaction rollback and claim checks are unchanged in ROM and project modes.

These fields cover only the instrumented Python locks, not every application lock
or SQLite engine waits in BEGIN/COMMIT. Nested request timers can overlap, so do
not add all timing fields as exclusive portions of dispatch time. Zero can mean
no instrumented acquisition occurred. This adds diagnostic evidence, not a proven
latency improvement.

### Known flag context in reusable techniques

A source-layout proposal was repeatedly rejected as compiler selection because it
mentioned a debug flag. Shared knowledge now distinguishes a flag that describes
the conditions of a technique from language asking to use/switch compiler settings.
Explicit compiler guesses and selection requests still go to compiler tools;
function progress reports still go to function notes. Accepted proposals still need
the existing model agreement and user/automatic acceptance policy. This classifier
fix does not validate the proposed compiler behavior or change any compiler settings.

### Retry paused functions without rotating runner credentials

Retrying paused functions only needs the worker identity for model-scoped eligibility
and attribution. It now uses attribution_agent rather than local_agent: issuing a
new token here invalidated a running worker's token. Both successful and failed scans
retain existing credentials; a missing identity is created without a usable bearer
token. Starting a runner remains the explicit credential-issuing path. This fixes a
reproducible invalidation path, not every observed authentication failure.

### Metadata imports during compilation

Progress imports previously advanced the compile invalidation revision even when
only notes or project instructions changed. Concurrent compiles were then discarded
with "Progress changed while this attempt compiled" despite unchanged build inputs.
The revision now advances for the existing judging-change classification: source,
best-source, headers, compiler settings, symbols, set-aside or layout changes.
Metadata still imports normally and is retained when the candidate result is saved.
Explicit reimports remain invalidating. Unrelated source imports can still invalidate
an in-flight result; this change does not provide per-function revision tracking or
remove the stale-result guard.


## Matched integer prototype repairs

`matched_integer_prototype` turns selected matched-callee evidence into a bounded
local-repair hypothesis. It compares one candidate-owned, file-scope declaration
with a referenced matched definition in the same project. Only known integer
widths and signedness are changed, including integer return types. Explicit
argument casts, call expressions and parameter names are preserved. Conventional
fixed-width aliases require compatible explicit typedefs in the candidate context.

The shared ROM/project proposal path offers up to three individual callee changes
and one combined candidate, using the existing compiler budgets, cancellation,
trial history and exact judge. Agents can request the family with
`try_local_repairs`; background local/deep repair searches receive it through the
same generator. Existing matches and shared headers are not rewritten. An
improved score is saved by ordinary search rules; a function is matched only by
the ordinary exact-byte/objdiff verdict.

Pointers, callbacks, floating types, uncertain typedefs, qualifiers, conditional
interfaces, conflicting/shared declarations, escaped function names and argument
count differences remain review items. All positions in a proposed interface
must be supported; this pass does not partially guess a complex signature.
Matched C supplies a candidate contract, not proof of the original interface.

### Recognize exact SDK assembly names without assigning C work

Naming and compilability are separate decisions. The automatic naming pass may
use a unique full-size relocation-normalized SDK identity even for a hand-written
assembly routine. It still uses the normal guarded rename path, preserves the
assembly status and reason, and never counts a C match. Ordinary SDK identity
lookups for C work retain their assembly exclusion; the naming cache is separate.
A read-only real indexed project recovers four libultra identities among34 assembly
routines, including three generated names. This avoids treating known interrupt/
TLB helpers as unknown game functions while preserving the queue safeguards.


### Check explicit callback contracts before searching allocation

The shared function brief now compares explicit direct-call callback formals
against already-fetched selected callback definitions. In the saved V-Rally
constructor draft it identifies `void(void)` callback declarations/casts versus
selected `void(void*)` definitions. A cast does not repair callable-type
compatibility. Review the real dispatcher, registered callbacks and other direct
uses together; a consumed typed view behind a justified public entry may preserve
the source's actual accesses, but must still compile and match independently.

The cheap claim receipt only flags explicit callback casts and points to the full
brief; it adds no selected-definition lookup on the reservation path.
The full read-only hint reuses the bounded selected-callee lookup, reports at most two
unique discrepancies and inspects at most16 direct call sites per helper. It does
not scan an entire game's registry or mutate a signature. Unknown typedef callback
types, indirect calls, conditional preprocessing and macro registries remain
manual-review cases. An exact selected definition is evidence, not proof of the
original interface or every object's runtime lifetime.

## Dated usage-limit resets

Helpers recognize explicit English month/day reset messages in addition to relative,
ISO and time-only forms. A stated timezone is evaluated at the reset date, including
daylight-saving transitions. Missing years can cross New Year when the result is
within the existing eight-day sanity bound. Invalid, past, ambiguous or distant
resets remain unknown and use the existing conservative fallback waiting.

This changes scheduling only. It does not bypass quotas, switch providers, resume
paused agents or issue a model request while waiting. Existing live fallback timers
are not rewritten by this change.

## Next experiment after repeated instruction output

After two successive unchanged instruction diffs, the retry hint uses the judge's
normalized rows and the project's processor. Register, stack, call, operand, order
and control-flow differences prompt different investigations. Compiler and link
diagnostics take precedence. Release feedback can reuse the latest measurement when
the current source and build inputs still agree. The advice runs no extra compiles
and leaves the existing claim budgets and exact verdicts intact.

A scripted comparison used the same homemade demo checksum in ROM mode and an
imported objdiff project under pinned KMC GCC 2.7.2. Three equivalent spellings of
the incorrect initializer `0x1235` produced the same diff in each mode. The
previous hint suggested changing the loop counter's signedness. The one suggested
trial went from 10 to 410 in ROM mode and from 1 to 121 in project mode. The new
hint pointed to the differing immediate. Restoring the target's `0x1234` through
the ordinary patch tool matched in both modes on the first guided retry.
This measures the prescribed next step for one controlled mismatch in two
judges. It does not measure autonomous model match rates or token use.

### Handoffs on the next claim

The agent's stall instructions ask for the tested approach, the observed effect
and one untested step against the candidate the next worker inherits. The step can
be an advisory investigation or an exact-anchor patch. The release transaction
publishes it when the claim ends. A push-back leaves the handoff unpublished.
Ordinary release notes remain available as history.

The new claim and explicit brief show a handoff only for the same candidate,
target extent and build inputs. The patch view rechecks applicability and suppresses
a patch that has since been tried. A later attempt supersedes an advisory step.
Validation reads the existing input fingerprints and runs no new compiler.
The handoff uses the local project store. Room synchronization continues to carry
ordinary release notes.

The real ROM and imported-project demo replay compiles three equivalent incorrect
initializers, releases the stalled claim, and verifies the next worker's claim
and patch view. It then edits the ROM context or the imported include file
and verifies that the claim, brief and patch view withhold the handoff.

## Model routing on comparable hard claims

Automatic routing compares completed, tested claims that had already been released at
least three times when the model took them. Each comparison uses the starting function
size, saved score band or presence of a draft, and effective compiler profile. ROMs
use the selected profile, including flags, ranges and per-function overrides. Imported
builds compare within a unit and a build-control snapshot, including a declared
per-file compiler where the console exposes one. Imported projects can also obtain
flags from files outside these recorded build controls.

A routing preference needs at least 20 distinct completed functions per model in the
same group, with a substantial gap after smoothing. Only recent history counts, and
the current function must fall in that group. A retry on the same function does
not become another independent sample. Exact outcomes are credited to the claim
that did the work under its starting profile. Unfinished, untried and legacy claims
without a starting snapshot do not train the comparison.

Per-agent and project queue overrides still choose the order explicitly. A deferred
function can still be claimed when no other eligible work is available.

A fixed-outcome comparison used three held-out hard queues in each of ROM and imported
mode. The project-wide policy assigned 4 of 6 cases to the model with the better
record for that case. The comparable policy assigned 6 of 6. The fixtures reverse
which model is better across compiler profiles and starting score bands. Separate
demo tests drive both real judges to verify what constitutes a recorded miss and
an exact win. The fixed outcomes measure assignment behavior without model calls.

## Faster continuation and diagnosis

CLI and API candidate tools share the narrow saved-progress preflight. It reuses
the acknowledged file index and checks the function's saved C alongside the
manifest and headers. Relevant changes take the ordinary synchronization path.
The existing publication and judging guards still apply.

Patch feedback identifies the accepted edit when it remains in the current
continuation. When the compiler supplies source locations, the reply includes
uniquely anchored C from that same revision. A variant batch preserves the score
winner and keeps one other continuation if it recovers a target region. Use
`get_candidate(base="regional_alternative")` before another attempt, which
ends that alternate's availability.

`get_search_brief` follows the active continuation by default. Pass
`base="saved_best"` to inspect the inherited best. The first scored large
draft gets a short investigation for a structural, call or profile issue when
its mismatch supports one. Recent measured function-output fingerprints are
shared across workers for the same build. Repeated-output feedback can surface
one captured exact repair when the recorded compiler, flags and mismatch agree.

An exact local ROM `compiler_experiments` result can be submitted by
`suggest(function=..., trial_id=...)`. The receipt supplies source and settings
to the ordinary fresh judge and approval. Imported diagnostics still follow
their project-owned compiler approval path.

Automatic low-progress and repeated-output releases publish the attempts and
remaining measured mismatch as a scoped handoff. An applicable, untested patch
from an earlier handoff remains available. A fallback diagnostic next check
uses the ordinary search brief.

## Optional live model routing comparison

Open **Agents → Model routing comparison** for a project and choose a maximum
of 1–200 sampled claims. About one eighth of comparable hard functions are
assigned to one of two groups, stable by function for the run. Normal routing
continues in the control group. The overlap group also makes those functions
available to other eligible models from the same comparison. Existing work,
explicit queue orders and model eligibility limits still govern admission.

The cap counts sampled assignments, including claims that ended without a
compile. Stop ends sampling and lets held claims finish. The results compare
completed claims grouped by starting candidate, compiler profile and configured
claim limits, for groups with results on both sides. Helper-hours use elapsed
time on single-function sampled claims, including waiting in the claim. The
comparison runs on ordinary agent traffic when enabled and starts no helpers.
