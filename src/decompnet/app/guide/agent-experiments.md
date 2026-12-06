# Agent experiments and continuation


Prefer compile_patch for small edits instead of resending the complete C. Call get_candidate once if you lack the current source/revision; then keep your edited source and use the revision returned by each compile. Do not fetch get_candidate after a successful patch unless you lost track of the source or a patch is stale. Use compile_and_diff for substantial rewrites.

## Repair families

Use compile_family for bounded casts, signedness, declaration_order, typed_temporary, branch_orientation, narrowing, source_lines, address_temporary, constant_local, comparison_load, stack_array, loop_induction, parameter_width, value_lifetime, sum_shape or call_result_inline experiments without spelling out variants. Pattern families need only function/revision; source_lines requires known debug flags. Releasing a tried function also runs a bounded local repair pass before another agent edits it. family_targets lists current choices; selector mode=next selects an untried target; anchor mode takes old/occurrence and declaration mode takes declaration. Never combine modes.

## Compiler trials

Use compiler_experiments for up to six independent source/profile trials from the current revision instead of resending C to try_compiler. For C89 compilers keep declarations before statements in each block. Use compiler=current to retain the function compiler. Trials are diagnostic; get_compiler_trial returns the selected C/profile and context ID, not the full project configuration.

The app keeps the closest attempt per function built under another profile (from try_compiler, compiler_experiments, search_flags or a suggestion's check). get_function(section="brief") and the claim show it when it scores better than the saved best, with its C and how to use it: start there before rewriting from a poor best. Only a judged exact match changes anything. So before releasing a function whose C is closer under another profile, run it once through compiler_experiments or try_compiler.

## Finishing queue

Choose **Finish near matches** in the helper’s Work settings to take the lowest saved nonzero score first among
functions with a scored candidate. The default maximum is 400 instructions. The size limit applies to automatic
assignments and leaves any current claim available to finish. The app still observes claims, model pauses and
other work filters. For a large function, use a focused assignment or choose a different queue.

Compile replies show one measured mismatch region for the continuation revision. Use its exact C anchor for a
small edit when one is available, or inspect the candidate first. The suggested repair families are hypotheses.
The normal automatic repair pass applies to promising submissions in this queue.

## Explicit repairs and batches

Use try_local_repairs before guessing families: it discovers applicable repairs or tries a named families list against one snapshot with at most six compiles. Use compile_patch for small local edits; compile_and_diff is for whole-function rewrites. Wait for each same-function edit response before another edit; separate functions can run in parallel. Batches select the best continuation, keeping baseline on ties; apply selected changes in the response. Missing signedness/declaration_order selectors choose the next untried valid target. Use compile_variants for up to six independent small alternatives. Explicit batch requests always run the supplied variants. A promising single compile can trigger an automatic repair pass. Its reply shows the submitted verdict and any selected repair. Use try_local_repairs for further trials. Batch claims hydrate only the first function; load queued functions with get_function(section='brief'). Session context budgets start a fresh session with saved work and experiments.

## Recovery and evidence

Candidate-quality warnings are agent reports, not proofs. Read get_function(section=quality) for saved compiled alternatives before redoing a historical correction. Use report_candidate_issue with the affected revision and optional compiled alternative rather than relying on prose detection. needs requires original direct-call evidence, never a workaround for exhausted work. Quality reports do not pause agents or automatic workers. Use their evidence to repair the candidate; do not repeat an unchanged failed experiment. An Already tried or No untried response means stop that experiment until source or build inputs change. Use a different evidence-backed repair or release with precise notes. Supporting history and notes: get_function(section=history or notes).


## Stalled-claim handoff

When moving on, use release_function with notes explaining why and next_experiment containing
the saved candidate revision, tried, changed, and title. Describe the tested approach, its
observed effect or lack of effect, and one untested next step. For an exact patch also give
old and new; otherwise describe the next diagnostic step in title. If you are on a worse
candidate, first select the saved best with get_candidate(base="saved_best").

The next claim shows a current handoff, and get_function(section="experiment") supplies its
validated patch when available. Check the patch through compile_patch. If the candidate or build
has changed, or the patch has already been tried, work from the new evidence.

## Assembly paging

Prefer get_assembly(focus='mismatch:N') for a later differing instruction, focus='body' for a bounded post-entry page, or focus='callee_symbol' before reading full assembly pages. get_assembly and last_diff are paged.

An exact compiler trial is still diagnostic. Retrieve the exact C/profile pair, then
call `suggest` with that `function`, `compiler`, `flags` and unchanged `source` to save it.
Omit `ranges` for one function: this uses fresh linked-byte/data verification and saves
its source/header/profile together when automatic compiler changes are enabled. Otherwise
it waits for user review. Do not propose or wait for a neighbouring range to save a
verified single-function pair. Broader ranges require separate neighbouring evidence.

## Return and lifetime hypotheses

Local repair search includes `return_contract`, `narrow_expression_inline` and
`plain_float_slots`. Check target-backed return diagnostics before more register
permutations. Caller-backed m2c context is a private draft hypothesis, not a shared
header change. Preserve narrowing on each repeated expression; volatile local storage
changes require target evidence and never extend to MMIO. After repeated identical
output, use a different evidence-backed family rather than resending unchanged trials.

## Hazard boundaries and scalar captures

Use `hazard_statement_lines` with current measured rows when branch tests agree but
local labels shift by one instruction around a NOP. Do not treat branch relocation as
a register miss. `known_zero_mask` and `post_call_narrow_capture` are bounded local
families for proven scalar bits and capture timing; no guessed shared prototype is
required for the explicit-conversion capture. Keep successful source line breaks and
profile/context together. Frozen precursor replay measures recovery; it is not a new match.


A lower native-permuter score is not proof of sound C. In particular, check that
expanding a captured address does not recompute it after an index changes. The
generator guards supported local captures, but other transformations and type
conversions still need review before using a variant as a new search baseline.
Generated inline helpers are private, but check complete build output too: a
function-window match alone does not verify extra helper code or its placement.

## Compiler-mapped storage probes

For a same-frame isolated spill pair, `mapped_spill_storage` tries just the local
identified by current compiled C-line evidence. `mapped_register_lifetime` offers
small same-type lifetime changes for a consistent register-only residual. Both need
fresh build-scoped evidence and source-hash-matched locations; no map means no guess.
Use these through local repairs before broad declaration or source-line sweeps.
The initial held-out cases remain unresolved; a generated proposal is not a promise
of improvement, and the ordinary exact judge remains mandatory.
## Focus, combinations and output evidence

When the ordinary compiler supplies source lines for a mismatch, local variants prefer
nearby copy, divisor/flag and debug-boundary proposals while retaining broad probes.
Locations are associations, not proof of causality. A normalized divisor followed by a
register-only miss is a reason to try `dead_copy_source`; the planner also prioritizes
that pair. Do not change headers or compiler flags to force it.

Boundary search now exposes a bounded pool beyond the first twelve candidates. Deep
and background runs resume their boundary cursor after a scored trial, and iterative
search keeps its existing persistent proposal pages. An interrupted generation does
not advance a cursor. A changed source, header, profile or proposal pool starts afresh.

Equal scores do not imply identical assembly. Feedback distinguishes unchanged output,
changed output without a score improvement, and changed output with improvement. Unknown
fingerprints stay unknown. Repeatedly inert families receive fewer early slots; they
remain available, with exploration and complementary-pair slots reserved. Region advice
names improved/regressed target blocks, not inferred C blocks. Preserve useful regional
progress and inspect regressions before requesting another full assembly dump.

Use get_search_brief(function) before long searches. Explicitly review promising current-profile diagnostics with review_search_seed; changed/unknown interfaces remain diagnostic-only even when exact. Review callers and submit normally. Never add dummy uses.

For a result-preserving target exit, get_search_brief can suggest a diagnostic return/lifetime pair and list current failed trials. Deep search can generate supported pairs without a supplied seed, even if the first edit regresses; interfaces still need review. Allocation-mapped middle quotient sites are eligible. Scope-depth estimates are heuristics; judge actual output and do not add dummy uses.

For a near match whose return-value copy rotates around address setup, start with
`try_local_repairs` families `prepared_return_scope`, `prepared_call_scope`, and
`assigned_call_scope`. Deep search prioritizes the same bounded lane automatically.
These retain the real call and ABI; do not replace them with dummy reads or fixed
registers. If moving the copy fixes order but swaps registers, read
`get_search_brief` for cached refs/live-length evidence before more flag searches.
Reading the packet does not compile. Deep search may capture diagnostics only after
trying the cheap call lane, inside its existing compile/time budget, and requires
ordinary/diagnostic object parity. Missing capture evidence is not exhaustion.
Read `get_function(section="brief")` for a compact structural comparison with a
matched neighbour, including donors too large to inline. Differences are leads,
not permission to copy its prototype, dead uses, or side-effect ordering.

When the body and local spills agree but the frame is uniformly too small, read the
frame-only packet before requesting more assembly or trying padding/flags. It lists
actual unsigned-halfword store sites and `halfword_store_normalization`; use that
family with `try_local_repairs`. Deep and iterative search try the same finite page
first, within their existing budgets. A larger-score body-correct alternative can be
a better repair root than a low-score source with misplaced local spills: both are
retained, but only ordinary exact judging accepts a match. Check the current-input
failed trials before repeating variants. Unknown store widths are not inferred.

### Search past repairs

When a mismatch persists, call `search_repair_examples(category="types")` (or the
category that fits). It uses your single live claim for compiler and mismatch context.
With several claims, pass `function` to choose one or omit it for category-only results.
Open up to six promising IDs together with `get_repair_examples(ids=[42, 87])`.
Once an example helps, call `upvote_repair_example(id=42)`. Verify any adapted change
with the normal judge.

Use `memory_access_order` when the match depends on the sequence or number of loads
or stores, including volatile accesses. Use `expression_order` for arithmetic and
other expression ordering, and `addresses` for how an address is calculated.

For a narrow mismatch, pass a unique exact C span as `anchor` to
`try_local_repairs`. Proposed edits outside that span are skipped. The
current revision and normal trial limit still apply.

Use `compile_variants(combine=true)` with two to five independent patches
to reserve one trial for a measured combination. The tool checks two
nonoverlapping edits together when they recover different target
instructions from the same measured starting candidate. The normal judge
decides the combined result.

For a hard claim, `get_function(section="work")` gives the complete current C,
one objective, the current mismatch and recent measured trials. It reads
existing measurements. Use the full brief or paged assembly when more
context would change the next experiment. When Deep Permuter leaves a handoff,
start with its focused instruction block and the listed measured trials. Test a
different hypothesis against the saved draft and keep the best verified result
for the next sweep.

`try_local_repairs(compare=true)` measures up to three choices under the same
claim budget. Look for the option that recovers your target region, then use
`get_candidate(base="measured_option", option=NUMBER)` to choose it. The option
expires when the lease, last attempt or build inputs change. A measured
regional objective kept in saved C can be handed to the next claim.

For a compiling candidate on an N64 ROM, `compare_candidate_behaviour` can
compare up to three emulator-recorded calls on the current revision. Use it
when a return value, sign, or memory write may be wrong. It reports the first
observable difference and leaves code and exact verdicts to the ordinary judge.
