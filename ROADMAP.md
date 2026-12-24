# Roadmap

- Done: the native N64 port's byte-order check (docs/PORTING.md, "Byte-order findings"): the runtime recorder
  (`consoles/n64/port_glue/byte_order.c`), report reader (`port/byte_order.py`), the instrumented build (a rewrite of
  the game's C from the pinned Zig's clang syntax tree, `port/byte_order_rewrite.py`, wrapping each multi-byte load and
  store in `bo_load`/`bo_store`, host DMA/memcpy in `bo_forget`), the Check byte order button that builds it, plays
  the scripted controller and writes the report (`port/byte_order_build.py`), and the port-fix queue made from the
  findings. Address-taken locals and parameters are instrumented too, and the rewrite is checked with the pinned Zig
  (a `-fsyntax-only` probe it refuses had made every rewrite fall back to the original C), and the instrumented
  host builds and links with `PORT_BYTE_ORDER`. Open: not yet run on a real game; an initializer (`u32 x = v;`) of an
  address-taken local isn't recorded; ROM data a native build converts to host order (`bo_store_n`) has no
  call site because no build converts it (the wasm builds copy the ROM's bytes as they are); a "—" for project-mode consoles in the table until their ports are built.

- Done: bounded indexed-record copy recipes reach shared local repairs, iterative
  search, deep search and copied-judge replay, including large MIPS functions.
  Candidate-owned declarations, raw target bases, scalar widths and volatile
  access order gate proposals; the ordinary ROM/PROJECT judges still decide.
  One frozen original 907-instruction case recovered its prior 99.8% near match
  automatically; exact completion and broader held-out effectiveness remain open.

- Done (stage a & a2 of the Rust deep lanes): one long-lived `decomp-mcp-gateway deep-lanes` process per app or lane
  process runs every Rust deep search as a turn on its own thread and answers the Python search's frontier picks
  in-process (`app/rust_permuter.py`, `LaneServer`; `gateway/src/deep_lanes.rs`), instead of a `deep-permute`
  process per function and a `deep-frontier` process per pick. `DECOMP_RUST_LANES=off` and older gateways keep a
  process each. Done (a2): coordinated Rust-eligible passes dispatch turns directly on the sweep's worker threads
  in-process (`app/deep_lanes.py`, `Lanes.direct` / `direct_rust_lanes_enabled()`, default `on`; `DECOMP_DIRECT_RUST_LANES=off`
  keeps the `py-deep-lanes --coordinator` child), reusing the app's already-loaded `RomNetwork` and its shared
  `rust-deep-lanes` `LaneServer` with zero `py-deep-lanes` child processes (~6.4 GB RSS saved and no JSON pipe between
  `deep_sweep` and `py-deep-lanes`); non-coordinated passes still spawn per-lane `py-deep-lanes` children. Planned: (b) adaptive
  repair weighting (`adaptive_repairs`: pooled outcomes read from SQLite every turn) kept in the lane process for a
  whole pass; (c) the rest of the first moves in Rust where equivalence can be shown. Done for (c): the learnt
  rewrites (`mined_rule_pass`) are the Rust search's first phase (`--seed-candidates`, `SeededEngine`: the same
  candidates in the same order, one at a time, ending at the first improvement, each under its family), so the
  prepass no longer judges them in Python. Done for (c) too: the relocated-source pass's direct_relocated_call_base
  branch is an expanding seed (`expand` in `--seed-candidates`): the child judges the saved C natively and makes the
  repairs from its rows with the library's Rust module (ABI `decomprepair_dispatch_json`), judged next, one at a time
  (`rust_permuter.relocated_first`; `DECOMP_RUST_RELOCATED=off` keeps it in Python). Done for (c) in part: the
  saved-draft and draft-restart passes are expanding seeds where the library's Rust port of `diff_gated_repairs.proposals`
  (decomp-repair's `diff_gated_repairs`, compared with the Python router by `tests/test_diff_gated_rust.py`) covers the
  function's compiler: all gated MIPS toolchains (KMC GCC, IDO 7.1, EGCS, IDO 5.3) and MIPS compilers the router does not gate; the draft's chain climbs in the child
  (`expand.climb`). `rust_permuter.diff_gated_first`; `DECOMP_RUST_DIFF_GATED=off` keeps them in Python. Still in Python, each needing more than the native judge's score
  (reasons in `deep_permuter._rust_or_python`): compiler preflight (needs the judge's difference rows and link
  problems back, and applies settings through the app's settings path), the other-compiler sweep and profile
  probe (misses already scored natively since #5588; an exact pair is applied by the app; `profile_climb`'s
  `explore_level` proposals now run natively via `rust_generate.draft_proposals` on `rust-deep-lanes` without
  spawning `py-deep-proposals`, and `prepass_only=True` skips `function_diff`/`candidate_order` and screens the
  saved baseline via `native_profile_judge.score`), the saved-baseline
  recovery (it applies a relinked C through the app's store), the relocated-source pass's unsigned-float-bias branch
  (it reads the game's data for a symbol the repair picks), the twin
  trial (`twins.try_pair`'s donor renaming and bookkeeping) and the SDK and assembly set-asides (the app's
  classifiers); these light prepass steps now run directly on the sweep's worker threads in-process under (a2) without
  needing a separate `py-deep-lanes` child process.
  Rooms, ranked passes and (unless `DECOMP_RUST_OBJDIFF=on`, below) imported builds stay in Python (`rust_permuter._eligible`), as does a turn whose
  repair library is not built. A hung turn's thread cannot be killed: after four, the next search starts a
  fresh lane process.

- Done in part (the native objdiff judge, docs/RUST_OBJDIFF_JUDGE.md): the Rust `deep-permute` child can search a PROJECT-mode
  (fork) function with `DECOMP_RUST_OBJDIFF=on` (default off): `app/deep_objdiff_plan.py` plans the unit once (its own compile
  command from `ninja -t commands`, or for a make project from a dry run `make -n -W <source> <object>`, the file text and the definition's span, the objdiff target and options, the neighbours that
  must keep matching) and `gateway/src/deep_objdiff.rs` compiles each candidate in a private copy beside the real source and scores
  it with the pinned objdiff exactly as `ForkEngine._attempt` does (`scaled(match %, n_insns)`); a match, an improvement, a broken
  neighbour or any shape it cannot place is judged by the app. Verified against the app's fork judge on the N64 demo (KMC GCC +
  ninja): 109 of 110 candidates equal, the one other an exact match whose loaded constants differ (the app's literal check says
  score 1). NOT verified, no compiler or tool installed where this was written, so each is a gap (—): GameCube and Wii (dtk +
  mwcc), DS (ds-decomp + CodeWarrior, one compiler version per source file), PC (Ghidra + MSVC/COFF objects), make recipes with recursive makes, shell
  expansions or a `-C` folder, units with objdiff symbol mappings, units linked into the game (`source_is_linked`) and a function whose definition
  is not yet in its unit's file. Native misses are not recorded in a project (the app's judge records what it judges); the first
  phases of the Rust search that read the ROM (learnt rewrites, relocated source, saved-draft restarts) stay in the Python prepass
  there.

- Planned: a cap on concurrent user-started deep searches across the app, kept below the shared
  workers. Upstream's deep permuter (#244, n-delic 1.0.10-alpha.2) caps them so searches can't take every
  shared worker on a small machine; ours limits CPU through the shared compile pool and refuses a second
  search of one function, but any number of functions may each run one.

- Done: the app repair dialog shows Codex messages as they arrive and accepts guidance for
  the next turn in the same repair session. Reopen the conversation from the screen that
  started it or from the App repairs list in Background work.

- Done: single-toolchain metadata lookup avoids rebuilding the whole catalogue; macOS
  compiler watchdogs coalesce recent OS process scans while preserving per-tree limits.
- Done: agent start/stop requests use reserved control workers; stopping one helper
  releases only its project. Usage accounting skips source synchronization, and
  active cleanup owns its eligibility scan.

- Done: repair implementation fingerprints reuse one search-session snapshot and refresh
  next run; actual compiler/header/target guards remain fresh.
- Done: deep-search history and speculative-compile preparation reuse advisory
  fingerprints for one bounded batch, then recapture inputs at judgment. Large
  lexical stability checks reuse exact bytes and staged include names only.
  Compiler activity now distinguishes executing requests from search/background/shared
  admission waits, and full-search benchmarks include preflight and generation.

- Done: deep/permutation candidate scoring and history priming read captured database
  inputs without per-candidate saved-tree synchronization. The active-project watcher
  owns file synchronization; revision and saved-file recheck guards remain in the judge.
  Plain-call preflight reuses bounded exact-header parses across candidates.

- Done: balanced deep searches generate broad local repairs in bounded background
  subprocesses too, so parallel functions do not serialize that work in the app
  interpreter. Candidate order, cancellation and the ordinary judge are preserved.

- Done: bounded pure bit-predicate helpers, masked-bit staging, CFG-checked storage
  reuse composition and operation-scope topology repairs share the local repair pipeline.
  Deep search retunes extracted helpers before broad generation; its fixed-width frontier
  preserves allocation and ordering alternatives. Cached GCC phase evidence can guide
  structural ordering. A frozen known score-55 checkpoint recovered exact in four builds;
  fourteen helper variants did not improve an earlier score-180 checkpoint.
  Planned: proved external PROJECT/C++ invocation support and distinct-function/compiler
  transfer measurements; model-token savings remain unmeasured.

- Done: distinct-function frozen holdout selection is available from the replay CLI,
  with repair applicability/decline coverage. Fresh connected-prefix costs inform
  advisory ordering; scratch guards explain declined proposals. Target-site recovery
  feedback directs surviving-window ranking without removing whole-function exploration.
  A six-source scratch holdout found no incremental recovery; model-token savings remain unmeasured.

- Done: native scalar dependency guards discard rejected ASTs instead of retrying mutated
  parents. Deep-search efficiency counters distinguish process starts, candidate checks,
  cached skips and bounded compatible-output duplicates; saved results keep family/path data.
  Frozen distinct-function holdouts and pre-page family ablations measure transfer without live adoption.

- Done: bounded scratch-role reuse reaches shared ROM/PROJECT repairs, autopilot,
  iterative search and deep search on known 32-bit ABIs. Agent briefs explain the
  applicable selector/pointer/sentinel plan beside current-build failed trials.
  A private original-checkpoint replay recovered exact linked output on its first
  generated combined candidate; broader transfer and model-token savings are unmeasured.

- Done: bounded dead-parameter storage permutations and safe narrow-load subtraction proposals
  reach shared ROM/PROJECT local repairs. Scheduling-to-allocation bridges retain a bounded
  frontier slot; unconstrained native variable removal is disabled. A frozen known-checkpoint
  replay recovered exact linked output in ten compiles; broader transfer remains unmeasured.

- Done: frozen intermediate-source audits separate literal generation, first-page selection and
  ordinary search-admission gaps; bounded compiler probes can identify equivalent generated output.
  Unmeasured equivalents remain unknown. A six-proposal loop-combination lane retains measured
  structural regressions with unchanged frames and at most four extra instructions, inside the existing phase budget.
  Known-frame guidance currently reaches MIPS; other processor frame readers are planned.
  Consumed branch integer constants require existing direct C32 invocation proof: external PROJECT
  commands and unproved profiles remain disabled until language/preprocessing evidence is available.

- Done: one bounded `switch_constant_dispatch` proposal stages consumed comparison
  constants and preserves a four-case forward dispatch graph for eligible loops.
  The shared generator uses existing direct pinned C32 GCC invocation proof;
  V-Rally N64 ordinary/diagnostic and independent relinks reproduced the exact target.
  Planned gap: external PROJECT/custom commands have no proved language, integer
  width or hidden preprocessing scope, so this family stays disabled there.
  Broader compiler-profile invocation proof and real-profile validation are needed
  before enabling or claiming coverage for other adapters; architecture routing
  tests alone do not prove invocation eligibility.

- Done: helper startup and claim receipts read current database state without inline saved-file restoration. Startup reuses one eligibility scan, waits when all selected work is claimed, and shows elapsed preparation stages. Heavy drafts/diagnostics stay behind the ordinary claimed-function reads.

- Done: compiler surveys and installed/used-profile comparisons process all eligible functions in one stoppable run; finished comparisons remain saved for resuming after Stop.

- Done: independent operational databases per project, plus a dedicated transcript
  database per project. Desktop and headless startup automatically back up,
  migrate, validate and publish the new layout before workers run; interrupted
  upgrades and project registration/removal resume from durable journals. Missing
  files fail explicitly, old catalog writes are fenced, and globally stable IDs,
  notification cursors, room state, saved progress and shared learning archives
  retain their ownership. See [Project database isolation](docs/project-databases.md).

- Done: ROM splitting can re-disassemble dropped raw-word text at uniquely mapped,
  directly called, balanced scalar-MIPS frames. Existing emitted targets are anchored
  before adding new source boundaries; explicit data, indirect guesses and ambiguous
  overlays are excluded. Three bounded passes and scan limits retain coverage notes.
  Non-MIPS readers and imported build-owned text adapters remain planned.

- Done: C permutation workers no longer reserve functions locally or in rooms. Score
  improvements preserve other agents' claims; freshly verified exact matches finish the
  function normally. ROM submissions retain frozen-input/byte checks; imported builds
  use existing background source-restoration locks. Hosts accept legacy permutation
  claim/release requests without leases, and startup clears only legacy permutation claims.

- Done: N64 imports recover shared overlay slots from indexed DMA tables and adjacent loaders'
  cache bounds. Branches in one occupant of a shared slot cannot cut a closed function in another
  occupant. Rebuildable exports retain separate ROM placements and scoped symbols for overlapping banks.
  Unentered post-return branch and LUI words stay as data when they split a separately called, closed frame;
  the called entry and the cartridge bytes are retained.
  Strong, unambiguous self-call evidence also corrects inferred code placed over a sibling bank.
  Byte-matched emulator RAM ranges refine smaller inferred banks when their local calls corroborate the mapping.
  An inferred KSEG0 address beyond the console's maximum RAM can be corrected from a unique observed placement
  when two independently closed internal callees agree; conflicting observations still stay for review.
  A contiguous observed bank can carry that mapping into a neighbouring fragment when two closed entries
  there are called by the independently verified predecessor and no call supports its former placement.
  Existing projects can also add verified functions in independently corroborated overlapping banks: the search stages the
  affected scopes together and retains them only if the old functions and new bodies split exactly.
  Disjoint observed fragments that overlap the same existing bank share its exclusive scope.
  Scoped caller searches also use later menu snapshots and a separate alternate path, requiring the caller and
  callee to coexist byte for byte in two captures before a closed body can be staged.
  Named, loader-consumed directories also bound shared-slot banks; independently closed code is recovered
  inside each bank, while banks without proven code remain raw and are reported as a coverage gap.
  Reimport also keeps an unchanged, closed leaf immediately before its previous bank when two distinct
  functions in that same bank call it and staged splitting preserves all existing entries.
  The search also recovers an exact, complete SDK body immediately before a function when its neighbouring
  functions establish the same mapping, including routines whose first instruction precedes their stack frame.
  It can recover a closed body in a data subsegment when an existing function on the same mapping calls it,
  preserving the surrounding data and staging the new split alongside every existing function.
  Short-lived code loaded from an unowned data tail at a different address can also be recovered when a closed
  caller and two distinct closed callees coexist byte for byte in two snapshots, with no competing mapping.
  Initial imports use the same check before the final split, after a private preliminary split proves the tail
  has no existing functions to displace.
- Planned: finish auditing address-based consumers for overlapping ROM banks. Function briefs, caller
  evidence, class and struct inference, matched-neighbour hints and polish evidence select the caller's bank;
  the conservative global index is retained for operations that must detect every possible reference.
  The global class list omits ambiguous bank-only classes; ask by function name to inspect one bank.
- Done: the N64 missed-function search can recover a verified body inside a handwritten boot
  assembly unit while keeping the surrounding assembly. Planned: apply the same verified
  recovery automatically during the initial import.
- Done: MIPS project reports and judges expose a global untyped `func_` entry hidden inside another
  symbol when both sides of the split have independently closed control flow and their addresses agree.
  The original target object stays untouched. Other untyped entries still need boundary evidence.
- Done: N64 imports map audited inline data spans separately from executable text when their
  full surrounding fingerprints match. This prevents constants and alignment words from cutting
  otherwise closed function bodies.
- Done: N64 imports recover gzip-compressed boot programs using loader addresses and verified
  text/data member boundaries. Rebuildable exports check the linked bytes against those members
  before retaining the cartridge's original gzip encoding. Audited embedded tables use full-span
  fingerprints to keep their bytes out of the function inventory.
- Done: N64 imports recover boot code decoded in place by a verified backwards byte-XOR loop.
  The cartridge mapping and complete loop determine its bounds, and export rechecks every decoded byte.
- Done: N64 imports recover audited adaptive-Huffman boot programs when both their loaders and
  decoded text match their full fingerprints, retaining separately loaded raw banks. Exports
  verify the decoded programs before keeping the original compressed cartridge; other loader
  variants still need their own evidence.
- Done: N64 imports recover an audited CRC-checked RNX boot page chain and keep its data prefix
  separate from executable text. Exports verify the decoded image against the cartridge pages.
- Done: N64 imports recover audited byte-run and backreference programs when the loader,
  mappings and complete decoded images agree, including a program observed at two addresses;
  exports check the decoded bytes against the cartridge.
- Done: N64 imports recover audited chunked bitstream boot programs and runtime-confirmed overlapping banks,
  preserving data prefixes and checking decoded bytes when exporting. Each supported loader build is checked against its own
  directory, decoded image and observed text. Other loader variants need separate evidence.
- Done: N64 imports recover boot programs stored in loader-referenced ERZ pages, checking each
  page's RNC checksum and the loader's destination and call. Exports verify the linked program
  against the decoded pages before retaining the original cartridge encoding.
- Done: N64 imports scan separately decompressed code blocks independently and leave the
  artificial padding between them as raw bytes, so inferred code ranges do not join different blocks.
  A uniquely supported linked address is recovered when at least eight independently called bodies
  close on that mapping; a fragment without its own closed target retains its prior placement.
  Planned: review blocks whose mappings are ambiguous or exceed the bounded evidence search.
- Done: boundary repair recognizes an unreachable alignment gap after a return in an adjacent segment with the same
  ROM-to-RAM mapping and overlay scope. Reimport preserves independently called, byte-verified functions whose
  entry shares the preceding return's delay slot, including their saved work and archived tail.
- Done: N64 imports recover a whole gap between two code segments that share a mapping
  when the game's data stores the gap's start as a pointer and the gap is one balanced
  frame (a racing game's command handlers, 3.5 and 8 KB, called only through a table).
  A switch's cases are followed through its table in the data splat's config maps.
  Planned: the same pointer evidence for raw text inside a segment
  (`rom/mixed_code.py`, every MIPS console), which still needs a call.

- Done: N64 imports scan the gaps between code on one ROM-to-RAM mapping as they scan
  loader banks (`consoles/n64/code.py`, `complete_gaps`): functions reached only through
  an address the code builds (`lui`/`addiu`), frameless leaves, switches whose table sits
  in the overlay's own data (including GCC's scale-in-delay-slot idiom), several functions
  in one gap. A racing game's import gained 16 functions (31 KB), its object handlers
  among them; none it had before moved. Play's host writes down each address the game starts
  running (`PORT_ENTRIES`, the project's `runtime-entries.txt`), Play says which no function
  starts, and the next import takes them as entries, opening a gap between two overlays
  under the mapping of the code before it (two more on that game).
  Alignment-based gap mappings need a unique best offset and at least two calls not already explained by a
  mapped bank; ties and calls that might target an existing overlay remain for review.
  A runtime-observed bank can count its first entry as an internal call when that entry is a complete called leaf,
  even when it has no stack frame; the other mapping and overlap checks still apply.
  A project that exists gains them without a reimport: Code coverage review's **Add missed
  functions** (`find_missed_functions`, the console's `missed_functions`) runs the same
  search on the project's own splat config and adds what it finds as open functions and
  code segments, its matches, attempts and notes as they were (that game's project: 18).
  Initial N64 imports also repeat this verified search and final disassembly until no further bodies survive the
  final boundary checks; a conflicting or failed re-split leaves the previous import split intact.
  Concurrent status and source updates are retained; changed original bytes, symbols or mappings
  still cause the staged search to stop without overwriting the newer work.
  Planned: the same for the other MIPS consoles' splits (PS1, PS2), runtime entries that
  fall inside a listed function as split evidence (`automatic_boundaries`), the browser
  build's entries, and a body that tail-jumps into the next function in its gap.

- Done: passive N64 code and asset observations retry with the pure interpreter if the cached interpreter crashes;
  partial captures are discarded and stateful or already-debugged runs are never repeated automatically.
- A full N64 coverage scan can use the installed reversing emulator to corroborate called, closed candidates in
  an exclusive overlay slot when their caller and bytes coexist in two RAM snapshots. It reports evidence for
  review, not execution proof. It also reports an observed RAM address for a review candidate whose unique,
  complete body is present there and closes at that mapping, including when its original guessed address was
  different. It checks breakpoints in bounded pages and records execution only when the captured RAM at that
  breakpoint still matches the complete body. Completed checks survive Stop and are reused only for the same
  original image, analysis image and project layout. A captured return address that points to a direct call
  to the entry, or an indirect call with a no-op delay slot and a captured target register equal to the entry,
  is stronger review evidence, but need not be the last edge taken. Full scans also review plausible instructions
  scheduled before a frame; only the address actually called can become a recovery. Neither a RAM copy nor sampled execution
  alone proves all game states were covered. **Add missed functions** can use an unreviewed or confirmed current audit's exact
  execution capture and verified call target when the complete framed or leaf body also closes at that runtime mapping,
  even if flow did not close under the candidate's earlier guessed address; it stages the
  result and retains only scopes and functions whose split preserves the existing project. Initial imports and **Add
  missed functions** also sample traceable indirect calls in the reference emulator, check the complete caller, target
  body and captured bank against the original image, and retain only entries that pass the staged split. Observed bank
  bytes are bound to their accepted function and image; conflicting contexts stay ambiguous. These finite runs do not
  establish coverage of unvisited scenes. With **Include called scan candidates**, **Add missed functions** also offers
  the scan's candidates that a detected function calls on its own mapping and whose flow closes, without runtime evidence
  (N64; dismissed candidates are skipped, and each body still has to pass the staged split). **Add missed functions** follows calls to a fixed point and can recover
  uniquely mapped scoped bodies after a temporary export split preserves existing project entries and each new body;
  their overlay scopes and existing symbols are retained. Conflicting groups are subdivided; a stopped search
  retains its verified groups and rechecks them on resume. The cartridge split is checked separately from appended
  relocatable analysis banks, whose records remain intact. Games with unverified mappings remain for review.
  Planned: equivalent runtime adapters for the other consoles and project-mode targets; trace virtual TLB
  addresses in paged N64 programs when runtime observations currently expose only physical RAM.

- ROM Explorer can replay a user-supplied controller sequence on the N64 reference emulator to observe assets
  in a later scene. Planned: equivalent controller-guided asset observation for other consoles when their
  reference emulators and original-image adapters can provide verified runtime snapshots.

- Full MIPS coverage scans trace indirect calls in every detected function, with a bounded search per function.
  Completed groups are checkpointed against the image, layout and tracing implementation, so Stop and resume do
  not discard earlier callback evidence. Branches inside their own function no longer generate spurious candidates
  under unrelated overlay mappings; calls and transfers outside the function remain reviewable. A function that
  exceeds its own bound is still reported as incomplete.

- N64 imports also recognize cartridge tables of headerless, chunked MIO0 executables whose back-references can
  reach earlier chunks. A decoded program is included only when a called entry and a long prefix match the game's
  observed RAM; its analysis image is reconstructed from the original cartridge again during export verification.
  Standard MIO0 streams and aligned raw DEFLATE streams are also recovered when three called targets and 64 KiB
  of loaded bytes agree with one unambiguous cartridge stream. Code that is never observed running can still be missing.
  An audited ring-buffer loader also supplies its source and destination; its decoded program must match a called
  entry and 64 KiB of runtime memory before import, and export decodes the original cartridge stream again.
  Existing projects need a saved-project restore or another supported migration to use the expanded image.

- Saved projects retain fingerprints for post-import discoveries and re-run verified discovery before applying
  their saved layout. A restore stops without changing the save if a discovery cannot be recreated. Planned:
  replay reviewed donor and runtime-only mappings without requiring rediscovery, and carry the same verified
  identities through rooms: a room layout alone cannot safely recreate an entry missing from a guest's image map.

- Done (MIPS ROM mode): a candidate's constants that no segment maps are compared with the bytes loaded with the
  function's code at its ROM-to-RAM offset (the judge took them for .bss and accepted any value), and Check again
  reopens matches saved with wrong ones.
- Done (N64): where the game's own indexed loader copies each file to a fixed address, the constants of code inside
  that file are compared with it, whatever address the import gave the code; Check again judges those matches again.
  Planned: place existing projects' functions at the loader's address too (only a reimport does now; one platformer
  imported before the recogniser has five overlay segments at another address), and read the files of other loader
  shapes and of PS1, PS2 and PSP games, whose constants outside a mapped segment are still not compared.

- N64 reimport stages non-overlapping existing entries omitted by the new split when the analysis image and each
  body still match. It retains them only when a temporary split reproduces both the new and existing bodies.
  Across ROM consoles, when boundary repair recreates an omitted matched entry with identical bytes and placement,
  its saved C is judged again and remains attached as a best attempt if it cannot be judged. Planned: equivalent
  staged reimport adapters for the other ROM consoles and review for competing boundaries.

- Done: N64 imports scan all unowned intervals in corroborated loader banks,
  following newly recovered calls and materialized callback addresses to completion.
  Quiet balanced frames need adjacency or independently corroborated callees and
  an RA spill/restore; unknown mappings, data-only patterns, overlapping bodies and
  independent interior entries remain unpromoted. Existing targets stay unchanged.
  Shared MIPS validators also accept short return stubs and frame pops immediately
  before JR, reject edges bypassing a pop, and use the full bounded 64 KiB body
  budget rather than the smaller review-audit instruction budget. Other consoles
  need a verified loader-range adapter before the bank-scanning rule can apply.

- Done: N64 imports split discovered code at explicit ROM-to-RAM bank ranges when
  two independent helper calls agree on at least three adjacent transfers. Shared
  MIPS import repair also separates closed frameless leaves after established
  returns, excluding unreferenced alignment padding. Fresh private-cartridge import
  has no boundary findings and exports an identical ROM without saved decisions.

- Done: MIPS imports keep a boot string as data when an existing data symbol,
  a direct call and a trapping boot stub establish that its printable suffix was
  misidentified as a function. Independent entries and overlapping mappings remain.

- Done: N64 imports separate a returning TLB boot stub from compiled code when
  distinct direct calls strongly agree with an established later load mapping.
  Explicit data/BSS, competing mappings and uncertain boundaries are left unchanged.
  Existing projects need a reviewed reimport; running projects are not rewritten.

- Done: N64 imports recover loader-indexed compressed code pages mapped through a
  TLB, together with their separately loaded data, when the loader and every page
  agree. Rebuilds verify the decoded image against the original cartridge.

- Done: N64 imports also recover RNC program blocks with stale packed checksums
  when their decoded size and checksum validate. Corrected mappings are checked
  against runtime snapshots again to retain independently observed overlapping
  banks; exports verify the expanded image before restoring the original cartridge.

- Done: saved-match recovery eligibility scans use the current database without
  triggering implicit progress-folder exports on every project/fork lookup. Explicit
  synchronization and frozen-input checks remain at each bounded recovery group.
  Empty candidate pools also avoid decoding headers.

- Done: saved-match recovery defaults to checking all available candidates, with Stop
  available throughout. Independent optional time and compile limits are collapsed by
  default, and older historical matches are no longer hidden by a global record cap.

- Done: saved-match recovery overlaps up to eight bounded compiler jobs, respects background
  worker and compile limits, skips forced synchronization for functions without candidates,
  and publishes each small group once. Fresh exact judgments and commits remain serial;
  cancellation discards pending results, releases group claims and preserves completed work.
  Candidate alternatives release the project lock between groups; throughput updates live.

- Done: app-only MCP startup probes validate authenticated project metadata without
  synchronizing saved files or waiting for their verification lane. Ordinary tools
  still synchronize progress; probes retain project-existence and authentication checks.

- Done: app and permuter SQLite writers share OS-backed admission before BEGIN, including
  schema initialization, match-library writes and maintenance. Waiting leaves readers and
  the local connection mutex free; optional bookkeeping stays nonblocking, cancellation and
  process-exit recovery release admission, and commit failures roll back without replay.

- Done: saved-progress metadata scans read function status once, import missing historical
  evidence in cancellable batches and hash shared headers once per scan. Recovery indexes
  historical donors by address while retaining target, relocation, ABI and exact-byte checks.

- Done: authentication reads token identity on every request but coalesces advisory
  presence timestamps to five seconds and skips them when a writer is busy.
  Presence may temporarily look offline under contention; revoked tokens stay invalid.

- Done: compiler-profile match application verifies up to eight candidates concurrently, reuses
  short-lived server-owned exact verdicts only for unchanged function inputs, and publishes
  settings/matches in one guarded transaction. Unrelated agent progress no longer invalidates
  every passing candidate; changed and ambiguous overlay entries are skipped. Exact matches release claims and redirect displaced workers.

- Done: dated usage-limit messages such as `resets Nov 9 at 5pm (Europe/London)`
  use the stated date and timezone, including near-year rollover. Invalid or distant
  dates retain conservative fallback waiting; no provider request bypasses a limit.

- Done: saved verdict metadata no longer restarts full-project verification; assembly decisions are scoped to their functions and overlay records retain distinct identities. Saved-match recovery freezes inputs after synchronization, ignores autosave-only metadata, waits cancellably for writers, and retains committed matches when derived indexing is busy.

- Done: SQLite writer acquisition releases the process-local mutex between short busy
  waits, retaining the configured timeout and never replaying transaction bodies.
  Other processes can still cause timeouts; this removes a local queue amplification.

- Done: a progress file disappearing during enumeration/stat/read restarts the entire
  read-only capture, up to three attempts. Partial captures are discarded; persistent
  failures, permissions, links, conflicts and ordinary exact verification remain guarded.

- Done: progress-file failures name rejected relative paths and bounded filesystem
  error codes/filenames, preserving link rejection and the original exception cause.
  This improves diagnosis; it does not resolve long synchronization lock waits.

- Done: shared saved-C baseline hits publish independent diff evidence for the requesting
  worker and lease, so `last_diff` can read a rechecked candidate without compiling again.
  Source/build scope guards and ordinary exact-match adoption remain unchanged.

- Done: copied `project/function` claim labels resolve with an explicit matching project,
  including imported `symbol@unit` paths and ordinary alias/held-claim selection.
  Exact stored names, project isolation and ambiguous-name errors retain precedence.

- Done: bounded independent integer/function-address setup permutations before visible
  loops and labels reach shared local, autopilot, deep/iterative, donor and replay paths
  for proven macro-free direct C32 GCC invocations.
  Dependencies, memory expressions, hidden types/preprocessing and volatile setup fail
  closed; no calls or control edges move and the destination exact judge is retained.
  Planned: source-preserving preprocessor span mapping is needed to cover included
  or macro-defined setup types. Imported/external builds and other compiler adapters
  also need complete invocation evidence before this rule can be enabled.

- Done: bounded terminal branch layouts reach shared local repairs, autopilot,
  deep/iterative search and repair replay. Candidate-owned directly called inline
  void helpers can be rewritten without editing shared headers. Unknown preprocessing,
  moved declarations and unsupported control flow remain excluded; every candidate
  still uses its destination compiler and ordinary exact judge.

- Done: attempt source and full repair evidence use checksum-verified compressed shared payloads,
  preserving IDs and lazy exact reads. Explicit cancellable backfill, opt-in daily failed-source
  retention and indexed 100-row compile-history pages keep bulk data off ordinary list reads.
  Existing atomic database compaction remains a separate idle-time action.

- Done: cross-game searches shortlist indexed fingerprints from open and closed games before
  live donor indexing, prioritize widely shared code and compatible compiler profiles, and try
  verified donors before unfinished candidates. Indexed transfers appear in saved results,
  with current-stage counts and visible rejection reasons; every transfer still uses the destination judge.

- Done: header cleanup waits cancellably for SQLite write-lock acquisition, with visible
  retry status and no transaction-body replay. Failed UI jobs expose a bounded recent
  application-log tail and their error details directly in an opened, copyable log panel.

- Done: deliberate user jobs start on independent foreground threads and bypass the automatic
  maintenance lane and its pacing. A cleanup click promotes an already queued automatic cleanup
  without duplicating it. Scheduled retention, resumed automatic recovery and repair handoffs
  retain background scheduling; database transaction/compaction guards remain intact.

- Done: deep searches retain the full user time allowance without early no-progress or
  repeated-output rotation. Historical rotated turns become pending for a full retry.
  User candidate limits, cancellation, matches and genuine errors still end a turn.

- Done: compiler-profile changes select affected identities before loading source/target rows and retain
  final race/byte guards. Boundary caches use project revisions and ignore room cursor churn; completed
  agent session history, cost estimates and efficiency summaries reuse revision-backed snapshots.
- Done: cross-game exact reuse loads and tries one donor project before visiting the next, including
  imported destinations. Imported donor scans fingerprint only matched-function units, report object
  progress and check cancellation/time budgets between objects; incremental discovery preserves prior leads.
- Done: ROM room deep searches continue from cached local inputs during host outages.
  Exact bundles and input-bound better attempts are queued durably and retried after reconnection;
  the host still verifies its own matches. Transport failures are retryable, not source-review failures.
  Planned: offline imported-room searches need a complete reproducible local build adapter;
  these drafts currently require the host build.

- Planned: MIPS `R_MIPS_LITERAL` pool linking with independently known target `$gp`,
  corresponding instruction/address witnesses and original data checks. The current
  ROM judge explains missing `$gp` or unsupported literal linking and keeps rejecting it.

- Done: explicit machine-draft regeneration generates fresh C and makes one local compile/judge
  attempt per function, without autopilot repair variants. A dedicated pool supports 1–64 user-selected
  threads (automatic up to eight), independently of shared background workers; room confirmation remains.
- Done: room clients reopen their saved project immediately while reconnecting, with a nonblocking
  update notice. Applied-snapshot availability survives restarts independently of live sync/presence;
  first joins and host approval/refusal retain their existing gates.
- Done: pending room submissions use indexed project-key bounds and SQL status filtering;
  the review drawer fetches metadata without loading completed evidence or private source/header bodies.
- Done: remaining room controls, repair selection, imported-project preflights, agent settings/tool
  metadata, upload disk I/O, static assets and status/log reads run outside the HTTP event loop.
  Read-only snapshots bypass saved-progress synchronization; mutations keep verification gates.
  Synthetic stalled-helper tests require health requests to remain responsive.
- Done: sharing-dialog reads run in the UI worker lane against the current database,
  so saved-progress verification cannot make them synchronize on the HTTP event loop.
  Network discovery, member/settings reads and response encoding stay off that loop.


- Done: Settings database cleanup with removed-agent history, a rolling age limit in days or weeks (with legacy UTC cutoffs retained),
  automatic enforcement, counted cancellable batches and preserved work/usage totals.

- Done: bounded named-donor materialization; indexed/revision-cached latest headers;
  bounded room match/attempt deltas with a race-safe cursor; layout-versioned audit caching.

- Done: removing an agent clears its app transcripts and API conversation while
  retaining saved work and usage totals; late callbacks cannot recreate cleared logs.

- Done: retain in-flight compile results during metadata-only progress imports;
  source, header, compiler and layout changes still invalidate stale results.

- Done: named autosave workers per ROM project, with saved Pause/Resume controls
  and thread CPU attribution in Background work. A shared slot bounds background
  sync concurrency; explicit saves and authoritative verification remain enabled.

- Done: saved, live maintenance CPU budget in Background work. Indexing, SDK naming
  and identical-function reuse share a cooperative percentage of one CPU core;
  foreground work and compiler subprocesses are outside this budget.

- Done: restore saved notes directly without per-note session/attempt history scans;
  retain original timestamps and measured score changes in ROM progress saves.

- Done: retry paused functions using attribution only, preserving running helper
  credentials on successful and failed scans without issuing new bearer tokens.

- Done: compiler-tested fresh drafts, bounded private MIPS callback/argument/frame recovery,
  owner-aware ROM data context, persistent generation/compiler/link diagnostics and cancellable
  draft regeneration without clearing matches or attempts. Draft refresh now preserves exact call names, rejects partial m2c output and tries at most six private compilation repairs after a raw ROM draft fails. Cached draft failures retry after this generator revision. The default pass targets missing compiling C; an optional full refresh includes all unmatched functions. Room members compile locally with host leases and match confirmation. Imported m2c projects use their own build.
- Done (ROM mode): a draft that never compiled is tried again after a newer repair library, functions with no compiling C are drafted first, a branch to a label the function lacks is drafted as a return, and IDO's two subscript errors are repaired. Planned: the same retry and order for project-mode (Ghidra) drafts, whose recorded failures come from the fork engine, not `draft_reports`.
- Planned: callback/frame evidence readers for PowerPC, ARM and x86; explicit variadic, floating-point
  and complex/variable-frame ABI recovery. Ambiguous frames and unbounded data remain unresolved.


- Done: preserve overlay branch labels during ROM import, recover missing local labels
  at recorded instruction addresses in existing drafts, follow renamed entry symbols,
  and retry recovered failed drafts through the ordinary compiler and exact judge.
  Background draft planning now supplies the complete function inputs it uses.

- Done: allow flag context in reusable knowledge proposals while retaining explicit
  compiler-selection routing, function-note scoping and model/user review.

- Done: bounded matched-callee integer prototype candidates in shared ROM/project local repairs,
  with preserved explicit casts, unchanged shared headers and ordinary exact judging. Complex interfaces
  and argument-count changes remain review items.

- Done: distinguish original ROM container provenance from judging settings in new repair captures
  and full offline replays, with complete snapshot/hash guards and unchanged raw historical evidence.

- Done: unchanged saved-progress checks return under the project lock without waiting for
  unrelated shared verification work. Real imports, writes and judging retain the shared slot.

- Done: separate saved-progress project-lock and shared-verification wait timings in MCP
  transcripts, plus inclusive sync duration on return/failure, without changing synchronization.

- Done: MCP SQL connection, fallback-lock, execute and fetch timings on successful and failed
  tool calls; failed database-open/execute phases retain elapsed time without logging SQL or bindings.

- Done: numeric MCP transaction-writer and candidate lock acquisition timings,
  with synthetic rollback, release and claim-check regressions. This diagnoses
  contention without changing concurrency or exact matching.

- Done: keep newly generated native inline helpers private, with a real two-unit
  GNU89 link/execution regression and traced/untraced generator coverage. Extra
  helper code still requires complete project build verification.

Implemented: native expression expansion checks captured operand stability before
rewriting or deleting an initializer. ROM, imported-project and deep native jobs
share the generator guard. Unsupported control/memory/qualifier cases are skipped;
this does not prove equivalence of arbitrary native rewrites.

Implemented: the shared native permuter batch wrapper rejects a possible read before
initialization of an introduced ordinary scalar temporary using bounded CFG must
analysis. ROM, imported-project and deep native batches share the guard. Existing,
escaped, qualified or shadowed locals, constant controls and unsupported syntax receive no verdict;
this limited guard is not a general undefined-behavior proof. Generator-internal
walk reset feedback remains planned; every emitted descendant is checked independently.

Implemented: bounded constant field-store lifetime reuse inside a one-shot scope,
using an existing compatible consumed scalar and CFG liveness in shared source
repairs. Scope, escape, qualifier, macro and branch-entry guards preserve behavior;
manual semantic repairs remain separate and exact judging remains mandatory.

Implemented: bounded reversal of chained assignments to distinct, identically typed
ordinary struct fields in shared source repairs. Field layout, qualifier, macro,
array and RHS effect guards preserve conversions and one RHS evaluation; source
line breaks remain intact. Related SDK discovery and layout reconstruction remain
reviewed source hypotheses, with ordinary exact verification required.

Implemented: bounded integer-index to local-array pointer phase proposals in shared source
repairs, with explicit 32-bit metadata, unique array/scalar lifetime guards, and pure local
copy capture before a call. Macro expansions and argument-side writes remain opaque;
unrelated volatile accesses retain their source order and default CFG policy.

Implemented: bounded, sequenced byte-loop guard storage proposals in shared source repairs,
with MIPS target-evidenced stale counter-copy hypotheses and conservative local-use checks.
Guard storage proposals work in ROM and imported-source searches; counter-copy evidence adapters
for other processors remain planned.

Implemented: bounded source-owned byte-load macro address repairs in the shared deterministic
search, with explicit 32-bit ABI/type guards and normal exact-byte verification. Unknown
macro effects, conditional definitions and complex index expressions remain opaque.

Implemented: indexed legacy/scoped pause-record lookups for idle work receipts. Project-local point and
binary-range seeks replace the settings/function cross-scan while preserving the exact revision digest.

Implemented: batched candidate-scope inputs and revision-keyed, model-scoped paused-queue read snapshots.
Unchanged ROM queues reuse immutable scheduling results; source/header/symbol/callee changes and retry
records invalidate immediately, while imported external files are inspected on every decision.

Implemented: lightweight agent project facts and claim receipts, serialized claim retries, read-only live-claim
recovery, dedicated MCP health/metadata workers and bounded startup probes, numeric tool timing, connection
failure outcomes, current-profile compiler diagnostics with remembered rejected flags, and bounded assembly
fallback when mismatch mapping is unavailable. See docs/AGENT_WORKFLOW_EFFICIENCY.md.

Implemented: typed batch symbol/address ownership and unambiguous read aliases, cached full model-ID
resolution before worker creation, lease-bound release receipts for agent/room retries, and candidate
selection/writer/score provenance in stale and continuation responses. ROM and imported-project metadata
share the resolver; unavailable addresses remain unknown. See docs/AGENT_WORKFLOW_EFFICIENCY.md.

Implemented: Reimport reuses the verified retained original in ROM and supported scratch
projects, without asking for the file again. Missing/changed originals use file selection;
flattened analysis images and files escaping the project root are excluded. Project-scoped
jobs reattach progress/Stop after navigation and reject duplicate starts.

Implemented: automatic framed MIPS import/reimport normalization joins generated fragments,
retains overlapping delay slots once, and separates independently framed successors only
when bounded direct flow, byte identity, mapping and reference guards agree. N64 detection
completes parents truncated to a one/two-instruction prologue. Existing projects require
explicit reimport; ambiguous mappings, indirect flow, kernel stubs and other processors or
project builds retain review/adapters rather than guessed ownership.

ROM exports rejudge a matched MIPS return that shares its delay slot with the next detected
entry, then emit the shared instruction once. Each matched C function remains independently
checked against the original image; other overlapping layouts still need review.

Implemented: possible start-boundary suggestions (`app/start_boundaries.py`): a leading word that looks like alignment padding or a dead word is suggested as "start +4" in the brief and Review function boundaries.

Implemented: automatic start and end fixes the bytes prove (`app/entry_fixes.py` decides, `boundary_repairs.apply_entry_fixes` applies): stray words before a function's real entry (another function's leftovers: delay filler, a frame given back and taken again, `break 7`, `j self`, a callback's `lui`/`addiu`) are archived as padding and the real entry becomes the function; a function swallowed after a loop that never returns is split off; a value the stray words compute and lose, an empty function with another's words after it, a function cut where its first part branches into the rest (joined), a retained tail a person's adjustment left for review that other code points at (kept), and functions set aside only by their shape (no verdict) are fixed too. Applied on import (before drafts) and Check again through the same guarded preview/commit as a person's repair, each labelled automatic in Repair history with undo; an undone fix is never applied again; matched functions are never changed and the matches that refer into a changed extent are rebuilt first; a checkbox in Review function boundaries (the project setting `automatic_boundary_fixes`) turns it off, and Apply safe fixes there applies them on request. On an N64 game 41 fixes go in (every known problem but the TLB routine a person must decide); over 41,251 matched functions of 93 N64 games none is flagged. Planned: run it on a PS1, PS2 and PSP game (the shared MIPS path reaches them, but no game or demo build was available to check it), carry the old row's saved C to the new entry (5 of 23 trimmed functions on an N64 game matched with it at once), the same rules for other processors, and project mode (objdiff units have no image-wide layout to cut; `split_source` would carry it).

Implemented: guided mapped MIPS boundary evidence, neighbouring instruction windows, explicit before/after extents and one-shot agent recommendations with cited supporting/counter-evidence and uncertainty. Advice never edits layouts, claims work or compiles, and stale inputs are labelled.

Implemented: mapped MIPS boundary audit/quarantine, original-byte repair previews, retained-record delay-slot/join/end/padding/data/keep/stray-word (`split_gap`) decisions and guarded undo; agents propose any of them (`propose_change`) for one-click approval. Guided evidence/agent investigation and repair adapters for other processors and imported object projects remain planned; source-free audit/repair evidence and limitations are documented in docs/CODE_COVERAGE_REVIEW.md. Safe-fix discovery now shares layout/image reads, avoids discarded full previews and coalesces saved-folder checks within each decision while retaining the complete safety fingerprint and commit guards.

Implemented: overlay-scoped data-region review with reversible new-claim pauses, explicit investigation
outcomes, independent-model verification requests, function-scoped prepared compiler evidence with a bounded
fresh byte recheck, and actual CLI tool handshakes before function handoff. See docs/AGENT_WORKFLOW_EFFICIENCY.md.

Implemented: room verification resolves compact automatic overlay names and can independently recompile an
entry from a small multi-function C submission, retaining declarations and line positions. Exact linked bytes/data
remain required; updated host builds invalidate failed-profile caches and pending explanations do not accumulate.
Function compiler profiles use original image offsets when overlays share RAM addresses; saves, exports, room
headers/results and the shared judging/search paths retain that identity.
Implemented: revision-scoped agent blocker review and retry explanations, validated structured
handoff experiments, bounded claim evidence, and immediate shared CLI usage-limit publication.
See docs/AGENT_WORKFLOW_EFFICIENCY.md.

Implemented: explicit reviewed MIPS raw-tail recovery with staged disassembly, original-prefix and overlap guards,
saved progress, and raw/export boundary reconciliation. Added a source-independent corruption benchmark
and bounded leaf review hints. New-function adoption and other-processor/imported-build extent recovery remain planned.

Implemented: source-free MIPS fallthrough/delay-slot review, legacy incomplete-entry visibility,
derived boundary-review filters and map state, raw/interior audit metrics, and a bounded
completion audit in the overview. Detected progress is never whole-image completion proof.
See docs/CODE_COVERAGE_REVIEW.md. Imported builds and non-MIPS processors still need
coverage/boundary adapters; compressed or unmapped programs require validated image mappings.

Implemented: transactional project progress rollups for ROM/imported projects; batched sidebar and
room claim reads; bounded overview/map/cross-project snapshots; changed-row map transfers; separate
lightweight UI capacity and a reserved foreground compiler slot. Simultaneous deterministic sandboxed
ROM compiles share only the compilation; linking, judging, attribution and persistence remain per request.
Private diagnostic/cancellation and custom filesystem compilation paths are not shared.

Implemented: bounded matched callback-owner discovery across selected/saved MIPS ROM source,
private-header declaration renaming during repository sync, and separately verified supplied
assembly through installed ROM compiler drivers. Source proofs retain provenance but are
reverified after restore. The overview separates four status counts and all-code C coverage.
Imported-build assembly verification and non-MIPS compiler-unit discovery remain planned.
Implemented: recorded-model exhaustion with worker-local fallback for unspecified models, plus explicit
bounded Retry paused functions grants. Same-model workers share pauses; different models retain their
own turns. Grants respect filters and held work, bypass only selected recent-release cooldowns and
are consumed in the claim transaction. Legacy unattributed pauses remain for audit, not as model
evidence. Room workers without recorded model metadata use the worker-local fallback.

Implemented: processor-owned MIPS local acyclic register-chain advice routes a bounded eight-proposal
lifetime/declaration lane in iterative and deep search without diagnostic compiles. Branch-target and
delay-slot residuals prioritize source control-flow repairs over literal edits. Closed-cycle budgets
and exact acceptance are unchanged. Readers for other processors and numeric register aliases remain
planned.

Implemented: temporary room HTTP failures (including gateway errors) preserve queued saved progress for retry
in ROM and project rooms, instead of treating them as the host rejecting the candidate.

Implemented: bounded residual follow-ups in iterative and deep search; typed later-local reuse for
subtraction, bitwise operations, unsigned literal shifts and scalar call results; dominated acyclic
branch regions and optional unambiguous GCC donor ranking. Shared source hypotheses retain the
normal judge and budget. Private frozen multi-case MIPS export comparisons pin all inputs; other
architectures/imported builds retain copied-evaluator replay. Wider shifts and cyclic live regions
remain unsupported.

Implemented: bounded single-call one-shot scopes, debug-aware initialization grouping and
repeated-float staging, and disjoint pointer/integer scratch unions. Closed register cycles
prioritize these lifetime hypotheses. One private KMC known-match replay recovered exact
bytes through three generated steps. Unknown imported per-file debug/ABI metadata keeps the
corresponding grouping/union trials disabled; build-owned metadata adapters and wider-pointer
union support remain planned. Call scopes and allocation advice use the shared source pipeline.
Implemented: explicit ROM function compiler suggestions freshly verify and atomically save
source/header/profile for one entry without neighbour confirmation. Disabled auto-apply waits
for review; legacy single-function range suggestions with saved C recheck on Apply. Broader
ranges and imported file/build settings retain their existing verification workflows.

Implemented: N64 ROM imports and Deep Permuter identify known linked C runtime routines by the
complete function and analysis-image digests. The library setting controls whether they are set aside.
Known relocation-free `guMtxCatF` assembly variants use the libultra SDK assembly path.
The same detection covers EPI raw DMA, priority enqueue/yield, CPU register and interrupt helpers,
and additional `guScaleF` and `bcopy` variants. ROM analysis splits a verified
merged scheduler target into dispatch, cleanup, and interrupt-mask entries before assigning SDK names.

Implemented: N64 ROM imports name and set aside exact libultra matrix conversion, cache maintenance,
and scheduler queue-pop assembly variants as SDK code before agents can claim them. The Deep Permuter also
checks existing local ROM projects for these signatures before searching C candidates.
The exact whole-cache writeback routine also recognises a build that uses a different scratch register.
Six short or relocated 64-bit conversion helpers are also identified in their verified original and expanded
images; their complete linked bodies and constant data were checked against the pinned SDK source build.

Implemented: N64 ROM imports recognise an exact low-word-first 64-bit multiply helper and set it aside
before agents can claim it. Fresh imports name a unique unnamed copy `mul64_low_first`.

Implemented: NOP-only MIPS targets remain rebuildable as set-aside assembly in ROM imports and project objects;
Check again applies the same classification to existing targets.
Incomplete nonzero targets still receive advisory boundary review; original bytes, symbols, matches and explicit
operator overrides are preserved.

Implemented: resumable local-ROM CPU source queues, explicit mapped/prepared assembly reconsideration
with atomic exact-only publication, dedicated interrupted-claim recovery, bounded real mapped
caller/callee and predecessor discovery for MIPS compiler-unit judges, and measured coherent SDK-pair
ranking. Up to sixteen explicit alternatives share the bounded pass budget. Queue status is not a
complete-image verdict; repository sync retains the full rebuild gate. Imported-build queues and
non-MIPS compiler-unit readers remain planned.

Implemented: bounded typed pointer/index plus one-shot-scope repairs in shared source search,
agent experiments and the existing permuter pre-pass. One copied KMC register-only case
recovered exactly; broader compiler/processor evidence and additional slot shapes remain planned.

Implemented: measured statement-line layout and candidate-only narrowing-cast hypotheses, compatible actual
extern recovery, consensus missing-callee aliases, and original lines for existing inline helper bodies.
Private mixed-entry/callee-clobber evidence is recorded and defers ordinary signature searches. Private
translation-unit ABI adapters, non-MIPS normalization readers and imported private-header adapters remain planned.

Implemented: ROM room match submissions retain source, successful compiler/ordered flags and private
header evidence. Hosts rejudge exact linked bytes before atomically accepting function-only settings,
and sync compiler ranges/private contexts to clients. Pending submissions show reasons and support
retry; upgraded clients recover saved local matches, and hosts can recover older source-only submissions
with bounded installed-profile searches. Imported projects retain their existing build/tree verification;
portable per-file profile/header adapters remain planned.
Implemented: private same-file static-helper discovery with original line directives, bounded source-boolean
configuration alternatives, include ABI correction, and consensus exact-neighbour callback hypotheses.
Explicit matched-ROM export repair tries ROM-proven scalar references and retained-pool alternatives, caches
misses and publishes only after linked-byte/data plus export-layout checks. Imported build-owned contexts and
export adapters remain planned; scalar-load symbol reading currently covers MIPS only.

Implemented: lightweight authenticated helper connection checks retry temporary transport failures with
capped backoff before any model call. Configuration/authentication failures retain phase, duration and
redacted diagnostics; old generic connection pauses recover on restart. Session completion is distinct
from helper stopping, and reusable knowledge proposals need not wait for consensus.

Implemented: shared native collapsible boxes for function compiler settings and cross-project comparisons.
Exact target-byte peers include matched and unmatched functions; absent exact peers, bounded
processor-aware instruction-pattern similarity supplies explicit naming leads. Names use the existing
rename checks; similarity never establishes matching C.

Implemented: bounded actual missing prototypes, target-backed commented calls, isolated word-field
order hypotheses, real data-symbol bindings and a narrow measured MIPS terminal clear/flag branch.
SDK private-ABI and register/frame-only blockers receive distinct diagnostics. Full translation-unit
compilation/clobber adapters, general missing-branch reconstruction and non-MIPS operand/tail readers
remain planned; imported builds retain their own headers and receive body-only compatible trials.

Implemented: bounded mapped-source CPU recovery, actual ABI/call declarations, verified record transfer,
measured record-gap and coherent constant/extent trials, MIPS table-supported label/arm hypotheses,
focused stack/declaration/helper follow-ups, and opt-in atomic promotion after a fresh linked-byte/data
recheck. Cached measurements resume before broad profile searches. Private context/profile publication
remains ROM-only: imported-build adapters and non-MIPS operand/table readers are planned; unknown
source types, arbitrary missing arm bodies and ambiguous debug lines are never inferred.

Implemented: compact claims prioritize verified mismatch regions while keeping complete candidates; last_diff
can reuse an exact scoped baseline without compiling. Unchanged-output advice starts earlier with recent
change history and respects exhausted/released claims. Compiler failures include bounded declaration/context
guidance, and stale edits include current C near the requested anchor without fuzzy replacements. Claude
partial-message usage is deduplicated and reconciled with final totals; interrupted coverage remains explicit.
Implemented: private original range-predicate helpers and bounded mask-signedness context trials in
mapped ROM preparation; focused two-load repair ranking; MIPS candidate-only epilogue boundary
warnings; concrete comparison/immediate revision leads; current-source/build-scoped unsuccessful
probe summaries. Shared diagnostics/ranking reach applicable imported builds. Private predicate/field
header context requires imported-build adapters; cross-architecture epilogue readers remain planned.

Implemented: session transcripts auto-refresh incrementally with a pause toggle, preserve expanded entries,
and follow the bottom only when already there. New judge-recorded improvements appear as score timeline
markers; historical attempts without saved improvement evidence are not inferred from agent prose.

Implemented: startup claim packets and get_candidate include bounded C-line mismatch evidence for the exact
candidate/build; compact compile feedback retains it. Uses cached baseline builds and unchanged compiler flags.
Missing/unsupported line tables remain explicitly unavailable; mappings are advisory associations, not causes.

Implemented: function notes can be removed, managed-agent session notes append to one handoff, and saved
score evidence shows the session’s score reduction. Legacy notes are grouped only with session evidence;
remote workers without local helper-session history retain separate notes and unavailable score attribution.

Implemented: copy a complete selected session (including unloaded messages) to the clipboard; export all recorded sessions and full events for one project agent as JSON to Downloads,
independent of transcript dialog pagination. Unrecorded CLI internals cannot be reconstructed.


Implemented: ROM function compiler results show current project assignment and matched-function counts for
each exact compiler/ordered-flags profile. Imported projects own their build settings; equivalent per-file
profile usage needs a build-system adapter and remains planned.

Implemented: reached reference include-tree macros in explicit source contexts, bounded initializer-helper
expansion in preparation and shared local repairs, advisory folded object-base and retail switch-table
case/group comparisons, and explicit bounded batch rechecking of historical exact bundles. Table evidence
is MIPS ROM-only; equivalent readers for other architectures and imported build-owned table data remain
planned. Typed-layout synthesis and missing-case-body synthesis are not implemented.

Implemented: original object storage preservation, advisory local-static scope and extern-load
diagnostics, narrow-prototype/paired-word MIPS call evidence, and resumable per-profile saved-draft
preflight. The prototype reader is MIPS-only; equivalent evidence for other architectures is planned.
Imported projects retain their own build/profile workflow.

Implemented: bounded same-project verified-neighbour context hypotheses, direct separate body/header
checks, and explicit fresh rechecks of saved exact profile bundles for ROM projects. Imported-project
context reuse/pair submission needs an adapter for its own build headers; planned. MIPS internal
temporary-argument caller evidence is advisory; equivalent readers for other architectures are planned.

Implemented: referenced enum/object declaration recovery, strict aligned MIPS relocation hypotheses, unique independently linked small-helper naming and bounded helper/profile retries across budget boundaries. Source call/branch diagnostics retain adjacent instructions and mapped statements. Relocation recovery for other processors/imported-build targets and imported private-header application remain planned; behavioral source changes are advisory only.

Implemented: source preparation advances cached private profile searches, retains scoped link failures,
and explains reference/saved-draft call differences plus explicit helper declaration conflicts.
SDK version identification and automatic retail-source patching are not implemented.

Implemented: explicitly selected definition-preserving source candidates, bounded numeric conditional-branch
selection with original line layout, advisory repeated-address-load diagnostics; instruction-guided MIPS runtime width/ISA/ABI hypotheses, SDK-signature profile priority,
proven interior-address source repairs and advisory specialized-call diagnostics; bounded compiler preflight
before long ROM searches and after saved deep-search improvements,
explicit profile-induced match results, opt-in mapped source before deep mutations, advisory type/retail checks,
side-effect-free comparison and unsigned product order hypotheses, input-scoped retries, existing-record
structure-return and SDK-style setter hypotheses, typed local SDK candidates by name, separate MIPS function/export
layout diagnostics, and compressed-cartridge repository identity checks. See [the live API workflow](docs/LIVE_API_WORKFLOW.md).
Planned: runtime/specialized-call evidence readers for other architectures, preflight integration with imported
projects' own file-compiler workflows, standalone-layout adapters for
non-MIPS object formats, and export normalization for compiler-emitted prefixes. Imported projects retain their
existing objdiff/whole-image gates; no generic preflight changes their build settings.

Deep search now chains bounded local repairs after random improvements. Register reuse hypotheses share
all normal draft/permuter paths. Fresh exact judgments repair score-zero/open bookkeeping; plain return
conflicts can recover a buildable ROM candidate with an honest baseline and retained history. A bounded numeric/structural source frontier and immediate reseeding now preserve useful alternatives.
Project sweeps now use progress-sensitive soft allowances within the requested hard cap; rotated
functions remain eligible next run. Explicit single-function searches keep their requested limit.

Bounded integer/call repairs now include evidence-led local widening, candidate-owned callee prototype widths,
integer lifetime splits/merges, call distribution into branches, terminal goto leaves and switch layout variants.
They share the ROM/imported-project judge and existing budgets; a better similarity score remains a draft.
Bounded scalar CFG liveness now supports masked-value reuse, extra lifetime merges and m2c draft hints.
Unknown syntax gives no advice. General C/C++ CFG analysis, fallthrough switch rewriting and shared-header
prototype inference remain future work.

Targeted address association and call initialization now share bounded local repair paths.
Input-scoped experiment costs reduce ineffective family priority while retaining exploration.
Last exact source/header/compiler evidence travels with saved progress; imported evidence never
accepts code. MIPS stack diagnostics separate saved slots from local operands. Equivalent readers
for non-MIPS architectures and imported-project GUI diagnostics remain planned. Experimental
bitfield frame hypotheses require explicit local-family selection.

Narrow call-argument donor staging is shared by local search. Iterative and one-function deep
search share output-scoped ineffective-family rotation and an earned two-level continuation
for measured complementary repairs, within their existing time/compile limits. Imported
ELF builds now read real function bytes/relocations before trial restoration. COFF uses conservative
section-level output for rotation only, never function-depth continuation. Unsupported object formats
and remote room trials without host output evidence retain ordinary ordering/depth; add genuine readers
or host evidence before enabling continuation there. Source-bound debug-line associations can split
independent call/operand repairs into bounded local hypotheses while retaining original candidates.
Compiler/profile-scoped productive sequence outcomes now guide alternating exploration passes.

Connected exact repair sequences now guide shared family ordering and deep local follow-ups.
Each candidate retains its own mismatch advice. Compact build-scoped evidence reaches agents;
failed rechecks of locally captured exact source raise deduplicated regression alerts.
See [learned repair search](docs/learned-repair-search.md). Durable cross-restart alternative
source frontiers and controlled live agent-token comparisons remain future work.


Bounded allocator combinations now include CFG-dominated pointer-call branches, mixed initializer
clusters and paired value-phase splits/reuse. Search reserves regional recovery slots under the
existing time/compile caps. A read-only exported-MIPS-ROM benchmark records linked/data-judge
results and compile/time costs; imported and other-processor adapters remain planned (copied
measurement callbacks are already supported by repair replay). Controlled replay recovery is
not new game progress and full recovery from every earlier checkpoint is not demonstrated.

What's planned for decompdecomp, roughly in order, and why. Every item keeps the rule that matters most: a match is
byte-identical after linking (ROM mode) or objdiff 100% (fork mode). Nothing here accepts code that only does the
same thing.

Every console gets every feature it can: one pipeline, ROM mode and project mode alike. A "—" in the table below is
a gap to close, each with its item here (CONTRIBUTING.md, "Every console gets every feature").

Want to work on one? Open an issue first, so two people don't build the same thing. CONTRIBUTING.md has the rest.

Public projects with a verified full source image can protect partial units with
[`verify_image`](docs/whole-image-verification.md): source changes must keep the complete output
identical, in addition to passing the function judge. This shared project-mode check works with any console.
Verified Splat imports also support assembly-only checkouts and maps at the checkout root;
references still require the complete original image hash, and assembly contributes no recovered C.
Imports and Check again can also generate references for version-matched assembly images declared by nested
Splat Makefiles, including extracted compressed programs with their own original SHA-1 files. Each code section
is linked at its original address and checked against that image before the combined objdiff configuration is
published. Coverage notes identify the images included; opaque binary sections are not counted as functions.
Nested C builds still need their own objdiff configuration or a single supported top-level Splat layout.

ROM-mode compiler comparisons save the complete ranked results per function. Any compiled row can be
applied after revalidation. Bulk comparisons skip completed tests while their source, context, target,
installed tools and compiler profiles are unchanged; interrupted functions are retried on the next run.
Project-mode compiler comparisons remain a gap.

Kimi Code 2.x helpers use the same MCP tools and session controls as other CLI helpers, with isolated
configuration and request token breakdowns. Live integration checked on macOS; Windows and Linux
launcher behavior is covered by portable tests but still needs physical host verification.

WorkBuddy helpers run Tencent's CodeBuddy Code CLI (npm, or the copy inside WorkBuddy.app) with the same
MCP tools and session controls as Claude Code. Its models are read from `codebuddy --help`.

N64 additionally lists PM matching GCC 2.8.1, EGCS 1.1.2, reconstructed SN64
970404 and original SN64 builds 0004/0006. All five profiles have real compile/link checks on macOS, with explicit
license acceptance for the original packs. Physical Linux and Windows/WSL
checks remain outstanding. Imported
projects keep their own build scripts. See [compiler coverage](docs/sn64-compilers.md).

Additional Linux/WSL N64 comparisons now include original EGCS, GCC 4.4 and
SGI IDO 4.1/5.2/6.0, IDO 5.3 C++ and MIPSpro 7.4.4. IDO 7.1's own C++ driver (NCC, from the same install) is an
explicit per-function N64 profile, `ido-7.1-ncc`, for C++ games whose float operand order only NCC keeps. GNU profiles have compile
and linked byte checks in an emulated Linux environment. All five SGI packs now
pass real C compile/link checks after license acceptance,
including early ECOFF conversion; the C++ pack also passes a class test. Physical
x86 Linux and WSL verification remain gaps. macOS
now has an optional shared local Linux runner, with real GNU compilation, engine
byte checks, export-style builds and cancellation verified on Apple Silicon.
Native original-toolchain Mac builds and automatic VM execution of arbitrary
imported-project builds remain gaps; see [Linux VM coverage](docs/linux-compiler-vm.md). Experimental SGI/GCC 4.4 profiles are
explicit selections, excluded from routine installed-compiler comparisons.

The website’s KMC GCC 2.7.2 demo compiles self-contained C to N64 assembly and ELF in a Web Worker.
It can compare a local reference object byte for byte. [Browser compiler build](site/tools/README.md)

Public N64 project builds can use a [local native MIPSpro 7.2.1 C++ frontend](tools/mipspro721/README.md)
on Apple Silicon, with the project’s QEMU runtime available as a fallback.

GCC 2.8.1 code generation can now be paired with original SN ASN64 2.56 through
an explicit compiler profile. Real macOS checks cover arithmetic, calls/data
relocations, floats, branches, and seven byte-exact functions from an isolated
retail-game sample. The new C-only profile uses the same compiler selection,
comparison, per-function settings and export paths. Physical Linux/WSL checks
remain outstanding. Shared instruction diffs expose encoding-only disagreements
hidden behind identical disassembly aliases without weakening the byte judge.

PS2 Sony EE-GCC 2.9 (991111), 2.96 and 3.2 now use the same optional macOS
Linux runner; SN Systems EE-GCC 2.95.2/2.95.3 use native Mac wibo. Installed SN packs
whose path contains spaces run from a private temporary copy; their old driver embeds
an unquoted self-relative include path, so symlinks alone cannot fix it. User-provided
kits remain in place and still need paths without whitespace for these old drivers;
an adapter that preserves in-place kit access remains planned. Original
compiler binaries and the linked byte judge are retained. Physical Intel Mac
verification remains planned; Apple Silicon checks use isolated homemade programs.
CodeWarrior PS2 2.3.3/3.0.1 also run through native Mac wibo after explicit
license acceptance. Both pass homemade-demo matching, C++ method and export checks
on Apple Silicon; physical Intel Mac and retail-game checks remain planned.

- Extend donor-based discovery to code in unmapped ROM regions, including N64 USO overlays. Decode and
  validate the original image and preserve each overlay's relocation and address scope before judging C.
  Extend merged-function recovery to ROM-to-ROM donors and processors with other boundary rules.

- Donor-assisted coverage review now previews exact function spans from same-ROM imported ELF projects.
  N64 reads bounded raw and Yay0 USO text sections. The review can add non-overlapping entries, while
  conflicts stay available for manual boundary review. Add relocation-aware location evidence, support
  more overlay formats, and rebuild the new banks from C on export.

- N64 ROM import now reads native symbol anchors in raw and Yay0-compressed USO text and
  recovers corroborated closed functions in separate banks. It needs no imported project.
  Matching uses the original loader symbol and kind for each text relocation and compares the
  pre-relocation bytes exactly. Exports compile matched C into raw or Yay0-compressed USO text,
  keeping the original relocation and data sections. Rebuilding private overlay data from C,
  translating public symbol names to USO aliases and supporting other overlay formats remain planned.
- Native UV modules now import into separate module-relative text banks. The loader's entry,
  local calls and relocated text pointers anchor function recovery. Exact pre-relocation bytes
  and section bindings gate rebuilding matched overlay text. Donor review for UV modules,
  module data rebuilds and functions without closed boundaries remain planned.
- Startup-registered N64 overlay directories now supply scoped banks for imports, including
  a reserved index between populated records. The directory and its loader establish the ROM
  bounds and shared RAM base. Rebuildable exports preserve each bank's ROM placement.
- Resident N64 directory copy loops now establish overlay ROM bounds and instruction-cache
  ranges. Banks that reuse a RAM range keep separate symbols and function boundaries.

## Decompkit public imports

A public N64 decomp checked by Decompkit manifests (`config/decompkit.toml`, a verifier instead of a per-file build)
now imports: `forks/decompkit.py` writes a `GNUmakefile` that gives each manifest unit its own object through the
project's verifier, and on an Apple Silicon Mac the build runs in the app's Linux image on its own Colima VM with
Rosetta (`forks/build_vm.py`), started by the app itself. What's left:
- Units compiled by SN GCC (through wibo) can't build on an Apple Silicon Mac: neither Rosetta nor QEMU runs wibo's
  32-bit code segments. They're measured as code with no source and named in the project's coverage notes. Run them
  on the Mac itself (wibo's macOS build, with the Linux object parser in the VM), or on an Intel or Linux machine.
- On a complete N64 game objdiff measured 93.8% where the project's verifier says 100%: splat's disassembly splits
  some functions the catalogue keeps whole (a `func_` at a label inside a catalogued function), and the project's
  hand-written assembly units have no C. Derive the references' function boundaries from the catalogue
  (`recomp_function_boundaries.toml`) and set the assembly units aside as assembly.
- The feature table below hasn't been run on such a project; audit it before claiming support.

## ROM-backed public imports

An imported public project without a matching build can use an existing exported ROM analysis as a local workspace. The selected game's SHA-1 must match the export's image directly; compressed analysis images are not supported yet. The public checkout stays separate and new matches remain in the local analysis. The N64 class and struct readers do not yet read these generated reference objects. A whole-game rebuild with those matches, portable save and reimport, and the remaining project features have not yet been verified for this workspace. Add those capabilities and audit the feature table on a real project before claiming them as supported. Setup retains and validates copied files across interruption and preserves the prepared workspace before measurement. Resuming target preparation and measurement still repeats those phases; add durable checkpoints for them.


These workspaces use the project engine with the ROM judge, so the ordinary public-decomp column below is not evidence that every feature has been checked here. An N64 scratch copy was used for the checks marked below; other MIPS platforms still need the same audit. A — is work to implement or verify before claiming support.

| ROM-backed public import feature | Status |
| :-- | :-- |
| Original image and function verification; claims, briefs, compile and match, machine drafts, Autopilot, header-aware redraft | ✓ N64 scratch copy |
| SDK assembly set aside, local fingerprints and twins pass, cross-game lookup, project map and re-measure | ✓ N64 scratch copy; cross-game match still needs a donor check |
| Drafting C++ methods, class recovery, struct layouts and debug-symbol briefs | — class and struct readers need the reference image adapter; audit methods and debug symbols |
| Compiler ranges, suggestions, survey and flag search | — expose and test the reference profiles through the project compiler tools |
| Joining and splitting code, assembly and agent verdicts, Check again, boundary reports | — audit each path against reference-backed units |
| Cross-game and regional matches, shared knowledge, permuter and polishing | — exercise actual matches and confirm the reference judge protects them |
| Names, saves and reopen, reimport, rebuildable export and rooms | — implement missing integration and verify the resulting project preserves matches |
| Setup progress | — retain reference preparation across interruption and resume verification without repeating completed checks |

## What works where

Polishing can ask helpers to check 64-bit PC compilation and repair casts between pointers and 32-bit integers.
ROM projects can use the built-in compiler check. A built-in check for project mode is planned. Until then,
helpers use the project's own 64-bit build where available.

Each feature and the platforms it covers today. A — is a gap: pick one up (the notes under the table say where to
start). Keep this table true when a feature ships or reaches another platform. Each column's code is its console's
folder, `src/decompnet/consoles/<id>/`; a new console adds a column (CONTRIBUTING.md, "Consoles").

| Feature | N64 | PS1 | PS2 | PS3 | PS4 | PSP | GBA | GameCube · Wii | Windows PC | Xbox | Xbox 360 | DS | Public decomps |
| :-- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Closest attempt under another compiler profile kept for the next worker | ✓ ROM | ✓ ROM | ✓ ROM | ✓ ROM | — project build owns the compiler | ✓ ROM | ✓ ROM | ✓ per-file compiler | ✓ per-file compiler and flags | ✓ as PC | ✓ per-file XDK copy | ✓ per-file compiler | — build owns the compiler |
| Loader/buffer tracing, named contracts and small wrappers | ✓ MIPS / named PI DMA | ✓ MIPS static | ✓ MIPS EE EABI | — | — | ✓ shared MIPS reader | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Controller-guided later-scene asset observation | ✓ N64 reference emulator | — | — | — | — | — | — | — | — | — | — | — | ✓ N64 forks with their game image |
| Automatic texture banks (CI4/CI8, mixed CI8 palettes, RGBA32, RGBA16 mipmaps, RNC 1/2 and byte-sum RNC banks, named four-block banks, embedded ZIP packs, textures loaded by uncompressed display lists, bounded indexed textures in compressed model archives, group-correlated inferred sprite palettes, emulator-observed display-list textures with uniquely matched ROM pixels, I64 images in a chunked-RNC filesystem, model textures in a deflated asset table, UVTX files in a UV FORM filesystem, a texture table of back-reference-packed textures with inferred widths, display-list textures and sprites in a table of relocatable VPK0 files, image packs and model bitmaps in a party-game series' main filesystem, FLA2-packed texture banks, zlib RGBA members with stored dimensions, named textures in Iain block archives, RDP textures in paired ROM resource directories; a fork's own splat image segments, JSON asset lists and sno texture sheets) | ✓ ROM | — native formats planned | — native formats planned | — | — | — native formats planned | ✓ ROM (`DPAK` pictures) | — image adapter | — image adapter | — | — | — image adapter | ✓ forks with the game file (N64 checked) |
| Audio browser, filters, sortable samples and explicit WAV preparation | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | ✓ ROM (GAX samples) | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Indexed dialogue scripts with scene and speaker browsing, verified voice playback and related cutscene scripts | ✓ ROM | — | — | — | — | — | — | — | — | — | — | — | — |
| Port settings menu (Tab or F1 in the game's window; recomp-ui's menu model when built: docs/PORTING.md) | ✓ SDL3 window; RT64 window (adapter ABI 4; drawn over a real game, key presses there not yet tried); browser build (web/settings.js); — Miyoo build | — | — | — | — | — | — | — | — | — | — | — | — |
| Port option: 60 fps (chosen in Porting > Port options; drawn between the game's frames at the screen's rate: docs/PORTING.md) | ✓ browser build (WebGL: vertices interpolated between two frames; software: frames blended) and SDL3 window (frames blended; Mac app, Steam Deck, Retroid); interpolating vertices in the window build and RT64 window, the browser-view app, Miyoo and Android: not yet. Built and tested with stubs; not yet run in a window or browser against a real game | — | — | — | — | — | — | — | — | — | — | — | — |
| Port options, graphics: internal resolution, aspect ratio, texture filtering, vsync, start in full screen (chosen in Porting > Port options; docs/PORTING.md) | ✓ browser build (resolution and texture filter in the WebGL renderer, aspect by CSS) and SDL3 window (aspect, vsync, full screen; Mac app, Steam Deck, Retroid); — resolution and texture filtering in the window (software renderer only), the browser-view app, Miyoo, Android. Built and tested with stubs and node; not yet run in a window or browser against a real game | — | — | — | — | — | — | — | — | — | — | — | — |
| Port option: splash screen (Original, a port card before the game's logos, or over them; a text card or the user's image; no third-party logos: docs/PORTING.md) | ✓ browser build, iPhone/iPad project and SDL3 window (Mac app, Steam Deck, Retroid); — ending the card when the game's own logos end (needs a dev boot recipe), the browser-view app, Miyoo, Android. Built and tested with stubs and node; not yet run in a window or browser against a real game | — | — | — | — | — | — | — | — | — | — | — | — |
| Port options, controllers: one gamepad per port (up to 4), remappable buttons (SDL gamecontrollerdb.txt natively), Rumble Pak through the game's own detection (docs/PORTING.md) | ✓ browser build and iPhone/iPad project (Gamepad API, `vibrationActuator`) and SDL3 window (Mac app, Steam Deck, Retroid; `SDL_RumbleGamepad`); — a rebinding screen that listens for a press, per-player mappings, the Controller Pak (memory card), the browser-view app, Miyoo, Android. Built and tested with stubs and node; not yet run with a real gamepad against a real game | — | — | — | — | — | — | — | — | — | — | — | — |
| Port inspector (F3 in the browser build: live watch of project symbols and struct fields, and the newest frame's display list; a release export leaves it out: docs/PORTING.md) | ✓ browser build (web/inspector.js; built and run in a browser: not yet); watch list edited in the Porting tab (struct fields from guess_struct) — window builds, Miyoo, Android, iOS | — | — | — | — | — | — | — | — | — | — | — | — |
| ELv9 sector extents, PATH keyframes and NCS command inspection | ✓ ROM | — | — | — | — | — | — | — | — | — | — | — | — |
| Texture gallery, filters and distinct address / loader reference links | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | ✓ ROM | — original image adapter | — original image adapter | — | — | — original image adapter | ✓ forks with the game file (N64 checked) |
| Native directory roles: animation, collision, placements, grid, sequences and demos | ✓ validated schema / linked records | — native formats planned | — native formats planned | — | — | — native formats planned | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Native ADPCM animation, linked textures and source-family I4 fonts | ✓ bounded native previews | — native formats planned | — native formats planned | — | — | — native formats planned | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Text/pointer record inspectors and PSF2 glyph atlas | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Model browser and automatic indexed geometry / local mesh wireframes (raw, RNC 1/2, EMsh in byte-sum RNC and RNX with linked effect textures, embedded ZIP, zlib packed vertex-cache commands, named Iain scene meshes, Fast3D local display lists, paired cartridge F3DEX2 lists) | ✓ ROM | — native formats planned | — native formats planned | — | — | — native formats planned | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| PD3V textures, static assemblies, linked scenery and glTF export | ✓ ROM | — native formats planned | — native formats planned | — | — | — native formats planned | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| B1 (including relocated and bit-packed controls, parallel tables and repeated cartridge-address records) / libmus PtrTablesV2 audio banks, table evidence and mono VADPCM/PCM16 previews | ✓ ROM | — native formats planned | — native formats planned | — | — | — native formats planned | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Native frame/palette/mip selection and explicit animation | ✓ ROM | — native formats planned | — native formats planned | — | — | — native formats planned | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Image, texture/palette and audio previews (including split libmus songs, sequenced effects and compressed multi-bank cartridge scores on N64) | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | ✓ ROM (`DPAK` pictures, palettes, GAX samples) | — original image adapter | — original image adapter | — | — | — original image adapter | ✓ forks with the game file (N64 checked) |
| Agent asset discovery, automatic checks, independent review and similar regions | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — original image adapter | — original image adapter | — | — | — original image adapter | — original image adapter |
| Indexed Eurocom EDL archives, texture, local-mesh and point-only previews, and companion resource tables | ✓ ROM | — | — | — | — | — | — | — | — | — | — | — | — |
| ROM Explorer: whole analysis image, references, clues and notes | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | ✓ ROM | — image adapter planned | — image adapter planned | — | — | — image adapter planned | ✓ forks with the game file (image and segments; no function references yet) |
| Automatic guarded-return diagnostic pairs | ✓ MIPS ROM | ✓ shared MIPS reader | ✓ shared MIPS reader | — | — | ✓ shared MIPS reader | — | — return-path reader | — return-path reader | — | — | — return-path reader | — immutable private diagnostics |
| Reviewed diagnostic-root deep lane | ✓ local ROM | ✓ shared ROM lane | ✓ shared ROM lane | — | — | ✓ shared ROM lane | — | — immutable file snapshot | — immutable file snapshot | — | — | — immutable file snapshot | — immutable file snapshot |
| Typed later-local reuse and bounded residual follow-ups | ✓ | ✓ | ✓ 32-bit scalars | — | — | ✓ | — | ✓ 32-bit scalars | ✓ 32-bit scalars | — | — | ✓ | ✓ by target ABI |
| Frozen multi-case exported-ROM repair CLI | ✓ MIPS | ✓ MIPS | ✓ MIPS | — | — | ✓ MIPS | — | — copied evaluator | — copied evaluator | — | — | — copied evaluator | — copied evaluator |
| Local register-chain and jump/delay-slot search hints | ✓ | ✓ | ✓ | — | — | ✓ | — | — reader planned | — reader planned | — | — | — reader planned | ✓ MIPS; other readers planned |
| Per-model pauses and bounded fresh-turn retry | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓; room model metadata falls back to worker |
| Targeted scalar scheduling repairs and experiment costs | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ |
| Resolve competing saved progress on pull from origin | ✓ portable save | ✓ portable save | ✓ portable save | ✓ portable save | — | ✓ portable save | ✓ portable save | — | — | — | — | — | — source-unit integration planned |
| Portable last-exact evidence | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ historical, own build |
| Stack slot layout diagnostics | ✓ | ✓ | ✓ | — | — | ✓ | — | — reader planned | — reader planned | — | — | — reader planned | — GUI adapter planned |
| Linked switch case diff and caller-backed matched return review | ✓ bounded MIPS ROM | ✓ shared MIPS conditions | ✓ shared MIPS conditions | — | — | ✓ shared MIPS conditions | — | — | — | — | — | — | — owned-build adapter planned |
| Callee stack-write diagnostics and floating-point initializer search | ✓ MIPS | ✓ shared MIPS conditions | ✓ shared MIPS conditions | — | — | ✓ shared MIPS conditions | — | — | — | — | — | — | ✓ MIPS floating-register diff only; caller stack-write adapter planned |
| Diff-gated deep source repairs | ✓ KMC, EGCS and selected IDO MIPS | ✓ shared MIPS conditions | ✓ shared MIPS conditions | — | — | ✓ shared MIPS conditions | — | — | — | — | — | — | — build evidence adapter planned |
| Learned repair sequences, scoped brief evidence and sweep rotation | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ build-scoped |
| Last-exact failed-recheck alerts | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ local judgments only |
| Public dtk SDK binary identification | — own corpus planned; local archives supported | — own corpus planned; local archives supported | — own corpus planned; local archives supported | — | — | — own corpus planned; local archives supported | — | ✓ built targets; direct evidence, advisory references | — own corpus planned; local archives supported | — | — | — own corpus planned; local archives supported | ✓ GameCube/Wii targets; other corpora planned |
| Status | recommended | beta | beta | beta | beta | beta | beta | beta | beta | beta | beta | beta | the project's own |
| Start from your own copy | ✓ bounded TLB boot-map recovery | ✓ | ✓ | ✓ decrypted EBOOT.ELF | ✓ decrypted ELF | ✓ unencrypted or decrypted program and modules (ISO, CSO, CHD) | ✓ ROM | ✓ | ✓ | ✓ default.xbe, .xiso or Redump .iso | ✓ XEX2, decrypted base image or disc image (Ghidra or a `functions.jsonl` map) | ✓ | fork by address |
| Called framed recovery inside dropped raw text | ✓ | ✓ | ✓ scalar MIPS | — | — | ✓ scalar MIPS | — | — build-owned adapter planned | — reader/build adapter planned | — | — | — ARM/build adapter planned | — own-build adapter planned |
| Judge | link · compare | link · compare | link · compare | link · compare | objdiff | link · compare | link · compare | objdiff | objdiff | objdiff | objdiff | objdiff | objdiff |
| Machine drafts (m2c, Ghidra for x86) | ✓ | ✓ | ✓ | — | ✓ Ghidra | ✓ | ✓ (m2c `gba-gcc-c`) | ✓ | ✓ Ghidra | ✓ Ghidra | ✓ Ghidra (PPC64) | — (no assembly to read) | by architecture |
| Draft cleanup stage (record views, gbi macros, m2c's byte steps, table cursors as indexes) | ✓ | ✓ m2c path | ✓ m2c path | — | — Ghidra drafts planned | ✓ m2c path | ✓ m2c path | ✓ m2c path | — Ghidra drafts planned | — Ghidra drafts planned | — Ghidra drafts planned | — (no assembly to read) | m2c drafts |
| Drafts from a close matched look-alike (`twin_drafts`) | ✓ | ✓ not run yet | ✓ not run yet | — | — | ✓ not run yet | — | — project-mode alignment planned | — project-mode alignment planned | — | — | — project-mode alignment planned | — |
| Matched neighbours in the brief and the skill's orient (callers, callees, file neighbours, shared globals, look-alikes, with their C; in the skill, also matched functions sharing the mismatched region's instruction shape, with their C there) | ✓ | ✓ not run yet | ✓ not run yet | — | — | ✓ not run yet | — | — no cross-references in project mode | — no cross-references in project mode | — | — | — no cross-references in project mode | — |
| Draft result type from the exits and callers (`draft_return_type`, on: the callers decide where the exits cannot; 5 better / 7 worse of 20 fires, 2 exact) | ✓ reader | ✓ reader | ✓ reader | — PPC reader planned | — | ✓ reader | — ARM reader planned | — PPC reader planned | — x86 reader planned | — x86 reader planned | — PPC reader planned | — ARM reader planned | — |
| Callers and the result type they show (`get_callers`, the brief's line, `callers.py`) | ✓ stored callees | ✓ not run yet | ✓ not run yet | — | — | ✓ not run yet | — ARM reader planned | — project callees not stored | — project callees not stored | — | — | — project callees not stored | — |
| Row-coverage ranking of combinations (`prove_chain.py --combine`, `pair_row_coverage`, off: measured no gain) | ✓ ROM | ✓ not run yet | ✓ not run yet | — | — | ✓ not run yet | — | — judge rows exist; project judge worker planned | — | — | — | — | — |
| Emulator call hints (`get_call_hints`, the brief's recorded-calls lines; draft candidates `draft_call_hints` off: measured no gain) | ✓ MIPS reader | — no emulator yet | — no emulator yet | — | — | — no emulator yet | — | — no emulator yet | — | — | — | — | — |
| Compile-tested draft refresh and saved diagnostics | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ m2c | ✓ Ghidra | — | — | — draft generator planned | ✓ supported draft generators |
| Initial callback, forwarded-argument and overlapping-frame recovery | ✓ bounded MIPS | ✓ bounded MIPS | ✓ bounded MIPS | — | — | ✓ bounded MIPS | — | — processor reader planned | — processor reader planned | — | — | — processor reader planned | ✓ MIPS C; other readers planned |
| Autopilot: free matches from drafts | ✓ | ✓ | ✓ | twins only | — | ✓ | ✓ (demo: 34 matches) | ✓ | ✓ exact drafts of tiny shapes (32-bit); Ghidra's made compilable | ✓ as PC | ✓ Ghidra drafts, not run on a game | twins only (no drafts yet) | — |
| SDK source repair candidates | ✓ N64 candidate judged; exact match pending | — console check pending | — console check pending | — console check pending | — object-judge adapter planned | — console check pending | — console check pending | — object-judge adapter planned | — object-judge adapter planned | — object-judge adapter planned | — object-judge adapter planned | — object-judge adapter planned | — object-judge adapter planned |
| Drafts follow the header (and, in ROM mode, matched callees' own prototypes), made in the background; `redraft` | ✓ | ✓ | ✓ | — | — | ✓ | ✓ (m2c and `redraft`) | — | ✓ Ghidra's; Ghidra reads the project's own types for the globals declared with them, not run on a game yet | ✓ Ghidra's, with the project's types as PC's, not run on a game yet | — Ghidra drafts fit the declaration; `redraft` not checked | — | ✓ ROM-backed MIPS; — other public builds |
| C++ methods drafted as `Class::method` | ✓ | ✓ | ✓ | — | — | ✓ | — | — | ✓ (RTTI, and classes from the vtables constructors store) | ✓ (RTTI, vtables) | — no RTTI reader for PPC64 yet | — | — |
| Twins: free matches from identical code | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ (ran; no pairs in demo) | ✓ | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |
| Resumable source/profile queue and explicit assembly reconsideration | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — owned-build adapter planned | — owned-build adapter planned | — | — | — owned-build adapter planned | — owned-build adapter planned |
| Supplied assembly code/data verification | ✓ ROM driver | ✓ ROM driver | ✓ ROM driver | — | — | ✓ ROM driver | — | — own build adapter planned | — own build adapter planned | — | — | — own build adapter planned | — own build adapter planned |
| Indexed SDK object assembly proof | ✓ MIPS ROM | ✓ MIPS ROM | ✓ MIPS ROM | — | — | ✓ MIPS ROM | — | — owned-build adapter planned | — owned-build adapter planned | — | — | — owned-build adapter planned | — owned-build adapter planned |
| Library C that library detection finds set aside (opt-in, Libraries for this game; linked when your SDK has it) | ✓ MIPS ROM, built-in ultralib table; port glue and replaced, and n_audio (no public source) | ✓ MIPS ROM | ✓ MIPS ROM | — | — | ✓ MIPS ROM | — | — owned-build adapter planned | — owned-build adapter planned | — | — | — owned-build adapter planned | — owned-build adapter planned |
| Built-in exact SDK assembly detection before claims | ✓ exact libultra bodies | — pack planned | — pack planned | — | — | — pack planned | — | — pack planned | — pack planned | — | — | — pack planned | ✓ N64 self-contained ELF references and validated makerom entry relocations; other packs planned |
| Exact C / verified source assembly / verified SDK assembly / other assembly / open counts | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ counts | ✓ counts | — | — | ✓ counts | ✓ counts |
| Local mapped source preparation | ✓ | ✓ | ✓ | — | — | ✓ | — | body only¹ | body only¹ | — | — | body only¹ | body only¹ |
| Verified neighbour context hypotheses and separate body/header bundles | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — own build adapter planned | — own build adapter planned | — | — | — own build adapter planned | — own build adapter planned |
| Bounded flag preflight before long search | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — own build | — own build | — | — | — own build | — own build |
| Existing-record structure-return / typed inline-setter hypotheses | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ C shapes | ✓ C shapes | — | — | ✓ C shapes | by supported C architecture |
| Separate function and export-layout checks | ✓ MIPS ROM | ✓ MIPS ROM | ✓ MIPS ROM | — | — | ✓ MIPS ROM | — | — own build | — own build | — | — | — own build | — own build |
| Consumed-constant forward switch repair | ✓ proven C32 GCC ROM profiles | — real-profile validation planned | — invocation/validation planned | — | — | — invocation/validation planned | — | — external invocation proof planned | — external invocation proof planned | — | — | — external invocation proof planned | — external invocation proof planned |
| Branch integer-one staging / measured loop combinations | ✓ proven C32 / known frame | — profile validation planned | — profile validation planned | — | — | — profile validation planned | — | — frame/invocation proof planned | — frame/invocation proof planned | — | — | — frame/invocation proof planned | MIPS known-frame lane; invocation/other frame proof planned |
| Permuter on near misses | ✓ | ✓ | ✓ | ✓ | — | ✓ | — | ✓ | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |
| Deep permuter in the cloud (`offload_worker.py`, docs/PERMUTER_OFFLOAD.md: a share of the queue on rented CPU, judged again here) | ✓ ROM pack, unchecked on a real host | ✓ ROM pack, unchecked | ✓ ROM pack, unchecked | ✓ ROM pack, unchecked | — packs are ROM-only | ✓ ROM pack, unchecked | ✓ ROM pack, unchecked | — packs are ROM-only | — packs are ROM-only | — packs are ROM-only | — packs are ROM-only | — packs are ROM-only | — packs are ROM-only |
|Lend idle computers of yours over a tailnet (`app/lend.py`, docs/HOSTED.md: pairing codes, a Lend computers panel; Deep Permuter pair and two-move search batches only)| ✓ ROM pack, unchecked on two real computers | ✓ ROM pack, unchecked on two real computers | ✓ ROM pack, unchecked on two real computers | ✓ ROM pack, unchecked on two real computers | — packs are ROM-only; a stateless unit judge for project mode is planned | ✓ ROM pack, unchecked on two real computers | ✓ ROM pack, unchecked on two real computers | — packs are ROM-only; a stateless unit judge for project mode is planned | — packs are ROM-only; a stateless unit judge for project mode is planned | — packs are ROM-only; a stateless unit judge for project mode is planned | — packs are ROM-only; a stateless unit judge for project mode is planned | — packs are ROM-only; a stateless unit judge for project mode is planned | — packs are ROM-only; a stateless unit judge for project mode is planned |
| Experimental CPU constant ranking in Deep Permuter | ✓ MIPS pairs | ✓ MIPS pairs | ✓ MIPS pairs | — | — | ✓ MIPS pairs | — | — | — | — | — | — | ✓ with MIPS target bytes |
| Agents read compiler passes and allocation priorities (`compiler_passes`) | ✓ GCC; IDO (static recompilation): ugen's assembly before as1, and uopt's allocation table with the IDO allocation listing tool (ucode —: binary, no reader) | — GCC unchecked | — GCC unchecked | — | — | — GCC unchecked | — | — Metrowerks prints none | — MSVC prints none | — | — | — | — own build |
| Agents read a pass function from the compiler's installed source (`compiler_source`) | ✓ GCC, checked on KMC 2.7.2 (IDO —: no source) | ✓ GCC with a pinned source, unchecked | ✓ GCC with a pinned source, unchecked | — unchecked | — unchecked | ✓ GCC with a pinned source, unchecked | — unchecked | — Metrowerks has no source | — MSVC has no source | — MSVC has no source | — MSVC has no source | — Metrowerks has no source | ✓ GCC with a pinned source, unchecked |
| Agents grid statement orders, edit combinations and marked grids up to 2000 with the exact judge (`score_permutations`) | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — judge worker is ROM-only | — judge worker is ROM-only | — | — | — judge worker is ROM-only | — judge worker is ROM-only |
| Agents run a bounded greedy chain of repair families (`prove_chain`) | ✓ ROM | ✓ ROM | ✓ ROM | — | — | ✓ ROM | — | — judge worker is ROM-only | — judge worker is ROM-only | — | — | — judge worker is ROM-only | — judge worker is ROM-only |
| Agents search the recorded matching evidence by symptom (`search_learnings`) | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout |
| A function's brief names the recorded evidence that fits it (compiler, code shapes, last diff; `learnings_relevance`) | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout | ✓ checkout |
| Hand-written assembly set aside | ✓ | ✓ | ✓ | ✓ (`sc` stubs) | — | ✓ | ✓ (`_call_via` helpers, `svc`/`swi` stubs) | ✓ | Visual C++'s exception-handling stubs (64-bit: the funclets its exception data names) | Visual C++'s exception-handling stubs | — no PPC64 `asm_reason` yet | BIOS call stubs, pieces of functions | MIPS, PowerPC, ARM's BIOS stubs and pieces of functions |
| Source splitting (`split_file`) | — | — | — | — | — | — | — | ✓ | ✓ | ✓ | — no `split_source` yet | ✓ | by project |
| Pieces of functions joined to their function | — | — | — | — | — | — | — | — | ✓ (`scratch.merge_pieces`; 64-bit: .pdata's extents, none to join) | ✓ (`scratch.merge_pieces`) | — no `join_functions` yet | ✓ (`recover.merge_pieces`) | — |
| Agents' verdict "no C makes this" (3 agents of 2 models: set aside, red in the map) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |
| Check again (and before helpers start, once after each update) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | partly: code no C makes set aside; no new analysis yet | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |
| Kernel stubs set aside and named | — | set aside (BIOS calls) | ✓ | ✓ import stubs (NIDs) and `sc` calls | — | set aside, named by library and NID | set aside (BIOS calls) | — | ✓ import thunks | ✓ import thunks, named from the kernel export list | ✓ import thunks left out of leaf functions | — (BIOS calls set aside, not named) | — |
| Reviewed existing raw-tail recovery (local ROM) | ✓ | ✓ | ✓ (scalar decoder) | — | — | ✓ | — | — | — | — | — | — | — |
| Derived incomplete state / raw coverage / completion audit | ✓ | ✓ | ✓ (scalar decoder) | — | — | ✓ | — | — | — | — | — | — | — |
| Read-only gap/pointer/interior audit / incomplete-target warnings | ✓ | ✓ | ✓ (scalar decoder) | — | — | ✓ | — | — | — | — | — | — | — |
| Runtime corroboration of scoped coverage leads | ✓ N64 ROM, sampled | — runtime adapter | — runtime adapter | — runtime adapter | — | — runtime adapter | — runtime adapter | — runtime adapter | — runtime adapter | — runtime adapter | — | — runtime adapter | — runtime adapter |
| Recover closed, directly called execution-backed audit entries | ✓ N64 ROM, staged | — runtime adapter | — runtime adapter | — runtime adapter | — project adapter | — runtime adapter | — runtime adapter | — project adapter | — project adapter | — runtime adapter | — | — project adapter | — project adapter |
| Guarded jump-table / local callback-consumer audit (scalar MIPS ROM) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | — | — | — | — |
| Saved code-audit decisions and evidence (local) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | — | — | — | — |
| Called whole-gap recovery (conservative import rule) | ✓ | — | — | — | — | — | — | — | — | — | — | — | — |
| Matching-only ELF32 entry extraction for scattered pools (ROM export) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | — | — | — | — |
| Closed-body recovery throughout verified loader banks | ✓ | — | — | — | — | — | — | — | — | — | — | — | — |
| Gap recovery between code on one mapping: built pointers, leaves, switches (import) | ✓ | — | — | — | — | — | — | — | — | — | — | — | — |
| Function entries seen running in Play, taken by the next import | ✓ | — | — | — | — | — | — | — | — | — | — | — | — |
| Automatic proven framed/leaf boundary repair on import/reimport | ✓ | ✓ | ✓ (scalar decoder) | — | — | ✓ | — | — | — | — | — | — | — |
| Automatic start/end fixes the bytes prove (`entry_fixes`, import and Check again, undoable) | ✓ | ✓ shared MIPS path, not yet run on a game | ✓ shared MIPS path, not yet run on a game | — | — | ✓ shared MIPS path, not yet run on a game | — | — | — | — | — | — | — |
| Guided boundary repair and advisory agent investigation (local mapped ROM) | ✓ | ✓ | ✓ (scalar decoder) | — | — | ✓ | — | — | — | — | — | — | — |
| Function-end reports (`report_boundary`) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ (2-byte boundaries) | — | ✓ (agents agree, the rebuild checks) | ✓ | ✓ shared, not run on a game | — | — |
| Agents propose setting a function aside (assembly or SDK code); you approve or dismiss it, undoable (`propose_change`) | ✓ | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game | — | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game | ✓ shared, not run on a game | ✓ shared code, not yet run on a game | ✓ shared code, not yet run on a game |
| Agents propose boundary changes, including stray words between two functions (`split_gap`); you approve, undoable | ✓ | ✓ shared MIPS path, not yet run on a game | ✓ shared MIPS path, not yet run on a game | — | — | ✓ shared MIPS path, not yet run on a game | — | — boundary repairs are mapped MIPS ROM only | — boundary repairs are mapped MIPS ROM only | — | — | — boundary repairs are mapped MIPS ROM only | — the project's build decides extents |
| Your own compiler (Setup: another build of one it has) | ✓ | ✓ | ✓ | ✓ your SDK | — | ✓ | ✓ | — | ✓ your Visual C++ (x86 and x64 copies): 32-bit and 64-bit games the pack's build doesn't match exactly | ✓ your XDK | ✓ your XDK (one or several copies), under wine | — | the project's own build |
| Compiler ranges and suggestions | ✓ | ✓ | ✓ | ✓ (ps3dev GCC, your SDK's) | — | ✓ | ✓ per function or address range (agbcc, old_agbcc, agbcc_arm, agbcp for C++) | from scratch: per source file (`try_compiler`, Settings); else the project's build | per source file (`try_compiler`, Settings) | per source file (`try_compiler`, Settings): Visual C++ 7.0 / 7.1, your XDK's own | per source file (`try_compiler`, Settings): your XDK copies, ranked by the XDK survey | from scratch: per source file (`try_compiler`, Settings); else the project's build | the project's build |
| Verified cleanup of rare compiler profiles | ✓ ROM mode | ✓ ROM mode | ✓ ROM mode | — | — | ✓ ROM mode | — | — | — | — | — | — | — |
| Deep Permuter detects a near-match's compiler (`profile_detection`: its saved C under every installed profile, matched neighbours, the compiler map, code habits; told and tried first) | ✓ demo; copies of three real games | ✓ shared ROM path, unchecked | ✓ shared ROM path, unchecked | ✓ judge and neighbours, unchecked (code habits: MIPS only) | — | ✓ shared ROM path, unchecked | — | — per-file compilers: planned | — per-file compilers: planned | — per-file compilers: planned | — | — per-file compilers: planned | — the project's build |
| Profile probe: the few per-function profiles an open function's target points to (`-mfp32`, `-G8`, SN 2.7.2's builds (also for a KMC function that releases its frame before `jr ra; nop`), the 0001 + 0004-assembler pack for any `ldc1` target, KMC for libultra, the profile most matched neighbours use, the project's most used per-function profiles, `-fforce-addr` for a target that reads offsets off a held symbol address, an IDO project's own flags with `-g3` for a function moved to another compiler), a static helper of an SGI library file in one `-O3` unit with its matched or published callers, and an open library function with no such caller as each same-sized function of its detected neighbours' ultralib file at the file's own level (N64, `library_units.py`), the SDK sample audio manager's DMA callback written with the target's own symbols as a starting source (N64, `sdk_sample.py`; other consoles: planned when one has a copied sample), and every other -O level of the function's compiler (for the saved C and the machine draft, a clearly closer level then repaired by the Deep Permuter), judged once per saved C by the Deep Permuter and the autopilot's saved-source pass, an exact pair applied for that function only, and the neighbours' profile adopted for that function only when its saved C scores strictly better under it (`profile_probe.adopt_neighbours`, never a range) | ✓ demo; the rules from ~1,000 hand matches of one SN 2.8.1 game | ✓ flag and neighbour rules (`-G`), unchecked | ✓ flag and neighbour rules (`-G`), unchecked | ✓ flag and neighbour rules, unchecked | — | ✓ flag and neighbour rules, unchecked | ✓ -O levels and neighbour rules, unchecked | — per-file compilers: planned | — per-file compilers: planned | — per-file compilers: planned | — | — per-file compilers: planned | — the project's build |
| Drafts under other profiles: after the background drafts, each open function's stored draft, a fresh draft and its saved C judged under its own flags with `-g` (old GCC only, however far the C is; repaired there too where the target shows `-g`'s marks) and under the profiles the project's matched functions use, the most used and its matched neighbours' (and the other `-mfp` flag where the target's float registers point to it), the compiler comparison's best profile for a function far from matching first and those functions before the rest (`comparison_leads`), an exact pair applied for that function only, the closest kept as its closest attempt (`profile_drafts`) | ✓ demo, `-mfp32`/`-mfp64` variants | ✓ shared ROM path, unchecked (no demo compiler here) | ✓ shared ROM path, unchecked | — no machine drafts: m2c can't read its code | — the project's build | ✓ shared ROM path, unchecked | ✓ shared ROM path, unchecked | — per-file compilers: planned | — per-file compilers: planned | — per-file compilers: planned | — | — per-file compilers: planned | — the project's build |
| Drafts at the neighbours' optimisation level: a function far from matching (best score ≥ 5 per instruction, or none; never one at ≤ 100), or whose draft judged at that level already beats its best, whose nearest 12 matched neighbours with its toolchain mostly (≥ 6 and ≥ 2/3, neighbours matched under the default with no profile of their own counting for neither level) share another level gets its own flags at that level judged first for its drafts and saved C, the closest repaired under that level (bounded), an exact one applied for that function only, and a brief line (`neighbour_levels`) | ✓ unit tests; shared ROM path | ✓ shared ROM path, unchecked (no demo compiler here) | ✓ shared ROM path, unchecked | — no machine drafts: m2c can't read its code | — the project's build | ✓ shared ROM path, unchecked | ✓ shared ROM path, unchecked | — per-file compilers: planned (Neighbour-level drafts in project mode) | — per-file compilers: planned (Neighbour-level drafts in project mode) | — per-file compilers: planned (Neighbour-level drafts in project mode) | — | — per-file compilers: planned (Neighbour-level drafts in project mode) | — the project's build |
| Repair rules learnt from the Deep Permuter's matches (`mined_rules`): a statement-sized change that made two different matches becomes a rule, tried first on other functions (C only) | ✓ unit tests; extraction measured on saved matches | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, unchecked | ✓ shared, not run on a game | ✓ shared, unchecked | ✓ shared, unchecked |
| Flag search (`search_flags`) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ demo (agbcc's own list) | — (the project's flags only) | per source file: every Visual C++ flag that changes code, by version (`consoles/pc/clflags.py`), swept or named (`flags=`) | per source file (the PC's catalogue) | — not checked | — (the project's flags only) | the project's build |
| Installed-compiler comparison (Settings and the function page: Find better compiler settings) | ✓ ROM | ✓ ROM | ✓ ROM | ✓ ROM, unchecked | — project mode: planned | ✓ ROM, unchecked | ✓ demo | — project mode: planned | — project mode: planned | — project mode: planned | — | — project mode: planned | — the project's build |
| Compiler map and the judge's survey | ✓ | ✓ | ✓ | — | — | ✓ | ✓ matches and the judge (no code habits: MIPS only) | ✓ from scratch: per source file (its own compilers, nearest first); else the project's build | ✓ per source file, Rich header | the XDK build's compiler (no Rich header: one per game) | the XDK survey (one compiler per game by default) | ✓ from scratch: per source file (its own compilers, nearest first); else the project's build | — |
| Range checks: a range applies after its neighbours confirm it | ✓ | ✓ | ✓ | — | — | ✓ | ✓ shared path, not run on real neighbours | ✓ from scratch: per source file; else the project's build | ✓ over source files | ✓ | — not checked | ✓ from scratch: per source file; else the project's build | — |
| C++ classes from the code (`get_class`) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | ✓ (named by RTTI where the program has it) | ✓ (RTTI where the program has it) | — no RTTI reader for PPC64 yet | — | — |
| Struct layouts from loads and stores (`guess_struct`) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | ✓ | ✓ | — no PPC64 field reader yet | — | — |
| The game's own debug symbols: names, types, prototypes | — | — | ✓ symbol table, STABS, DWARF 1; the compiler of each object file | names (types and prototypes: —) | — | ✓ symbol table, DWARF 1 | — | — | ✓ PDB (Visual C++ 6.0's PDB 2.0, MSF 7.00), linker map, COFF symbols (64-bit games': untested) | — (an XBE has none) | — not read yet | — | — |
| Twins across your games | ✓ (also under the donor's profile) | ✓ (also under the donor's profile) | ✓ (also under the donor's profile) | ✓ | — | ✓ | — | ✓ (between project-mode games; not run on two GameCube games yet; — donor's profile) | ✓ (between PC projects; — donor's profile) | ✓ (as PC's; not run on two Xbox games yet) | ✓ shared, not run on a game | ✓ (between project-mode games; not run on two DS games yet; — donor's profile) | — |
| Cross-game C++ constructor entry replay | ✓ N64 overlays; — main ROM | — | — | — | — | — | — | — | — | — | — | — | — owned builds planned |
| Cross-game switch-label recovery | ✓ N64 overlays; — main ROM | — | — | — | — | — | — | — | — | — | — | — | — owned builds planned |
| Find imported donor code inside a merged function during manual search | ✓ MIPS ROM target | ✓ shared MIPS path | ✓ shared MIPS path | ✓ shared MIPS path | — separate owned build | ✓ shared MIPS path | — ARM/Thumb boundary reader planned | — separate owned build | — separate owned build | — separate owned build | — | — separate owned build | ✓ verified ELF donor to MIPS ROM |
| Preview and add exact same-ROM donor code | ✓ mapped raw and USO text | — image adapter planned | — image adapter planned | — image adapter planned | — separate build | — image adapter planned | — image adapter planned | — separate build | — separate build | — separate build | — | — separate build | ✓ ELF donor for supported ROM destinations |
| Named Claude accounts, assigned per helper; recorded usage per account | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Grouped ROM variants: selector, identities, checked shared C and single-repository export | ✓ demo + two real releases verified | — adapter validation pending | — adapter validation pending | — | — | — adapter validation pending | — | — object adapter planned | — object adapter planned | — | — | — object adapter planned | — object adapter planned |
| Other releases of a game: found, paired, names, header types and code brought over | ✓ | — not yet run | — not yet run | — | — | — not yet run | — | — object pairing planned | — object pairing planned | — | — | — object pairing planned | — object pairing planned |
| Automatic attempts from similar verified C | ✓ (ROM) | ✓ (ROM) | ✓ (ROM) | — | — | ✓ (ROM) | — | — | — | — | — | — | — |
| Look-alikes in a game get a match's C at once, with its compiler profile and the target's constants (`lookalike_profiles`) | ✓ (ROM) | ✓ (ROM) not run yet | ✓ (ROM) not run yet | — | — | ✓ (ROM) not run yet | — | — no per-function profiles in project mode | — no per-function profiles in project mode | — | — | — no per-function profiles in project mode | — |
| Bounded automatic reuse, tiny templates and local SDK C | ✓ (ROM) | ✓ (ROM) | ✓ (ROM) | — | — | ✓ (ROM) | — | — | — | — | — | — | — |
| Shared knowledge (two models agree) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |
| Tidy each source file once it's polished (shared types in one header, names, dead declarations) | — | — | — | — | — | — | — | ✓ | ✓ | ✓ | — needs `rename_symbol` | ✓ | ✓ |
| A later exact source replaces a matched one (previous kept in history) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |
| Polish matched code (still matching) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | — needs `rename_symbol` | ✓ | ✓ |
| Dead-looking code tagged, never rejected (matches a target instruction / steering only), in briefs and polishing | ✓ | ✓ shared path | ✓ shared path | ✓ shared path | — | ✓ shared path | ✓ shared path | in-session parents only | in-session parents only | in-session parents only | — | in-session parents only | in-session parents only |
| Per-game portability checklist for polishing | ✓ | ✓ | ✓ | ✓ | — polishing support pending | ✓ | ✓ | ✓ | ✓ | ✓ | — needs `rename_symbol` | ✓ | ✓ |
| Small polish plans, prepared evidence and verified identical-helper reuse | ✓ shared path | ✓ shared path | ✓ shared path | — | — | ✓ shared path | — | ✓ shared path | ✓ shared path | — | — | ✓ shared path | ✓ shared path |
| Real names for the game's symbols (`rename_symbol`) | ✓ | ✓ | ✓ | ✓ | ✓ functions | ✓ | ✓ | ✓ | ✓ | ✓ | — no `rename_symbol` yet | ✓ | dtk and ds-decomp projects |
| Globals tab: the game's data symbols beside their `D_` address names, with a Type column (agents' `set_global_type`; emulator stores) | ✓ | ✓ shared path | ✓ shared path | — | — | ✓ shared path | ✓ shared path | — | — | — | — | — | — |
| Save and restore (`progress/`, Open a saved project); remember each project's save destination | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | partly: the project's git, best attempts saved; Open a saved project on the project folder (an older edition's too) copies it with them | partly: the project's git, best attempts saved; Open a saved project on the project folder (an older edition's too) copies it with them | the project's git; best attempts saved; the PE view made again from your XBE or disc | the project folder (no git repository: a reimport is taken back from a snapshot); not checked | partly: the project's git, best attempts saved; Open a saved project on the project folder (an older edition's too) copies it with them | the project's git; best attempts saved |
| Pull requests of the synced GitHub repository: list, merge, resolve conflicting progress saves | ✓ list, merge, resolve (a git fixture shaped like a contributor save) | list, merge, resolve a progress save (shared code; not run on a real repository) | list, merge, resolve a progress save (shared code; not run on a real repository) | list, merge, resolve a progress save (shared code; not run on a real repository) | list, merge, resolve a progress save (shared code; not run on a real repository) | list, merge, resolve a progress save (shared code; not run on a real repository) | list, merge, resolve a progress save (shared code; not run on a real repository) | list and merge; — Resolve conflicts: contributors send source, not a `progress/` save | list and merge; — Resolve conflicts: contributors send source, not a `progress/` save | list and merge; — Resolve conflicts: contributors send source, not a `progress/` save | list and merge; — Resolve conflicts: contributors send source, not a `progress/` save | list and merge; — Resolve conflicts: contributors send source, not a `progress/` save | list and merge; — Resolve conflicts: contributors send source, not a `progress/` save |
| Pause and resume automatic rechecks of saved matches | ✓ ROM | ✓ ROM | ✓ ROM | ✓ ROM | — | ✓ ROM | ✓ ROM | — uses project build | — uses project build | — uses project build | — | — uses project build | — uses project build |
| Saved README preserves notes, with completion bar and function map | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | — not checked | ✓ | ✓ |
| Reimport: a new split, matched work kept (Settings) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | — | ✓ (Ghidra again, the newest rules) | ✓ | ✓ functions found again, every match kept | — | — |
| Rebuildable export (ROM modes also create a verified local Git repository on new import) | ✓ | ✓ | ✓ | — | — | ✓ | ✓ | the project | the project (`ninja rebuild`) | the project (`ninja rebuild` writes your default.xbe back, byte for byte) | — not checked | the project | the project |
| Set up as a project folder (import checkbox or Export panel; guessed `units.json`; edits to `src/<segment>/<function>.c` judged by the ROM judge on Refresh) | ✓ demo: 14 of 16 files found | ✓ demo: 1 of 18 files found (no padding between objects) | ✓ demo: 1 of 18 files found (functions padded like files) | — | — | — offered; demo not run (no PSP compiler build for Apple Silicon) | — | the project | the project | — | — | the project | the project |
| The reversing emulator for agents (`watch_in_emulator`: which code writes an address, what a function is called with, on the user's ROM) | ✓ mupenRE (Linux, macOS) | — no emulator pinned yet | — no emulator pinned yet | — | — | — no emulator pinned yet | — | — no emulator pinned yet | — no emulator pinned yet | — | — | — no emulator pinned yet | — no ROM to run |
| Function trace: which functions run in each scene (Porting, Function trace: a "Runs at" column and scene filter in the function list, a line in each brief, `get_function_trace`) | ✓ mupenRE (Linux, macOS) | — needs a PS1 emulator with breakpoints | — needs a PS2 emulator with breakpoints | — | — | — needs a PSP emulator with breakpoints | — | — needs a GameCube/Wii emulator with breakpoints | — needs a way to run the program with a break on each function | — | — | — | — no ROM to run |
| Code the game loads, found by running it (import and Reimport, consoles/n64/loaded_code.py) | ✓ when mupenRE is installed | — no emulator pinned yet | — no emulator pinned yet | — | — | — no emulator pinned yet | — | — no emulator pinned yet | — no emulator pinned yet | — | — | — no emulator pinned yet | — no ROM to run |
| Static recompile (N64Recomp, docs/N64RECOMP.md phase 0) | ✓ N64Recomp (Linux, macOS; bounded native-crash isolation, explicit stubs) | — no recompiler pinned | — no recompiler pinned | — | — | — no recompiler pinned | — | — no recompiler pinned | — no recompiler pinned | — | — | — no recompiler pinned | — no ROM to recompile |
| Behaviour checked against the original (`compare_behaviour`, docs/N64RECOMP.md phase 1) | ✓ (recorded in mupenRE, run through N64Recomp's C and the WebAssembly port's) | — no emulator or recompiler yet | — no emulator or recompiler yet | — | — | — no emulator or recompiler yet | — | — no emulator or recompiler yet | — no emulator or recompiler yet | — | — | — no emulator or recompiler yet | — no ROM to run |
| Pictures checked against the console (Check pictures, Porting tab: both sides drawn from RAM by the port's renderer) | ✓ (mupenRE writes the console's RAM at each graphics task; the port starts from the console's save and replays its pacing) | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet |
| Dev boot: the port starts in gameplay, skipping menus (Porting tab, Dev boot: an agent records a recipe judged by a run)  | ✓ (recipe in port/dev-boot.json, read by the host; accepted only when a run reaches gameplay and one without it does not) | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet | — no port host yet |
| State checked against the console (Check state, Porting tab: the first frame, struct and field that differ, `port/state_log.py`) | ✓ (the structs you name read from the console's and the port's RAM at the same frames, fields from the recovered layouts) | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet |
| Sound checked against the console (Check sound, Porting tab: the first quarter second where loudness, silence, spectrum, clipping, sample rate or start differs, with both clips to hear, `port/sound_compare.py`) | ✓ (mupenRE's audio plugin and the port host's `PORT_AUDIO_LOG` log each buffer with its retrace) | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet | — no emulator yet |
| Open-candidate behavior checks (`compare_candidate_behaviour`) | ✓ (sampled emulator calls against a disposable candidate port) | — no recorded-call harness | — no recorded-call harness | — | — | — no recorded-call harness | — | — no recorded-call harness | — no recorded-call harness | — no recorded-call harness | — no recorded-call harness | — no ROM to run |
|Scan for rendering faults (Porting tab, `port/render_scan.py`: the port's frames searched for static, flat colour, streaked textures and half-drawn frames)| ✓ (the native port run headless with a scripted controller; its findings name the graphics task for `n64_frame_compare.py`)| — no native port yet| — no native port yet| — no native port yet| — no native port yet| — no native port yet| — no native port yet| — no native port yet| — no native port yet| — no native port yet| — | — no ROM to run |
| Port readiness report (docs/PORTING.md, phase 0) | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available | ✓ shared, not run on a game | ✓ shared ROM/project report; kit where available | ✓ shared ROM/project report; kit where available |
| Data in C, judged by bytes (`compile_data`, docs/PORTING.md phase 1) | ✓ (data after the last code segment, `.bss`; Start agents → Write data as C) | — no `bss_start` reader | — no `bss_start` reader | — | — | — no `bss_start` reader | — | — project mode: data is in the project's sources | — project mode | — | — | — project mode | — |
| The game's C compiled for a PC (Porting → Compile for PC, docs/PORTING.md phase 3) | ✓ (pinned Zig's clang, 64-bit x86 Linux target; nothing linked yet) | — no port kit yet | — no port kit yet | — | — | — no port kit yet | — | — project mode not read yet | — project mode not read yet | — | — | — project mode not read yet | — |
| The ROM's data as the kit's extractor config (Porting → Write asset map, docs/PORTING.md phase 2) | ✓ (Torch YAML, one BLOB per resource; typed textures and display lists not yet) | — no port kit yet | — no port kit yet | — | — | — no port kit yet | — | — project mode not read yet | — project mode not read yet | — | — | — project mode not read yet | — |
| The ROM's data extracted and checked (Porting → Extract with Torch) | ✓ macOS and Linux (Torch built from pinned source with pinned CMake); — Windows: Torch's MSVC build isn't driven yet | — no port kit yet | — no port kit yet | — | — | — no port kit yet | — | — project mode not read yet | — project mode not read yet | — | — | — project mode not read yet | — |
| What stops the C linking for a PC (Porting, from Compile for PC's objects, docs/PORTING.md phase 3) | ✓ (undefined and twice-defined symbols, sorted by what fixes each; nothing linked yet) | — no port kit yet | — no port kit yet | — | — | — no port kit yet | — | — project mode not read yet | — project mode not read yet | — | — | — project mode not read yet | — |
| Port fixes judged twice (Start agents → Fix C for the PC, `fix_for_pc`, docs/PORTING.md phase 4) | ✓ (console match by the function judge, PC build by the pinned Zig's clang) | — no port kit yet | — no port kit yet | — | — | — no port kit yet | — | — project mode not read yet | — project mode not read yet | — | — | — project mode not read yet | — |
| Port: a native build of a finished game (docs/PORTING.md) | — planned: libultraship, Torch | — planned: PsyCross | — | — | — | — | — | — | — | — | — | — | — |
| RT64 compatibility Play (Porting → N64ModernRuntime) | ✓ macOS preview, verified on a partial demo; — retail validation, exports and other systems | — | — | — | — | — | — | — | — | — | — | — | — |
| iPhone/iPad Xcode export (Porting; offline browser port, touch controls; device playthrough pending) | ✓ wrapper compiles; packaging and input tested | — no browser port kit | — no browser port kit | — | — | — no browser port kit | — | — project mode not read yet | — project mode not read yet | — project mode not read yet | — | — project mode not read yet | — project mode not read yet |
| Verified Git export sync (explicit Settings action) | build.json export | shared export adapter | shared export adapter | — | — | shared export adapter | — | source already in checkout | source already in checkout | — | — | source already in checkout | source already in checkout |
| Commit and push bound portable progress | ✓ | ✓ | ✓ | — | — | ✓ | — | — own checkout UI planned | — own checkout UI planned | — | — | — own checkout UI planned | — own checkout UI planned |
| Create full verified rebuildable repository with nested app progress | ✓ | ✓ | ✓ | — | — | ✓ | — | — source checkout setup planned | — source checkout setup planned | — | — | — source checkout setup planned | — source checkout setup planned |
| Merge independent rebuildable upgrades with a byte-identical rebuild | ✓ verified on an isolated game | ✓ shared build adapter | ✓ shared build adapter | — no full export | — no full export | ✓ shared build adapter | — no full export | — source checkout | — source checkout | — no full export | — | — source checkout | — source checkout |
| Add missing origin remote in Settings | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ |
| Opt-in automatic push after a configurable commit threshold | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ |
| Review and push existing Git commits to origin | ✓ | ✓ | ✓ | — | — | ✓ | — | ✓ | ✓ | — | — | ✓ | ✓ |
| Batched local commits for improved best drafts | ✓ | ✓ | ✓ | — | — | ✓ | — | — per-unit source adapter planned | — per-unit source adapter planned | — | — | — per-unit source adapter planned | — per-unit source adapter planned |
| Automatic per-match local commits with agent notes | ✓ | ✓ | ✓ | — | — | ✓ | — | — per-unit build adapter planned | — per-unit build adapter planned | — | — | — per-unit build adapter planned | — per-unit build adapter planned |
| Opt-in local commits for verified polished functions | ✓ | ✓ | ✓ | — | — | ✓ | — | — per-unit source adapter planned | — per-unit source adapter planned | — | — | — per-unit source adapter planned | — per-unit source adapter planned |
| Progress bars for foreground jobs | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Public project build prerequisite hints | — | — | — | — | — | — | — | — | — | — | — | — | ✓ (observed missing cross tools; Make-specific checks) |
| Verified objdiff references for public Splat projects | — | — | — | — | — | — | — | — | — | — | — | — | ✓ N64 and PS1 simple code splits; — overlays and nested builds |
| Find a game in a local library by declared SHA-1 | — | — | — | — | — | — | — | — | — | — | — | — | ✓ N64, including supported original ROM versions and byte orders; exact-file splat; — dtk, configure and whole-disc PS |
| Rooms: decompile together | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ shared, not run on a game | ✓ | ✓ |

Ranking currently reads adjacent MIPS `lui`/`ori` pairs. Validate match rates on real near-misses and add
other processor readers where target constants can reliably guide candidate order.

Git export sync stages additions and updates only files it owns, validates each C candidate and the full rebuilt image, then publishes commit-ready files. It preserves build scripts and existing hand-maintained source, lists skipped candidates, supports cancellation and detects concurrent checkout changes. The N64 adapter was exercised on a private racing-project copy; shared export and imported-mode behavior has synthetic Git/build coverage. Custom layouts, including the GBA exporter, need an adapter before they can use this action.

Linked-image exports: progress, maps, disassembly and Check again work through objdiff. Agent edits,
autopilot, permuting, polishing, joins/splits and compiler changes for these **read-only snapshot units: —**.
They require a project adapter that preserves whole-program compilation and promotion locks while rebuilding
individual drafts. Ordinary source-object units retain the table's existing behavior. The first exporter is MIPS;
other processors need their own linked-object writer.

Where to start on a gap:
- **PS3, PS4, GBA and Xbox columns of the fork's own rows.** The merge of upstream 1.0.10-alpha.2 brought these columns back
  into this table; the rows only this fork has say "—" for them until each feature is run on that console's demo
  game through the app's engine (copying another column would be a guess, not a check).
- **PS4**: Linux x86-64 imports decrypted ELF and judges with strict objdiff. Synthetic tests cover leaf functions and same-file, cross-file and import calls, including rejection of incorrect callees and code. The checked rows are covered by the demo conformance tests. Other rows stay “—” until exercised through the real PS4 engine: twins, permuting, polishing, saves/README cards, rooms, shared knowledge, Check again and verdicts need console-specific validation. Autopilot, header-aware drafts, compiler switching/surveys, source splitting, piece joining, class/structure recovery, reimport and whole-game export remain implementation gaps. Encrypted SELF/PKG and PRX modules are unsupported.
- **Long C++ names in exports and Windows paths.** Progress saves shorten source filenames to fit a filesystem
  component, but ROM exports still write the full symbol name (`rom/export_build.py`), and the save change does not
  account for Windows' 260-character path limit. Extend the same safe naming and path handling to exports and check
  complete paths on Windows.
- **Public project build prerequisite hints** run in `ForkProject.run` for public checkouts. The other columns
  describe starting a game from scratch and do not use public-project setup.
- **PowerPC (GameCube, Wii) and ARM (DS) readers.** For these processors, class recovery and struct layouts would
  work on a project's objects in fork mode, not on a ROM; the readers are the part to write (CodeWarrior's vtable
  pointer is often not at offset 0). x86 has its reader (`arch/x86_fields.py`): PC classes and struct layouts come
  from it (`Console.classes`, `Console.structs`); PowerPC and ARM readers (`arch/ppc.py`, `arch/arm.py`, their
  `Arch.field_accesses`) would give GameCube, Wii and DS the same through those parts.
- **Xbox** shares the Windows PC column's code (`consoles/xbox/` only makes the program); a gap there is usually
  a PC gap.
- **Xbox 360** (`consoles/xbox360/`, from the mrppp fork) is project mode on a 64-bit big-endian PowerPC: its
  column was filled from the code and its tests, not from runs (nothing was run on the demo or a real game when it
  arrived). See "The Xbox 360's missing parts" below.
- **Windows PC**: autopilot's Ghidra drafts compile, but rarely match beyond the tiny shapes exact drafts cover:
  Ghidra drafts a delinked object without its callees' prototypes, so a method call loses `this` and a callee's
  arguments are guessed (a draft fed the project's headers, through a Ghidra script that applies them, is the next
  step). Games built with Visual C++ 6.0 to 2010 and 2017 can match; 2015's and 2019 and newer's build with 2017's,
  2012-2013's with 2010's, a 64-bit game with 2017's 64-bit compiler or, for any other build, your own x64 copy: Newer
  Windows games, below, is the plan for the packs' own compilers. A class’s constructors are one real name
  (`CFoo::CFoo`), so of two at two addresses (a copy constructor) only one can be written as a constructor:
  names.py would need the mangled signature in "names". A
  game's own DLLs come along when its folder or .exe is given by path; a dropped .exe comes alone (a browser doesn't
  hand over the folder), a project made before can't take its DLLs in yet (Reimport analyses the programs
  a project has), a project restored or cloned asks only for the .exe (`ForkProject.needs` names one file: the DLLs go in
  `orig/` by hand, as its README says), and a game whose .exe can't start (for ARM, mostly /GL, protected) can't start
  from its DLLs either. Visual C++ 2017 inlines a file's small functions into their callers, defined before them or after: a
  project's file that holds two of the original's (about 4 KiB of functions each) needs `split_file` where the second
  starts before its callers match (the guide says so).
- **Windows PC debug symbols** (`consoles/pc/debuginfo.py`): Ghidra's function boundaries stay Ghidra's, though a
  PDB gives each function's size; CodeView embedded in the program (NB09, NB11: Visual C++ 4-5 with /PDB:NONE)
  and Visual C++ 4's 16-bit type records aren't read; a class's methods aren't written into its struct (C++ calls a
  method only through a declaration in the class), and optimised code's register locals (2005's S_LOCAL ranges)
  aren't listed. A game's PDB has to be beside its program, or dropped with it, at import: a project made before
  can't take one in yet.
- **Function-end reports** cut MIPS, ARM/Thumb and PPC functions (`engine._cut`) and, in project mode, a console's own
  (`Console.cut_function`: PC's functions.json). DS and GameCube/Wii projects need theirs, so their agents aren't
  offered `report_boundary` yet.
- **Tidying a ROM project**: its C is the database's, one function at a time, with one shared header per segment
  (`edit_context`), so there's no file to tidy (`app/readable.py`, `_untidy`). The header is the place to start: its
  types and names, then the functions' C that uses them, each still matching.
- **Struct layouts** read MIPS and x86 loads and stores (`arch/mips_fields.py`, `arch/x86_fields.py`); another
  processor adds its reader as its `Arch.field_accesses`, and structs.py does the rest. Still open on MIPS: the PS2's
  fifth to eighth arguments (t0-t3), and a pointer into the middle of a struct handed to a callee (`&this->pos`). On
  x86: an element of a global array reached as `[index + address]` (every address the code names is a global of its
  own, `D_<address>`, so the array's fields past the first aren't the element's type), edx's __fastcall argument,
  and the sign of a field the code only or's and tests.
- **Twins across games** and **restoring a save** work on ROM projects (`app/twins.py`, `app/saves.py`). In project
  mode a project's matched C is its git repository; twins across games pair two projects' target objects
  (`shared_reuse.transfer`), the same path for every project-mode console (PC proved it; GameCube, Wii and DS use
  that code, but weren't run on two of their games); what's missing is opening a save's best attempts in a new copy
  of the project.

ROM projects now keep an indexed library of verified functions from the user's other local games, report every
cross-game transfer, suggest nearby code and names, and can index names and fingerprints from user-selected local
SDK object archives. Global SDK folders are scanned once for every project, with unchanged-file caching and
per-project automatic or explicit library selection. Imported project target objects supply detection evidence too.
GameCube/Wii target objects now also use a checksum-pinned public dtk pattern pack, automatically checked
by the SDK naming task. Direct identities retain the pattern hash, target SHA-256, object/unit and symbol.
Repeated target fingerprints, conflicting pattern names, mismatched relocation layouts and contradictory
named referents are rejected. Referenced names remain advisory. Exact SDK release identification, C
prototype recovery and public fingerprint corpora for other consoles remain planned; local archive
identification continues to work across modes. Full feature checks on real games beyond this SDK scan
remain the existing platform validation work, not implied by these detections.
SDK identities now have a separate badge in function lists. Automatic claims and small-function batches leave
identified SDK code until after game code, across ROM and imported projects; explicit claims and user stars
still take precedence. Identification uses recorded provenance or unambiguous full-size archive signatures,
without changing project settings or awarding matching C.
Removing a managed folder removes its indexed references, while manual imports are preserved. The archive's source is never bundled; a signature is a hint until compiled C passes the judge.

Library C that the user's own SDK archive reproduces is set aside instead of matched (Libraries for this game,
on unless the project turns it off, `sdk_assembly.SETTING`). An N64 racing game had its Controller Pak functions named from the user's
libultra archive and still went to the agents for C that a port replaces and a rebuild needn't. The judge is the
same as for SDK assembly: the archive's object linked at the function's address, every code and data byte
compared. With a port kit only what it replaces or its glue supplies is set aside; its native code (libultra's
math, the synthesizer) and names it doesn't know keep their C work. Turning it on checks every identified function
in one run with progress and Stop; turning it off gives them back. On that game 18 of 92 identified functions
were set aside: the rest are native, unknown to the kit, or a build no local archive has (its `osPfsInitPak`
matches only a reconstructed 2.0I signature, with no archive to link). Archives indexed before their reference
records existed are now found through the folder inventory. Left: the same for imported (project-mode) builds,
which need an owned-build adapter like the assembly proof.

It now reads the same library detection Play uses to leave libultra out of a build (`sdk_assembly.detected`: the
console's built-in signatures, the SDK folders, identities the user confirmed), so it works with no SDK at all.
Where a local archive has the function its bytes are still linked and compared; otherwise the proof says it is a
signature match (`verification_method` `sdk-signature`), and a changed target undoes it. On that racing game 32
functions are set aside, the same 32 with the SDK folders removed, `osPfsInitPak` among them. Measured across six
N64 games, every libultra function named from the SDK folders is in the built-in table except n_audio
(`libgn_audio.a` 2.0J-2.0L, 50 functions on one game), which ultralib doesn't rebuild, and one
`__osRepairPackId` build no SDK release has. n_audio now ships too: no public C rebuilds it as the SDK shipped it
(the GCC decomps carry only NuSystem's synthesizer subset, which didn't reproduce, and the full players exist only
in Rare's IDO forks), so its table is the fingerprints and names of the SDK's own `libgn_audio.a`/`_d.a` 2.0J-2.0L,
like decomp-toolkit's GameCube corpus (tools/naudio_signatures.py, `Console.sdk_tables`), less the 63 fingerprints
the ultralib table already names (n_audio's copies of libultra's audio code: two names on one fingerprint would be
no identity). With no SDK that racing game now has 242 library functions found, 53 of them n_audio, up from 186.

A library no public source builds is set aside on the detection alone (`Console.sdk_without_source`: the N64's
n_audio, which ultralib has no C for): waiting for that C had left a racing game's `n_alSynNew`, `n_alCSPNew` and
`n_alFxNew`, named from exact signatures, to agents and deep passes. The port runs their original code. Check again,
and the deep permuter before it searches a function, set library code aside too.

SDK sample code is set aside the same way (`Console.sdk_sample_code`: the N64's scheduler, sched.c). The port runs
the game's own copy of it (recompiled where it has no matched C), and that had kept `__scExec` and the rest, named
from exact signatures, open for agents. Matched copies stay matched. Left: the native libultraship build (Compile
for PC) has no C for a scheduler function set aside; it could read ultralib's sched.c as it reads the math.

Library code the port compiles from C (`gu*` math, libultra's synthesizer) is set aside too once the user installs
libultra source (decompals/ultralib at the table's commit, a proprietary pack: its C is SGI's and Nintendo's), and
the WebAssembly build compiles ultralib's C for it (port/ultralib.py, docs/PORTING.md). On that racing game 15 more
functions are set aside this way (`guLookAt`, `guPerspective`, `guMtxXFML`, libultra audio), and all 15 of ultralib's
units compile with the build's flags; `guTranslate` follows once an agent's claim on it ends. Left: the native
libultraship build (Compile for PC) reading the same units, and a check that runs the port with them.

The WebAssembly port's N64 host boots any game, not only the racing game it was written on: it read that game's
first C function by name (`boot_start`), its image end (0xA7FE0) and PAL, and held its own functions (its bzero at
0x80091920, its 64-bit helpers, its names) for every game. The boot is now read from the ROM (the header's entry
and region, the entry routine's BSS and jump), library assembly reaches the host by its detected name, and the
racing game's own functions are in its own file (`port_wasm/games/`). A second racing game (another studio, loaded
at 0x80025C00, NTSC) now builds, boots into `main` and starts its first thread, whose code has no C yet. Left: the
tiny hand-written assembly detection can't name yet (under 32 bytes, as `__osGetSR`), stubbed and logged.

Similar-code autopilot attempts are bounded and use the unchanged compiler/link judge on MIPS ROM projects.
They learn unambiguous symbol correspondences, try local-permuter repairs and proven donor flags, and persist
trial results and a resume cursor. Compiler-flag hits are saved as evidence for review, not silently applied.
Aligned MIPS word-table offsets can also propose a candidate-local numeric ID macro correction when the
source explicitly declares a 32-bit table and the macro has one unambiguous index use. Relocated offsets,
redefinitions, other uses and uncertain element sizes are skipped; every proposal still passes the linked judge.
Near-miss repairs now use percentage eligibility and assembly-guided mutations, plus an installed full permuter.
Aligned high/low address evidence can correct known symbols and combine that with literal/explicit field-offset
edits. Literal address addends and typed array indices now use compiled stride evidence, including adjacent
symbolic-high/numeric-low address pairs. Non-adjacent load/store low halves now use conservative straight-line register tracking and full-address
reconstruction before proposing repairs, including full-address aliases in candidate-local declarations and uses. Register copies, numeric-only upper halves, and control-flow dataflow
remain planned. Dynamic addends, ambiguous mappings and named-field reconstruction
still need deeper analysis. Candidate-local padding repair now handles simple struct definitions in the
candidate itself, with bounded proposals from aligned load/store offsets. Shared-header layout reconstruction,
complex/nested types and field reordering remain planned.
Repair evidence now describes whether the selected pair changes C tokens, layout, comments/spacing,
no source text, or lacks a saved failed source. These labels preserve source-line boundaries and string
literals; they do not auto-dismiss or implement suggestions. Bounded source hypotheses also include
masked/narrow-store integer parameter widths, reusing an unused scalar local for a pointer's final integer
live range, and splitting/commuting selected addition shapes. All go through the ordinary ROM/imported judge.
Fixed-width typed-pointer additions also get a scaled integer-address alternative on supported 32-bit
processors. Calls, increments, complex indices and unknown/64-bit targets are excluded; exact verification
is still required. Definition lookup keeps neighbouring functions on the same source line out of these edits.
Repeated byte masks through an ordinary local also get a bounded linked width/cast/reuse hypothesis,
optionally collapsing an earlier copy-and-mask of the same value. This submits the related edits together
even when individual steps worsen the score; escaped, qualified or subsequently modified locals are skipped.
ROM autopilot machine drafts and quiet transfer trials now retain the actual compile-invocation settings
in repair evidence, including range/temporary overrides. Historical project snapshots remain explicitly
weaker evidence; imported-project per-file build flags are still not recorded by this ROM-only compile path.
Fresh machine-draft captures identify their raw, refined or stack-buffer generating variant, without
automatically approving review records. Simple signed-local additions can also be tested through an inline
helper on supported 32-bit targets; ordinary exact verification must reject any helper left as a real call.
Pointer loads can be staged through a previously unused ordinary void-pointer local, provided it is
overwritten before its next read. This keeps evaluation in place and uses the same ROM/imported judge.
Free template/library/address candidate captures identify their automatic strategy and origin; their review
state still requires an explicit decision.
Debug-enabled MIPS ROM builds also try a bounded coupled pointer-to-integer storage and sibling-scope
hypothesis. Both edits are submitted together, including cases where a separate intermediate worsens
the score. Imported builds currently omit this family because their per-file debug flags are not available
to the shared repair scheduler; forwarding verified per-file settings remains planned.
ROM autopilot has a lazy saved-context fallback after its ordinary draft variants fail: reachable local
prototypes/types and the target's signature can supplement or replace shared declarations. Function bodies,
macros and initializers are excluded, strict m2c parsing is required, and at most raw/refined alternatives
reach the normal exact judge. Existing successful drafts incur no extra generation. Candidate-local context
for imported projects' separate file-context drafting route remains planned.

Deterministic candidates also split field/address expressions into pointer temporaries, materialize small
arithmetic/comparison literals, and materialize both floating comparison loads in either load order without
inverting the comparison. Saved drafts and fresh m2c autopilot try explicitly bounded byte stack buffers,
including canonical indexed fill loops. Guarded induction alternatives translate simple typed-pointer
loops to indexed accesses and back, plus a narrow string-loop latch repair. All five families reach the
same ROM/imported judge and agent-local family tools; unsupported syntax is skipped. Families rotate within
the candidate cap. These are bounded hypotheses, not general C control-flow reconstruction or semantic proofs.

Bounded scheduling repairs include debug-flag-gated statement/else line joins, floating-expression
hoisting before stores, and scalar parameter assignments split through compatible locals. After an agent
releases a tried function, a separate machine pass tries at most six candidates with an eight-second
scheduling budget (an in-flight compiler may finish later), before another agent edits it. It uses the
ordinary ROM/project judge, leases, per-candidate cache and repair provenance; room clients defer to their host.
Automatic claims pause a candidate immediately after its no-improvement budget is exhausted, or after three
ordinary releases in the same state. Source, context, symbol, compiler
or repair-rule changes reopen it, and explicit selection remains available. Imported builds also observe
source, include headers and common build configuration files; custom generated dependencies outside those
paths still need richer per-file dependency records.

Saved near misses now have a persistent bounded, width-three repair search, disabled by default with a separate
configurable budget after normal autopilot, a persistent round-robin cursor, and cached failed compilations.
It retains improving/equal-score candidates and chains address, literal and targeted local repair families,
ranked by remaining mismatches. Identical compiler outputs retain at most two source shapes for expansion;
frontiers and output counts survive runs, and changed repair implementations invalidate the frontier. This uses
the same MIPS ROM feedback; object-mode and other-processor support await the context/readers described below.
Generated targeted proposals now have persistent parent/pool cursors beyond the old shortlist. Numeric
improvements earn bounded complementary follow-ups, explicit offset evidence prioritizes operand sites, and
a small input-keyed proposal cache avoids repeated generation within a visit. Frozen equal-budget suites
report successes, failures and regressions. The existing object-mode/other-processor orchestration gap remains.


Saved repair candidates retain donor provenance, including conservative exact-reconstruction recovery for
older saved transfers. Verified repair pairs feed regional symbol learning; new data/callee bindings require
two independent pairs. Mappings can repair other saved candidates and stale/ambiguous evidence is excluded.
These mappings share the MIPS ROM pipeline; object mode still needs its per-file context and relocation work.
Saved MIPS candidates now get direct constant repairs without first needing an address change. Fixed shifts,
explicit multiply/divide factors and bounded repeated-literal edits share the normal judge and search budget.
Signed expression reconstruction, implicit pointer/array strides, variable shifts and other processors' readers
remain planned; object mode still needs per-file source adaptation.
Candidate-local MIPS signatures can now repair ordinary register-argument shifts: missing incoming parameters
and forwarded leading arguments in small single-call wrappers. Both byte orders use the same reader/judge.
Floating/aggregate/variadic arguments, stack arguments, nonempty wrapper signatures, complex calls and other
processors' calling conventions remain planned. Imported object projects still need per-file prototype support.
Tiny MIPS templates and explicitly imported SDK C go through the same judge. Verified regional pairs can teach
explicit pointer-offset edits; reconstructing named struct layouts and shared types remains planned. New verified
matches trigger a bounded, configurable automatic cascade. Project-mode support for these additions is planned:
per-file compiler context, template readers and SDK source placement must be integrated with the object judge.
ROM-mode SDK source reuse also tries explicitly opted-in source repairs under the same byte judge. Project-mode SDK
source repairs are **—** until that source-placement and object-judge work is complete.
Explicit MIPS ROM searches can also adapt up to two aligned literal changes from an imported ELF donor,
using its declared compiler context where available. Explicit searches also shortlist nearby imported MIPS
objects by instruction sequence, align their relocation names, and try the donor and destination compiler
profiles. The destination judge verifies the resulting C.
Project-mode similar-transfer support is planned: align target-object relocations and adapt file-local declarations before trying
similar C through objdiff. Other processors need an instruction reader for this search.

A matched function's open look-alikes in its own ROM game are tried as soon as it matches: its C with their names, with
the donor's own per-function compiler profile (published for the receiver only on an exact judge's verdict) and a
compile-guided search for the constants they differ in (32-bit LUI/ORI pairs, negative, repeated and swapped values;
`app/lookalike_profiles.py`, `arch/mips_immediates.value_sites`). Planned: project mode, once its sources carry a
per-file compiler the same way (DS's `set_file_compiler`) and its objects are aligned like the similar-code pass; other
processors need their immediate reader.

The similar-code pass now finds donors by content across every game (a shingle index of four-instruction runs,
`similarity.ShingleIndex`, before the size-ordered shortlist), works best-first through a game's open functions by how
alike their closest donor is, compares compiler profiles by the flags that change code (`similar_matches.codegen_key`),
renames donors with another relocation layout from their aligned instruction runs, tries another game's donor with that
game's profile the same way as a donor in its own game, and sends a new match to its look-alikes in the user's other active
games at once. A transfer that doesn't build is tried once more with the donor header's missing types. Still ROM mode
and MIPS only (project mode: the paragraph above); an idle game keeps a new match in a queue in the catalog and tries
it first on its next pass. Struct fields at other offsets are moved (`decomprepair.field_offsets`: `p->f`, `p->a.b`,
`a[i].f`, each dereference of a chain), calls are fitted to this game's prototypes (`call_arity`), numbers that differ
between several games' C are set from the target's instructions (`similar_matches.consensus`), and the results drawer
shows what each step found ("What each similar-code step found"). Planned: a callee inlined in one game but not the other.

Cross-game C++ constructor entry replay currently covers N64 overlays with IDO. Main-ROM linking and owned-build
projects need their own verified constructor-entry selection and export handling before this retry can reach them.
Cross-game switch-label recovery currently uses verified N64 overlay tables. Other ROM and owned-build modes need
equivalent target and compiled-table evidence before it can safely propose the same retry there.

The Deep Permuter's two-move pass (`app/paired_moves.py`, judged through `app/judge_pool.py`: a pool of `decomp
judge-worker` processes) runs for ROM projects, whose functions carry target bytes the worker judges exactly. Project
mode (GameCube/Wii/PC/DS) has no standalone exact judge yet: objdiff judges there, so the pass is skipped. Planned: a
judge worker for project-mode units, then the same pass. It found nothing on the first function it was built for
(docs/COMPILER_MATCHING_LEARNINGS.md); a register-allocation-priority search is the next step for that kind of diff.

### Draft cleanups for Ghidra drafts

Machine drafts from m2c get cleaned copies judged beside them (`app/draft_cleanup.py`, measured in
docs/learnings/finding/draft-cleanup-measurement.md). Consoles that draft with Ghidra (`Console.own_drafts`) return
before that stage; the same record-view rewrite should be measured on their drafts and wired in where it helps.

### Drafts from look-alikes in project mode, and result-type readers beyond MIPS

A ROM function with a matched look-alike (90 % of its instructions) gets that function's C with its own names as a draft
candidate (`app/twin_drafts.py`, docs/learnings/finding/draft-start-candidates.md). Project mode has twins by object
fingerprints but not the relocation alignment the names come from (as for the similar-code reuse pass), so it has none
yet. The result-type reader (`Arch.return_contract`) is MIPS only; x86, PPC and ARM readers would let
`draft_return_type` run there, and the callers' verdict (`app/call_evidence.py`, MIPS only: `Arch.call_sites`) would do the same. On the N64 game
measured the exits alone gained nothing; the callers decide where they cannot, and it is on
(docs/learnings/finding/return-type-from-callers.md). Project mode stores no callees, so it has no `get_callers` yet,
and no matched-neighbours section in the brief either (`app/matched_neighbours.py` reads the ROM cross-references,
the MIPS instruction look-alikes and, for the shape of a mismatched region, the functions' assembly text); GBA, PS3 and
PS4 have no look-alike reader for it. Project mode would need its objects' disassembly stored per function for the
shape search; the brief does not run the shape search yet (it has no candidate's rows when it is written).

### A donor's own compiler profile across games, in project mode

A ROM function whose identical match in another game misses under its own profile is judged once more under the
donor's recorded profile (`match_library.donor_profile_trial`); an exact result becomes this function's own profile
when the project lets compiler changes apply themselves, otherwise a note (never a range). Project mode (GameCube/Wii,
PC, Xbox, DS) builds each source file with its own compiler and has no per-function profile to adopt, so it gets the
own-profile trial only: — there until a per-function build adapter exists. Fresh matches are offered to the other
active games' identical open functions in every mode (`match_library.offer`).

### Float constants written as literals beyond MIPS ROM projects

m2c reads a float constant from the compiler's literal pool through a global (`extern f32 D_8000930C;`); the library's
`float_literal_global` writes the literal (`500.0f`) from the word the app reads in the ROM
(`app/float_literal_words.py`, docs/learnings/finding/float-literal-through-global.md). It reaches every MIPS ROM
console with a float unit (N64, PS2, PSP: a `lwc1` through `$at` or `$gp`); the PS1 has no float unit, so it has
nothing to find. Planned: PowerPC's `lfs` from the small data (`@sda21`) and x86's `fld` from a constant need their
processors' load readers (GameCube/Wii, Windows PC, Xbox), and project mode needs the word from the unit's original
object rather than a ROM; doubles need both words proved before the literal is written.

### Call arguments and return values from the target's registers beyond MIPS

Library families that read which register the target's code fills to fix a call or a return m2c got wrong:
`missing_call_argument_local` (an argument the target computes into `$a0`-`$a3` and the draft left off, taken from the
local that already holds it, the callee's declaration from its matched C: the app passes `callees`,
docs/learnings/finding/missing-call-argument-local.md) and `returned_register_local` (the local in the register the
epilogue copies into `$v0`, docs/learnings/finding/returned-register-local.md) and `untouched_argument_parameter` (a
middle argument register the target never writes: the caller's own incoming argument passed on, the caller's signature
widened, docs/learnings/finding/untouched-argument-parameter.md). They reach every MIPS console, ROM and project mode alike
(N64, PS1, PS2, PSP). Planned: PowerPC (`r3`-`r10` and `r3` for the result, GameCube/Wii) and x86 (the pushes before a
`call` and `eax`, Windows PC, Xbox) need their processors' call-setup readers, and ARM (DS, GBA) `r0`-`r3`.

### The Xbox 360's missing parts

The Xbox 360 console arrived from the mrppp fork (#5710) with import, discs, XDK copies, the XDK survey, Ghidra
drafts and reimport, but without several of the connector's parts a project-mode console needs (CONTRIBUTING.md,
"Adding a console", step 4), and its column was filled from the code, not from runs:
- `rename_symbol`, `split_source` and `join_functions` (polishing, real names, splitting and joining all wait on them);
- a PPC64 `asm_reason` and SDK identity for hand-written and XDK library code, and an RTTI and field reader for
  `get_class` and `guess_struct` (`arch/ppc.py`'s readers would serve the GameCube and Wii too);
- running each feature of the table on `projects/demo-xbox360` (it needs the user's xsdk kit, Ghidra and objdiff)
  and on a real game, then turning each "not run" and "not checked" into a ✓ or a "—" with its reason.

### Release years for every console's compilers

A project can name the year its game came out (Settings, "Game release year"), and compilers released after it are
never offered, tried or accepted (`Compiler.released`, `Console.compilers_for`, `consoles.too_new`). Only the N64's
compilers have their years so far; every other console's compiler counts as unrestricted ("—") until its entries get
`released=`. Fill them in per console, and set the year automatically where a public decomp or ROM header says it.

### Deep permuter in the cloud for project mode

Cloud runs (`app/cloud_offload.py`) send a verification pack, which only ROM projects can make. Project-mode consoles
(GameCube, Wii, PC, Xbox, DS, public decomps) need a pack of their build instead: the unit's objects, `objdiff.json`
and its compiler, so the worker can run objdiff as the app does. Proprietary compilers also need a way onto the
worker that keeps them on the owner's own account.

### decomp-match beyond N64 IDO and KMC games

Contributors help match a game on decompile.wtf with `decomp-mcp-gateway match` and their own ROM
(docs/DECOMP_MATCH.md). It covers N64 ROM projects built with IDO or KMC GCC. Still to do: SN64 (its Python driver and
psyq-obj-parser), the KMC intrinsics prelude, the other ROM consoles (PS1, PS2) and project-mode games, and a
Windows build of the standalone gateway. On a KMC game 4 of 11 known matches scored above 0 locally; find why (the
owner's judge decides, so it only misleads the contributor).

## Recently done

- **Pull requests card.** A project whose checkout has a GitHub origin lists its open pull requests in Settings
  (title, author, mergeable state, checks; sortable), merges a clean one, and resolves a contributor's conflicting
  `progress/` save: the save whose exact matches include all of the other's (by address, so renames count) wins
  whole, the other side's changes outside `progress/` stay; otherwise the saves are merged by function. Every
  action queues for the repository (`repository_pulls.py`).

- **Agents propose changes; you approve them with one click.** In an N64 session, matching agents found driver code
  that should be set aside and an entry that had swallowed two functions (a return, two stray words that are no
  instruction, then a second prologue), and nothing they could call would act on it: one agent's `not_c` waits for
  agents of other models, `split_function` refused the stray words, and `suggest_boundary` needs an investigation the
  user starts. Now `propose_change` records the change with the agent's evidence and changes nothing; "Waiting for you"
  counts the proposals, and its drawer lists them (sortable, with every agent's evidence) with Approve, Dismiss and
  Undo. Approve runs the app's own guarded code: `set_aside_by_you`, or a fresh boundary preview and apply that
  rechecks the matches referring into the changed extent. A proposal whose function changed since says what changed
  and isn't applied. One reviewed step, `split_gap`, now ends a function after its return, keeps the stray words out of
  any function (archived as padding with their original bytes, undoable) and starts the next function, from Review
  function boundaries, from a proposal, and as the answer `split_function` gives where it refused. Set-aside proposals
  work in every mode; boundary proposals reach mapped MIPS ROM projects only, like the rest of boundary repair.
  Planned: run both on a PS1, PS2 and PSP game, and boundary proposals for other processors and project mode once
  boundary repair reaches them.

  Agents can also propose `reopen` (a set-aside function that C makes after all; not one the project's library setting or library detection put aside; undo files it again) and `set_aside_sdk` on a function filed as plain assembly that is really library code.
- **The Deep Permuter detects which compiler built a near-match.** An N64 game built with KMC GCC 2.7.2 had eight
  near-matches stuck at score 10 that were SN GCC 2.8.1 code. Under SN their saved C was exact, or one edit away. The
  first sweep tried one compiler per family, and SN and KMC are both GCC. It also listened only for an exact match.
  Now, for a saved best within 300 of a match, the sweep scores that C under every installed profile of the console
  with the judge (cached per source and profile, counted against the compile allowance). It tries first the profiles
  that the function's matched neighbours, the compiler map, its moves and its code habits point to. The code habits
  now include three that tell one GCC from another: zeros copied between registers, float literals loaded from
  memory, and globals loaded through their own address register (docs/learnings/finding/kmc-272-versus-sn-281-code-habits.md).
  It then tries the best toolchain's `-mips2` and flag variants. An exact pair goes through the usual recheck and
  suggestion. A clearly better profile (half the score or less), or a better one that three or more matched
  neighbours were judged with, is recorded for that C. It goes into the function's notes, the run log, and a
  words-only suggestion. The permuter probes every candidate under that profile first and climbs under it. Nothing
  changes a function's compiler by itself (`app/profile_detection.py`). ROM projects only (see "Compiler detection
  for project mode").

- **A near-match is repaired under the profiles matched functions use.** Even when its saved C scores worse there, the
  Deep Permuter now runs a short best-child chain of the repair families under the matched neighbours' profile and the
  project's most used per-function profiles (`profile_climb.explore_usual`; an N64 function at 15 under its own
  settings and 25 under the right ones was exact there two repairs later). ROM projects, like the rest of the climb.

- **Scores follow the flow, not the instruction count (score version 3).** On a large function one instruction added
  or removed shifted every later branch (and jump to the function's own symbol), and each one cost 10 or, for a
  relocated jump, 150 as another call: a candidate that fixed a whole loop scored 2,175 against a best of 340. A branch
  whose target is the instruction its counterpart's target pairs in the diff's alignment now costs nothing
  (`scoring._Alignment`; MIPS, PowerPC, x86, ARM and Thumb forms; a match is still byte-identical). Open bests are
  rescored once by Check again after the update; ROM mode only (fork projects keep objdiff's percentage).

- **Scores weigh meaning; stalled bests restart from the draft.** A memory access at another offset, another
  constant or another call costs 150, more than a reorder (scoring.PENALTY_MEANING, score version 2; open bests are
  rescored once by Check again). An unmatched function's brief warns about a best that stores one place twice,
  reads unset locals or makes a local volatile (advisory only: hardware and volatile stores are never flagged), and
  offers the machine draft as a second start once the best has stalled; the Deep Permuter climbs from that draft too
  (`draft_restart_pass`). ROM mode for the score and the permuter pass — fork projects keep objdiff's percentage and
  their permuter doesn't take the draft chain yet (no `_judge_with` there); the brief's lines work everywhere.
- **Agents & models controls.** Collapsible sections show installed agent apps, prompt templates, optional tool
  visibility and recorded usage, manual project-scoped MCP connections, and saved API endpoints. Global and
  per-helper prompt and tool choices take effect on new sessions; disabled tool calls are rejected immediately.
- **64-bit Windows games (x64).** A 64-bit program (PE32+) imports like a 32-bit one and builds with Visual C++
  2017's 64-bit compiler, the packs' only one: a game built with 2015, 2019 and newer, or 2005 to 2013's 64-bit
  compilers builds with it, and the import says how near that is; a build the pack doesn't have exactly reaches
  your own x64 Visual C++ copy (kits/visualcpp.py) when you've added one, as a 32-bit game reaches your x86 copy. Its
  functions come from the program, not
  Ghidra's guesses: the exception directory (`.pdata`) has the start and end of every function that uses the stack
  (a function's chained parts joined to it, its jump tables in it), and the leaf functions between them are read
  from the code, one after another (on the 64-bit demo Ghidra finds 7 of 18 functions; a test compares the two).
  The funclets of C++ exception handling are set aside exactly, as the functions' own exception data (FuncInfo, or
  `__try`'s scope table) names them. Its relocations are x64's: rip-relative (REL32 to REL32_5), image-relative
  (ADDR32NB: a switch's tables and some arrays, read through `__ImageBase`) and 64-bit addresses; the project's
  objects are AMD64 (functions.json's `"machine": "x64"`), its names undecorated and 9 digits or more
  (`func_140001000`), its rebuild check reads PE32+ and moves a DLL by DIR64 relocations. RTTI is read the 64-bit way
  (RVAs, 8-byte vtable slots) and the struct and class reader follows x64's calling convention (rcx is `this`,
  rdx, r8, r9 the next arguments). Demo Quest built by 2017's 64-bit compiler (`build.py 14.16-x64`) imports with
  every function at its exact extent, all of it matches from its C, and it rebuilds byte for byte; a small real
  64-bit C++ program (exceptions, /GS, /MD, virtual classes) imports with its funclets and import thunks set aside,
  its classes named by RTTI, and its functions match from their C++. The drop zone takes a 64-bit .exe and
  offers its pack.

### Source folders for ROM functions
A ROM project's function can be filed in a folder of the exported source (`src/audio/sfx/<name>.c` instead of
`src/<segment>/<name>.c`), from the function drawer's Source folder button or by polishing agents with
`set_source_folder`; saves carry it. Each function still compiles alone. Project-mode games keep their own
repository's files (—). Projects polished before this get a **File polished functions** helper task (`app/filing_agents.py`: `list_unfiled`, `set_source_folders`) that files them in batches from their descriptions and neighbours. Next: join functions that share a path into one C file, checked against the ROM, since
file-level statics and function order can change the code.

### Save folders watched instead of read file by file

Before and after every tool call that touches a project, the app checked whether its save folder changed by
statting every file in it (36 ms for a save of 9,850 files with a warm cache, far more when the disk is busy or
the cache cold). A watch now vouches for a quiet folder (`app/folder_watch.py`): inotify on Linux (the kernel
queues the event before the write returns, so a check costs microseconds), FSEvents on macOS with a fence file
in the app's own `.decomp` folder (the check waits for the fence's event, which comes after every earlier change;
about 11 ms, so it is used from 1,000 files). Any doubt (a broken or overflowed watch, a lost fence) falls back to
the full read. `DECOMP_FOLDER_WATCH=0` turns it off.

### Does a function behave like the original? compare_behaviour

A helper asks `compare_behaviour(function)`. The user's ROM runs in the reversing emulator to the function's first
calls, each call's registers and memory are recorded, and each runs through the function's recompiled C (the
original's instructions, N64Recomp) and through its decompiled C as the WebAssembly port builds it. What differs comes
back: $v0, $v1, $f0, and the memory each left, by symbol, outside the call's stack (`app/behaviour.py`). On a racing
game it finds the backwards race start in one line (`$v0: recompiled 00000800, decompiled 00000000`). Porting's **Check
behaviour** runs it over every matched function the game reaches in one run of the game (Port readiness: "Behaves
like the original", the counts and the functions that differ), saved per function and redone only where the C
changed. Left: calls that wait on another thread, which time out today, and calls past the first.

### The game as C before the decomp is done: N64Recomp

Supported port builds and behaviour checks run N64Recomp on demand to translate a ROM project's functions into C
(MIT, pinned with its five libraries and built from source like Torch). It reads the split and the user's own ROM
and writes to build/recomp
(`consoles/n64/recomp.py` through `Console.recompiler`, `app/recompile.py`). It finds the code the split doesn't list
by the calls into it, sets aside as stubs what N64Recomp can't translate, with its reason, and checks the C with the
computer's compiler. Porting lists every discovery for review and can add selected ranges to the split.
Port readiness shows the last run. On a racing game: 2,125 functions and 12 more, 14 stubs, the
rest compiling, in 16 seconds. docs/N64RECOMP.md phase 0; next, phase 1 (each function's recorded calls run through
its recompiled and decompiled C).

### Agents watch the real game: watch_in_emulator

Helpers run the user's own ROM in the reversing emulator (`app/emulator_watch.py`, through the console's part
`Console.emulator`; N64: mupenRE). kind=write lists the code that writes an address with its caller, kind=call each
call of a function with its arguments, each named by the project's symbols, from a VI on and with a controller
script. A run that outlasts the gateway's deadline says "still running" and the same call collects it. On a racing
game it repeats the backwards start's investigation: the code writing a car's matrix, and the angles its setup
gets, about 40 s each.

### Matched but suspicious: calls that disagree with what they call

A WebAssembly build records each call whose C disagrees with the function it calls (`port/wasm/calls.py`). Each one
matches the console, because on MIPS arguments and results are just registers, but can behave differently in any
other build. Port readiness lists them by kind, worst first, with a step of its own: results taken from a void
function, variadic and fixed prototypes mixed up, structs passed by value at another size, arguments missing, extra
or of another width, and results of another width. A result counts only when the caller uses it. On a racing game:
794 calls in 505 functions, the worst 19 among them the backwards race start's.

Left: a helper task that puts each one right while the function still matches; the same report for native PC builds
(`port/pc_compile.py` sees the same C).

### Your N64 ROM runs in the reversing emulator

**mupenRE** (Compilers & tools → Tools) is RetroReversing's mupen64plus core with libRetroReversing, pinned by
commit with the HLE RSP, SDL2 and libpng and built here from source like Torch (`consoles/n64/emulator`). It runs your
own ROM headless, as fast as the computer allows and the same way every run:
- scripted input, timed in vertical interrupts (the port's input format);
- RDRAM written at an exact VI, big-endian like the WebAssembly port's dumps, so the two compare word by word
  (`differences`);
- write breakpoints report the code that writes an address;
- execution breakpoints report a function's arguments.

From the command line: `python -m decompnet.consoles.n64.emulator ROM --vis N --dump VI:FILE --watch ADDR --break ADDR`.
It found why a racing game's port started every car facing backwards: the port lost the `$v0` a void wrapper left
for its caller.

### A finished game exports as an app or a browser build

Play it's **Export…** (Porting) makes the game something to keep and share, from the last save, without
decompdecomp (`port/wasm/export.py`, docs/PORTING.md): a standalone app for the computer it runs on (a macOS app;
the program and a launcher on Linux and Windows), or a browser build, a folder with `index.html` for any static web
server. Neither holds the ROM: each asks the player for their own. The browser build (`port/wasm/web.py`) runs the
game's own WebAssembly in the page with the kit's host compiled beside it; a racing game's opening, menus and races
are byte for byte the native build's frames, at the native build's speed. Play shows a step-by-step progress bar,
and only what changed is built again.

Left:
- the browser build in Firefox, untried. Browsers without JavaScript Promise Integration play its Asyncify
  module (`app-asyncify.wasm`): a racing game runs to a race on it in Chrome as fast as with JSPI, and in Safari
  more slowly (4 to 9 frames a second while stages load, against 12 to 17), so JSPI stays the first choice;
- the Linux and Windows apps run untried (the macOS app is tried end to end), and signing the macOS app. The macOS
  app is universal (arm64 and x86_64): a racing game's Intel half reaches its language menu under Rosetta with the
  Apple Silicon half's frame counts, and it opens on an Intel Mac once its quarantine is cleared. The app is
  signed ad hoc with a compiled launcher; signing with a Developer ID and notarizing it (no first-open prompt) are left;
- the app with its own window (SDL3, `window/sdl.c`, Export… → Standalone app with its own window) on Linux and
  Windows: "—" for now. The window code, its ROM dialog and `port.env` already build on Linux (it opens the system's
  SDL3); the export would build or ship SDL3 there, and Windows needs SDL3.dll, LoadLibrary in place of dlopen and
  its own `port_live_app`. Play inside decompdecomp could offer the SDL window too. On the Mac, a gamepad and the
  sound in the window are untried by hand;
- the browser build for consoles other than the N64: "—" until their kits have a host.

Each export also adds a workflow to the project's repository that makes it again on GitHub for every published
release (never pull requests): the browser build to GitHub Pages, the apps and the handhelds' packs attached to the
release (`port/wasm/workflows.py`, `python -m decompnet.port.wasm export`). Left: the browser build's workflow run
end to end on GitHub (the command it runs is tried from a fresh clone of a racing game's save); the apps on a
runner have no recompiled C (it comes from the ROM): a function with no C yet runs from the player's ROM, interpreted
(docs/PORTING.md, "Functions with no C yet"); caching the toolchains between releases.

### Export for iPhone and iPad

Porting → Export… → **For iPhone / iPad (Xcode project)** bundles the same browser port in an offline WKWebView
app, with touch analog stick, D-pad and every controller button. The touch controls also appear in the browser
export on touch devices. The export can be made on any desktop; installing on a device needs Xcode on a Mac,
the owner's Apple signing team and Developer Mode. The README and completion steps explain setup. A local-only
HTTP origin keeps ROM selection and saves on the device across launches. The release workflow attaches the
unsigned Xcode project; it never signs or uploads to Apple. Current scope: N64 ROM ports, like the browser export.
Wrapper compiled against the iPhone SDK; export packaging, shared build inputs, workflows and multitouch tested.
Left: physical iPhone/iPad gameplay, speed, audio and gamepad validation; simulator launch is blocked locally by
missing Xcode CoreSimulator components. Other consoles and PROJECT mode need a browser port kit first.

### The browser build's WebGL renderer

The browser build's page can draw on the GPU (Renderer: WebGL, at 1x to 4x the console's resolution) as well as in
software (docs/PORTING.md, "The browser build's renderers"): `render.c` reads the display lists as for software and
sends each primitive with the RDP's state (`render_gpu.h`); `web/gl.js` draws it with WebGL 2. A racing game's boot,
menus and races draw as in software, and the player can switch while it plays. Smooth motion draws in-between
frames at the screen's refresh rate, at the game's own speed (a PAL racing game's 25 frames a second shown as 60 or
more), its vertices found again from frame to frame by what the game loaded for them.

Left:
- frame-buffer effects: a frame buffer read back as a texture or by the CPU (copied to RDRAM when a texture load or
  the CPU reads it, as GLideN64 does), and a frame buffer drawn as a texture without the copy;
- the RDP's coverage anti-aliasing (WebGL's multisampling in its place), the dither and the VI's filters besides
  gamma;
- a games-wide check: only one racing game has been played with it; Firefox and Safari untried;
- the native window (`window/sdl.c`) on the GPU: the same `render_gpu.h` drawn by OpenGL or SDL_GPU.
- in-between frames for what a game makes anew each frame (CPU-animated or camera-space vertices): matched by
  matrix instead (as RT64 does), and the HUD's 2D at the game's frames while the 3D lags one behind;
- a 30 fps option for PAL games (the retrace at 60 Hz): the game would run a fifth fast, its sound too.

The Miyoo Mini is a third kind (Export… → For Miyoo Mini, `port/wasm/miyoo.py`): the same build's game with its
host compiled for the handheld's 32-bit ARM by the pinned Zig, the game's memory mapped at its own addresses
(`miyoo/mem32.c`), the screen, buttons and sound through the device's SDL 1.2 (`miyoo/miyoo.c`), packed for the
stock OS, Onion and MinUI. A racing game boots to its language menu under qemu-arm with the PC build's frames.
Left: the first run on a device (speed above all: next, "The Miyoo Mini export at full speed"), Allium and spruce's
launchers, an icon, save states and the in-game menu Miyoo64's ports have.

The Steam Deck is a fourth (Export… → For Steam Deck, `port/wasm/steamdeck.py`): the PC's own host with its SDL3
window, compiled for x86-64 Linux by the pinned Zig from any computer, full screen, packed as a folder to add to Steam
as a non-Steam game, SDL3 taken from the Steam client the Deck already has. A racing game links whole for it from a
Mac. Left: the first run on a Deck (and on a Linux PC through the same pack), Steam artwork and a controller layout
for the shortcut, the Deck's gyro and back buttons, and a pinned SDL3 in the pack for a Deck whose Steam has none.

The Retroid Pocket is a fifth (Export… → For Retroid Pocket, `port/wasm/retroid.py`): the same host and SDL3 window
compiled for 64-bit ARM Linux (baseline ARMv8-A, glibc 2.28) by the pinned Zig, full screen, packed as a ROCKNIX /
PortMaster port (`ports/<Game>.sh` beside `ports/<Game>/`), SDL3 taken from the system. Left: the first run on a
device, PortMaster's `control.txt` and gptokeyb hotkeys, artwork for the Ports menu, and stock Android (next).

### The Retroid Pocket on Android

Built (Export… → For Retroid Pocket / Android, `port/wasm/android.py`): an installable APK for 64-bit ARM Android
8.0+, made from any computer with only the pinned Zig. The game is the native build compiled as a static musl program
(`android/android.c` in place of `live.c`) packed as `lib/arm64-v8a/libgame.so`, started by a NativeActivity
(`android/glue.c`, built freestanding against stub libraries) that shows its frames, plays its sound through AAudio and
passes the gamepad on; the binary manifest and the v2 signature are written in Python, signed with one key per data
folder so new exports install over old ones. Left: the first run on a device; immersive mode (the navigation bar
hidden needs Java); an icon; touch controls (built for Android, iPhone / iPad and web: the Porting tab's editor,
`port/wasm/touch.py`) still to try on real devices; a ROM chosen with Android's file picker so the APK could be shared without one; 32-bit
ARM (older Android handhelds); a GPU renderer instead of the CPU's frames.

### A finished game runs as a WebAssembly build

The Porting tab's **Play in browser** builds the game from its last save (only what changed) and opens it
in a window of its own (the browser where no window can open) (`port/wasm/play.py`).

`python -m decompnet.port.wasm SAVE` (`src/decompnet/port/wasm/`) builds a finished N64 game from its save
repository: the matched C goes to WebAssembly by the pinned Zig, then back to C by the pinned wasm2c (WABT 1.0.42),
and is built with a host (`consoles/n64/port_wasm/host.c`, `PortKit.wasm`). The game runs in a memory laid out as
the console's: data at the N64's addresses, big-endian, copied from the user's own ROM at start. So the C needs no
64-bit fixes, and data the ROM holds doesn't have to be in C first.

The host does libultra's work: the game's threads one at a time by priority, with preemption when a woken thread
outranks the one running; message queues; cartridge DMA; the VI retrace; and the RSP's status register. A racing
game of 2,125 functions runs its main loop: 740 graphics and 297 audio tasks and 149 frame swaps in 6 seconds.

The game's save repository holds what only the port needs (`port/wasm/`): matched C it leaves out, C only the port
has, and the port's version of a matched file. The build goes to `port/wasm/build/`, which git ignores.

Left:
- the renderer (`consoles/n64/port_wasm/render.c`, a software RSP and RDP into the game's own frame buffer) draws
  the racing game's opening and title screens, its language menu (3D flags, menu text) and the Rumble Pak prompt,
  reached with scripted input (`PORT_INPUT`). Texture coordinates drawn without perspective correction are taken at
  half scale (its menu text); its cars' 4-bit skins, drawn with it, are sampled whole. Textures are filtered as the
  RDP filters them (its three-texel bilinear filter, or the four-texel average), as the game asks for its 3D and
  text, at no cost in speed natively or in the browser. The blender follows its selectors in both cycles, with
  fog: the RSP's fog alpha per vertex (G_FOG, G_MW_FOG) and the fog colour, which the game's races use for most of
  what they draw (measured: the RDP states it draws with, by pixels). Anti-aliasing as the console does it: the
  RDP's coverage per pixel (8 samples), a mesh's shared edges blended by their coverages, and the VI's filter softening
  silhouettes as the frame is shown (about 10% slower). Then what other games rely on, from a list of the
  graphics fixes Miyoo64's fifteen handheld ports needed, checked against the renderer (tests on display lists
  built in Python, `tests/test_n64_port_render_gbi.py`): Fast3D, F3DEX 1.x (F3DLX, F3DLP) and S2DEX 1.x told apart
  by their signatures and decoded with their own opcodes, G_LOAD_UCODE switching microcode inside a list,
  G_BRANCH_Z, G_MW_MATRIX; lights in their own slots (F3DEX2's LIGHT_1 at offset 48: every light was one slot
  late); a shared edge's pixels drawn once; TEXEL1, mip levels by the level of detail, detail and sharpen, every
  combiner input; mirroring inside a clamp; depth in the game's own z image in the RDP's format (games draw into
  it and read it), primitive depth and decal mode; G_TEXTURE_GEN; IA16 palettes; alpha as coverage; dithering;
  8- and 32-bit colour images; the VI's mode (the frame at its size, gamma, the dedither and divot filters); lines
  (G_LINE3D from L3DEX, L3DEX2 and Fast3D); one-cycle mode running the combiner's second cycle, as angrylion's
  renderer does. The RDP in its own fixed point, checked against angrylion's renderer frame by frame
  (`tools/n64_rdp_compare.py` with `PORT_RDPDUMP`, `--ours` to replay a recording through the current renderer;
  `tests/test_n64_port_render_rdp.py` with `N64_ANGRYLION`): triangles sent as the microcode's triangle commands and
  clipped at its guard band, walked in quarter scanlines with the RDP's coverage and its partial-pixel correction,
  rectangles through the same walker; the combiner, blender (its divider and delta-z shifts), bilinear filter,
  perspective divide (its reciprocal table), dither (colour and alpha), alpha compare, coverage times alpha, depth
  test and delta z in integers; coverage kept in the pixel's low bit and RDRAM's hidden bits (a pixel's real
  coverage, with or without anti-aliasing); two cycles pipelined as the RDP runs them (the next pixel's TEXEL0 and
  alpha, the previous pixel's memory in the first blend), the blender's partial reject, copy mode 64 bits at a time
  up to the scissor's edge. S2DEX's objects reach the RDP as the microcode sends them: texture loads (palettes
  through a 4-bit tile), rectangles for sprites (scaled, flipped) and backgrounds (in strips that fit TMEM, cut where
  the image wraps), triangles for sprites turned by the 2D matrix (its rev counter needle). Twenty-two test scenes
  match exactly, and so do 40 recorded tasks of a racing game (menus at 640x480, races, replays). YUV textures as the RDP
  reads them: loaded split across TMEM's halves (U and V a pair, Y a texel), U and V filtered at half the columns,
  and the texture convert stage per cycle (G_TC_CONV, G_TC_FILTCONV; G_SETCONVERT's K0 to K3), which also turns a
  texture that isn't YUV to garbage as the console does when a list leaves the bits 0; two YUV scenes match
  angrylion. The WebGL path gets a YUV texture converted on the CPU, a step or two off where the RDP takes Y and U,
  V from different corners (converting in the shader would need the tile's raw YUV and K0 to K3 in the draw). The
  chroma key (G_CK_KEY): the last cycle's A passes as the colour and its (A - B) * C + D, before the shift, against
  each channel's width (G_SETKEYR, G_SETKEYGB) gives the alpha, in software and the WebGL shader alike; two scenes
  match angrylion. A two-cycle span's first pixel past the scissor reads memory there (the next row's first pixel)
  for the next pixel's first blend, as the RDP does. Rare's F3DDKR, known by the CRC of its data (it carries no
  signature): its matrix slots, 10-byte vertices with billboarding, triangles carrying their own texture coordinates
  and culling, counted display lists and address offsets; a racing game's European release (imported with no C,
  run on N64Recomp's C) draws its logos, title and intro. The host leaves what each boot chip's code leaves (its copy
  in RAM, the RSP's memories, the chip's ID) and the cartridge reads directly, which that game checks against piracy
  (without them its world was drawn upside down and its tracks mirrored): its menus, adventure world and a race on its
  first track run, and every recorded task (title, intro, hub, race) matches angrylion exactly, now that
  interpenetrating depth scales a pixel's coverage as the RDP does. Not yet: YUV 4-, 8- and 32-bit tiles;
  F3DDKR's other releases and Rare's later games that use it (their data's CRCs). The WebGL path's shaders compute as render.c does (the combiner in 9 bits, the 5-bit filter weights,
  the blender's 5-bit weights and partial reject, alpha compare in integers), checked by drawing the RDP's test scenes
  both ways in a headless Chrome; what GL can't do the RDP's way (its edges, shade interpolated in floats, no dither,
  the two-cycle pipeline's next pixel, TMEM read past a tile, delta z) stays its own. Past the prompt the game loads its tracks and runs its demo race (cars, track, replay cameras,
  credits), and a race started from its menus (Arcade, car selection, the start line, driving). It plays in a browser
  with the keyboard or a gamepad, and its sound (`PORT_LIVE`); its saves go to an EEPROM file. SRAM through extended
  PI DMA is supported; raw PI SRAM access, the Controller Pak, the 16 Kbit EEPROM and flash saves remain planned, as
  does automatic detection of saved C that relies on adjacent stack objects. Cartridge CPU-write bus latching
  clears at the next retrace; instruction-level PI busy timing remains planned. Also planned are the
  resampler's exact taps, and a run of the host and its live view on Windows (they compile for it, untried);
- the 19 switches with wrong case labels corrected in the racing game's decomp (the judge now catches them: Check
  again unmatches them, and the port's overrides are the corrected C), then their overrides go;
- the overrides moved into the matched C behind `#ifdef PORT` through Fix C for the PC;
- the console's other connector parts for PS1 and the rest: "—" until a host exists.

### The repair library stands on its own

It now lives in its own public repository, RetroReversing/decomp-repair (v0.1.0, history kept), which decompdecomp
pins by tag.

The repair families that only read a function's C and code (127 of them, with their readers: 161 modules) moved
from `app/` into `src/decomprepair/`, a library that imports nothing from decompdecomp
(`tests/test_decomprepair.py` checks it). It only proposes C; compiling and judging stay in the app. The 36
families that drive work through the network, a project or the ranking stay in `app/` and call it.
`decomprepair.propose.propose(source, name, ...)` runs every family with the inputs it asks for and times each one;
`python -m decomprepair FILE.c --function NAME` writes the proposals for any compiler, objdiff or the permuter.
Measured on three test functions: proposing takes 10-130 ms, about 1% of a run with KMC GCC (300-450 ms a compile)
and 5-10% with IDO 7.1 (about 40 ms), spread over 119 families with none above 9 ms: no case for rewriting it in
another language.

### The asset recognisers stand on their own

They now live in their own public repository, RetroReversing/decomp-assets (v0.1.0, history kept), which
decompdecomp pins by tag. The N64 recognisers (textures, sound banks, models, animation, fonts, resource
directories), the RNC unpacker and the pixel, PCM and VAG readers every console shares moved from
`consoles/n64/` and `rom/asset_formats.py`/`asset_archives.py` into `decompassets`, a library that uses only the
standard library and imports nothing from decompdecomp (`tests/test_decompassets.py` checks it; the old module
names are aliases). `decompassets.n64.regions(image)` finds every asset with no offsets given, and `preview` shows
one. The one thing it needs from the app is a reader of MIPS code, for the loader calls that place a sound bank's
samples: the N64 console passes `arch.mips_assets.read`. The tests that use only these modules (129) run in the
library; the ones that go through ROM Explorer stay here.

### Microcode and wrong base symbols put right for a port

Of the last data a finished N64 game's link check listed, two were the RSP's microcode (rspboot, 208 bytes, and the
text after it), which the game only points at when it builds a task: Compile for PC now gives each zeroed room of
its size in its order (`rsp_placeholders.S`), so `ucode_boot_size = D_80001DE0 - D_80001D10` still holds; a symbol
counts only when its ROM bytes begin with libultra's rspboot (`PortKit.coprocessor_boot`), or it starts where such
one ends. Two more were base symbols the decompiler chose wrongly, labels inside code used as `(u8 *)&D_x + 0x58F4`
to reach a variable: **Fix calls by old names** now also rewrites each such use to the variable at that address (a
place inside one keeps its offset), judged on the console and the PC like the renamed calls. The same pass takes `static` off a function its own C keeps file-local
while another function calls it (libultra's `_decodeChunk`), and every rewrite now changes code only: an earlier one
rewrote a comment that described the old expression. Left: the last two,
functions in stretches of the ROM the split took for data (new-function adoption, above).

### ROM offsets and the boot's values defined for an N64 port

Two kinds of symbol a finished game's C reaches are neither code nor data: names the original linker gave
positions in the cartridge (a finished N64 game passes `D_15DB10`, where its ZIP archive starts, to its DMA reads),
and what the N64's boot leaves at 0x80000300 for libultra (TV type, ROM base, memory size, the buffer kept over a
reset). Compile for PC now defines both (`port/fixed_symbols.py`, the N64 kit's `boot_globals`): ROM offsets as
symbols at those addresses in an assembly file (`.set`, which links on macOS and Linux alike, checked by linking and
running one), and the boot's values with libultra's types and the values the boot would leave (PAL, NTSC or MPAL
from the game code's country, a cartridge, a cold boot, 4 MB). Both go in the project's `port/src`, and the link
check counts them as defined. Left: the port's DMA glue reading those offsets from the user's ROM; symbols at a
segment's end (memory the game fills itself).

### An N64 port keeps the game's threads

libultraship's message queues never wait, because the ports built on it rewrite the game's threads into one main
loop. decompdecomp's glue for it (`consoles/n64/port_glue/threads.c`, plain C and POSIX threads) keeps them instead:
each game thread is a host thread and, as on the N64's one CPU, only the highest-priority one that can runs; it gives
the CPU up when it waits on a message queue, yields, finishes or wakes a higher-priority thread. Its message queues
wait, and replace libultraship's whole `os_mesg` at link time (every symbol of it, the event table a real
definition), so libultraship's VI timer posts through them from its own thread. Tested by a C program (priority
on send, a one-slot queue, jams, yields among equals, events from a host thread) and under ThreadSanitizer; linked
against libultraship built on a Mac with only the Command Line Tools. The kit counts the thread functions as
provided. Left: preempting a thread that never waits (counted, `port_thread_stalls`), RSP tasks handed to
libultraship's renderer and mixer, the rest of the glue.

### N64 port runs repeat with the same input

Timing moved a port's random numbers and its uninitialised locals, so lockstep and frame comparisons drifted for no
bug. On the console an idle thread calls libultra's `guRandom` whenever the CPU idles; the glue
(`port_glue/threads.c`) and the WebAssembly host (`port_wasm/host.c`, the table's `port_idle_random_address`) draw
exactly one number per retrace instead, paid by a game thread, and `PORT_IDLE_RANDOM=0` turns it off (for an emulator
whose idle call is patched out). The game's C is compiled with `-ftrivial-auto-var-init=zero` (`IR_FLAGS`). The browser build's host draws the same way
(through the page's table; `web.py` gives it `port_idle_random_address`), a game whose `guRandom` has no project name is
found by library detection (a full-size signature match or a person's confirmation: `port/idle_random.py`, passed to
every build as `idle_random`), and the native export's `port/src` gets a registration file that hands the function to
the thread glue (`port_idle_random_function`) before `main`. Left: the libultraship export that compiles
`port_glue/threads.c` with `port/src` doesn't exist yet, so the registration is tested by linking it against the glue and
not by a game; none of it has been run on a real game here, and the browser host was not rebuilt.

Lockstep with the reference emulator (`--lockstep` in `tools/n64_frame_compare.py`, `--idle-random` in the side-by-side
viewer): the emulator's idle thread's `guRandom` call is found in a short run's RAM and patched to a nop (`EMU_PATCH`, pure
interpreter), the port runs with `PORT_IDLE_RANDOM=0`, and frames pair by count. Left: not run against a built emulator or
a real game yet (Check pictures offers it as a checkbox, `app/picture_check.py`), and a game whose idle thread doesn't
loop on a bare `guRandom` call isn't recognised (it says so and compares as before).

### Library functions a person confirms, for the port

The app names library functions only from full-size signature matches. A game built with a libultra version it
has no signatures for keeps those functions as its own C, and a port would build them with everything they reach:
on a finished N64 game, an unrecognised `osCreatePiManager` pulled in the device manager, its queues and the 64DD's
interrupt code. `POST /api/port-identity` records a person's confirmation (`port/identities.py`): the function is
renamed to the library's name through the judged rename, and `meta.port_sdk` says who confirmed it. Only the port
reads it (Compile for PC, the link check, readiness): it is never taken for a signature match. Left: a place in
the GUI to confirm one, and the link check suggesting candidates.

### Where each libultra function comes from in a port

The N64 kit said every `os*` and `gu*` function was replaced by libultraship. Read against libultraship's source
(its libultra layer at a3f1e102, the commit Torch pins), it defines 46 of libultra's functions and variables, and
declares but leaves to the game the math (`gu*`, `sins`, `__cosf`). The kit now says so (`consoles/n64/port.py`:
`LIBULTRASHIP`, `sdk_group`): what libultraship or the host's C library defines is replaced; libultra's math and
the synthesizer are the game's own C, compiled for the PC; the rest of libultra's console plumbing (threads, RSP
tasks, the cartridge manager's queues, Controller Pak and 64DD internals, `osRomBase`) is **glue**, which the port
supplies. Compile for PC builds the native ones; the link check lists glue as its own group, and counts what the
kit provides apart from what nothing defines. Left: the glue itself (a main loop in place of threads, RSP tasks
handed to libultraship's renderer and a mixer, stubs), and reading libultraship's list from its pinned source
once it's a pinned tool.

### Calls by a function's old name put right

The link check finds callers that use a function's old name (an automatic `func_` name, or an earlier chosen one
the symbol table keeps) and knows the name it has now. Porting → **Fix calls by old names** rewrites them,
whole words, in the calling functions only, and judges each of those twice: its console build must still be the
game's exact bytes (the regression test, on those functions alone) and the PC compiler must find no more errors;
one that fails keeps its C and is listed (`port/renamed_calls.py`). The rewritten functions' recorded symbols are
refreshed, so the link check drops what was fixed at once. No agents, no tokens.

### The game's zeroed memory defined for the PC

Almost all the data a finished game's C reaches by address and that has no C is memory the game zeroes at boot
(`.bss`): on a finished N64 game, 1,332 of 1,355 such symbols. It has no bytes to extract or judge; a PC program
only needs each defined at the size the PC needs. Compile for PC now writes those definitions after compiling the
functions (`port/zeroed.py`): each name is defined with the type the game's own C declares it with
(`__typeof__(x) x;`, the declaration copied from the function that makes it), so a pointer gets 8 bytes; an array
declared without a size gets twice its console room in PC-sized elements; a name whose type only its function
knows is zeroed bytes, twice its room, in a second file. The PC compiler checks them, the link check counts them
as defined, and they go in the project's `port/src` (names and types, no game bytes). Left: code that runs off one
variable into the next, and pointers declared as 32-bit integers, which show only when the port runs.

### What stops the game's C linking for a PC

Compile for PC now keeps what each function's object defines and needs (`pc_compile.symbols`, pyelftools), and
Port readiness works out what a link of all of them would refuse (`port/pc_link.py`): symbols needed and defined
nowhere, sorted by what fixes each (functions renamed since their callers were written, the game's assembly,
unmatched functions, data that is only an address in the split's assembly, what the kit provides), and symbols
defined twice. A kept port fix refreshes its function's symbols. On a finished N64 game, after its PC fixes:
1,444 undefined: 1,338 data symbols (phase 1's work), 72 libultra and C library functions for libultraship, 20
calls to functions by a name they lost when polishing renamed them (an automatic `func_` name, or an earlier
chosen one the symbol table keeps: the console build links by address and never noticed), 13 functions in
assembly, and one libultra helper its C defines `static` that another function calls; nothing defined twice.
Left: an agent
task for the renamed calls and the duplicates, then the real link against a pinned libultraship.

### Torch pinned, and the asset map extracted and checked

Torch (HarbourMasters, MIT) is a pinned tool: its source and the six libraries its CMake would fetch, each a
commit tarball with a SHA-256 in `toolchains.toml`, built on first use with a pinned CMake 4.4.4 and the system's
C++ compiler, downloading nothing else (`_build_torch`; 81 s on an M-series Mac). Porting → **Extract with
Torch** writes the asset map, runs Torch on it and the user's ROM, and checks every resource against the ROM bytes
it names (`asset_map.extract`, the N64 kit's `torch_extract` and `torch_resources`); the archive (`.o2r`, the
game's own bytes) goes in the project's `build/port`, out of git, and the readiness report says whether the map
was extracted since it last changed. A finished N64 game: all 11 resources came out of Torch as the ROM's bytes,
11.2 MB, in under a second. Left: Windows (Torch builds with MSVC there), Torch's typed resources (textures,
display lists), libultraship pinned the same way for the port export.

### The ROM's data written as Torch's asset map

Porting → **Write asset map** (ROM projects with a port kit, once ROM Explorer has scanned): every byte of
the ROM outside its code segments is put in one resource, grouped as ROM Explorer read it: an archive the game
unpacks itself (kept whole: a ZIP's members are inflated by the game's own code, which Torch can't do), audio, or
other data; padding and a few unnamed bytes between files join their neighbours, the cartridge's trailing fill and
the N64's boot bytes are left out, and the map is checked to cover the ROM exactly once (`port/asset_map.py`). The
N64 kit writes it as Torch's config, keyed by the ROM's SHA-1, and one BLOB per resource
(`consoles/n64/port.py`, `torch_files`), into the project's `port/assets` folder: offsets and sizes, no game
bytes. The readiness report says when it's missing or older than the scan. A finished N64 game whose data is one
10.8 MB ZIP: 11 resources (the archive, two audio banks, eight small data blocks), 64 KB of them bytes ROM Explorer
can't name yet. Left: textures, palettes, vertices and display lists in Torch's own types where they lie in the
ROM unpacked; a run of Torch itself on the map (it isn't pinned yet); the port's glue turning the game's cartridge
reads into reads of these resources.

### Agents fix the game's C for the PC, judged twice

**Start agents → Fix C for the PC** (ROM projects, once Compile for PC has run): agents claim one function at a
time from what the PC check listed (those that don't compile first, then pointer casts; fewest tries first), see
its C and the PC compiler's errors, try fixes (`check_for_pc`) and submit one (`fix_for_pc`). A fix is kept only
when the console's compiler still makes the game's exact bytes and a 64-bit PC build has no errors and fewer
pointer-size warnings (`port/port_fix.py`); what only the PC needs goes behind `#ifdef PORT`, which the PC check
defines and the console build doesn't. A kept fix is the function's C, saved and committed like polishing.
Driven through those calls on a copy of a finished N64 game: two functions with 19 and 2 PC errors fixed by
pointer types, both still matching byte for byte, and a manual save wrote both. A first LLM run (Claude Haiku, one helper) on that game kept 11 fixes and
released 10 functions too big for one pass with notes saying why (gcc's `__builtin_next_arg`
varargs, functions with 20+ pointer errors). Its notes changed the judge and the guide: a fix is kept when it's no
worse on errors and pointer warnings and better on one, so a big function is fixed in steps; a fix the header
alone made is kept by submitting the C unchanged (it was refused as "the C it has already"); and the guide says
how to keep the console's operand order behind `#ifdef PORT`, type display-list words as `uintptr_t` on the PC and
replace gcc's varargs. Then it paused on a function whose C, copied from a twin, is a whole preprocessed file
(7,942 lines): a long function's brief now shows only the lines the PC flags, numbered, and `check_for_pc`/
`fix_for_pc` take `edits` (old/new pairs) in place of the whole C. Two bugs found on the way: the PC check dropped
a function's leading blank lines, so its line numbers were short by that many; and Zig answered a second compile
of the same C from its cache with no warnings, so a repeated check (or check_for_pc then fix_for_pc) lost pointer
warnings; each compile now gets an empty cache (0.1 s). It needed a fix first: the app claimed a function to match for it
before each session and, finding none on a finished game, never started the model. Left:
display lists built by hand as two words (a `Gfx` is bigger in libultraship), which compile and need the port
build to find; a per-function view of the PC errors in Functions.

### The game's C compiled for a PC

Porting → **Compile for PC**: every matched function the port keeps (the game's own and the library code it
compiles as it is, not what the kit replaces) is compiled on its own with the project's shared header by a current
clang for a 64-bit PC: the pinned Zig (`toolchains.toml`), whose clang brings its own headers, so every computer
gets the same result. What fails and what keeps pointers in 32-bit integers is kept per function
(`port/pc_compile.py`) and counted, by kind, in the readiness report and the `port_readiness` tool. On a finished
2,121-function N64 game, 1,904 of 2,005 functions compile; 101 don't (calls with no declaration, integers passed as
pointers, its own size checks), and 397 cast pointers to 32-bit integers. Left: a per-function tool for phase 4's
fix agents, libultraship's headers in place of the game's own declarations of libultra, other consoles' kits.

### The game's data in C, saved and exported

Matched data units are saved with the project's progress (`data.json` and `data/<name>.c`), committed with it,
tracked by rebuildable repositories and judged again on restore. The export builds each matched datum from its C at
its address, so the byte-for-byte rebuild proves it: a finished 2,121-function N64 game's export rebuilt byte for
byte with 218 data units built from C. Fixed on the way, each of which stopped that export: splat gets one name per
address (two names an agent gave one address: "Duplicate symbol detected"); a renamed function the export extracts
is linked by its C's name, not splat's automatic one; the judge steps know the addresses of data the assembly
defines (`labels` in build.json); data is placed at its exact address (a 2-byte datum at ...42 was aligned to ...44).
Left: data the split wrote as assembly, and data whose C brings strings of its own.

### The game's data drafted as typed C, from its code

Porting → **Write data as C from the code**: no agents, no tokens. The game's own loads and stores say each
datum's fields (width, sign, float, pointer); a draft is written only when they explain every byte, and kept only
when it holds the game's bytes. What's left goes to the data agents, whose brief lists what the code does with it.
The last datum before `.bss` now ends there (it had no end). Left: data reached only through pointers the reader
doesn't follow, overlays, other consoles' `bss_start`.

### Agents write the game's data as C

**Start agents → Write data as C** (ROM projects, offered with polishing): agents claim the game's data one unit at
a time (`claim_data`), write it and have it judged by its bytes (`compile_data`), and give back what they can't
with a note (`release_data`). The queue comes from the game's own references, fewest tries first; claims are leases;
data agents see only their tools. Driven through those tool calls on a finished N64 game: 79 of 80 units matched,
none handed out twice. Left: an LLM run on a real game, the export building data from C, typed drafts.

### The game's data as C

Phase 1 of docs/PORTING.md, its judge and tools: `get_data_unit` and `compile_data` turn one of a ROM project's data
symbols into C, kept only when it holds the game's bytes at its address, all of it, pointers resolved by name.
Where a datum ends comes from the game's own references; where the data is, from the program (the N64's boot stub
says where `.bss` starts, and the data runs from the last code segment's text to it). On a finished 2,121-function
N64 game, drafts of its 129 zero-filled data and 19 function-pointer tables all matched. Left: an agent task with
claims and a launch option, the export building data from its C, typed drafts, overlays, other consoles.

### Port readiness report

Phase 0 of docs/PORTING.md: Overview's **Port readiness**, the `port_readiness` tool and `GET /api/port-readiness`
say what stands between any project and a native port, without changing it or running a compiler. A console's
`port_kit` (consoles/: the N64's is libultraship and Torch, consoles/n64/port.py) says which proven library code it
replaces and which graphics microcode it renders. On a finished 2,121-function N64 game: 94 library functions the
kit replaces, 55 compiled as they are, 22 of the game's own still assembly, 1,551 data symbols reached by address,
38 addresses written as numbers, F3DEX rendered and S2DEX to check, in under a second. Left: running it on the PS1, PS2
and PSP demos (no kit: the counts that don't need one) and a PS1 kit (PsyCross); pointers in 32-bit integers.
Project-mode reports read current C/C++ unit files and source includes, with separately labelled inferred source
paths, assembly and matched functions without readable C. Every registered console and an unknown platform are
covered by synthetic project reports. The checklist leaves data/image coverage unchecked and lists build/runtime
adapter gaps instead of offering ROM-only buttons or treating 100% objdiff as port readiness.

### Agent asset discovery

ROM Explorer can assign agents the entire unknown-data queue, a ROM range or a function’s
referenced data. Durable project-scoped passes have leased region claims, progress, Stop/resume,
restart recovery, provider-session continuation and paginated findings. CLI and API workers
share a restricted inspection/proposal tool set with a task-aware MCP startup check; matching tools, symbol edits and review actions
are unavailable to them. Proposals retain names, formats, layouts, advisory boundaries, related
regions, citations, counter-evidence and uncertainty. Failed approaches and review feedback
are retained for later passes. Human review can preview/edit, accept or reject proposals;
acceptance updates local annotations only and checks original-image/layout and note revisions.
No decoder scripts run. Object-build adapters and executing/reviewing proposed decoders remain
planned; asset format descriptions are advisory text.

### ROM Explorer

Runtime N64 scans recognize CI4 rows loaded as tiled bytes through physical or direct-mapped addresses, and preview
the observed columns with their captured palette when the source pixels and TLUT uniquely match the cartridge.
They also preview runtime-resident indexed float meshes when their descriptors, vertices and polygon records match
one cartridge mapping; scene placement, materials and animation remain separate.

Runtime-guided N64 scans can preview local non-flat triangle batches whose submitted vertex loads match indexed ring-LZ resources; scene transforms, materials and animation remain separate.
Runtime-observed CI4 and CI8 loads can also identify ring-LZ texture records when the decoded pixels and captured palette match the cartridge. Palette mode remains an explicit preview choice when it was not observed.

Indexed LZ banks expose named textures, including RDP textures drawn in separately paletted strips. Their object
records expose local F3DEX2 meshes and levels of detail, and packed Standard MIDI banks offer stereo playback.

BAM3 and counted big-endian TIM sprite banks expose individual textures and palettes after bounded decompression.
Unnamed B1 relocators can establish a nearby sample-table address, including uncached cartridge addresses.
Detached compact MIDI tables offer stereo previews when a unique validated wave bank matches the scores.
Consecutive paged RNC code banks with independently corroborated linked calls are imported in separate overlapping scopes; unidentified bytes stay unclassified, and cartridge export verifies every expanded bank.
Runtime-backed paged indexed tiles expose dimensions and captured palettes from complete per-tile descriptors; CI4 and RGBA5551 remain inferred. Paged grayscale sprite sequences can also expose inferred frame layouts and an optional transparent color key; original timing and transparency remain unknown.
Captured audio event queues can also link RNC-compressed compact MIDI directories to relocated instrument banks and cartridge samples; previews are single-pass approximations, disclose skipped notes, and offer bounded later windows for longer songs. Captured active players also link paged RNC sequence directories to output-checked B1 controls; sibling sequence bank choices are inferred from note coverage.

Iguana resource archives now expose CI4 and CI8 bitmap banks with palette-backed previews
and padded texture row support, including named banks with separate headers, pixels and palettes. Variable-sized RNC pages and two-byte-aligned typed bitmap sets also expose indexed and intensity textures. Their QMesh resources also expose wireframe geometry from
validated vertex and triangle commands. Typed compressed geometry also exposes independently
validated local mesh choices without an archive name; a rest pose is shown only when its
skeleton validates, and materials and animation remain unverified. The same archive directory pairs relocated B1 wave
banks with compact MIDI sequences and locates DEAN commentary clips for bounded playback. Frontend-first archives expose named wave banks, DEAN commentary and sequences, including archives with two-byte member alignment, padded directories and backslash paths; a bank selected by complete note coverage is identified as inferred.
Packed archive directories also support playback using codebooks recovered from the
checksummed program output. Output-checksummed RNC B1 controls can identify a unique
ADPCM sample table, including four-byte-aligned tables between checked control streams,
with an adjustable preview rate.

Audio browser now prepares selected samples without autoplay. Native libmus pointer
banks validate tuning/loop/book graphs and uniquely fitting marked wave tables, with
explicitly editable preview rates because the banks store none. Validated raw libmus
tracks with a uniquely resolved wave bank have bounded stereo previews. Archived
channel-table playback and additional bank adapters remain planned.
Checked named LZO filesystem members, including an older inline-directory layout and
NUL-terminated names with stale padding, also expose libmus sample banks and row-major
indexed, intensity and RGBA16 image previews; the image interpretations are inferred
from their stored layout. Multi-plane previews use the four-bit plane as inferred alpha
for bounded indexed layouts or when it agrees with the direct color transparency bit,
and otherwise disclose the unrendered plane. Named libmus songs and effects preview against their
matching validated sample banks at an inferred playback rate; paired numbered effects can
also use an inferred shared bank, as can songs linked by consistent ROM pointer tables.
Original transparency and
sequences without a resolved bank remain planned.
Named animation archives expose validated clip counts and inferred XYZ motion paths;
their meshes, skeleton hierarchy and packed rotation playback remain planned.

The byte strip also has a rounded-square region type map using the function map renderer,
with image/audio evidence and local 3D model classifications. Evidence-based grouping joins
display pages by imported data symbols or loader extents, with an ungroup control. A texture
comparison gallery tries common row-major formats/dimensions and palettes; a linked usage
summary separates address references, loaders and buffer consumers. A fitted, rotatable
wireframe viewer supports manual integer/float vertex layouts and optional index buffers.
Runtime-backed chunked RNC scene files can expose local models after validating nested directories, vertex relocations and closed display lists. Supported CI4/CI8 textures, per-corner UVs and primitive colors follow bounded material commands; linked material images are also selectable in the texture browser, and unsupported materials fall back to neutral geometry. Lighting, combiner effects, scene placement and animation remain incomplete.

When an entire ordered triangle topology uniquely links a packed-frame capture to a scene model, the model browser also offers the captured pose with the scene's static textures and UVs. These are sampled poses, not reconstructed animation clips.

Some packed vertex sources also carry frame groups whose generated lookup table matches captured RAM. The browser can play their source vertices with the scene's static materials at an adjustable preview rate; original timing, interpolation and scene placement remain incomplete.

Output-checked RNC streams containing 8-bit FLC files expose their embedded animation frames, with bounded palette, byte-run and word-delta decoding. Their presence in a cartridge does not establish runtime use or transparency.

Captured CI4 pixels and palettes can also identify bounded records in chunked RNC streams whose chunk size is uniquely implied by their stored count; the stream has no verified checksum, so the complete captured match supplies the evidence.

Captured F3DEX 1.x tasks can identify complete tiled CI8 images whose pixels and adjacent palette match checksum-validated RNC resources; previews identify ambiguous source locations. Captured indexed tiles also follow the RDP palette-lookup mode when it overrides a tile format; complete CI4 pixels and adjacent palettes are matched to checked RNC resources. Captured F3DLX meshes can also be previewed when all vertex records match checked RNC resources; indexed packed frames can corroborate captured interpolated poses with neutral materials; mixed-matrix meshes use their captured view-space transforms, and local and view-space meshes show vertex colours where lighting and fog were disabled. View-space meshes link CI4 textures where the captured sampler and vertex coordinates are supported and the pixels and palette match a checked resource, including single-matrix meshes. When most source palette colours agree, previews can also show observed runtime palette changes and identify them as captured. Previews disclose ambiguous sources. Captured F3DEX 1.x views also link CI8 tiles when complete vertices, pixels and palettes match decoded paired resources, including separately indexed members, with requested later scenes and distinct views prioritized, up to 256 captured entries, and a notice when the capture limit omits views; compressed indexed texture banks with per-image palettes also preview from bounded streams; other materials, lighting and animation remain incomplete. Captured triangles can also identify generated local geometry when many distinct positions match a checked RefPack resource; generated attributes, transforms and materials remain unverified.

Texture and geometry settings persist as local annotations. Embedded ZIP texture packs now
validate member CRCs and complete trailer-count layouts, with per-texture, palette and frame
selection; old maps refresh automatically. Other archived asset formats need format adapters. N64 indexed geometry detection validates
node/part/section tables, byte-plane vertices and cache-relative polygon runs; raw and RNC 1/2
models offer mesh selection and local wireframes. Other native model and skeleton formats remain planned; supported indexed models now
have linked textures and explicit-play rigid-node ADPCM animation. A validated indexed cartridge
directory supplies typed animation, collision, grid/bounds, placement, sequence and demo
metadata and paged records. Skeleton parent/child and part-variant tables, material/texture links,
collision wireframes with neighbours/surface IDs, object bounds/animation types and placement
records now share sortable inspectors. Portable text/pointer inspection and PSF2 glyph atlases
reach all ROM adapters. Supported ADPCM track playback, rigid node assemblies, linked texture surfaces and
named-writer I4 fonts now have bounded previews. Other skeleton formats, semantic surface
labels and uncorroborated headerless fonts remain planned. Empty records stay explicit, and failed zlib/gzip probes no longer classify bytes
as compressed. Scene reconstruction, sequence synthesis and other native schemas remain planned.

A project tab maps every byte of an imported ROM analysis image, including unknown and
unmapped ranges. Inspect recorded functions/data symbols, interior-address references,
overlay ambiguity, bounded hex/text previews, sampled pointer chains, format signatures
and bounded gzip/zlib validation. Save local labels and evidence notes. Opening the tab starts a
project-scoped scan with Stop, measured progress and reattachment in another window;
a stopped rescan retains the previous complete map. Classification is separate from
matching and never establishes that an unreferenced region is unused.

Loader source groups now retain complete source extents and block-local call/load evidence,
including named DMA/copy/decompression contracts, small wrappers and user-declared roles.
N64 B1 sound-bank detection now validates control graphs, ADPCM books and sample-table
evidence, with sample selection and explicit-play mono VADPCM/PCM16 previews. Uncorroborated
adjacency stays tentative; unresolved tables never classify waveform bytes.

Raw texture/palette previews, PNG/JPEG images, PCM WAVE/standard mono VAGp playback and
bounded gzip/zlib/Yaz0/MIO0/Yay0 decoding share one local preview panel. Unchanged inputs
reuse the saved map. See [ROM Explorer](docs/ROM_EXPLORER.md) for support and limits.


- **Verified SDK assembly and independent display names.** Indexed local SDK objects
  can identify handwritten ROM routines through the ordinary MIPS code/data linker.
  Ambiguous, changed-library and stale-target evidence is rejected. Display names keep
  source symbols/prototypes intact; an explicit source rename remains regression checked.
  Verified SDK assembly has its own count and never receives C credit or automatic C work.
  Rename scans cache identifiers by immutable source digest and load full rows only for
  affected definitions, callers, header changes or new-name captures. Source changes invalidate
  the cache. Evidence and source-rename progress remain visible in the function drawer.


- **Narrow-load and parameter-carrier sequences.** Near-match search now tries bounded
  compositions of scope removal, narrow subtraction and compatible storage rotation
  before broad exploration. Original m2c drafts remain first, with at most three new
  lifetime/load alternatives across ROM and imported-project drafting. An earlier
  private V-Rally checkpoint recovered exact linked bytes on candidate seven; cross-game
  rates and token savings remain unmeasured. Existing search budgets and judge are unchanged.

- **Coordinated compiler-phase repairs.** Shared draft and deep/iterative searches
  can combine dead-local latch snapshots, staged word arithmetic, byte-table index
  captures, MIPS32 address operand order and immutable loop captures. Residual MIPS
  debug NOPs can trigger bounded dependent-line joins; structurally recovered pipeline
  detours retain an existing frontier slot and budget. The unchanged linker recovered
  a frozen V-Rally final checkpoint in three compiler checks. Cross-game match rates
  and token savings are not yet measured; compiler learning notes record the limits.

- **Fork release 1.0.9-rr.2.** Blacksmith builds and verifies the Windows portable ZIP
  alongside setup, with Apple Silicon macOS and Linux downloads. New installs use the
  separate RetroReversing data folder.

- **Lower-cost fork CI.** Ubuntu checks must pass before Windows or Apple Silicon macOS
  checks start. Intel macOS builds are paused, along with automatic labels and site deployment.

- **Portable Windows app.** A ZIP bundles a relocatable `decompdecomp.exe`, Python and app
  dependencies. No app installation is needed; Microsoft window prerequisites must already be
  available. CI extracts the archive to a different path and checks the EXE and server imports.

- **Separate fork data.** Installed copies default to `Decomp-RetroReversing` in the user home;
  checkouts and separate source handoffs use `Decomp-RetroReversing-dev`. Explicit `DECOMP_HOME`
  overrides still work. Upstream data is never selected or migrated automatically.

- **RetroReversing fork releases.** Tags and app versions use `X.Y.Z-rr.N`; Python packages
  use `X.Y.Z+rr.N`. Updater ordering preserves fork revision numbers across Windows, macOS and Linux.

- **Readable PS1 and PS2 titles.** Imports resolve serials through bundled offline metadata,
  keeping the game code and region. Unknown discs use a useful volume label or retain the serial.
  Existing serial-only project names resolve for display without rewriting project data.

- Project opening uses an accurate compact summary on reserved UI capacity; expensive diagnostics, build preflight and room refreshes arrive after the page appears. Header version reads no longer fetch shared header text.
- Optional startup work is split into named per-task threads with project context, progress and cooperative Stop controls in Background work. Heavy tasks remain serialized; unchanged ROM library archives are skipped using persistent input stamps.

- Focused agents are recorded through metadata-only creation, skip whole-project draft/reuse preparation and ordering waits, and show live creation stages with elapsed time. Worker-side saved-file synchronization remains required before work.
- Background contention: autosave keeps one-second dirty checks with 15-second deep file checks; reuse and startup scans share one maintenance lane with cooperative UI yields and lower priority; SDK corpus indexes are shared across projects; persistent local connection failures back off to five minutes plus worker jitter.

- Check again and helper startup reconsider obsolete agent tooling verdicts when
  the effective compiler supports a target-backed live return-address C repair,
  including fixes shipped under the same package version. Valid assembly, user
  choices, and claims remain protected; bounded ordinary judging verifies matches.


- The notification panel renders cached events immediately, shares an in-flight history request, offers loading/error retry feedback, and reads bounded indexed history using reserved UI capacity.

- Project maps read compact per-function history dates independently of contributor rollups, reducing cold opening work while retaining identical recency semantics and revision invalidation.

- Paused retries check filtered candidates incrementally, stop at the requested allowance, release shared locks between candidates, and report checked/ready counts in a background job.

- Polishing agents skip matching-only preparation and waits on start, restart and resume; agent creation remains visible in the Agents panel when the launcher closes.

- **Your own compiler on every ROM console.** N64, PS1, PS2, PSP and GBA games can be built with your own copy of
  a compiler they use, a build no pack has (an EE-GCC, a CodeWarrior PS2, an SNC, a PSP GCC, a KMC GCC, an IDO, an
  agbcc): Setup, Compilers & tools, "Your own PS2 compiler" (one per console, in its group), given the folder it's
  in, laid out as the pack's is (`kits/owncompiler.py`). It runs exactly as the pack does (the pack's command, wibo,
  the PS1's maspsx and assembler) from your folder, which is never copied; its compiler id starts with the pack's, so each console's
  flags treat it as that compiler. Checked on the N64, PS1, PS2 and GBA demos (a copy of each one's pack imported,
  matched and refused wrong C) and, per pack, byte for byte against the pack's own object (`tests/test_kits.py`);
  PSP's packs weren't on the machine it was checked on. GameCube, Wii and DS: see "Your own compiler for
  GameCube, Wii and DS".

- **Visual C++ 2017 for Windows PC, through wine.** The `msvc2015` pack (proprietary, installed after the user
  accepts it, 220 MB): Visual C++ 2017's last toolset (14.16, cl 19.16.27027.1) and the Windows 10 SDK it was used
  with (10.0.17763), from ojdkbuild's copies of the Build Tools, pinned by sha256. The SDK's headers are a toolchain
  of their own (`winsdk-10.0.17763`) that the pack names, so a later pack that uses the same SDK shares one copy
  (each version's folder says where it is: `includes.txt`). An install made from a toolchain's earlier entry (other
  archives, or its files laid out another way) counts as not installed, and Compilers & tools offers to install
  it again from the archives already downloaded; installs made before installs recorded their entry are judged by
  the archives they record. Two compilers, chosen per file in
  Settings or tried by try_compiler: `MSVC/14.16` (32-bit) and `MSVC/14.16-x64` (64-bit, the 32-bit host's
  program database DLLs beside it, so it runs by itself). wibo can't run them (under a patched wibo a hello world
  exited 99 and `#include <windows.h>` failed without a word), so on Linux and macOS they run through wine, which
  the user installs; the pack says how before downloading (`wine.py`). The app keeps its own prefix beside its
  toolchains and a wine server for it between compiles (0.2 s a compile instead of 2.7 s; it leaves ten minutes after
  the last one, or when the app quits). A build finds wine when a 2017 file builds (the app's build steps say where:
  `Console.build_env`), so a project configured before wine or the pack was installed builds one as soon as they are,
  and no older configure.py is given an argument it doesn't know. The build passes every path as `Z:\...`, and
  wine's output goes through a file: the services the first wine program starts outlive it and, given the build's
  pipe, held the build open for as long as the server ran. The older packs stay on wibo.
- **PSP.** A UMD image (read in place, also as a CSO) or the game's program, with its title and product code from
  PARAM.SFO. A PRX is placed at 0x08804000 the way the PSP loads it, then split by splat like any MIPS program; its
  import stubs are set aside and get the system functions' names (`sceIoOpen`) from the open-source PSP SDK's NID
  list, 2,491 functions in 91 libraries (on a PSP game with debug symbols it names 268 of its 274 stubs, all as the
  game's own symbols do; a NID it doesn't know keeps `<library>_<NID>`). The disc's other PRX modules come with it,
  each a segment laid out after the main program (that game: 28 modules, 9,508 more functions to decompile, 36,002
  more stubs set aside), their functions matching with CodeWarrior 3.0.1 too. The game's own debug symbols come with
  it: the symbol table and CodeWarrior's DWARF 1 (source files, prototypes, types, also for CodeWarrior PS2 games). Diffs
  read the Allegrex’s VFPU and its own instructions through rabbitizer. Compilers: CodeWarrior for PSP 3.0.1 (11 builds), the
  PSP SDK’s GCC 3.3.3 (1.3.1 and 1.7.1) and SN's pspsnc (known by its code, which moves registers with `or`: the demo built
  with it imports, matches at -O2 -G8 and rebuilds byte for byte). On a PSP game with debug symbols: 2,465 functions,
  2,458 named, CodeWarrior 3.0.1 matching its functions byte for byte. Every row of the table was then tried on the PSP
  demo and that game: autopilot matched 251 of the game's 1,968 open functions from drafts and twins 19 more, and its
  export with those 270 in C rebuilds byte for byte, from a fresh clone too. What that turned up is fixed for every
  console: the permuter now reads autopilot's drafts, get_class reads GCC 3's and SNC's vtables, SNC's C++ names
  match, a save keeps what was set aside, the export keeps switch cases in their function and links branches into
  other functions. Small data is read from each program's code, not its gp value (every module's info has one): that
  game keeps none, and the compiler test's drafts of 60 of its functions match 23 with it off against 12. Its export
  with all 28 modules (47,975 functions, 491 in C) rebuilds byte for byte in two minutes, from a fresh clone in four:
  the assembly between C functions is assembled a run at a time (1,216 objects; one per function kept ld busy for
  over 40 minutes), and 8-byte data as words (GNU as moved a module's doubles).
- **Autopilot on Windows PC.** Autopilot didn't run on PC: its free matches come from drafts that compile, and
  Ghidra's didn't (undefined4, in_ECX, a method's `this` dropped). Now it tries, for each function, exact drafts of the
  tiny shapes Visual C++ makes from a line or two of C, read straight from the code (getters, setters, constants, a
  global object's constructor call, thunks, vtable stores, float static initializers: `consoles/pc/drafts.py`), then
  Ghidra's draft made into C++ that compiles in the project (ghidra.h for its types, `this` for a method, callees
  declared by their calling convention). Each is judged like an agent's attempt. On a Visual C++ 6.0 game of 7,090
  functions, 670 have an exact draft and 524 matched for free (517 exact, 7 from Ghidra's drafts). The same drafts
  are made in the background (`app/drafts.py`, a source file at a time), follow the project's headers (a class that
  declares the function, a global's type), and `redraft` remakes one with an agent's declarations.
- **Windows PC: the frame pointer, per source file.** About half of a Visual C++ 2010 game's functions keep an ebp
  frame (/Oy-), which no C matched under the project's /O2. The import reads each source file's functions and builds
  the files that keep frames with /Oy- (`config/<version>/file_flags.json`, `scratch.frame_flags`); projects made
  before get it when the app starts, but for files with matched code. `search_flags` tries a file's flags (/Oy-, /O1,
  /Ob1) and keeps what matches, as `try_compiler` keeps a compiler.
- **Windows PC games bring their own DLLs.** Only the .exe was read, but many games keep much of their code in DLLs
  of their own (#12: a 2010 racing game's .exe is small; an engine and its game logic are two DLLs). Given by path,
  a game's folder or its .exe brings the DLLs beside it (two folders down, not in a launcher's or tool's own folder):
  each is a program of the project, its source files in `src/auto/<its name>/`, its functions named from its
  export table (functions.json's "names"), built with the Visual C++ its own Rich header names (the compiler per
  source file), its calls into other programs through its import table. DLLs are relocatable and many prefer
  0x10000000: the first keeps its address, a later one that would overlap is moved by its base relocations, as
  Windows moves it (delink.py does the same at build time), so func_/D_<address> stay names no two programs share.
  `ninja rebuild` and the rebuild check put each DLL back together against that DLL, and the import's other steps
  (thunks by its own import table, its debug symbols, classes, Reimport) read each program. Left out, each with why in the
  import's log: the C runtime, Windows' own names (a wrapper's ddraw.dll), middleware, copy protection, ASI plugins,
  ones the import can't start, and ones built a year or more after the program (mods). `consoles/pc/scratch.py`
  (find_modules), `Console.program_in` (a game that is a folder).
- **A Windows PC project rebuilds the whole game.** A PC project compiled each function and compared it with the one
  cut out of the user's .exe, but nothing put the program back together: its export was "—". `ninja rebuild`
  (tools/rebuild.py, standard library only) writes the whole .exe again, every function at its address from what
  `src/` compiles to where that is the game's code once its relocations are filled in from the project's symbols
  (a constant of its own, a string or a float, where the game has the same bytes), else from the delinked function,
  and the rest (headers, data, imports, resources) from the user's copy, and compares it byte for byte. It's the
  project's rebuild check too, so "Rebuild the game and compare" and every check of a join or a new analysis test
  the whole program with the matched C in it. On a Visual C++ 6.0 game of 11,846 functions it comes out identical
  with its six matched functions from C (constructors, destructors and exception handling), in under a second, and
  from a fresh clone of the project. Not a linker: the program's data isn't delinked, and Visual C++'s LINK.EXE would
  have to place every object, library and resource as the original did (and 2005's and later stop in wibo 1.2.0),
  so the code goes back where the game has it; moving code is the modding-ready check below.
- **A Windows game's own debug symbols.** A PC game that shipped its program database (.pdb), its linker's map or
  COFF symbols imported as if it had none. The import reads them now (Visual C++ 6.0's PDB 2.0 and the MSF 7.00 of
  .NET 2002 on, read by decompdecomp itself, no new dependency), using a PDB only with the build whose CodeView
  record names it: its functions and data get the game's names (functions.json's "names", methods as
  `Class::name`), its object files become the project's source files, and from a PDB its types, globals and free
  functions go into include/debug_types.h and each function's brief gets its prototype, parameters and locals. The
  demo built with 6.0's /Zi and /DEBUG imports with all 19 names and its two files, and C written with the game's
  own names and types matches. A .pdb or .map dropped with the game goes with it. No agent time; nothing leaves
  your computer.
- **The right Visual C++ pack at the drop.** A game of 2005-2010 was offered the 6.0-7.1 pack, and its import then
  asked for 2005-2010's: the page reads the program's Rich header (or its linker's version) as the import does.
- **Windows PC: reimport, and twins in and across your games.** Settings' Reimport works on PC projects: the
  program is analysed by Ghidra again and read by the newest rules (`scratch.reanalyse_program`), every function
  going to the source file that held its code, new code to files of its own, each matched function keeping its
  extent whatever the new analysis says there, names and each file's compiler kept, and the whole kept only when
  the code still rebuilds byte for byte. Twins never worked on PC: the targets are COFF objects, which twins read
  as nothing. They're fingerprinted now (`coffobj.py`), with names as C writes them, and code matched in one PC
  project is tried on its identical functions in another, where both files are built by the same Visual C++. A
  Visual C++ 6.0 game has 523 groups of identical functions (8 bytes or more) in itself; it and another PC game of
  the user's (a 2002 game whose program names no compiler) share no function of 32 bytes or more, so across games
  is proven on two hand-made projects only.
- **Windows PC: the compiler map, the judge's survey and range checks, over source files.** A PC game mixes
  Visual C++ versions (a 2010 game's Rich header counts files of 2010 SP1, 6.0, 7.0 and 2008), and each source file
  can have its own, but nothing measured which. `compiler_map` now works where a project's files each have a compiler
  (`app/filecompilers.py`): what the program's Rich header says built it (`Console.program_compilers`), matches by
  compiler, and the survey, which builds each file with agents' C with every compiler the program names
  (`ForkEngine.file_scores`, the file keeping its own): a function that matches with another and not its file's
  confirms it. The map spreads confirmations over neighbouring files (compilermap.build, a file for a function),
  and a run becomes a suggestion; a suggested compiler for a stretch of files, an agent's or the map's, applies only
  after a second file confirms it, walking out from the first and stopping at a file whose matches need its own
  (`rangecheck.evaluate`); refuted on both sides it's a quirk, with a note; a file nobody can tell goes to an agent.
  The Settings answer shows the survey and checks. On the demo, the file holding a function matched with 6.0
  refutes 7.1, built for real, and keeps 6.0; a Visual C++ 6.0 game's header names five 6.0 builds, so its survey
  has nothing else to try. DS has the code path (its files each have a CodeWarrior); where the ROM names no compiler
  the survey tries the project's own versions, nearest first, but a real DS game hasn't been run.
- **Windows PC: function-end reports.** Ghidra sometimes runs a function on into the data after its return, or
  into the next function. `report_boundary` works on PC projects: once three agents of two models give the same
  end (an address, or an offset into the function), the function ends there and the rest becomes a function of its
  own, open to agents when it reads as code and set aside with what agents said when it doesn't
  (`scratch.cut_function`). As a join is, it's kept only when the game's code still rebuilds byte for byte, never
  touches a matched function, and one that doesn't hold is remembered. Cutting off only the padding Visual C++ puts
  in the function's own section is refused. ROM projects still ask the user. API helpers have the tool now too.
- **Windows PC: import thunks named and set aside.** A call to a DLL's function declared without
  `__declspec(dllimport)` goes to a `jmp [__imp__Name]` the linker adds. Ghidra marks those as thunks and the
  import left them out, so their bytes became one function with the code before them, and calls to them read as
  calls into its middle (`_D_0062F7A6`). Each is a function of its own now, named after its import (`_RtlUnwind@16`
  where Ghidra knows the import's arguments), set aside with why, and its import's name is its real name, so a
  caller's brief and draft read `RtlUnwind(...)` and C that declares it either way pairs with it
  (`scratch.name_import_thunks`). Projects made before get it at start, never touching a run a matched function
  calls into. On a Visual C++ 6.0 game: 22 thunks (WinSock, DirectX, Video for Windows, KERNEL32), 21 of them cut
  out of two functions of an older project, whose code still rebuilds byte for byte.
- **Windows PC games of 2005 to 2012 build with their own Visual C++.** A game built with Visual C++ 2005 or later
  imported but built with 7.1, so nothing of it could match. The `msvc2005` pack (proprietary, installed after the
  user accepts it) has 2005, 2005 SP1, 2008, 2008 SP1, 2010 and 2010 SP1, from the decomp community's archives, and
  each runs through the pinned wibo (2010's with the redistributable's `msvcp100.dll` beside it). The import builds a
  game with the build its Rich header names (`RICH_BUILDS`), or the closest of its version and says so, and tells a game
  whose compiler isn't installed which pack to install. The demo builds with each (`build.py 10.0SP1`), imports with
  that build, and agents' C matches. Functions inlined everywhere are found one by one between the int3s these
  compilers pad functions with: the demo built with 2010 had 14 of its 19 functions found, the five in the gaps run
  together. On real games: a 2005 game without a Rich header (its linker says 8.0) builds with 2005 SP1, its 28,777
  functions rebuild byte for byte, and 8 of 9 small functions written by hand matched on the first try; a 2010 SP1
  game builds with 2010 SP1, 27,023 functions, 6,583 exception-handling stubs set aside, and 4 of 8 matched at once
  (the rest: two return types guessed wrong, a function compiled with frame pointers, which `#pragma optimize("y", off)`
  gives, and a C runtime function built for size). That game keeps an ebp frame in about half its functions: if all of it was
  built with /Oy-, a project flag would serve better than a pragma per function.
- **PC projects get the newest build tools.** A PC project kept the `tools/` it was made with, so a newer names.py
  (constructors and destructors paired by their class) or delink.py never reached one. The template's tools have a
  version (`scratch.tools_version`, the manifest's "tools"): a project with another gets them when the app starts
  (`WindowsPC.on_start`, `scratch.write_tools`), keeping its compiler and flags, in one commit and feed line, kept
  only when the rebuild check stays as it was and every matched function still matches (a unit that didn't build
  before doesn't count), and tried once per version, unless they were taken back because the project didn't build
  without them either or objdiff couldn't measure it: then again at the next start. A DS project's tools step
  checks its matches the same way. Agents' sources are never touched. A demo project made by the previous release
  got them with its rebuild identical.
- **Windows PC: `split_file`, and a compiler per source file.** A PC project's source files are runs of about 4 KiB
  of functions, so one can span two of the game's files, or two compilers (a game's Rich header often counts objects
  of Visual C++ 6.0 and 7.1). `split_file` divides one (`WindowsPC.split_source`: a unit of functions.json), kept
  only when the rebuild check stays identical and every match holds; each file can have its own Visual C++
  (`config/<version>/file_compilers.json`, which tools/configure.py reads), switched by `try_compiler` and the
  Settings panel as on the DS. On the demo, a file whose matched function 7.1 compiles otherwise stays with 6.0.
- **Newer PC games get source files of many functions.** From Visual C++ 2005 on, the linker aligns every function
  to 16 bytes with int3, and the import ended a source file at any gap between functions: a 2005 game got 19,028
  source files for its 20,863 functions, and a first build of 20 minutes. A gap that is only the padding the program's
  linker puts before most functions no longer ends a file (`consoles/pc/scratch.py`, `linker_padding`): the 2005 game
  gets 1,286 files, a 2010 one 1,324 (its Rich header counts 855 compiled files), and a Visual C++ 6.0 game, whose
  compiler pads its own functions, keeps its 1,851; the rebuild check stays identical. Projects made before keep
  their files.
- **A PC game's import says what it is and whether it can match.** A newer game said only "expect little to match",
  and a 64-bit one was refused at the drop with "decompdecomp starts PC games from their 32-bit x86 .exe". The import
  reads the program's headers (`consoles/pc/scratch.py`, `describe`): the Visual C++ version and build that compiled
  the game's own code (the Rich header's compilers, the build its linker shares; without a Rich header, the linker's
  version), how many files were built with whole-program optimisation (/GL), 32 or 64-bit, and the DRM or packer
  its sections show (SteamStub, SecuROM, SafeDisc, StarForce, Themida, VMProtect, Enigma, Denuvo, UPX), only named,
  never removed. 64-bit programs, Visual C++ 2017 and newer (out of scope for now), mostly-/GL games and wrapped ones
  aren't started, each with what it means; 2005 to 2015 games import, told they can't match until their compilers
  come.
- **C++ classes on Windows PC, by their own names.** A program built with `/GR` keeps each polymorphic class's
  name (`.?AVClassName@@`) next to its vtable, through the RTTI Complete Object Locator. decompdecomp reads it:
  `get_class` lists the classes (templates and nested names written as C++), each with its vtable, virtual functions,
  base classes and the functions that store its vtable (constructors, destructors); `get_function` names the class
  of a virtual function, and Ghidra's draft of a method reads `Class::func_<address>(...)` with `this`. Methods
  written that way match, and a renamed one still does. A 2008-era game: 1,522 classes, 3,517 methods drafted as
  `Class::method`; a 2014 rebuild of a 2004 game: 557 classes, 2,940; a game of about 2000 built without `/GR`:
  only the 34 classes of its MFC library. Their fields, and the classes of code built without `/GR`: next item.
- **Struct layouts and class fields on Windows PC.** x86 has its reader of what each function does with pointers
  (`arch/x86_fields.py`): `this` in ecx, the arguments on the stack (through esp, followed across pushes, calls and
  `__chkstk`, or an ebp frame), the words loaded from them, globals. `guess_struct` and the brief's layout lines
  work on PC projects as on MIPS games (a struct through `this`, arg0-arg3, what a function returns, a global), and
  `get_class` shows each class's fields (offset, type, which functions use them), merged across its methods, with its
  bases' inherited. Classes of code built without RTTI come from the vtables its constructors store, named
  `Class_<vtable address>` until the vtable gets a real name. The demo's entity struct comes out field for field
  (bar one written only as an array element); a C runtime's FILE comes out as FILE is. A game of about 2000 built
  without `/GR`: 458 classes (424 from its code), 4,917 of its 11,696 functions with a layout for an argument; a 2001
  game without RTTI: 38 classes (every vtable its code stores), 2,544 of 4,793; a 2008-era game: 1,980 classes (458
  of code built without RTTI), 15,632 of 20,863; a 2014 rebuild of a 2004 game: 593 classes, 11,664 of 24,784, its
  entity classes' position, matrix and model index where the community's headers have them. Reading a game takes 5
  to 15 seconds, once per change to the program or its functions' extents (a rename reads only the names again).
- **Constructors and destructors on Windows PC.** A Visual C++ game's small exception-using functions are often
  constructors and destructors, and a class's two are at two addresses: named after an address, only one paired, and
  a destructor written so (`func_004D9DD0::~func_004D9DD0`) was refused outright. An agent now writes
  `CFoo::CFoo` for one function and `CFoo::~CFoo` for another; the attempt gives each that real name, and names.py
  pairs `??0CFoo@@...` and `??1CFoo@@...` with the original's symbols, calls from other functions included.
- **Windows PC: exception-handling stubs are out of agents' way.** C++ built with Visual C++'s `/GX` puts the code
  that destroys a function's local objects during an exception, and its handler, in `.text$x`, which the linker puts
  after all of the program's code. Ghidra takes each stub for a function, the smallest in the project, so agents were
  handed them first. The import now sets aside the stubs in the run that ends the code (`scratch.exception_stubs`),
  with why (functions.json's `generated`), and projects made before get it at start. On a 2000s Visual C++ 6.0
  game, 4,677 of 11,877 functions, every one in that run and none in the main body or the C runtime; on a 2000s game
  rebuilt with Visual C++ 2008 tools, where dynamic initializers follow the run, 6,581 of 24,843. Hand-written
  assembly on PC isn't recognised yet (x86 has no `asm_reason`).
- **Pieces of functions joined on Windows PC.** Ghidra starts some functions in the middle of others: a lone
  epilogue after a call it took for one that never returns (`throw`), a catch block or an `__except` filter after
  the function's return. Neither part could match. Code that reads or restores ebx, esi, edi or ebp before saving
  or setting it is joined to the function before it when that one runs on into it, set up the ebp frame it reads,
  or jumps into it with a short jump (`arch/x86.piece`, `consoles/pc/scratch.merge_pieces`): on a PC game of about
  2000, 181 of 11,877 functions. MSVC's exception-handling funclets at the end of the code read their parent's
  frame too, and the first follows a function with a frame of its own: they're set aside first, and no join takes one.
  PC projects have a rebuild check now: the program's code put back together from the delinked functions
  (`scratch.check_code`). It found two older analysis faults, fixed for new imports: functions found in gaps lost
  the zero bytes their last instruction ends with (`ret 8`), and a jump table running into the next one had its
  entries relocated twice. Older projects get what the import learnt when the app starts or on Check again, one
  step at a time (the manifest's `analysis`): the repairs, the stubs set aside, then the pieces joined, never a
  stub; each step that changes code is kept only when the code still rebuilds byte for byte (on that game: 23
  tables, 390 functions, 179 pieces). Agents' `join_functions` works on PC too.
- **Saved guides keep your notes.** Saving creates a basic README only when one is missing. Later saves update
  counts and visuals inside hidden comment pairs, preserving the rest of the guide. A local SVG progress card
  shows completion, platform and a function map in ROM and project mode; it contains no game code.
- **Real names on Windows PC.** A PC project names functions and data by address (`func_0041B470`, `D_0066DDA4`),
  and `tools/names.py` pairs them with the original's symbols by that address, so rename_symbol refused them. A real
  name is kept by address in `config/<version>/functions.json` ("names"), and names.py takes it as that address in C
  and C++ (a method's too): the function and its callers still match. The report keeps the original's symbol, so the
  function's row does too, and agents find and call it by its real name.
- **The compiler of each object file, from a PS2 game's symbols.** Games linked by CodeWarrior's linker are often
  GCC's code with CodeWarrior's C library: the three with symbols had GCC's mark on 91-93% of their object files.
  The one that built most of the code is the game's, and SN's GCC is told from Sony's by its own code; the others'
  object files get their ranges at import, and Check again suggests them to older projects through the range check.
- **Less mechanical work for polishing agents.** Small local/type/comment plans preserve physical lines,
  prepared briefs supply existing declarations, calls, data and naming style, failed edits leave durable hints,
  and unambiguous verified plans are tried on identical C shapes in the same project through the destination judge.
  ROM failure suppression includes source/header/compiler/symbol inputs. Project builds keep their existing
  candidate-file/harness repeat check. Exact duplicate externs and guarded local includes are tidied through
  build verification and rollback before semantic file review; shared type extraction remains agent work.
- **Polishing reaches every function, then tidies each file.** A floor of 8 instructions and a ceiling of 400 kept
  polishing off a game's smallest and biggest functions for good: every size comes now, the middle first, and a
  function three tries didn't make readable is left. Once a source file's functions are all readable, a helper tidies
  it: types it shares with other files in one header, fields and classes named, the globals it still knows by
  address named (read_data first), dead declarations gone, one naming style (`tidy_done`).
- **Every compiler of the console, then the test of them all** (N64, PS1, PS2). The import offers to install the
  console's missing compilers, and a project page offers it until the first match; the compiler test then tries
  every one. A guess from the program alone can miss: one game's GCC code leaves its return delay slots empty as
  often as CodeWarrior's.
- **PS2 programs splat couldn't read** (#44): one without section headers, one whose DNAS block is marked as
  register info, one whose sections have no names, one with an empty section below its code. All import now.

- **A CodeWarrior version per source file on GameCube and Wii** (#26). A project started from scratch builds a
  source file with its own version when its `Object(...)` names one (`mw_version="GC/1.2.5"` in configure.py, which
  dtk-template reads): `try_compiler` switches a function's file, or tries them `"all"`, and Settings switches a
  file, a range or the whole game, keeping every file whose matches still hold. An agent found a file whose code
  matched only with GC/1.2.5 and GC/1.1 where the project built everything with GC/1.3.2; a file that mixes versions
  is split first (`split_file`), then the new file switches. Public decomp forks still build with their project's
  own compilers.
- **Visible progress while waiting.** Saved projects, room setup, exports, project checks, compiler changes and
  installations show a labelled work bar beside their logs. The bar clears on completion or failure; saved-project
  cancellation clears it too. Each action says when it starts and finishes, or why it stopped. Upload percentages
  still measure bytes transferred.
- **Globals types from the emulator.** A global's type is kept in the project database, across reimport and in saved
  progress files (`global_types`, by address). The emulator records a type
  only from MIPS stores of the symbol's whole size (floats exactly; integers as the unsigned type of that width).
- **Globals tab in project mode.** The Globals tab lists a ROM project's data symbols from its symbols table; a
  project-mode game (GameCube, Wii, Windows PC, DS, Xbox) keeps its data in the project's own files, so its tab says so
  and lists nothing yet. It needs a reader for dtk's and ds-decomp's symbols and for the PC project's data.
- **Names in project mode.** rename_symbol renames a function or a global in a project too: in the game's symbols
  (DS: ds-decomp's symbols.txt; GameCube, Wii: dtk's) and in every source and header file, kept only when the game
  still rebuilds byte for byte and every match holds. Polishing's names were local only before (func_0205d0f4,
  data_0222f194 stayed). Windows PC's names come from addresses (`names.py`): it says it can't rename yet.
- **Polishing on every console.** Helpers that make matched code readable (real names, types, a comment) worked on
  ROM projects only: a DS game at 57% had nothing to choose. In project mode a rewrite goes through the project's
  own file and is judged like any compile of a matched function: committed when it and the file's other matches
  still match, else the file is put back. Helpers there keep the function's name and describe types in the project's
  headers (edit_file).
- **Agents join what the rules miss** (project mode). `join_functions(function, with_function, reason)`: once 3
  agents of 2 models say two functions are one the analysis cut, the console joins them (DS: `recover.join_functions`,
  across two source files too), checked as an analysis is (the game rebuilt byte for byte, else taken back), never a
  matched function; a refused join is remembered. Check again only ever joins, so what agents joined stays. A
  console that can't join yet (GameCube/Wii) isn't offered `join_functions`, and a join is refused before any votes
  are recorded, so nothing goes into `joins_refused`.
- **What no C makes is out of agents' way, and progress counts the rest.** On a DS game 159 of 557 open functions
  were pieces of others (ds-decomp's symbols in the middle of functions: a lone epilogue, a register save running on
  into the next symbol, a lone `bx ip`), each given up on by five to seven agents in turn. ARM code that pops pc
  without having pushed, jumps through a register its caller set, uses r4-r11 before saving them or never returns
  is set aside (`arm.piece`), and a
  DS project joins such pieces to the function they belong to (`recover.merge_pieces`, checked by dsd): on that game
  119 joined, 4 functions matched at once with the C agents had written, no match lost, the ROM still identical.
  What shapes can't tell, agents can: `release_function(..., not_c=true)` with the reason, and once 3 agents of 2
  models agree the function is set aside, red in the map, until the user gives it back. Percentages and counts leave
  set-aside code out. **Check again** (About this project) looks at a project with what the running version knows;
  it also runs before helpers start, once after each update.
- **PlayStation (PS1) games from your own copy** (beta): a disc image (BIN, ISO or CHD; SYSTEM.CNF says which
  program it boots) or its PS-X EXE, with the disc's overlays. Functions are built as PSY-Q games were: GCC 2.6.3,
  2.7.2 or 2.8.1, then maspsx, which does what Sony's assembler ASPSX did, then GNU as; the import tries the three on
  the game's code. BIOS call stubs and unsupported GTE operations are set aside as assembly. Fixed rotation and translation matrix intrinsics let ordinary C callers pass the same byte-exact judge without accepting submitted inline assembly. The demo game matches function by function
  and rebuilds byte for byte; no real game is tested from start to end yet. A disc whose boot program is a loader
  gives the program it loads (`exe.loaded_program`), and where splat's guess at the code misses the entry point (a
  loader that is mostly a picture: 1 function found), .text is where the code's returns and frames are (137).
  Overlays inside an archive file (a game's areas, each with its code, one after another) are found too
  (`overlays.embedded`): on one PS1 game, 77 overlays in a 68 MB file, 26,483 functions besides the program's 2,398.
- **Nintendo DS games from your own copy again** (beta, #23): a ds-decomp project for the ROM, as in 1.0.2, now with
  all 24 CodeWarrior for DS versions and a version per source file (`config/<version>/arm9/file_compilers.json`, as
  DS decomps keep it). `try_compiler` switches a function's file to another version, or tries them `"all"`, and
  keeps the one it matches with when the file's other matches still hold: a game whose code mixes 1.2 and 2.0
  (1.2's `ldmia {..., lr}; bx lr` epilogue) no longer sticks at 80-95%. Machine drafts are the gap: a ds-decomp
  project keeps no assembly for m2c to read.
- **DS functions only pointers reach.** dsd's analysis follows calls, so callbacks, state tables and everything they
  call stayed outside any function (77% of one game's main program), and functions calling across those gaps never
  reached 100%. `consoles/nds/recover.py` finds them by their starts, adds their calls and pointers, and drops what
  dsd refuses to delink: 1,784 more functions in that game, every match kept. Projects made before it get them once
  when the app starts (`ForkEngine.reanalyse`): kept only when the rebuilt ROM is unchanged, and the project's
  activity says so. dsd also ended `.text` at the last function it found, and the 45 KB of code after it was
  `.rodata` to it, its 19 calls from `.text` unrelocated: `.text` now ends where that code does
  (`recover.extend_text`), with 207 more functions and 13 source files of their own. 2,987 functions in all.
- **A DS game rebuilt byte for byte.** The link stripped what nothing points at, and nothing points at an overlay
  holding only data (the game loads it by number): those came out empty, every overlay after them moved, and the
  rebuild differed in 209 overlays and every pointer to them. It links everything now (`-nodead`), and the header
  gets the copy's secure area checksum (of the area encrypted, which a dump no longer is; dsd left it 0). The game
  that differed rebuilds identical, its 1,784 recovered functions included. Projects made before get their build
  fixed at start (`scratch.write_tools`, kept unless an identical rebuild stops being one).
- **The matching evidence in installed copies.** `search_learnings` reads `docs/learnings/` and
  `COMPILER_MATCHING_LEARNINGS.md` from the checkout the app runs from; an installed wheel carries only the package,
  so there it answers that the evidence is missing. Ship the entries (or a built index of them) as package data
  (`app/learnings_search.py`); the brief's recorded-evidence section (`app/learnings_relevance.py`) is
  empty there for the same reason.
- **Code shapes for the brief's recorded evidence beyond MIPS.** The brief picks docs/learnings entries by the
  function's compiler, its code's shapes and its last diff. The shapes (a loop, a jump table, narrow fields, a word
  copy, notable instructions) come from `Arch.learning_tags`, which only MIPS has (`arch/mips_learning_tags.py`);
  PowerPC, x86 and ARM functions are matched by their compiler, their last diff and the rarest instructions entries
  name. Few entries cover those compilers yet; give each processor a reader as its entries grow.
- **IDO's ucode stages.** `compiler_passes` shows IDO's ugen assembly and, with the "IDO 7.1/5.3 allocation listing"
  tools (RetroReversing/ido-static-recomp, which implements the `ecvt` decompals' builds assert in), uopt's own
  allocation table (`app/ido_allocation.py`). Still missing: the ucode itself (`.B` before uopt, `.O` after) is
  binary, with nothing here to read it; values are named from the C by cfe's frame layout, which stops at a
  declaration whose size it can't tell (a struct by value, an unknown typedef); the IRIX-emulated IDO builds
  (`consoles/n64/irix.py`) keep no stage files and have no listing build.
- **Near-match tools in project mode and on other GCC consoles.** `compiler_passes` runs only where the app's own
  compiler adapter compiles a native GCC driver (checked on N64 KMC GCC); PS1/PS2/PSP GCC builds need a run each, and
  project-mode units compile through their own build. `score_permutations` needs a standalone objdiff judge worker
  for project mode (`app/score_permutations.py`, `app/compiler_passes.py`); `prove_chain` needs the same
  (`app/prove_chain.py`).
- **The permuter's real rewrites in forks.** decomp-permuter got no header in a fork, so it refused every
  function ("Syntax error in base.c": `u16` was no type it knew) and only the six simple rewrites ran, in every
  fork and on DS. It now reads what the function's file includes and declares.
- **Model routing.** Each model's share of its claims that matched, in the project, tells the models at work
  apart (on an N64 game free models matched 14-25% of what they claimed, stronger ones 42-77%). A model well behind
  the strongest one at work leaves functions given up on three times to it, and the strongest takes those first;
  near misses already go to the permuter. Nothing changes until two models have 20 claims each.
- **Helpers' effort.** The launcher's Effort, opencode's until now, is every helper's: Claude Code's (`--effort`,
  Low to Max with Extra high), Codex's (`model_reasoning_effort`, Minimal to Extra high) and the API helper's
  (OpenAI's `reasoning_effort`, Minimal to High, for servers whose models reason). A model at another effort is a
  helper of its own (`claude-opus-xhigh-1`), so its matches and spend are counted apart.

- **Agents try before they release, and say what a function waits for.** On a large x86 game agents released
  functions seconds after claiming them, untried (12,565 releases, median 5 s). release_function now answers a
  release before compile_and_diff's move-on rule once with what to do; a release without a compile doesn't count
  against the session; `needs=<function>` records a prerequisite: the function waits (claimed last), the one it
  needs goes first and is handed over, and the match brings the waiting one back first. Notes saying "already
  matched" on a function that doesn't match are marked out of date.
- **Rooms that say what's happening** (1.0.4-alpha). A guest waiting for the host sees "Waiting for the host to let
  you in" over the project, not an empty one and a red "Room offline"; then "Getting the host's work", counting down.
  A new guest starts at the room's newest event instead of replaying its history into the feed and notifications,
  and one that was away catches up a page at a time (the sync started from nothing at every start). Each computer
  has a colour on its agents' names, the same on every screen, and the Agents tab lists what the room's other
  computers' agents are on. A git project's join waits to be let in (with approval on, it failed), and a declined
  or removed guest is told so.
- **Room presence during slow syncs.** A separate heartbeat keeps members online while importing the host's work
  or rebuilding a source project. Sync failures and recovery are logged, and syncing continues automatically
  after a temporary connection failure. Applies to ROM and project rooms on every console.
- **Bring saved ROM progress into a room.** When joining with a game already imported, saved matches the host has
  not matched yet are submitted for the host to verify. Better unfinished attempts are shared when both projects
  use the same compiler settings; functions whose layout or name differs are skipped.
- **A standalone app.** Its own window (GTK and WebKitGTK) and a tray icon, so closing the window doesn't stop
  helper agents; **Quit** ends everything the app started. Only helpers the app starts work on projects: the old
  `decomp mcp` bridge is gone, and the first start removes its registrations from your agents. A development copy is
  a separate app (`~/Decomp-dev`) that never touches the installed one.
- **Helpers that restart by themselves**, with backoff; on a usage limit they wait until it resets. The API helper
  (any model with an API key) is the main helper: the app runs its whole loop.
- **One notification centre** (the bell) for every project, and **Report a problem** on every page.
- **Save and restore** (ROM projects): the work as plain files in `progress/`, every few minutes; **Open a saved
  project** rebuilds it on another computer from your own copy, and judges every function again.
- **Reimport a ROM project** (Settings): replace the split from a newly selected copy, keeping matched C only where
  its target is unchanged, plus notes, settings, saves and the names agents gave (functions are paired by address).
  A matched function the new split doesn't have keeps its C in a note. PC projects reimport too (Ghidra again);
  other project-mode consoles can't yet: their project's own analysis makes the functions (DS's Check again redoes
  what decompdecomp adds to it; GameCube/Wii's doesn't yet: Next).
- **Polish matched code** (ROM projects): helpers give matched functions real names, types and a comment; a change
  counts only when the function still matches. The project shows matched and readable.
- **Shared knowledge**: what agents learn about a game reaches every agent once helpers of two different models
  agree on it.
- **Twins across your games**: code matched in one of your games is tried on the identical functions of the others
  (libraries, the compiler's runtime). No agent time; nothing leaves your computer.
- **A real permuter**: decomp-permuter rewrites near misses on the parse tree, weighted per compiler, on spare
  cores at a low priority. On nine near misses made from the demo ROM's functions it matched all nine, the old
  regex rewrites five. They stay as the fallback, for C decomp-permuter can't parse.
  A user can also start a bounded deep search for one unmatched function. It shares the background worker pool,
  honours the time and variant limits, and records only improvements that pass the normal judge.
- **Better drafts**: m2c drafts every function in the background, from the header declarations its code uses, and
  again when they change; `redraft` runs m2c with an agent's own declarations; methods of known C++ classes are
  drafted as `Class::method`. On GTA San Andreas, 37 of 40 sampled drafts read the header (none did before).
- **Flag search** (`search_flags`, MIPS): each flag of the compiler changed once, up to 12 builds; an agent can
  name the ones to try (`flags=`), from that same list. PC and Xbox games started from scratch: per source file,
  over every Visual C++ flag that changes code, by version and target (`consoles/pc/clflags.py`).
- **PS2 debug symbols** (#3): names and sizes from the symbol table; from STABS the source files as units,
  prototypes, parameters and locals in the brief, every type and global in the header; the same from the DWARF 1
  CodeWarrior writes (.debug, .line), with the line each function starts on. Big headers: the brief
  carries only the declarations the function uses.
- **PS2 kernel calls named**: the stubs (`addiu v1, N; syscall; jr ra`) get the kernel call's name: 154 in GTA San
  Andreas, 129 in Ridge Racer V.
- **Consoles as packages**: one folder per console (`consoles/<id>/`), a template and a conformance test. PS1 and
  GBA were public decomps only after the rewrite; PS1 has its package, and GBA's is back with its header check, its demo, its splitter,
  its judge and its export.
- **macOS app**: a native Cocoa/WKWebView window with the private window user agent,
  native open/save panels, downloads, Edit/Reload/Quit menus and the page's close confirmation. A uv source
  installer creates a Finder app in `~/Applications`. Intel and Apple Silicon CI exercise portable regressions
  and the hidden native window. KMC GCC/binutils require Rosetta on Apple Silicon; unavailable Linux-only
  compilers remain unavailable. Mac workers use per-thread QoS so they don't lower the whole app's priority.
  PS1 GCC 2.6.0, 2.6.3 and 2.8.0 build from pinned source on Intel and Apple Silicon Macs; GCC 2.7.2
  PSX/CDK and 2.8.1 use pinned native Apple Silicon builds with maspsx. The assembler helper uses the app Python.
- **More PS1 GCC variants**: GCC 2.5.7, 2.6.0, 2.7.2 CDK, 2.8.0, EGCS 2.91.66 and GCC 2.95.2 are listed for
  import surveys, compiler changes and export, each with a pinned toolchain and its own ASPSX profile. The demo
  can be built with each compiler and its game functions checked through the byte judge.
- **Linux packages**: a `.deb`, an `.rpm` and an AppImage with their own Python, built for each release.
- **Windows native app**: a WebView2 window, Start menu and desktop shortcuts, and a native tray icon.
  A custom native caption follows the app's theme, with Windows resizing, snapping and drag-to-restore. Scrollbars
  follow the page's theme too. Closing asks whether to keep helpers working. Kernel jobs end helper children after
  a session or an app crash. Tools have pinned Windows builds; Linux-only compilers use WSL 2 with Linux-side tool
  and build caches. Windows CI checks the native and portable code beside the existing Linux checks.
- **Struct layouts from loads and stores** (MIPS: PlayStation 2, N64; x86: Windows PC, Xbox). Every load and store
  through a function's pointer arguments, the pointers loaded from them and globals, made into types along the call
  graph: the brief names each pointer argument's likely fields (offset, width, how many functions agree),
  `guess_struct` writes the struct as C, says where else the type flows and which name matched code already gives it.
  Checked against the structs agents gave matched functions on GTA San Andreas: 95% of the offsets it proposes from
  other functions are right. x86's reader is `arch/x86_fields.py`; PowerPC and ARM need theirs (`Arch.field_accesses`).
- **Range checks** (MIPS ROM projects). An agent's "this range was built by another compiler" is a hypothesis: the
  judge tests the functions next to it (their matches, agents' attempts, the survey, habits), and where nothing
  settles it the nearest neighbour goes to an agent as a task. A range applies once a second function matches only
  with its compiler; refuted neighbours on both sides make it a quirk (dismissed, with a note on the function). The
  applied ranges are checked again the same way, by themselves. On GTA San Andreas's 72 ranges: 12 confirmed, about
  25 resting on one function, about 36 with no function whose C needs their compiler.

- **Compiler map** (MIPS: PlayStation 2, N64): which compiler built each part of the game. Measured on
  GTA San Andreas, compilers' habits only rule compilers out (-G0 code never reads through `$gp`; its CodeWarrior
  code never uses branch-likely), so what rules a compiler in is the judge: the survey builds agents' C for unmatched
  functions with each compiler the project uses, and C that matches with another compiler (and not today's)
  confirms it. Confirmations spread over their neighbours (one object file is one compiler) up to the furthest
  evidence; a run big enough becomes a suggestion, checked against every matched function. The ROM map shows it
  (Compiler view); agents read it with `compiler_map` and in `get_function`.
- **C++ classes from the game's code** (MIPS: PlayStation 2, N64). Constructors store their class's
  vtable into the object; from those stores decompdecomp finds each class, its virtual functions, its base class and
  every field its functions touch (offset, type). Agents read them with `get_class`; `get_function` names the fields
  of `this` a function uses. On GTA San Andreas: 507 classes, and the recovered entity layout (position at +4, matrix
  pointer at +0x14, model index at +0x22) is the one found by hand. Why: functions with virtual calls matched 7% of
  the time against 62% for the rest, because agents guessed the layouts.

## Next

### Check state reaches every frame and other consoles

Check state (`port/state_log.py`, docs/PORTING.md "Comparing state") reads the named structs from RAM dumps at forty graphics
tasks, at the same addresses on both sides. Still to do: a log at every frame (a port-side hook writing the regions as the
game hands over each task, not a dump at chosen ones), regions the port places at other addresses than the console's
(matched by symbol), and the other consoles once they have an emulator (the table's "—" cells).

- Autopilot's case-copy draft candidates (`case_label_copies`, then `symbol_run_pointer`) are gated by a target jump
  table with a shared destination, which `switch_tables.read` reads only for MIPS ROM games: read PowerPC, ARM, x86
  and project-mode tables so every console gets them.

### Check sound beyond the first run

Check sound (`port/sound_compare.py`, docs/PORTING.md "Comparing sound") compares the two sides' sound in quarter-second windows
from where each first sounds. Still to do: other consoles once they have an emulator (the table's "—" cells; the port side's log
is the same `PORT_AUDIO_LOG` in each host's audio code), a comparison of the game's own audio events (which sound started at
which retrace, read from the sound player's state, so a missing effect is named rather than found by its silence), the
browser build's sound (it has no log), and a spectrogram in the drawer.

### Matched callees' prototypes in project-mode drafts

ROM drafts take the prototype of each matched callee the shared header does not declare (`app/callee_prototypes.py`).
Project-mode drafts (GameCube/Wii and DS started from scratch, forks, Ghidra's) see only their source file's headers:
find the matched definition in the project's sources and give it to m2c or Ghidra the same way.

### Side-by-side viewer: more games, more consoles

Play beside the console (Porting tab; `port/wasm/side_by_side.py`, docs/PORTING.md "Side by side, live") runs the port and the
console in lockstep, one pad, the differing RAM named, sound from either. Next: run it on more games to confirm both sides
number retraces alike (`--emulator-offset` corrects it if not), and give the other consoles with a port and an emulator the
same page: it needs the console's own gate (the emulator parking before each retrace) and a RAM reader, as the N64's
`live.h` and `port_live_gate` are. The console's frames come at about 23 a second (the software renderer's own speed).

### Compiler detection for project mode

The Deep Permuter's compiler detection (`app/profile_detection.py`) scores a near-match's saved C under every
installed profile of a ROM project's console. Project mode does not get it yet. There, each source file has its own
compiler (`Console.file_compiler`, `set_file_compiler`), and a fork's build owns its flags, so the sweep can't judge a
function alone under another compiler. Next: score the unit under the compilers the console offers per file (the
`try_compiler` path, `app/filecompilers.py`), and use the files around it as the neighbours. Offer a file compiler
change as the same review-only suggestion. Every project-mode console: GameCube, Wii, Windows PC, Xbox, DS. PS4 and
GBA ROM projects have no compiler choice to detect yet.

### Learnt repair rules: more kinds of match

Rules are learnt only from the Deep Permuter's matches whose starting C is still saved (`app/mined_rules.py`), and only
for C (the rewrites leave C++ classes alone). Next: learn from agents' and hand matches, from changes in two places, and
check the pass on each console in the table, GBA, PS4 and project mode included.

### Closer attempts under another profile: what is left

The app keeps each open function's closest compile under another compiler profile and the briefs hand it on
(`app/profile_attempts.py`). Not covered yet: PS4 and public decomps, whose own build owns the compiler and flags, so
there is no other profile to try; carrying the attempt in saves, rooms and hosted projects (it stays in this computer's
project database); compiles by the profile probes and the Deep Permuter's sweeps, which keep their own records (the
drafts under other profiles, `app/profile_drafts.py`, keep their closest here); and judging an ordinary compile_and_diff
under other profiles unasked.

### Neighbour-level drafts in project mode

A ROM function far from matching whose nearest matched neighbours mostly share another optimisation level is drafted,
judged and repaired at that level inside the drafts under other profiles (`app/neighbour_levels.py`), and its brief says
so. Not covered yet: project mode, where a source file owns its compiler and flags (`Console.file_compiler`), so a
function's "level" is its file's. Next: count the levels of the files around it with matches and judge its draft
through `try_compiler`'s per-file path (`app/filecompilers.py`), which splits or switches a file only when its other
matches still match.

### Drafts under other profiles in project mode, and on the PS3

After the background drafts, a ROM project's open functions have their stored draft, a fresh draft and their saved C
judged under the profiles its matched functions use, and an exact pair is applied for that function only
(`app/profile_drafts.py`, run by the drafter, `app/drafts.py`). Not covered yet: project mode (GameCube, Wii, Windows
PC, Xbox, DS and public decomps), where a source file owns its compiler and flags (`Console.file_compiler`), so "the
profiles matched functions use" are the compilers and flags of the other files. Next: take those from the files with
matches, judge each function's draft and saved C through `try_compiler`'s per-file path (`app/filecompilers.py`),
which switches a file only when the function matches and the file's other matches still do. The PS3 has no machine
drafts (m2c can't read PPU code), so the drafter never starts there: its saved C could still be judged by the same pass
started without drafts. The PS1, PS2, PSP and GBA columns run the shared ROM path but were not run on their demos here
(their compilers were not installed); the float-register variant is MIPS GCC with an `-mfp` flag only.

### Profile probes for project mode

The profile probe (`app/profile_probe.py`) judges a ROM project's open function under the few per-function profiles its
target points to, and at every other -O level of its compiler (`app/opt_levels.py`), and applies an exact one for that
function only. Project mode does not get it yet, for the same reason as compiler detection: a source file owns its
compiler (`Console.file_compiler`, `set_file_compiler`) and a fork's build owns its flags, so the Deep Permuter skips
this first move there. The levels would apply where files have their own flags (Windows PC and Xbox: /Od, /O1, /O2,
/Ox through `set_file_flags`; CodeWarrior's -O0 to -O4 on GameCube, Wii and DS). Next: plan the probes from the unit's own objdiff rows, judge them through `try_compiler`'s per-file path
(`app/filecompilers.py`) and offer an exact one as the file's compiler change. Every project-mode console. The PS1, PS2,
PS3 and PSP columns run only the flag rules (`-G`) and the neighbours' vote today, unchecked on a real game: their
consoles have no hints of their own (`Console.profile_probes`) yet, such as an earlier compiler a game mixed in.
Adopting the neighbours' profile when the saved C scores strictly better under it (`adopt_neighbours`) waits on the
same per-file path: in project mode it would change a whole source file's compiler, so it would have to be a file
change checked on the file's matched functions first, never a function's alone.

### Deep passes that climb under a closer compiler profile

A deep pass scores candidates only under the function's own settings; other profiles are exact-only probes. An N64
game's `strcmp`, from a library built with GCC's scheduling off, matched with `-fno-schedule-insns
-fno-schedule-insns2` and three loops' loads reordered together, but under the function's `-O2` every reorder looks
like no change, and with the stored C that profile scores worst of all (83.5% against 97.2%), so neither the flag
search nor the permuter can find it (docs/COMPILER_MATCHING_LEARNINGS.md, 19 November 2026). Next: when a flag
variant comes closer than the function's own settings (the flag search now tries both scheduling flags; `-fno-schedule-insns2`
alone took it to 99.1%), let the deep pass score a share of its candidates under that profile, and under the
scheduling-off profile try statement orders that follow the target's instruction order; a match there goes through
the existing profile-bundle recheck before the function's settings change. Every console whose compiler has
scheduling flags (GCC and EE-GCC, SNC's `-Xsched=0`).

Done for every console's installed compilers (`app/compiler_fingerprints.py`, `app/profile_climb.py`): the deep
pass reads a function's habits from its bytes (where the frame is made, save order, delay slots, branch-likely,
moves, frame rounding, multiply/divide result reads), compares them with what each installed profile and its own
compiler's flag variants make of a small probe, measures the best-agreeing ones on the current C and, when one
scores it strictly better than the function's own settings, climbs under it with the same proposals before the
local repairs; an exact pair goes through `deep_profiles.probe`'s recheck and suggestion. Still to do: statement
orders that follow the target's instruction order under a scheduling-off profile (the `strcmp` needs them).

### ROM projects as project folders: editable units

Importing a ROM can now also lay it out as a project folder (`rom/project_layout.py`): the rebuildable export plus
guessed source files in `units.json`, each provisional until all its functions match. Its `objdiff.json` groups the
export's per-function units into one progress category per guessed file, and their targets are built, so the folder
opens in objdiff as it is. Every later export refreshes both. People (and any tool) can edit the folder's C, one
file per function as the export writes it: Refresh project folder judges each file changed or added since the last
write (`sources.json`) like the function page's Try, at the function's real address, credited to "you", then
regenerates the folder; an edit the project didn't take is written back in place or beside its function as
`.kept`, never lost (N64, PS1 and PS2 demos: `tests/test_project_layout.py`). A file may also hold several
functions (named after its guessed unit, or anything else): each is judged with the others' definitions taken out,
and a matched one is then built from a file of its own. A save records that the project is a project folder, and
Open a saved project sets the folder up again from the restored work; reimport keeps it (its next refresh regroups
the units). Agents still work through ROM mode. Next:
- the project page measuring the folder with objdiff as it does a fork's (today it shows ROM mode's own counts);
- agents, autopilot, the permuter and polishing working in the folder through that adapter (this clears
  linked-image exports' "—"), and a matched unit exported as one file once all its functions match;
- regrouping the units on their own after joins, splits, function-end reports and compiler-range changes, keeping
  confirmed units frozen (today Refresh project folder regroups them, from the project as it is then);
- better file seams where padding says nothing: on the PS1 and PS2 demos no padding separates objects (or every
  function is padded alike), so only 1 of 18 files is found. Candidates: each object's `.rodata`/`.data` block
  following the code's order, library signatures, and the boundaries agents confirm by matching;
- the folder's edits not yet taken (written back, `.kept`) in saves too; the PSP demo run with the checkbox.

### N64Recomp: a playable game from day one, and a reference for every function

Plan in docs/N64RECOMP.md. N64Recomp (MIT) turns each of the game's functions into C that does exactly what the
instructions do:
- **Fallback:** a port uses that C wherever the project hasn't matched a function yet, so a WebAssembly or
  N64ModernRuntime build plays before the decomp is done, and becomes decompiled C one function at a time.
- **Reference:** the same functions are a reference beside the reversing emulator. Recorded calls, run through the
  recompiled and the decompiled C, show where the port's C behaves differently even though its bytes match (the
  backwards race start's lost `$v0` would have shown on its first call).
- **Built:** the fallback in the native builds (Play, the app export, the Miyoo Mini's): a function with no matched C runs as its
  recompiled C, natively in the host, bridged both ways (docs/N64RECOMP.md, phase 2). In every build (the browser's,
  a GitHub runner's, any without recompiled C) a function with no C yet also runs from the player's own ROM, interpreted
  (docs/PORTING.md, "Functions with no C yet"), so no build needs the game's code; float arguments through function
  pointers and structures passed by value reach interpreted code as o32 passes them. What N64Recomp refuses, and
  code the split doesn't list that recompiled code calls, runs in the interpreter too; recompiled loops give other
  threads their turn. Left: float arguments through function pointers into recompiled C (its pointer bridges take
  integers), and the interpreter's speed (a function hot enough to matter is the one to match first).

Phases:
- pin and build N64Recomp, and write its configuration from the split;
- differential tests per function;
- the WebAssembly port with recomp where there's no matched C, with bridges generated from `sigs.txt`;
- N64ModernRuntime native ports;
- functions swapped to decompiled C as they match and pass their tests.

### The function trace on other consoles

The function trace (`app/function_trace.py`) needs `Console.emulator` with `run(..., breaks=, first_only=, scenes=)`: a
break on every function that reports once per scene. N64 has it (mupenRE). Another console gets it when its emulator
can break on execution: the frontend's `EMU_FIRST`, `EMU_SCENES` and `EMU_BREAK_FILE` (consoles/n64/emulator/frontend.c)
are the model. Left on N64: scenes found by themselves (from the game's own state, not VIs the user names), and a
trace that follows overlays loaded at the same address as separate functions.

### The reversing emulator for agents, ports and other platforms

The N64 import runs the game too, when the emulator is installed (consoles/n64/loaded_code.py): 20 seconds of it in
about two, pressing Start and A, with RAM written five times. A function the known code calls that's in no segment
and is code in RAM byte for byte as a stretch of the ROM gives its segment exactly, ROM range and load address; the
stretch the split has some of comes in as its gaps, a leaf function before the first frame starts it, and each one
found is followed for its own calls. When many cross-bank calls enter the middle of framed code, a longer run without controller input checks whether multiple callers and targets prove a different bank at the same RAM address; verified disjoint ROM ranges get separate scopes. A racing game whose small overlays each load at their own address had 48
functions its code calls in no segment (its main thread's code among them): its old split had 1,125 functions, a new
one 1,269, 39 KiB of code found only by running it. Left: code the game decodes as it loads (counted, not added),
a known segment the game runs elsewhere (reported, not moved), leaf functions just before a known segment's start,
and overlays a 20-second run doesn't reach.

- Other consoles: a pinned emulator each with write and execution breakpoints (`Console.emulator`, whose N64
  part is `consoles/n64/emulator`), PS1 and PS2 first.
- A breakpoint run starts in the slower interpreter from boot: a savestate taken at `from_vi` by the fast one would
  bring a late watch from about 40 s to a few.
- Compare with the emulator in Play: the port's memory at a frame against the console's at the same moment, the
  first differing range named by symbol (the port's frames and the emulator's VIs line up through the input script).
- libRetroReversing's function-call log (which functions ran, with what) read back, for a call-by-call comparison
  with the port's own trace.
- N64Recomp's output as a third reference, beside the emulator and the decompiled C (next item).
- Windows: "—" for now (the frontend loads the core with `dlopen`); a ROM that never starts its video interface
  counts no VIs, so only breakpoints and the timeout end its run.

### decomprepair: its own repository, a C parser, and other processors

- Move the 36 repair families still in `app/` that need a project or the network behind an interface the app
  passes in, so they can move too.
- Read C with tree-sitter instead of regular expressions (comments, strings and nesting handled once), keeping
  the regular expressions for code tree-sitter can't parse (macros, old dialects).
- Readers for PowerPC, x86 and ARM (today the evidence is MIPS).
- Publish it on PyPI, so other projects can depend on it by version.
- N64 display-list textures (0.3.0) read only uncompressed lists. Next: lists inside compressed blocks (a
  Turok-engine shooter's RNC-packed models), textures loaded as a sub-rectangle of a wider image, multi-tile and
  mipmapped tiles, and a file's displacement from the code that loads it where the file itself can't decide.
- N64 games whose textures sit in their own containers still need a recogniser each: raw texture data in MIO0,
  Yay0, Vpk0 or FLA2 blocks, sized by code or tables (a futuristic racer, a jet-ski racer, a snowboarding game,
  a monster-battle game), Rare's other packers, and a survival horror port. Done in 0.4.0: an off-road RC racer's
  chunked-RNC filesystem (I64 images) and a platformer sequel's deflated model table. Done in 0.5.0: the UV FORM
  filesystem of a flight game and a beetle racer (UVTX files drawn by their own display lists). Done in 0.6.0: a
  demolition game's texture table and its six codecs (widths inferred, 96% agree with its decompilation). Done in
  0.7.0: a fighting game's relocatable file table (VPK0, pointer chains, display lists and sprites). Done in 0.8.0:
  a party-game series' main filesystem (three packings, image packs, FORM model bitmaps).
- That series' HVQ-compressed backgrounds are not decoded yet: the games' own HVQ2 decoder is still assembly in
  their decompilations (only its setup is C), and the SDK's source can't be used. It needs that decoder decompiled
  or its routines reverse-engineered.
- A snowboarding sequel's tiled backgrounds (3 segments) use another layout than its texture sheets.
- A puzzle game's fork declares ~3,900 images, but in a config that splits a decompressed copy its build makes;
  ROM Explorer reads only the game file whose hash the import recorded. Reading a derived image a project verifies
  (its checksum file matching the copy on disk) would show them.
- Done in 0.9.0: a glove platformer's FLA2-packed texture banks.
- A monster-battle game builds its display lists in code from its own tables, and keeps raw texels in Yay0 blocks
  with no format or size: its textures need those tables read.
- A squirrel platformer keeps 7,762 deflated files with no headers (texels, then a 16- or 256-colour palette);
  their formats and sizes are in the models that use them, which aren't read yet. Guessing them from the bytes
  shows about half as noise, so none are shown.
- That fighting game's material textures (MObjSub, sized by the code that draws them) are not shown yet.
- That demolition game's widths could come from the code that draws each texture instead of being inferred.
- UVTX files whose palette is another texture file (which one comes from the level) are not shown yet.
- That platformer sequel's ~2,000 sprite assets (`0103…`) and its models' smaller mip levels.
- A Turok-engine shooter's front-end images (a small header with a type, dimensions, then RGBA16 pixels, RNC-packed)
  are not recognised yet.
- Move the tests here that only need a compiler to decomp-repair, with the compilers as an optional part.

### decomp-assets: other consoles, and other projects using it

- Recognisers for PS1 and PS2 assets under `decompassets/ps1`, `ps2`, beside `n64`.
- A command (`python -m decompassets IMAGE`) that writes what it finds as a splat or Torch asset list, so projects
  that extract from offsets can start from it.
- Publish it on PyPI, so other projects can depend on it by version.

### ROM Explorer: image adapters and deeper asset analysis

A forked decomp is explored on the user's own game file in it (the one whose SHA-1 the import recorded),
with its splat config's code segments when that config splits exactly this file: 48 of 64 forked N64
projects checked. Still missing there: function references (a fork's functions have no ROM offsets until
its symbols or map are read into the database), forks whose original is a disc or a folder (GameCube/Wii,
PC, DS), and forks that record no hash for their game. Object-build projects need adapters from their
original images and sections to units, relocations and runtime addresses; until those mappings exist,
ROM Explorer explains the gap instead of guessing offsets from objdiff.
Imported ROM analysis images can include expanded code; a separate physical-media view
with verified expansion/container mappings is still needed. ROM mode's shared image
adapter also serves other imported processors; demo validation currently covers the
four MIPS ROM columns in the table.

Extend the current block-local loader/buffer evidence through indexed file-ID tables,
mutable memory, cross-branch paths and arbitrary interprocedural consumers. Establish
asynchronous DMA completion before presenting runtime guarantees. Extend native texture-bank
recognition to other consoles and additional direct-color/mipmapped layouts. Add console texture tilings, stronger raw-image dimension/palette inference beyond the current comparison
gallery, other display-list/model-container and skeleton formats, runtime-accurate material rendering, other audio banks/compression formats, compressed B1 control graphs, alternate ADPCM book orders and music-sequence synthesis. Current source groups and named contracts are static evidence, not runtime
proof; raw preview choices remain manual interpretations.


### Your own compiler for GameCube, Wii and DS

Their projects (dtk-template, ds-decomp) take CodeWarrior by version from the community's compilers archive, which
holds every build known, so no game has needed one of its own yet. When one does: the project's build gets a
compilers folder of the user's beside the archive's (dtk-template's configure.py reads one), and the console lists
its versions (`Console.kit_compilers`), as Windows PC does for Visual C++ through `--own`.

### GameCube, Wii and DS: the rest of the table (#232)

PC got these first; these are the columns still short. In progress this round: a DS autopilot that says why it has
no drafts, and the DS latest/best attempt switch (PR #254). The rest:

- **Drafts in project mode** (`app/drafts.py`, `app/forkengine.py`). The background drafter starts only for a ROM
  project or a console whose `own_drafts` is set (PC), and `redraft` refuses a project-mode console that isn't PC: a
  GameCube or Wii m2c draft is made once and never follows the headers, and DS has no draft at all, because
  `forks/drafts.py` looks for assembly in the project tree and a ds-decomp project keeps only delinked objects. Make
  the drafter cache and remake m2c drafts when a header changes, let `redraft` pass an agent's declarations to m2c
  (`seeds.generate_from_asm`), and for DS read the unit's target object (`ForkProject.unit(...).target`) or write a
  temporary `.s` for m2c. The DS autopilot's "no drafts" guard is in progress this round.
  MIPS project drafts can fall back to a complete, unambiguous reference-object function when the project's assembly
  cannot be parsed; equivalent object-to-draft readers for PowerPC and ARM remain **—**.

- **C++ methods as `Class::method` on GameCube, Wii and DS.** The rewrite is `Arch.method_draft`, which only x86 has
  (`arch/x86.py`), and the class reader is MIPS and x86 (`classes.py`); both need the PowerPC/ARM readers in "C++
  classes and struct layouts for PowerPC and ARM" below. Then `_method_draft` (`app/forkengine.py`) and the brief's
  class lines work without a console-specific branch.

- **Check again and Reimport on GameCube/Wii; Reimport on DS** (`Core.recheck`, `Console.on_start`,
  `Console.reimport`). Check again calls the console's `on_start`; GameCube/Wii keep the default no-op, so they only
  set aside code no C makes, and `reimports` is PC's alone. Give `consoles/gc_wii/scratch.py` an analysis step like
  DS's `consoles/nds/recover.py` (dtk's splits and assembly, through `ForkEngine.reanalyse`), then a reimport that
  runs dtk again and pairs functions by address; DS's reimport runs `dsd` and `recover.py` again.

- **Compiler map, survey, range checks and flag search on GameCube, Wii and DS** (`app/filecompilers.py`,
  `app/rangecheck.py`, `ForkEngine.search_flags`). The map and the judge's survey work over source files where
  `Console.file_compiler` is set: a GameCube, Wii or DS program names no compilers, so the survey tries up to six of
  the project's own versions, nearest its own first, and range checks use the same candidates; a public fork's build
  decides alone. Their agents are offered `compiler_map`. `search_flags` is not offered, because `Console.file_flags`
  is `None`: start with per-file flags in dtk's `configure.py` and DS's build config, then `file_flags`/`flag_variants`
  as PC's.

- **Pieces of functions on ROM projects and GameCube/Wii** (`Console.join_functions`, `rom/split.py`,
  `arch/mips.py`, `arch/ppc.py`). DS (`recover.merge_pieces`) and PC (`scratch.merge_pieces`) join what their
  analyzers cut, and their agents are offered `join_functions`; N64, PS1, PS2 and GameCube/Wii have neither a piece
  rule nor a join (GameCube/Wii refuse one before any votes and don't offer the tool), though a saved layout can be
  joined (`rom/split.join_saved_functions`). Add `Arch.piece` for MIPS and PowerPC, then a ROM project join that
  keeps the split's layout and rebuilds; GameCube/Wii join in `consoles/gc_wii/scratch.py` as DS's does.

- **Kernel and SDK library code set aside and named (N64, GameCube, Wii, DS)** (`Console.sets_aside`,
  `consoles/*/scratch.py`, `arch/arm.py`). PC and Xbox set aside the code their compiler and libraries generate; these
  consoles count their SDK's linked-in library code as the game's, and DS's BIOS calls are set aside as assembly
  without their names. Start with known-library signatures or a hash list (`Console.library_candidate`, `kits/` for
  SDKs) and name the DS `svc` numbers as PS2's syscalls are (`consoles/ps2/syscalls.py`).

- **The game's own debug symbols on N64, PS1, GameCube, Wii and DS** (`Console.debug_info`/`debug_of`,
  `consoles/ps2/debuginfo.py`, `consoles/pc/debuginfo.py`). PS2 reads STABS/DWARF 1 and PC its PDB, map and COFF
  symbols; these consoles return nothing. Start with a map or SYM file the user's copy has (the common retail
  formats carry none), then the DWARF a full ELF or development build keeps, and give the function's brief its
  prototype and types through `debug_brief`.

- **Saved best attempts in a new copy (project-mode games)** (`app/saves.py`, `_save_best` and `_judge_saved`). A
  project's save writes each open function's closest attempt, but restoring a save judges the matches and leaves
  `best/` behind. Open those attempts in the new copy too, by function name, and keep them as the functions' best.

### PlayStation 3 from your own copy

ROM mode, as the PS2 and PSP: you give decompdecomp the game's program decrypted (EBOOT.ELF: a SELF is refused, it
never decrypts anything), it splits it (the module descriptor's functions first, then calls and prologues), and the
judge links each candidate at its address and compares what each instruction refers to (`arch/ppc64.py`: TOC slots,
function descriptors, the call-site TOC restore). Its imports are named from their NIDs and its kernel calls from
their numbers (PSL1GHT's lists, MIT), and their stubs set aside. It builds with the free ps3dev GCC (the demo) or your
own SDK's compiler (the `ps3sdk` kit: the game's `.comment` stamp picks the copy). Every feature of the table ran on
its demo (`projects/demo-ps3`), and a decrypted retail game (22,482 functions, SDK 2.5.0) imported whole: its module
descriptor (Sony's 8-byte pairs), its import stubs (all 194 named), its nameless sections and its SDK read as they
are, and its functions matched through the judge with Sony's GCC rebuilt from its GPL source (SDK 2.5.0, the
game's own), a getter of a global among them: that game reached its globals through GCC's minimal TOC (r30), which
the import reads off the code and builds with (`-mminimal-toc`), and its linker didn't narrow any TOC load. What's left:

- **The period compiler without an SDK.** `packaging/ps3-gcc/` rebuilds Sony's `ppu-lv2-gcc` (SDK 1.9.0, 2.5.0, 2.7.0) from
  the GPL parts of its published source; its `toolchains.toml` entries wait for it to be published.
- **Drafts.** m2c has no PPC64 target: a ROM-mode Ghidra draft (as PC's) would give PS3 drafts, autopilot's draft
  phase and `redraft`.
- **The processor's readers.** `arch/ppc64.py` has no field accesses (`guess_struct`), class reader (`get_class`),
  piece rule or compiler map yet; the unstripped program's DWARF types and prototypes aren't read either.
- **Later:** the rebuildable export, PRX modules, SPU programs.

### Xbox: what's next

The original Xbox is a beta PROJECT-mode console: decompdecomp reads your default.xbe (or an .xiso / Redump .iso),
makes it a Windows program at the same addresses, and from there it is the PC path (Ghidra, COFF objects, objdiff,
`ninja rebuild`, which writes your default.xbe back byte for byte). With your own XDK set up in Setup (a kit:
`kits/`), its library code in .text is set aside and a game of an early XDK builds with that XDK's own Visual C++.
On Windows a game of Visual C++ 7.1 needs your XDK: the msvc pack's 7.1 doesn't start there, the XDK's copy does.
Three retail games imported and rebuilt byte for byte (thousands of functions each). All three were built with
link-time code generation (/GL, /LTCG), as most Xbox games were: the import tells it from the program (or the import
dialog says), units build in harness mode (`tools/ltcg.py`: the unit, a driver calling its functions as the game's
call sites do, and stand-ins, linked /LTCG by the compiler's own linker through wine), briefs show each function's
convention, `standins_for` writes a starting harness, and a register-convention function of a retail game matched
through its driver. Briefs also say when a function is a member function (its `this` in any register) and of which struct,
and an attempt whose function got another convention than the original's says which registers differ. What's next is
real games: a whole one rebuilt from C, then the console's status can say recommended.

### Game Boy Advance from your own copy

ROM mode, as 1.0.2 had it: luvdis (MIT) finds the functions, agbcc (pret's GCC 2.95 rebuild) compiles the C, the
ARM/Thumb judge links each candidate at its address and compares the bytes, and the export rebuilds the cartridge.
The console, its header check, its demo, the luvdis splitter, the ARM/Thumb judge, editing and the export are back
(`consoles/gba/`, `projects/demo-gba`): the demo imports, all 123 functions are found after splitting/adding the
merged ones, 107 of the 114 with C match through the engine, and the export rebuilds it byte for byte with 71
functions as C. What's left:

- **Compilers.** `agbcc`, `old_agbcc`, `agbcc_arm` and `agbcp` (agbcc's C++ frontend with STLport; Linux build, run in WSL 2 or the Mac's VM runner) are selectable, per function or address range, with the
  compiler map, the survey, range checks, flag search and the installed-compiler comparison; no real game has been run
  through them yet. Still missing: a real C++ game run through `agbcp`, Camelot's patched GCC 2.96, and import-time detection of which parts
  used `old_agbcc` (today a function has to be tried or surveyed). pret's Linux and Windows release of `agbcc_arm`
  writes wrong `float` and `double` constants in a function's literal pool
  (docs/learnings/finding/agbcc-arm-float-pool-words.md); only the Mac build, made from source, is fixed.
- **ARM functions.** A split finds those that save their return address on the stack, and gives them an
  `agbcc_arm` range; ARM leaf functions have to be added by an agent (`split_function`), and projects imported
  before need a reimport to get any. Hand-written routines that save what they use are set aside as assembly. Run on
  one real game (4 MiB): its five ARM functions, all hand-written, were found and set aside, and the export rebuilt
  it byte for byte; no ARM function compiled from C has been seen in a real game yet.
- **Free matches.** ARM/Thumb look-alikes and twins, and the permuter's GBA weights (`agbcc` now maps to GCC's
  weights, but it wasn't run here); twins across games need the per-function Thumb mode too.
- **Code readers.** C++ classes (`get_class`), struct layouts (`guess_struct`, no `Arch.field_accesses` for ARM) and
  the game's own debug symbols aren't GBA readers yet.
- **Pieces.** The analyzer finds pieces (`arch.arm.piece`), but ROM projects have no join tool; `report_boundary` and
  saved-layout joining work at 2-byte boundaries.
- **Tidy** a source file is project mode only; a GBA ROM project's C is the database's.
- **Cartridge data.** ROM Explorer recognises `LZW.` streams, `DPAK` archives with their pictures, and GAX sample
  banks (decompassets `gba/`). Not yet: sprite banks and level records inside those archives, GAX songs and
  instruments one by one, and the BIOS's LZ77, Huffman and run-length blocks.

Only agbcc's free tools are needed; the BIOS, Nintendo's SDK and the cartridge logo never are (the demo's logo is
blank).

### Newer Windows games (Visual C++ 2012 to 2015)

PC projects build with Visual C++ 6.0 to 2010 (phases B and C are done: Recently done). The import already tells a
newer game apart (its build, /GL, 64-bit, DRM); what's left, one phase at a time. Visual C++ 2017's compilers are
installed (`msvc2015`, Recently done) and can be chosen per file. A game built with a Visual C++ no pack has (2012,
2013, 2015, 2019, 2022, or another build of a packed version) builds with your own copy of it: the `visualcpp` kit
(`kits/`), set up in Setup from your Visual Studio's VC folder, matched to the game's Rich header by build (2015 and
newer through wine). Without a copy, games built with 2017 and newer are still refused at import.

- **What 2005-2010 still lacks.** The newer exception-handling tables (`__CxxFrameHandler3`) need the stub rules
  tested again (a game rebuilt with 2010 tools: 6,583 stubs found; a 2005 game built without C++ exceptions: none).
  2005's RTM isn't in the pack: its Rich header build is SP1's (50727), so SP1 builds both, and a game of 2005-2006
  may need RTM (decomp.me's `msvc8.0`). wibo 1.2.0 doesn't run these compilers' linkers (`lstrcmpiW`, added to wibo
  after it), which only the demo's build needs. On a Windows computer the pack is untested: there the compilers need
  their C runtime (msvcr80, msvcr90 through side-by-side manifests, msvcr100), which wibo has built in.
- **D, 2012-2013, then 2015, then 2019 and newer.** The same, per generation: SSE2 float code by default from 2012,
  and one toolset for 2015's updates (Update 3 brought the new SSA optimizer). Until then 2015's games build with
  2017's 14.16, 2019 and newer's too, 2012-2013's with 2010 SP1. A game linking the C runtime from DLLs builds with
  /MD from 2015 on; older games doing so (msvcrt.dll, msvcr71...) don't yet. /MD is the whole project's, from the
  program: a DLL of the game's built the other way (/MT where the program has /MD, or the reverse) builds as the
  program does, and its calls into the C runtime may not match; the import says which. Giving each program its
  own needs per-file flags that a file keeps through split_file.
- **Files split off before split_file kept their flags.** Until #346 a file split_file made got its source's
  compiler but not its flags, so a file split off one built with /Oy- builds without it, and its open functions
  that keep a frame can't match. New splits get their own (`split_flags`); the files split before stay as they are
  until an analysis step (`WindowsPC.on_start`) gives /Oy- to each file whose functions keep a frame, has no entry
  in `file_flags.json` and no matched code, as step 6 did once.
- **E, whole-program optimisation.** With /GL the linker generates the code for the whole program, so one file's
  object says nothing about the program's bytes. Find out whether some functions can be judged by compiling their
  file with /GL and linking it with /LTCG against stubs; until then a mostly-/GL game isn't started.
- **Visual C++ 2017 on Windows, and /Zi under wine.** On a Windows computer the 2017 pack is untested. Under wine,
  /Zi with /FS fails (C1902: no mspdbsrv), which no project's build uses.
- **F, 64-bit games, what's left** (64-bit games start: Recently done). Each Visual Studio version's own 64-bit
  compiler, with its pack (2017's builds every 64-bit game until then); your own Visual C++ copies (the `visualcpp` kit)
  are now read for both their 32-bit and 64-bit compilers, including an x64-only copy, with distinct ids and
  target-filtered choices (user-supplied Wine compilers get the build environment even without a downloaded pack).
  Visual C++ 2019 and newer write a 64-bit C++ function's exception data in another form (`__CxxFrameHandler4`'s,
  their default), which `funclets_x64` doesn't read yet: such a game's funclets stay functions of their own, which no
  C makes. Autopilot's exact drafts of tiny shapes (`drafts.exact`) read 32-bit code only: a 64-bit game gets Ghidra's
  drafts. PDBs and maps of 64-bit games are read as 32-bit ones are, untested on a real game's. A whole-program
  optimised game's cold parts of functions, which `.pdata` chains to a function elsewhere, stay functions of their
  own.

### PSP: encrypted programs, ZSO images, imported names
Most retail PSP programs (EBOOT.BIN) are encrypted, and decrypting them takes Sony's keys: decompdecomp doesn't
carry them, so the user imports a decrypted copy (PPSSPP can save one). A pinned, checksummed decrypter installed
from Setup, like a compiler, would let a UMD image import as it is, and its encrypted modules with it (left out
now). Also: a module's own $gp isn't the judge's (one per project: a module that keeps small data where the main
program doesn't gets its own flags, but its $gp-relative data is named from the main program's $gp), its imported
variables (.rodata.sceVstub) aren't named, ZSO images (LZ4) aren't read, SN's pspsnc is tested on the demo only (no SN-built game was at hand: the
readable one is CodeWarrior's, the others encrypted), and the 2.4.1 CodeWarrior some games were built with isn't
archived (3.0.1 matches small functions;
bigger ones unverified).

### PSP drafts: the Allegrex's own instructions
m2c has no Allegrex target: the EE's reads PSP code, and knows `seb`, `seh` and `madd` but not `min`, `max`, `ext` or
`ins`, which PSP GCC emits from plain C. Drafts have `M2C_ERROR(unknown instruction)` there, and those functions
rarely match from autopilot (the guide tells agents what each one is). Rewriting them for m2c before it reads the
code (`min` as `slt` and `movn`, outside delay slots) would give those drafts their arithmetic back.

### Windows distribution

The Windows release MSI bundles Python and the app, creates Start and desktop shortcuts, and updates
through the app. Next: sign the installer and check for WebView2 and WSL during setup.

### Better splits reach existing ROM projects

A ROM project (N64, PS2) is split once, when it's made: a better split (code splat misses, function ends, compiler
ranges) only reaches games added after it. DS projects get theirs at start (`NDS.ANALYSIS`,
`ForkEngine.reanalyse`): versioned, kept only when the rebuild is unchanged, and the project's activity says so.
ROM mode needs the same, with more to carry: a split version in each project, and on start a new split whose
functions take over the old ones' work (matches, attempts, notes, claims) by address, kept only when every matched
function still matches and the export still rebuilds the game byte for byte. Functions the new split cuts or joins
go back to the queue with their old attempts as notes. Each improvement to the split bumps the version.

### How much usage each agent has left

Named Claude accounts can be assigned to helpers, with separate recorded usage (#45). Remaining allowance is
still planned. A window that shows, for each agent you use, what's left of its limits: the 5-hour and weekly limits of Claude Code
and Codex, and a monthly limit or the credit left on an API key where the provider says it. Helpers already wait for a
usage limit to reset; this shows it before they hit it, so you can pick which agents to start.

- Done: a usage limit is scoped to its own signed-in account and model. opencode signs in to each provider
  separately (the Zen console and the Go API), and some models have their own allowance, so a refusal there
  no longer pauses helpers on another account or model. The launcher and helper cards name the account.

### Big functions for every model

In a DS game at 58%, functions under 400 instructions were mostly matched, and 25 of the 29 over 400 were open:
40% of the code left, 10 of them never compiled. Agents of free models released them as "too big to transcribe in
one go", and they're right about the medium: a big function's Ghidra draft is 10-25 KB of C, more than one
compile_and_diff a model with a small output limit can send, and its assembly takes most of a small context.

The big ones that matched show the way. A 2,793-instruction switch matched in 2 compiles as 125 lines of C, and a
1,272-instruction one by a free model, in 2 compiles too: their cases are long runs of the same calls with other
numbers, and the agent wrote one-letter macros for them (`#define A(x) func_0206d4f8(x, 1)`). Two of the untried big
functions are in that file, macros defined, and their briefs don't show the match: a matched look-alike's C is shown
only under 3,000 characters.

1. **Briefs for big functions** (no new tool). Over 400 instructions, the brief says how such functions matched
   (macros for the runs of calls that repeat, the file's own macros listed), and shows a matched look-alike's C
   whatever its length, with its macros.
2. **One case at a time.** A `compile_part(function, part, code)` tool: the function's current C stays in its file,
   one part (a switch case, from the target's jump table: ARM's `add pc, pc, r0, lsl #2` and the branches after it;
   or a block between labels) is replaced, the unit is built and judged as always, and the answer is that part's
   rows of the diff. A first compile sends the skeleton (prologue, the switch, empty cases, epilogue). Each call
   carries 100-200 instructions' worth, which any model handles. The judge doesn't change: the function matches
   when objdiff says 100% for all of it.
3. **Several agents on one function, at once.** With parts, a big function can be held in parts: each agent claims
   a part, works on it with compile_part, and its change stays when the function's score gets no worse and no
   other part's rows get worse (the compiler allocates registers over the whole function, so a case can move
   another's; such a change is refused, saying which part moved). Agents see each other's parts land, through the
   file, and notes per part. Briefs give each agent its part's assembly only.

Measure each step on that DS game's 25: how many get tried and how far, against the week before. Step 2 is what
matters most for free models: step 3 adds speed, and contention on one file, so it waits until 2 shows parts can be
worked on alone.

### Library decomps built locally

Local SDK archives can now be paired with explicitly supplied C and declarations, then tried by exact fingerprint
with the destination compiler. The next step: match library decomps and
libgcc/newlib, built on your computer with the project's compiler (libultra on N64, the PS2 SDK libraries), and try
them as twins. Library sources are fetched only when you ask, never bundled: SDK code is the console maker's
copyright.

### Names from another build you own

Many games have a second build with symbols: a demo, a prototype, or a port to another platform. C++ symbols say the
class and the parameter types, so carrying them over gives agents real signatures. Pair functions by the text and
constants they use, spread the pairs through the call graph, and let the user approve the names in bulk (as boundary
reports are approved now). Names only: matching is unaffected. It also names the classes `get_class` finds.

### Other releases of a game

A game's releases (Europe, North America, Japan) are mostly the same code at shifted addresses. A Europe N64 rally
game matched and polished and its North America release at 62% shared 1,675 identical functions, yet twins matched
11 there: the donor's C names its own release's addresses. Done (app/regional.py, the overview's "Other releases of
this game"): a release found by its game code (N64, GBA: `Console.release_key`) or, on request, by identical code;
the user links it; functions paired (identical code in the game's order, then the rest by place); how addresses
move learned from the identical pairs' relocations; the other release's function and global names and its header's
missing types brought over through the checked bulk rename and header edit; and, first in autopilot's free pass,
its matched C with this project's names tried on each paired function (with the other release's compiler settings
for that function when only those match), its polished C on functions matched here. Pairs with the same
instructions and other numbers (app/regional_adapt.py) get the C fitted: the structs it defines laid out at the
offsets this release reads (checked by a compiler probe), offsets and constants that changed, a big global's fields
reached by byte offset moved as the address map says; and a variable inside one of this project's big blocks named
by its address (on a Europe/North America N64 pair: 177 of 719 open functions matched, 81 of them fitted). The
numbers are read from the instructions both releases have, lined up around added or removed ones; floats built from
immediates too (MIPS: `Arch.built_floats`); and each pair's names placed by its own relocations before the
game-wide address map (data inside a big block moves unevenly): 22 more of the 536 left. A big variable the C
reaches only by its fields starts where most of the pair's field addresses say, and fields that moved lay its struct
out again; the other release's header declarations come with C that needs them; a function a helper holds is tried
again at the end of the pass, and those still held are reported: 89 more of 524. Next:
- Structs from a shared header whose fields moved between releases: this release's own copy of the type, through
  the checked header edit (that game's header had none: its functions define their structs).
- Done: near pairs that still miss are real code change (an added call, a branch), not a single edit: a helper's
  brief shows the other release's C with this release's names, offsets and declarations, and the instructions
  only one release has or that differ (regional.brief).
- Done: before a helper gets it, the closest fitted C is edited where the code still differs (regional_edits): each
  differing instruction traced to its C line (the compiler's line table) and the edit it asks for tried there
  (`Arch.edit_hint`, MIPS: a constant, an operator, a comparison turned around, a load's width or sign, a call
  dropped or added), the best kept for a few rounds; then moved struct fields, array indexes and global offsets
  from the whole diff. On a Europe/North America N64 pair: 9 more of 441, 104 closer.
- Run it on PS1, PS2 and PSP games (their serials differ by region, so by identical code) and mark the table.
- Project mode: pair object files' functions (GameCube/Wii by game ID, DS by game code, PC by its executable).
Related: "Names from another build you own", for a build with symbols (a demo, a port).

### C++ classes and struct layouts for PowerPC and ARM

The class recovery reads MIPS and x86 (Windows PC: RTTI's names, the classes of code built without it, and their
fields: done), and struct layouts read MIPS and x86 loads and stores. Left: GameCube and Wii (CodeWarrior: the vtable
pointer often isn't at offset 0) with a PowerPC reader, and DS with an ARM one, in fork mode: a class reader and the
processor's `Arch.field_accesses` (`arch/ppc.py`, `arch/arm.py`), which `classes.from_facts` and `structs.py` use as
x86's do (`arch/x86_fields.py`). GBA gains the ARM reader too. Until then their agents aren't offered `get_class` or
`guess_struct`.

### A modding-ready check for the export

The export rebuilds the game byte for byte; mods need code that can move. Build a second copy with padding inserted
and report every address that is still hard-coded ("93% movable, 41 addresses left"). The matching build stays as
it is. A Windows PC project's rebuild puts each function back at the game's address in the user's copy
(tools/rebuild.py): moving code there needs its data delinked too, and a linker that lays the program out.

### A choice of runtime for a port

The user picks which runtime a game's port is built on, per game, where the console has more than one: for the N64,
libultraship (MIT; Fast3D renderer on Metal, OpenGL, DirectX; Torch's archive; builds on macOS with only the Command
Line Tools; queues that never wait, so decompdecomp's thread glue) or N64ModernRuntime (GPL-3.0; real libultra threads,
queues and timers; the RT64 renderer, complete S2DEX; reads the ROM at run time, so no extraction; RT64 needs full
Xcode on macOS for its Metal shaders). The kit becomes a list per console (`Console.port_kits`), the readiness report
and link check read the chosen one, and Port readiness shows the choice with what each needs on this computer.
Porting separates the build mode from the runtime. The N64 compatibility build preserves the game's 32-bit
memory layout. Play can use the local macOS RT64 adapter when configured. The adapter uses ModernRuntime's VI
registers and presents in an SDL3 Metal window. It keeps the compatibility host's scheduler, input, audio, saves,
and original RDRAM writes from the software RDP. The direct 64-bit C option and libultraship remain planned.

An Apple Silicon end-to-end demo used saved C, N64Recomp and the interpreter in one run and submitted the expected
framebuffer to RT64. A native graphics task captured in the reference emulator also reached RT64. Retail saves
still need live playthroughs. Raw cartridge DMA can now fill RAM and compatibility stack buffers, and local buffers
retain the eight-byte alignment required by original loader code. Two retail boot paths still need work: one
loads a relocated copy of libultra whose scheduler calls need to reach the host, and another calls its game entry
through a TLB mapping after a boot helper returns. Relative USO and UV analysis-bank functions and uncompressed USO
text are left out of static port builds until their runtime addresses and relocations can be resolved; loaded code
can still run through the interpreter. Next: support those banked C functions, verify more microcodes and games, support RT64 export,
replace the compatibility scheduler and device services where ModernRuntime can take them over, and add other
desktop builds.

### Ports: a native build of a finished game

A matched, polished game rebuilds for its console; the next step people want is a port. Plan in docs/PORTING.md:
a readiness report (extending the modding-ready check above), data migrated to C and kept only while the ROM stays
byte-identical, ROM Explorer's asset map written as a Torch config (offsets and types, no game bytes), a Port export
(CMake, libultraship and Torch pinned in `toolchains.toml`, glue for the main loop, input, saves, DMA and audio),
and a port-fix task for agents judged twice: the console build still matches and the port still compiles. N64
first (`Console.port_kit`), PS1 next on PsyCross; the rest "—" until a kit exists. First check: libultraship's
S2DEX coverage, then a hand port of one N64 game's boot, title screen and one track. Phase 0 is built (Recently
done: Port readiness report). Project-mode readiness is available for public and scratch projects on every
console. The project-build port adapters remain planned: preserve each project's headers, defines and translation
units when compiling/linking for a PC, map its own asset rules, then build Play/Export against the console's runtime.
The report exposes these gaps and never marks unavailable steps complete.

### A dev boot for the console side: Check pictures, a real game

Play beside the console now gives the emulator the dev boot's start (settings written at their retraces, the redirect as
a `j` patch; docs/PORTING.md). Check pictures, Check state and Check sound start from it too (a checkbox in each Settings,
`frame_compare.run_both(dev_boot=...)`). Still open: a built mupenRE running `EMU_WRITES` and the redirect (a homemade ROM did not
reach a retrace in a scratch copy, so it is untested there); the redirect catches direct calls on the console but only pointer calls in the port (a game that enters the
overlay by a direct call needs the build to route it through the table, or the recipe to write the state alone); and nothing has run on a
real game: the emulator's writer is tested compiled alone against a RAM array, not inside a built mupenRE.

### The Miyoo Mini export at full speed

The export runs the PC build's code (wasm2c, bounds checks, every access byte-swapped) and its renderer
(`render.c`: the RDP in floats, one core) on a 1.2 GHz Cortex-A7. On a Mac the racing game's build uses most of one
fast core; the Mini is roughly ten times slower, so expect it to run below full speed until: its frames are measured
on a device (the log's swap count); wasm2c's bounds checks are turned off (`mem32.c` already maps every address
the game may use); the renderer draws in integers on both cores, as Miyoo64's `gfx_soft.c` does (MIT:
keep its notice), or the frame is drawn at 320 wide where the game draws at 640. If that isn't enough, Miyoo64's
own route: the game's C compiled straight for ARM, which needs each game's big-endian data turned at load time.

### A software renderer for the libultraship runtime

A third back end for libultraship's Fast3D beside Metal, OpenGL and DirectX, drawn on the CPU: a native port
that runs without a GPU (headless machines, CI's screenshots, weak hardware). Start from Miyoo64's `gfx_soft.c`
(mr-finster/miyoo64, MIT: keep its notice), the software back end its fifteen native N64 ports draw with on a
handheld, under Fast3D. What carries over is its rasterizer: edge functions, the colour combiner evaluated from
Fast3D's shader ids, depth, NEON paths. What's new: it implements sm64-port's older C interface (26 calls, vertices
already projected on the CPU, a layout from its PSP port), while the libultraship that Torch pins has a C++
`GfxRenderingAPI` of about 45 (triangles in clip space laid out per shader, frame buffers created, copied, read
back and resolved, 64-bit shader ids, depth readback, textures for its ImGui menus). Waits for the native build
above to link and run on libultraship. Not a replacement for the WebAssembly build's renderer
(`consoles/n64/port_wasm/render.c`): that one draws into the game's own frame buffer as the RDP does, which
Fast3D doesn't.

### Browser room contributions

Delivered: normal GUI hosts serve a member-authorized browser workspace from the existing
restricted room server; no headless command is required. Saved C, read-only context,
claims and host-judged checks use the common ROM/imported-project pipeline. The browser
never receives target bytes or disassembly, private app APIs, file browsing or MCP access.

Remaining: local target disassembly/diffs from each guest's own file across processors,
browser context editing, compiler diagnostics that exclude target data, streamed identity
checking for large disc images and console-specific extracted-program identities. These
browser-only features are **—** across consoles until their adapters are implemented;
desktop rooms retain their existing support. Current browser identity checking handles
raw files up to 256 MiB and cartridge byte-order normalization; compressed discs need the
host's matching extracted program instead.

### A failed build step counts against its unit in make-built forks too

In a fork built with ninja, a unit whose build fails at a step before its object (objects linked into one, a
generated source) counts as not building: `ninja -t query` says what each failed step goes into. A make-built fork
has no such query, so only the failed target itself is counted, and an edit that breaks such a step there can still
be kept as breaking nothing. Make's own dry run (`make -n -W <file>`) or its database (`make -p`) could say the same.

### A list of open rooms (to investigate)

Asked for by a user: a page where you see the rooms running now and join one. Hosts would still host their own
rooms, as now (the host's decompdecomp is the room, through its tunnel or address); a small directory server would
only list the public rooms whose hosts chose to list them: the game's name and hash, the platform, % matched, members,
and the room's address, dropped when the host stops answering. Joining is unchanged: the guest's own copy of the game
must have the host's SHA-1, and only the work travels.

Before building it, find out:

- **Is it allowed?** What a public directory of rooms means legally for the project, in the places it's used: what
  it may show (titles are trademarks: name only, no box art or screenshots), whether listing a room makes the
  directory responsible for what the room does, and what notice-and-takedown it needs. Check that nothing a listed
  room sends is the game's code or data, for git projects too (forkroom.py: what a joining guest gets of the host's
  tree).
- **Who runs it, and for what cost.** The site is static (GitHub Pages), so the list needs a host of its own; a
  small worker with a heartbeat per room may be enough.
- **Abuse and privacy.** Listing is opt-in per room and off by default; a room on a plain address shows the host's
  IP, so only tunnelled rooms could be listed; room names need limits, and a host or the directory can delist one.

The answer goes here: build it, build part of it, or not, and why.

### Save folders watched on Windows

`app/folder_watch.py` watches save folders on Linux and macOS; Windows still stats every file of a save before and
after each tool call. `ReadDirectoryChangesW` with a fence like the macOS one (its notifications are asynchronous
too) would spare large saves that reading.

### The window's pages answered outside the app's process

The app's window now loads its pages through the MCP gateway (docs/MCP_GATEWAY.md, "The window's pages"): every
request goes on to the app unchanged, and four read-only ones (`/api/stats`, `/api/knowledge`, `/api/attempt-history`,
`/api/projects?brief=1`, app/window_reads.py) are answered by the reader process with the app's own handlers, away
from the interpreter lock the app's background work holds. Next:
- **Native answers for the hottest pages (phase 2).** As `gateway/src/native.rs` does for `get_assembly`: answer the
  most asked pages straight from SQLite in Rust, compared byte for byte with the app's handlers (like
  `tests/test_gateway_native*.py`). Start with `/api/stats` and `/api/attempt-history`, then the map.
- **The map.** `/api/map` is the window's heaviest read but needs what only the app has: rooms' remote claims and
  running function searches (send them with the reader's routes), its delta cache (the reader could keep its own
  and answer only full maps or deltas against its own signatures), and the derived snapshots it writes (the reader
  would read them only). `/api/mapcolumns` builds the compiler map.
- **More pages through the reader.** `/api/live` without its `sessions` section, `/api/state`'s parts that come from
  the databases, once the app sends the rest with the routes.
- **Browser sign-ins.** The reader answers only the window's secret; a browser signed in to `decomp serve` goes to
  the app, which keeps the sessions. And `decomp serve` has no window listener yet.
- The window's page moves to the gateway's port, so what it keeps in the browser's storage (the theme, a skipped
  update) starts afresh once; the port is kept in `.decomp/window-gateway.port` so it stays after that.

### Per-agent work selection (done)

The launcher and each worker card offer independent queue strategies, a best-match percentage ceiling and per-worker candidate-attempt limits.
Choices persist across sessions, apply to ROM/project mode and travel to the team host; automatic mode keeps
adaptive routing. Configured queues do not batch unfiltered neighbours.

## Later

- **Padding by processor (x86).** Retiring a pure-padding split head (editing.py `_cut`) asks the processor
  (`arch/`) for its own filler: MIPS zero, ARM/Thumb and PPC nops are now recognised and those padding heads
  retired. x86's reader exists (`arch/x86.py` — `0xCC`/`0x90` and the standard multi-byte nops) but isn't wired into a split path yet: `_cut` is
  ROM-only and PC/Xbox are project mode, so x86 padding heads aren't retired.
- **Better look-alikes.** A second measure (edit distance over opcodes) next to today's, and shared runs of
  instructions, which find inlined helpers and macros. Needs PowerPC and x86 opcode readers.
- **Decoders for data formats.** Tools that decode N64 display lists, PS2 GS/VIF packets and GameCube GX command
  lists for agents.
- **The permuter's C, tidied.** A matching variant from decomp-permuter can be hard to read; a polishing helper
  could tidy it, still matching.
- **Polish in the drafts.** Methods of known classes are drafted as `Class::method` in the brief; the polishing pass
  doesn't use them yet.
- **A Flatpak** on the GNOME runtime.
- **macOS signed/notarized** distribution and a menu bar tray icon.
- **macOS CPU and file-size caps** for compiler processes (Linux uses prlimit; macOS has the memory watchdog,
  `limits.CompilerMemoryWatchdog`).
- **A Deep Permuter memory ceiling on Windows**: its search processes are held to half the computer's RAM together on
  macOS and Linux (`app/deep_memory.py`); Windows has no process-memory reader there yet.
- **Windows memory caps** for compilers and project builds: the Job Object each one already runs in (`limits.attach_job`,
  which stops the whole tree at the time limit) can also cap its memory, as Linux's scopes and macOS's watchdog do.


Agent batches select the best scored continuation (baseline wins ties; all errors retain the starting C). Selection changes only the agent snapshot and displayed diff, never game files, attempts or judge verdicts, and is invalidated by the next submission, claim or context/settings change. Bounded stale-revision deltas avoid unnecessary full-source rereads; same-function edits remain serialized and stale edits never compile. Missing signedness/declaration-order selectors choose the next untried valid target. Compile/release feedback gives the remaining move-on budget, and repeated identical diffs recommend an applicable local family before another ineffective edit. Shared across ROM/imported modes.

Agents can call try_local_repairs to discover applicable repair families or test a named family list against one source revision, with six trials and the shared 60-second batch budget. Untried candidates rotate across families; normal claim limits and exact judges apply in ROM/project modes. Routine replies are compact; release/redraft handovers use the compact brief, and small whole-source edits receive one patch reminder per claim. A server cannot reclaim tokens already submitted by a CLI; patch savings depend on subsequent agent tool choices.

Agent-card matched and improved counters open project/worker-scoped, paged function lists with links to the function detail. List attribution follows the same current-match and historical-improvement rules as the counters. The native sort control has explicit focus styling and a compact layout.

Shared-header rejection trials are cached for up to 120 seconds in a bounded process-local cache, keyed by exact headers, project settings, matched members/targets, symbols and compile generation; identical concurrent trials coalesce. Only rejected edits are cached; accepted edits always run regression checks. This applies where edit_context is supported (ROM/shared-header coordination); imported source/header edits retain their ordinary project-build validation. Agent assembly reads can focus on a target symbol/anchor or the first available differing instruction (40-line cap), with ordinary paging as fallback. Anchor failures include bounded current-line/occurrence hints without fuzzy application, repeated stale deltas are suppressed, and family previews show actual changed lines.

Deterministic repairs can reuse a dead existing integer local for repeated member comparisons and try coordinated integer-address operand order for byte-pointer table loads on supported 32-bit processors. Both families run in the shared ROM/imported draft-repair pass and try_local_repairs, under existing trial/time limits and exact judges; they do not change compiler settings.
Conservative shared-header declaration preflight rejects clear primitive extern conflicts before regression compiles; uncertain declarations still use the ordinary judge. Agents can inspect later differing instructions or a bounded post-entry assembly page, and brief/draft section aliases avoid recovery turns. Bounded compiler experiments test up to six source/profile pairs against one revision, retain retrievable process-local evidence and never apply diagnostic matches. Imported trials restore source/compiler state and are not cached because external build inputs can change.

Volatile absolute-register lvalues can be tested as explicit uncached MIPS addresses; scalar reads and ordinary RAM globals are excluded. Local families receive stable mismatch-based advisory ordering, never filtering or bypassing exact judges. Near-match claim briefs retain full candidate C with a bounded target listing and full-detail tools. Compiler experiments accept current (including function-range flags, or imported per-file compilers where supported). Address/literal temporaries avoid splitting C89 declaration initializers.

Global permuter instruction, time-per-turn and turn-count limits are adjustable in
Settings, persisted and applied to new turns in both ROM and imported projects.

Captured-repair families coordinate dropping 2–3 simple trailing call arguments with local prototypes, literal struct-pointer byte offsets, and flat switch-case call distribution. They share existing ROM/imported local-repair budgets and exact judges. Process-local, scope-keyed observations demote families after repeated identical scored instruction diffs, without skipping compiles or normalizing source. Tool schemas distinguish compiler profiles from repair families; full/matched section aliases and actionable redraft guidance avoid recovery turns.

Agent batches can verify and cache missing baseline instruction evidence per claim/source/target/settings scope; imported verification restores the project through the diagnostic judge. A separate per-agent identical-output limit defaults to 8 (0 disables), releases the lease while retaining best source, and leaves no-improvement limits independent. Repeated batch warnings are compact with full warnings available on demand. Typed family selectors separate next/anchor/declaration modes, and paired adjacent-load scheduling candidates retain both loads and require the ordinary exact judge.
Agent cards have persistent metric reset baselines, total reported tokens and time
since the last improvement, retaining code, history and lifetime model accounting.

Repeated-output limits now remember bounded fingerprints across a claim and reset the repeat streak only for genuinely novel scored instruction output, catching alternating old results. Baseline summaries distinguish verified, scored and unverified evidence. Unknown inline repair categories map to other while retaining their original label and code submission. Shared local families can narrow array indices, split scalar floating-point lifetimes, and capture repeated pointer fields before aliasing stores; ordinary exact judges and existing budgets remain mandatory.

Function lists show check/improvement recency. Agent work selection supports oldest
checked first and a recorded-model untried filter in ROM and imported projects.

The shared deterministic repair pass now tries bounded unused scalar removal, scalar/pointer storage and adjacent local declaration order on supported 32-bit ROM/imported projects, preserving line layout and using normal exact judges. Close ROM misses rotate cached debug and optimization probes, two per pass, with manual compiler approval respected. Imported compiler flags remain owned by their build.

### Local source preparation and renewed free searches

¹ Imported builds retain their own declarations headers; reference-header injection remains a planned gap.

Opt-in Settings → Local source preparation reads explicitly mapped local reference bodies, preserves formatting,
applies supplied numeric retail macros and judges each seed before saving it. ROM mode installs improved seeds
with private per-function declarations; imported mode uses its existing build headers and objdiff judge. Both
modes share bounded preparation, cached trials and diff-focused permutation. External input changes renew bounded
random turns; the permuter's own improvements do not. See [the setup guide](docs/LOCAL_SOURCE_PREPARATION.md).

Remaining gap: imported projects cannot automatically inject a reference declarations header into the project
build. Their body must already compile against the project's own headers. This needs a reviewed header edit and
regression checking of affected units before it can become automatic.


Agent work selection now reaches small-function batches through the shared scheduler (including percentage,
model-history, attempt and lease filters). Paused queues wait without starting a paid session. Cooldowns and
local repair history use the function's compiler range, effective unit header, referenced symbols and target,
so unrelated symbols, other-unit contexts and progress bookkeeping do not reopen old work. Imported projects
also watch source includes and shared build configuration; unresolved includes conservatively watch include/.
Actual shared header/build changes still invalidate the corresponding evidence. Judged local misses persist
across claims and app restarts; failed builds remain retryable and explicit patch trials remain available.

Agent-reported historical candidate concerns are retained with bounded compiled alternatives and shown in both
ROM and imported briefs via get_function(section="quality"). Existing notes are labelled unanchored reports.
These are not semantic proofs: best scores, saved best C and the exact judge remain unchanged. Alternatives must
be rejudged in their current context. Custom generated dependencies outside the observed build/include files
still need richer build-system dependency records.

Shared deterministic repairs can stage a scalar store's byte address, route repeated pointer-to-integer casts
through an inline helper on supported 32-bit processors, remove/shrink unreferenced local padding, and narrow
an ordinary local when its existing uses already contain narrow casts. ROM and imported projects use the same
bounded draft/local-family pipelines and ordinary exact judges. These remain source hypotheses, not semantic
proofs or automatic compiler-setting changes; volatile, escaping and ambiguous cases are left alone.
Measured MIPS stack-only diffs can also propose two small missing-padding hypotheses when the prologue,
epilogue and every changed saved-register slot agree on the same positive frame delta. The optional iterative
phase uses its existing budget; agent local trials require measured evidence for their current source. Other
processors still use padding removal/shrinking until they have a corresponding frame reader.

A function drawer can launch a bounded deep permuter job for one saved, scored candidate in ROM or imported
projects, from its Deep permuter tab (upstream's design, `js/deep-permuter.js`, kept as upstream has it): a time and
a variant limit, the starting and best match, the gain, a progress bar and a run chart of each improvement, and the
last run after it ends. Compiler profiles, threads and maximum throughput stay with the project's Deep permuter. It bypasses the background queue's size and turn filters, visits the generated local repair list,
then uses ordinary random rewrites. Time/compile limits, progress, cancellation, normal judges and immediate
saving remain mandatory. Scoped misses survive another deep run; failed compiles stay retryable and cached
improvements must be rejudged. This does not claim to exhaust all possible C programs or compiler options.

Repair preflight filters provable plain-prototype arity errors in shared generated local families and ROM
permuter/reuse candidates, before the ordinary judges. Saved ROM GCC drafts get cached advisory warnings in
agent briefs and deep-search output. Planned: compiler-specific diagnostic flags for other backends and an
opt-in diagnostic build command for imported projects (their ordinary build diagnostics remain available).
Reuse discovery batches fingerprint names/cache reads and persists a separate cheap-discovery cursor; at most
half the remaining shared reuse time goes to that phase, leaving time for wider matching.

Project settings now offer a resumable deep permutation pass across unmatched functions in ROM and imported
projects. Each function's completed bounded turn is persisted with its source/build scope and budget. Unfinished
turns resume after restart; changed inputs become eligible again. Busy functions and candidates without scored C
wait without being marked complete. The pass uses the same local/random searches, claims and judges as a single
function, with a visible progress bar and stop button. No paid helper is launched.

Deep searches record trial counts and verified score reductions by rewrite family, with the complete random
rewrite lineage of each recorded improvement. The settings view shows current scoped queue counts and the
latest saved evidence; single-function output reports its phase and latest candidate. Tracking starts with
new trials; a final random rewrite can depend on earlier changes in its lineage. Results are evidence for
manual review and do not automatically reorder the search.

Agent cards show results first, with compact usage and timing, expandable details,
and a keyboard-accessible actions menu. The agent list scrolls with the page.

Exact-fingerprint partial C reuse now rejudges better saved candidates across local ROM and imported
projects, retaining only destination improvements and recording provenance separately from verified matches.
Trials are cached by candidate/target/context/settings, capped at 64 per pass and share existing search budgets.
Configured automatic cascades now queue compatible ROM and imported projects after new matches or improvements.
Exact transfers use the destination judge, independently of donor compiler settings. Wider similarity/template
search remains ROM-only; tracking dependencies outside an imported checkout remains planned. Imported reuse
snapshots local source/header/build inputs (at most 10,000 files / 32 MiB).

Cross-game transfer results use compact, responsive rows with separate provenance, result labels and score changes; recent partial improvements can be filtered independently.

Deep Permuter rechecks historical matches with the current header on local ROM projects before trying matched
same-game twins or searching candidates. The standalone saved-match recovery action can still try historical
headers. Saved-progress sync preserves scored drafts when their saved copies disappear or a replacement fails.
Project-wide passes can fill missing scored C by recompiling saved attempts, then trying Machine Drafts where
available. Room members receive recovered candidates through the host.
Compiler preflight pairs a corrected single-precision square-root call with narrowly scoped profile trials.
Exact fast-math results require per-function review. Register-only diffs get bounded operand-order and lifetime
trials. Boundary review highlights overlapping entries and corroborated PC-relative halfword table reads.

Cross-game checks live below Deep permuter in project Settings. Manual searches check all eligible candidates without time or trial budgets, including unfinished C, until finished or stopped. One stage indicator shows current donor/target progress. Shared metric buttons open results in a side drawer; full saved matches load on demand. Active manual searches reconnect to their existing server job after reopening the window. Automatic matching passes retain their existing limits.

Cross-game results can be collapsed per project without losing state on live refresh; Run now launches a dedicated, bounded cross-game check with progress and duplicate-run protection, in ROM and imported modes.

Deep-permuter trial measurements now retain scoring outcomes and elapsed judge time by rewrite family and phase.
Local follow-up candidates after a random improvement are counted separately, so their improvements and cost can
be evaluated without conflating them with initial repairs. Historic attempts remain in their existing counters;
new outcome and timing measurements begin when this version runs.

## Compiler profile cleanup in imported projects

ROM projects can consolidate rare profiles after exact byte comparisons and a final regression check. Imported
projects still need cleanup through their per-file build settings and objdiff unit checks, including stale-input
validation and rollback before any settings change is published. The app hides cleanup for these projects until
that path is implemented; their declared build commands must not be rewritten as ROM compiler ranges.

Project overview reads query SDK signatures by the game’s indexed fingerprints, reuse imported library reports, and prefer LibYAML’s safe loader for large compiler declaration maps. No judge or detection evidence changes.

### Compiler source-shape repairs

- Done: bounded short-array copy recognition, existing typed record accesses, lexical pointer scopes,
  synthetic one-shot wrapper alternatives, array-address sharing and paired conservative lifetime merges
  in the shared draft repair path. These are local compiler hypotheses, available to supported 32-bit
  ROM/project repair callers; incompatible compiler builtins fail through the normal judge.
- Done: one bounded regression branch in the persistent ROM/MIPS iterative repair phase, within its
  existing independent budget and rotation. Imported-project iterative search remains limited by the
  file-context adaptation already noted in `app/iterative_repairs.py`.
- Planned: infer new record layouts from verified multi-access evidence and adapt persistent iterative
  search to imported file contexts. Current repairs use existing simple record definitions only.

### Evidence-driven automatic repair search

- Done: persisted build-profile/mismatch outcome priorities in deterministic and random repair search,
  with minimum sample sizes, bounded nonzero weights and exploration retained.
- Done: target-aligned regional gains select the existing bounded regression branch in persistent
  ROM/MIPS iterative search and single-function deep search (both judge modes when rows are available).
- Done: bounded candidate-local inference of consistent scalar record fields in the shared draft path,
  including ROM and supported 32-bit imported-project callers. Shared layouts remain unchanged.
- Done: local, guarded triage of untouched repair examples, duplicate grouping and preserved manual reviews.
- Planned: broader real-game replay to establish whether inferred records or adaptive priorities yield
  more exact matches; the initial near-miss sample found no new matches from inferred records.

### Agent transcript efficiency

- Done: shared bounded pointer-chase reuse, independent scalar initialization order, terminal early
  returns and repeated member-store hypotheses, available to ROM/imported draft, permuter and local tools.
- Done: repair dialog batch/single-example compiler-output replay with explicit budgets, progress,
  cancellation and non-adopting results. Imported historical build input gaps remain as described below.
- Done: source-hash validation distinguishes cascaded provenance from the candidate that triggered it;
  random rewrite reports also validate the failed baseline hash before calling evidence direct.

- Done: the CLI preflight also executes read-only project_info through authenticated MCP before model
  launch; advertised tools alone cannot hide a failed helper/project association. Existing bounded
  lost-connection pausing from #194 remains in place.
- Done: declared byte-field F macros expand for the shared ROM/imported permuter input, including nested
  loads/stores. Unrecognised macro definitions and ordinary functions named F remain untouched.
- Done: bounded floating-product intermediate lifetime proposals in shared draft, permuter and agent
  local families. Existing casts/order remain explicit; loops, escaped locals and later live uses are excluded.
- Done: offline, bounded full-export replay for recorded ROM compiler profiles, with baseline/control
  validation and per-family rotation. Reports never adopt matches or alter example review state.
- Planned: standalone imported-project replay needs archived build inputs and historical headers; exports
  currently lack those inputs and are explicitly skipped rather than tested with guessed settings.

- Done: scoped diagnostic baseline preflight for generated agent batches, shared copy/scope/layout repair
  availability and adaptive priorities in ROM and supported imported-project callers. Explicit patches
  remain an escape path for correcting broken C; they still use the ordinary judge.
- Done: compact project-range summaries, normal-lease-preserving suppression of unchanged claim packets,
  explicit reasons for single-function batch fallbacks, and bounded retries for invalid authorization grants.
- Done: verified ROM agent symbol substitutions can complete recorded donor transfers using the existing
  unambiguous-provenance and independent-pair requirements. Imported transfer-origin support remains a gap;
  `repair_mappings.harvest` explicitly restricts this path to ROM projects.

- Windows compiler orphan cleanup after an app crash: add process birth verification and job-object ownership equivalent to the POSIX startup registry. Runtime timeout/tree termination is already supported.

Shared target discovery now covers ROM and imported objects, including assembly-only units, and local SDK
signatures. Explicit bounded cross-game passes populate the catalog; overview polling never crawls checkouts.
The results panel separates detected shared code, writable candidates, scaffolding blockers and verified
transfers. Imported function details expose the same grouped name hints. Native assembly units can receive
C candidates only when their existing build successfully probes the candidate object rule; references and
linked assembly remain unchanged. Projects without such a rule remain blocked and need a build adapter.
ROM → imported and imported → imported C are judged by the receiving project's objdiff configuration;
imported → ROM and ROM → ROM retain their link/byte judge. Cross-compiler exact candidates are permitted.

## Verified wrapper families and between-turn local repairs

Implemented: same-project small MIPS ROM wrapper reuse with one paired global-address substitution;
integer scalar-address lifetimes and ordered bitmask-store proposals in shared draft/permuter/agent paths;
and an opt-in bounded local pass after single-function agent near misses in both judge modes.
All proposals retain the normal judge and cache/budget gates.

Wrapper-family discovery on imported projects and non-MIPS targets: **—**. The initial index needs raw
ROM instructions plus resolved MIPS HI16/LO16/JAL relocation pairs. Imported objdiff units do not expose
that same target representation; an object-format adapter and equivalent relocation checks are needed.
Cross-project wrapper-family inference and multiple changing globals remain future work.

Transcript follow-ups: inherited-candidate declaration diagnostics/recovery, structured per-helper session
handoffs, credit-required model failures, target/supporting/full repair diffs and advisory pattern candidates
are implemented in the shared agent/repair pipeline. New bounded repair families use the existing local,
draft and deep-permuter paths and ordinary destination judges. Recovery only reuses unambiguous existing
single-line declarations; missing complex/multiline types still require an agent. Handoffs record exposed
notes/replies, not hidden reasoning, and never automatically execute suggested next steps.

- Done: local source preparation retains referenced mapped-file typedefs/macros; ROM preflight prioritizes bounded
  same-toolchain neighbour profiles; helper-only diffs explain target-call mappings without mutating symbols.
  Imported projects retain their own build headers/settings; no neighbour-profile override is applied to them.

## Library formatter repair learning

Implemented: approximate local SDK opcode leads, explicitly imported C macro dependencies, bounded
formatter source-shape combinations, target jump-table case order and historical-baseline warnings.
Shared C repairs reach ROM and imported-project judges through the existing draft/local/deep paths.
Library leads are advisory; they cannot rename code or count progress without the normal checks.
Target-table reading currently supports MIPS ROM assembly with bounded, mapped tables. Other
processors and imported object-mode table discovery: **—**, require their relocation/table adapters.
Approximate SDK hints in imported project mode: **—**, require reading the target unit object through
that mode's existing object-format adapter. Generic C source-shape repairs already reach that mode.
Source-less units mixing verified SDK assembly and unresolved functions are deferred during automatic C
preparation. Identify the remaining SDK bodies or split mixed units before opening their other functions.

- Done: typed SDK math-call mapping hints, allocation-extent advisories, bounded post-preparation compiler checks,
  and first-error compiler summaries with private full logs. Imported builds retain their own compiler settings;
  allocation/prototype hints are advisory and never alter symbols or record layouts.

## Target-guided local scheduling repairs

Implemented: candidate-owned missing first-call arguments evidenced by MIPS delay-slot loads,
byte-address alias hypotheses, single-field records across distinct call results, inverse record
access shapes, direct boolean masks, split call-result locals and compatible dead-result reuse.
Field-load capture tests offset orders observed in MIPS target assembly. Candidates are bounded
and round-robin by family; two-family bundles and the existing iterative/deep frontier keep
interactions available. Every accepted change still passes the ordinary destination judge.

Generic source repairs reach ROM and imported-project mode on supported 32-bit processors.
MIPS call/load evidence requires target assembly; other-processor argument recovery and
64-bit record layouts: **—**, need ABI-aware argument and pointer-width adapters. Shared
headers, symbol maps and compiler profiles are not changed by these local hypotheses.

- Done: explicit coherent reference source/header alternatives, same-file private helper prototypes,
  selected static inlining helpers, missing-macro/mixed-typedef advisories and a single bounded stale-input retry.
  Original bit-pattern object initializers remain verbatim; extraction rejects call expressions posing as definitions.
  Imported builds keep their own headers/settings: automatic SDK replacement there is **—**, requires their
  build system's existing header compatibility workflow. SDK-version identity remains advisory, not inferred fact.

Agent work selection now explains every strategy in the dropdown and selected-option help. The shared
`no_compiling_c` strategy restricts automatic and named new claims to open functions with neither a scored
candidate nor a recorded successful compilation, in both project modes; existing claims continue normally.
This is historical compile evidence, not a fresh build preflight or a claim that the function cannot compile.

- Done: MIPS raw-word I/O profile priorities, proven-address/width MMIO expression candidates, I/O local-storage
  candidates, and aggregate copies using existing byte-only records. Shared diff/preparation advisories flag
  constant and recovery-branch discrepancies without editing them. Ordinary judges, budgets and compiler approval
  gates remain. Imported projects retain build-owned settings; analogous target evidence on other processors: **—**,
  requires processor/ABI adapters. Existing one-retry stale preparation handling is reused rather than widened.
Captured lifetime follow-ups: split scalar casts from constant bitwise operations, reuse a dead unsigned
shift result in a store outside loops/gotos, and split a same-type floating cast before a product while
preserving factor order. Integrated with shared draft/local/deep families and advisory repair pattern views.
Isolated private replays recovered two recorded SN64 compiler-output controls with the new families;
a third selected KMC case was already recovered by the existing typed-temporary family. Replay recovery
is a regression result, not a new game match. Mixed/context-dependent examples remain for review.

- Done: mapped-file preparation tries up to eight unambiguous referenced object definitions verbatim before
  its extern-only alternative; explicit definition selections and paired contexts remain supported. Named-buffer
  address candidates require an existing array declaration and raw MIPS address evidence. Typed runtime-helper
  call-only diagnostics, entry-context/NOP/record advisories, and rejected-preflight-suggestion recovery share
  ordinary judges and budgets. Other processors' address/entry evidence adapters: **—**, planned work; imported
  projects retain build-owned compiler profiles and ROM-only entry diagnostics do not alter their setup.
## More complete linked comparison and call evidence

MIPS ROM comparisons show differing destinations for recognized guarded jump tables.
Other dispatch formats need their own extent and relocation readers. Matched signature
review requires a direct caller and processor proof of the consumed return register.
Callee stack-write diagnostics need a trustworthy caller frame and a bounded pointer
write footprint. Imported builds need an adapter that provides the same cross-function
evidence before those checks can run. The floating initializer lane requires a
register-only MIPS comparison and independent ordinary C field loads.

Deep search can use a single linked table's closed case permutation to propose
explicit source labels. It also routes observed KMC frame, reload, loop,
conversion, division and allocation differences to bounded C candidates.
Follow-up gates cover selectors across calls, the first field guard, loop-tail
bounds, grouped stores, stack records and strided field relocations. Signed
halfword uses and floating lifetimes also have bounded source candidates.
The same lane handles measured float argument order, divide-and-square reuse,
indexed store lifetimes, loop edges, clamps, paired byte decoders and guarded
store constants. Wide clears require an aligned resolved address and one typed
64-bit object.
Measured follow-ups include volatile byte reloads, branch-local offsets, split
loads, loop-exit resets, and arithmetic lifetime changes. IDO 5.3 can try a
direct countdown-field update from its own delay-slot evidence. Signed
multiply-high reconstruction requires big-endian MIPS.
EGCS square staging requires floating-register-only differences. These lanes
use the current input scope and ordinary compile budget. Imported builds still
need reliable per-unit compiler and linked table evidence. Other processors
need their own diff signatures before the corresponding source rules can run.

Measured KMC conversion and scheduling diffs can also coalesce an inequality around
a conditional call, reuse dead argument registers for packed float-to-int results,
swap independent float products, and keep a modulo switch selector in one local.
Additional gates select reciprocal reuse, earlier conversion indices, one explicit
strided table offset, signed high-word bounds, and an image-verified double bias.
The corresponding IDO gate reorders independent stores around a final argument
reload. These use the ROM-mode measured MIPS lane and the same byte-exact judge.

The measured KMC lane also tries offset-initializer shifts, clamp fallbacks on
the store edge, a shared zero-result label for list searches, and narrow
selector-load and float-store scheduling changes. Other gates cover masked
bounds, previous-record addressing, guarded float numerators, float word
stores, and address arithmetic after a single volatile base read.

Additional KMC gates cover the increment on a continue edge, float call-result
reuse, and reversed multiply operands from a halfword load. They also isolate
duplicate conversion bias, unaligned record copies, saved float zero across a
loop and call, shared-store branch polarity, packed-key load order, interleaved
float field updates, and a proven same-address spelling for a second call.

The measured guard and width gates cover non-null body pointer aliases,
fallthrough float reloads, resolved upper-word masks, normalized masked
booleans, cursor bias, byte-flag lifetimes, guard delay-slot immediates,
separate loop entry seeds, ordinary stack halfword reads, and signed-byte
adjustment lifetimes.

Measured inline and storage gates also cover shared halfword returns, split
indexed byte addresses, reuse of dead float locals across calls, unsigned-byte
entry guards, coordinate schedules, pointer-object qualifiers, narrowed call
arguments, explicit no-op cases, shared multipliers, and typed float stores.

Additional measured memory gates cover volatile pointer lifetimes, IDO mixed-width
zero chains, stack mask scheduling, paired float loads, split output store scopes,
narrowing after a guarded copy, default-case scaling, isolated unaligned word copies,
loop invariant argument order, and a shared null/success epilogue.

## Register-only local lifetime search

Shared draft, agent-local and deep searches offer bounded branch-tail locals, scalar call staging
and combined proposals for ordinary C in ROM and imported-project mode. Register-only diagnostics
prioritise these shapes. Search frontiers avoid expanding measured frame/code growth without
structural improvement, while retaining numeric improvements and ordinary exact judging. Generated
compile errors reuse input-scoped caches; agent summaries include failures and regressions.
Synthetic execution/search regressions are distinct from newly measured private-game recoveries.

Latest-match follow-ups: grouped build activity in repair evidence; same-width copied zero-test lifetime and
explicit pointer-return-call staging hypotheses in shared draft/local/deep search; actual multiline reference
macro dependency preservation; reference by-value aggregate and whole-structure snapshot diagnostics.
Unknown aggregate layouts/ABI shapes remain diagnostic-only. Macro invocations and original supporting types
are preserved rather than hand-expanded. Synthetic MIPS compiler controls cover the new lifetime families;
other processor/object judges retain the same shared dispatch and no acceptance criteria changed.

Private-context profile probes also cover prepared candidates that fail to improve under the current
flags (two probes within the existing shared budget). Their source/header/profile evidence is retained
for review; joint context/profile approval and automatic promotion remain future work.

- Done: bounded adjacent scalar prefix-result and postfix-store hypotheses feed shared
  draft, agent-local and deep-repair families. Pinned-compiler controls verify generated
  shapes; nonadjacent increment motion and automatic narrowing remain unsupported pending
  liveness and range evidence. No new full-game matches are attributed to this rule.

- Done: bounded arithmetic-before-call, explicitly typed element-store and local
  unsigned-short reuse hypotheses feed the shared repair pipeline. Matched callee
  types/prototypes and existing cross-game library leads expose attributed source
  declarations/macros for review in ROM and imported-project workflows. Live headers
  remain unchanged; adopting context still requires compilation and the normal judge.

## Typed pointer and paired declaration repairs

Shared draft, agent-local and deep paths extend pointer call staging and word-zero-test reuse,
add pointer-load inlining and CFG-safe pointer storage reuse, and offer a bounded declaration-order
cross product without requiring an improving first edit. Distinct plain struct-field stores can
swap only with memory-independent values. These ordinary C hypotheses reach ROM and imported
projects through their existing judges; uncertain aliasing/volatility stays with the agent.
Fixed-context replay distinguishes judge-only revisions from compiler/header changes. Private
linked replay recovered three already solved pointer/zero-test controls; an existing MMIO family
recovered a fourth. This is regression evidence, not new progress or measured token savings.

### Prepared source/profile review and data diagnostics

- Exact private source/header/profile probes can be reviewed together in local ROM projects. Applying
  rechecks the ordinary byte/data judge, claims and stale inputs, then saves a private header and
  function-only profile atomically. Imported builds retain their own header/profile ownership.
- MIPS link diagnostics distinguish exact linked instructions from differing initialized data and show
  the differing address range. Other linker adapters retain their current exact verdict; structured
  instruction/data detail remains an adapter gap.
- Original typed preparation still runs before broad permutation. At most two named-array copy
  hypotheses require an existing plain-int-array declaration, exact extent and verified ROM values.
- Private preparation history retains source/header hashes, profiles and failure categories, with
  source/header/profile/target/symbol/build scoped invalidation; it is review evidence, not progress.

### Smaller matching conversations

- Done: compiler-trial reads expose only the selected C/profile and context ID;
  complete private configuration stays in the internal diagnostic ledger.
- Done: multi-function claims hydrate the first function and retain a compact
  queue; queued briefs and full assembly remain explicitly available. Assembly
  defaults to the first mismatch, with a bounded body fallback and explicit paging.
- Done: explicit handwritten batches run their requested variants. Automatic local repairs
  are explicit tools or the optional after-submission setting; they never replace a batch.
  Existing failed-trial ledgers remain authoritative.
- Done: CLI and API conversations rotate after 80 tools or 160,000 tool-response
  characters, once active tools finish. Structured handoffs retain candidate
  revisions, remaining experiments, history and notes; claims and source survive.

## Raw MIPS address repairs

- Done: numeric effective addresses accompany symbolic ROM diff operands and agent
  mismatch feedback, derived from the target and fully linked candidate bytes.
- Done: bounded expression-local literal/byte-array high-half repairs, including
  independent pairs, reach draft, agent-local, deep and autopilot address passes.
  Synthetic guards cover signed offsets, clobbers, control flow, endianness, missing
  words, ambiguous destinations, macros, typed-pointer scaling and unrelated C.
- Verified privately: V-Rally PAL's historical `func_8000F660` near-miss replays
  80 -> 80 for either single, 80 -> 0 for the pair under the normal byte judge.
  No extra live matches or measured AI-token savings are claimed.
- Planned: analogous raw address diagnostics for processors other than MIPS;
  these proposals currently require MIPS instruction evidence.

### Matching efficiency feedback

- Done: persistent claim/build-scoped recent-score windows hand back work after
  24 scored trials with at most 1% recent gain, retaining best C and actionable
  notes. Larger explicit work budgets extend the minimum; changed build inputs
  invalidate the window. New sources remain eligible for later work.
- Done: compile replies summarize the first differing region and mismatch category;
  independent batches report selected revision, claim state and applied patch IDs.
- Done: existing compiler/focus-specific repair learning now includes measured
  trial time, with bounded weights and original-queue exploration preserved.
- Done: agent Details shows completed-session compiles, helper seconds and separate
  token categories per recorded match, grouped by model/build/work-selection
  cohort with observed function sizes. Unsuccessful work stays in the denominator;
  missing provider usage suppresses token averages. Legacy unscoped sessions are
  excluded from these comparisons. This is not exact per-function billing.

### Prepared-source investigation evidence

Local preparation now retains ranked compiled call/field/control evidence, source identities (including
coherent alternative files), explicit rejected-lead reasons and a compiled target/candidate difference
view. Ranking never assigns canonical names or changes source branches automatically. Unchanged rejected
ROM trials are skipped; changed source/header/profile/target/build inputs renew evidence.

MIPS incoming-register diagnostics recognize floating aliases and mixed `f12`/`a0` entry usage, show
available caller setup in agent briefs and distinguish incoming stack slots from C parameter counts.
Other processors need equivalent ABI adapters; imported builds currently expose measured scores/family
results without compiled structural differences. Their original build still owns compiler/header settings.

Repeated prepared register-only misses receive targeted lifetime/type/helper-context guidance. Local family
results exclude cached repeats, separate compiler profiles and retain denominators; after 32 trials a family
can influence preparation order with original-order exploration retained. These observations are not causal
model/compiler rankings, and no family or unmatched function is automatically excluded.

### Navigation loading and response ownership

- Done: project and function navigation clears stale identities/data immediately,
  displays a loading bar and supports retry. Overview and map reads start in
  parallel. Abandoned primary GETs are cancelled where supported; generation
  checks still reject responses that arrive after cancellation or A → B → A visits.
- Done: a pending function read cannot block a different function. Delayed map,
  compiler-column, statistics and diff responses cannot repaint a later visit.
  Compiler/deep-search jobs continue on the backend while their UI callbacks stay
  tied to the initiating function view; new views do not inherit old progress.
- Done: unfinished imported projects can be closed directly from setup, keeping
  the repository folder and all files on disk for a later import.

- Done: Agents & models shows the local MCP endpoint, transport and port, with
  project-specific tool descriptions/schemas. Manual clients can create copyable,
  persistent project-scoped credentials and revoke them without exposing the GUI
  secret or saving plaintext bearer tokens. External sessions remain client-managed.

### Structured lifetime repair and durable match promotion

- Done: shared bounded repairs forward a scalar through an existing same-type record field,
  separate one explicitly narrowed definition from later full-width uses, and sink a zero into
  the non-assigning arm of a simple branch. ROM and imported-project C repair pipelines share
  these candidates; unsupported/ambiguous syntax is skipped. Register-only diffs prioritize them.
- Done: conditional back-edge recovery handles nested switches and internal/outgoing gotos,
  refusing external entries and changed break/continue targets. Every candidate uses the usual judge.
- Done: random search retains quality-unverified starting checkpoints in explicit quality evidence
  and filters newly introduced nested compound-update chains. This is not an equivalence checker.
- Done: ROM progress import publishes a newly matched best draft's source and manifest together
  before acknowledging dirty writes; concurrent editor contributions retain precedence. Imported
  repository projects already edit their source tree directly and do not use this ROM save format.
- Done: public imports recognise portable progress bundled with standalone builds.
  ROM selection restores and reverifies saved work through the existing save
  pipeline, preserving the checkout and following the restored project identity.
  Open a saved project also accepts a repository root containing progress/.
- Done (#6538): Open a saved project accepts a GameCube, Wii, PC or DS game's project folder (or its progress
  folder), from this home or an older edition's (upstream decompdecomp, decomp.wtf: `~/Decomp`). The folder is
  copied, never changed; setup runs on the copy, its matches are measured again and the closest attempts come
  along (the old database read only, else best/). A ROM save inside another home is copied rather than bound.

Local browser workers can explicitly pair for manual KMC ROM tasks and host-rejudged plain-C submissions.
The bridge is origin/project scoped with expiring capabilities, one-use tasks and transaction-time stale/revoked
checks. Imported object projects, automatic room claims, richer source preprocessing and non-KMC compilers
remain planned: the initial browser toolchain has no matching build-context adapter for them.

- Done: concurrent deep passes publish function-attributed activity snapshots with
  bounded recent output and eight recent completions. Settings shows stable,
  clickable function cards with phase, rewrite family, match changes, trial budgets
  and improvements; combined diagnostics remain available in a collapsible log.
- Done: room members can run function-level and project-wide deep passes, taking
  and renewing host claims with separate identities for concurrent functions.
  ROM candidates compile locally; improvements use the existing room protocol and
  exact matches require host confirmation before local acceptance. Imported-room
  candidates use the host's build/judge. Compiler-profile changes remain host-owned.

- Done: RetroReversing fork builds show version and source commit in the sidebar,
  settings, bug-report text and startup logs. macOS/Linux/Windows packages embed
  their source identity and reject packaging uncommitted tracked changes.
- Done: autosave diagnostics put the actual exception, progress path, repair advice
  and fork build on the first log line, retaining the full traceback. Failed
  projects back off for 30 seconds while other projects continue synchronizing.
- Done: Settings accepts a GitHub fork URL and branch as the update source,
  validates it before saving, and displays the selected repository. Explicit main
  follows commits; existing release installs retain their previous behavior.
  Saving changes no code and does not restart; updates retain normal review and
  package/platform restrictions. Invalid sources leave the working source intact.
- Done: deep-pass summary includes matched, improved and active function counts;
  start/stop share one visible action with reset beside it. Improvement columns
  sort numerically or by name, retain order during refreshes, and show adjacent
  before/after scores plus score reduction. Local macOS builds can deliver a
  verified .app directly with --app-only instead of making an archive.

- Done: deep-pass sortable headings use the neutral Functions-table typography
  and ascending/descending arrows, with the active column highlighted in ink.
- Done: one sortable Rewrite performance table replaces duplicate rewrite and
  outcome summaries. Per-family details retain diagnostic counts; older missing
  timing/outcome data stays unavailable, and partial timing is labelled. CSV export
  includes every family in the selected order, detailed measured outcomes, timing
  coverage, and project/platform/version/build metadata without source or ROM data.

- Done: deep-pass activity cards default to active only, retain expandable output when sorted, and show measured elapsed duration for active and completed functions.

- Done: parallel deep searches use per-function runner credentials outside rooms too, preventing token invalidation between workers and the background permuter.
### Same-name verified source reuse

- Done: a shared bounded Autopilot/cascade phase tries meaningful same-name matched C across
  compatible ROM and imported projects before broader similarity search. Names are discovery hints,
  not identity/ABI or match proofs. Generated address names are excluded; targets and donor projects rotate.
- Done: imported donors use read-only, checkout-bounded includes and literal build hints. Missing
  conditional headers become preprocessor errors rather than guessed declarations. Supported pinned
  destination compilers produce a compact declaration closure and can try one source-declared numeric
  version boundary coherently across headers/body. No make/configure or model calls are introduced.
- Done: candidate/context/profile/target/linker/build inputs scope cached trials. ROM header promotion
  does not repeat an unchanged self-contained donor trial; imported destinations retain their native
  headers and normal objdiff build. Only the normal exact verdict creates a match.
- Planned: preprocessing adapters for drivers without a supported `-c` → `-E` mode, automatically
  supplying foreign static helpers/initialized data, and preparing assembly-only imported units from
  name-only leads. Those cases remain visible skips or need explicit existing source-preparation setup.

- Done: room deep searches publish one measured turn summary instead of phase-release boilerplate; latest summaries replace repeats per runner/function, and obsolete lease notes are omitted from function views and briefs without deleting history.

- Done: per-agent Work settings can omit assembly byte/address presentation columns from claims, briefs, full function reads, redrafts and assembly pages; labels and operands remain intact across ROM and imported projects.

- Done: metrics CSV export saves through the private app API to Downloads with a visible saved path or error, avoiding embedded-webview Blob downloads. Recent deep-search cards distinguish completed turns from active workers and expose failure reasons.

- Done: transcript tool cards show compact argument previews and group requests with rendered responses using recorded call IDs; unambiguous legacy exchanges pair across pages while ambiguous concurrent legacy calls stay separate.
- Done: agent improvement lists correctly convert match ratios to percentages and label the current total match explicitly, distinguishing it from the agent’s historical improvement.

- Done: one tool-schema catalog serves transcripts, manual MCP setup, global agent tool settings and per-agent controls. Optional tool switches filter authenticated MCP discovery and API schemas, with dispatch enforcement for cached calls; essential claim/compile/release tools stay available. Persistent local usage counters include surviving historical transcript requests once, retain future calls across restarts/removal, and identify tools with zero recorded use without claiming complete pre-tracking coverage.
- Done: manual MCP connection setup is collapsed by default in Agents & models, using the shared keyboard-accessible disclosure styling.

- Done: global and per-agent initial-prompt templates (ROM/imported/polishing) and app-instruction overrides support preview, inheritance and reset. Sessions freeze their effective templates; authenticated MCP initialization/discovery and API system messages use the selected instructions, transcripts record the effective text, and prompt profiles separate efficiency cohorts. Project instructions and continuation context remain appended.
- Done: agent cards show one reported-usage line (unknown usage is not zero), one agent-scoped compile total, current function match/instruction metadata, and a clickable distinct-functions-worked-on total that respects metric resets.

### Count-lifetime repair coverage

- Done: shared mismatch-category/position diagnostics in ROM and imported Diff views,
  bounded structural alternatives, and MIPS count-phase/guard-width hypotheses through
  shared drafts, agent local experiments, iterative and deep repair paths.
- Planned: validate count-load scheduling and temporary-width adapters on non-MIPS
  compilers before enabling these compiler-facing source families there. Diagnostics
  and frontier retention already apply across processors; the MIPS replay is not a
  claim of matching gains on other architectures.

### Compiled C line associations

- Done: the C editor marks differing/extra/moved instructions red and operand changes yellow, with line-number buttons showing target/compiled instructions. Compile responses give agents bounded evidence from the same source map. Associations come from the exact scored object, with unchanged compiler flags; edits and function navigation invalidate editor highlights. Shared ELF DWARF 1/2+ and ECOFF readers serve ROM and imported projects; imported file lines are translated to the displayed function fragment and stale objects are rejected.
- Done: the C editor marks the lines the compiler refused (GCC, SN, IDO, Visual C++ and CodeWarrior messages for the judged `func.<ext>`), with the message a click away, colours comments, strings and directives, and has indent keys. Not yet: project-mode units (GameCube, Wii, PC, DS and forks), whose compiler names the unit's own file and lines; marking them needs the unit's line translated to the displayed function fragment, as the source map already does.
- Done: a GCC object with no line table gets a `-g` twin compile of the same C, trusted only when its function code (and relocations) are byte-identical (`source_lines.neutral_object`, `Network.line_object`), so the editor marks and the agents' compile responses show C lines for games built without `-g` (the twin is only compiled for a miss). The Deep Permuter compiles the candidates that edit the marked C lines first (`app/deep_line_order.py`, chained after the constant-distance order); nothing is dropped, and a parent with no map keeps its order.
- Done: IDO needs no twin (its plain objects carry ECOFF lines, checked on the real compiler; its `-g`/`-g2` switch the optimizer off and `-g3` changes the code), so the editor, agent responses and Deep Permuter line focus already work for it. CodeWarrior ROM builds (PS2, PSP) get a `-sym on` twin under the same byte-identical rule; the flag is not yet checked on a real CodeWarrior here (not installed), so a mismatch simply means no map.
- Done: the Deep Permuter's local-repair search reads each near-miss source's line map lazily (`deep_line_order.locator`: its own compile and byte-identical twin, once per source), so the localised families (targeted storage, scan loads, loop shapes, layout, `repair_localisation.proposals`) work for GCC games built without `-g`, where they used to see no map.
- Done: the generator keeps most rewrites on the marked C lines. The Deep Permuter sends the parent's marked lines as `focus_lines` (decomp-repair 0.5.578, `permuter_focus_lines.py`: decomp-permuter's own `Region`, so no change to it), writes twice the variants per compile slot (`permute.LINE_FOCUS_OVERGENERATION`) and thins each batch to the candidates that edit a marked line plus a quarter of the rest (`deep_line_order.thin`). Per-line partial progress needs no line map: the frontier already keeps candidates that fix target regions (`region_repairs`).
- Done: more of the Deep Permuter reads the line map (`app/deep_line_order.py`). Candidates are compared by statements, not lines (the permuter reprints a function with its own layout, so a line diff called every line changed). (1) Telemetry: marked-line versus other candidates that improved, and rewrites that compiled to the parent's code, are counted and summarised in the search log every 25 batches. (2) Crossover: two frontier candidates that edit different lines of the best source are merged into one extra candidate per pair (`line_crossover`). (3) Blame propagation: after three batches from a parent with no improvement, the focus follows the variables on the marked lines back to where they are set (up to two definitions). (4) A rewrite that compiled to the parent's code three times on the same lines, without ever improving, is skipped there. (5) The statement's shape (`call+field`, `cond`, ...) is a second key, `kind@shape`, for the adaptive repair policy. (6) A sweep takes near misses (score per instruction, in buckets a factor of two apart) before far ones, where it used to be a plain shuffle. Not built: ordering by the number of marked lines (it needs a twin compile per function, so the sweep uses the stored score instead), and sharing shape outcomes across projects (the policy table is per project).
- Planned: the twin for project mode (objdiff; GameCube, Wii, DS CodeWarrior units), and line focus for the plain permuter and for decomp-permuter's own site choice (a decomp-repair change).
- Planned: CodeView/COFF, STABS and relocatable debug tables with overlapping executable sections. Unsupported or absent line information is shown explicitly; target-only instructions are never assigned a guessed C line. Optimized line associations are advisory, not causal proof.
### Expression recipes and bounded value proofs

- Done: token-level frozen-output ablation separates independent edits on the same line.
- Done: private compiler-profile expression recipes learned from exact connected deep-search
  edges, accepted local experiments and iterative-search victories; reused in deep/local search and optional iterative repairs.
- Done: shared draft repairs prove intervals for straight-line signed integer locals before
  proposing narrower storage, with compiler ABI checks and the ordinary exact judge.
- Planned: CFG-aware interval joins and loop invariants. Branches and unknown statements are
  deliberately rejected rather than assigned speculative bounds.
- Planned: train recipes from reviewed historical repair examples only after a fresh ordinary
  exact verdict. Frozen-control replay alone must not train acceptance evidence.

- Done: Repair examples puts compact source-repair cards and filters first, with candidate concerns, local testing/analysis and exports in separate disclosures. Cards preview the captured explanation and open directly onto source changes; coding-agent setup loads only when its investigation section is expanded. Review statuses use plain labels, form controls stack on narrow windows, and per-example tests reveal their progress section automatically.
- Done: session transcripts distinguish app-only connection probes from tools exposed to the agent, including legacy pre-prompt probes without rewriting saved events. New probe calls do not increment agent tool-use counters. CLI and API matching sessions preload bounded project facts and one ordinary coordinated claim; prompt previews never claim, and polishing keeps its own file-claim flow. Reusable matching knowledge has explicit per-function note guidance, allows general known-compiler behavior tips, and pending single-model proposals can be accepted or rejected manually without changing the two-model automatic acceptance rule.

### Post-match repair analysis and cost evidence

- Done: bounded automatic frozen-output ablation for new supported captures, a Repair examples toggle,
  persisted reports, and source-free summary exports.
- Done: bounded installed-rule verification for agent ROM matches with a comparable failed attempt.
  The original linker must approve a generated candidate before a fresh capture is filtered.
  The winning attempt retains the rule and failed-attempt identity.
- Done: paired native-GCC phase comparisons gated on unchanged compiler output, mismatch-shape-specific
  exact repair sequence hints, and per-profile/focus compile and elapsed-trial-time efficiency rates.
- Planned: copied-build replay adapters for imported projects and phase diagnostics for other compiler
  backends. Imported-project repair examples remain available for review until an exact replay has
  captured the original per-file build inputs. Timing currently
  measures summed trial elapsed time; per-child CPU accounting across compiler runtimes remains planned.

### Repair capture follow-ups

- Done: bounded later scalar declaration swaps, typed clamp and record-pointer load staging, independent loop update order and call postincrement placement in shared draft, autopilot, deep and explicit local repair paths. Every candidate uses the ordinary judge.
- Done: missing call arguments use known matched callee signatures and unambiguous incoming caller parameters. Address-taken scalar buffers grow only from compatible, bounded contiguous constant-index callee writes. Called matched helper changes refresh local retry evidence.
- Done: single-line macro directives and dependent statements remain protected while unaffected regions can receive repairs; unsupported preprocessing receives an explicit diagnostic.
- Planned: preprocessing-backed conditional/multiline macro repairs, CFG-aware dynamic callee write extents, and captured callee bodies for frozen historical replay. Unknown field layouts/signatures, ambiguous arguments and pointer aliases deliberately skip these narrow families. Shared C hypotheses reach ROM and imported projects across processors; compiler-specific matching gains require ordinary verdicts and are not inferred from source-pattern coverage.

- Done: the update dialog offers packaged-app users source checkout instructions, Git/uv prerequisite links, a new destination path and an explicit background Git download from their configured repository/branch. Completion supplies terminal commands and explains the development copy's separate project home. Downloads never install, launch or replace the packaged app, and existing destinations are rejected.

- Done: restarted matching sessions receive a complete renewed-claim brief. Room clients reconcile their own stale local leases only after a successful host grant, transactionally in ROM and imported project flows; host failures and other workers' claims remain intact. Existing batched tasks can be renewed by name without being mistaken for a new conflicting claim.

- Done: selective branch pointer lifetime combinations and declaration-order bridges in shared C candidate
  repairs, with guarded terminal switch-tail distribution and advisory repeated-call shortfall clues.
  ROM and imported candidates use their unchanged ordinary judge. Unsupported control/macros stay unchanged.

### Decision and address repair hypotheses

- Done: bounded MIPS halfword arithmetic, single-case switch, shared flag-guard join and
  selector/address staging through shared drafts and local/iterative/deep search. Pointer
  liveness, macro/control-flow exclusions and the ordinary exact judge gate candidates.
- Done: promising ROM candidates prioritize debug-profile alternatives; compact register-only
  advice and manual-connection claim cleanup shorten investigation overhead.
- Planned: validate these source families on non-MIPS compiler adapters before enabling them.
  Imported projects share MIPS source repairs but retain build-owned compiler settings;
  automatic standalone profile adoption is ROM-only.

- Done: bounded repair combinations retain equal-score deep-search alternatives, scoped cached
  local diff evidence and family paths. The optional iterative phase persists paths and gives
  measured structure gains a limited follow-up burst without dropping pending work. Correct-region
  damage ranks structural alternatives without excluding the numeric winner or changing the judge.
- Done: Repair examples can benchmark multi-step frozen-control recovery, reporting compiles,
  elapsed time, first recovery and family path. Deep activity and iterative notes report bounded
  exhaustion/budgets and failed or pruned work. Imported standalone replay still requires a copied
  build adapter; live imported deep search uses its existing normal judge.

- Done: the update dialog source-download section uses the normal vertical content layout rather than the compact progress-bar class, so instructions and destination controls remain fully visible.
### Repair search measurement and combinations

- Done: two bounded flat-score family combination probes, retained exact alternatives in
  optional frozen benchmarks, and preservation of remaining parent waves after an exact hit.
- Done: full-scope iterative cache keys and uncached iterative timing/outcome training of
  adaptive priorities, with smoothed exact throughput and exploration retained.
- Done: reusable unresolved-case batch benchmark with equal budgets, source-free reports,
  first-exact cost and measured baseline/best scores. Copied evaluator required; no adoption.
- Validated: eight private unresolved N64 functions, 128 candidate trials, no matches or
  score improvements. This does not establish gains on other consoles.
- Planned: copied imported-build benchmark adapters and broader independent unresolved
  cohorts; the current iterative autopilot remains MIPS ROM-only. Shared measurement and
  policy helpers remain usable by existing supported local/deep paths.

- Done: saved-file verification uses a small reserved header spinner instead of a transient page banner. Details, progress and pause/resume are available on demand without shifting project content; reduced-motion and paused states are respected.

### Agent transcript efficiency follow-ups

- Done: feedback distinguishes recovery from beating the saved best; agents can explicitly select saved-best or last-compiling C for continuation without a compile, source-file change or verdict.
- Done: claim exploration budgets start from the inherited pre-attempt best, so recovery from a worse rewrite does not perpetually renew the allowance. Missing historical baselines retain the legacy counter.
- Done: explicit reasoned move-on releases bypass the one-time negotiation; compile responses explain the policy. Session function counts are upper limits in default prompts.
- Done: compiler advice identifies bounded candidate-local C89 declaration suspects and offers explicit recovery. Raw provider usage accounting is grouped in a collapsed app-only transcript section; source events and usage totals remain intact.

- Done: agent C-line mismatch evidence uses bounded Markdown rows with readable change names and Expected/Current columns, escaped code cells, explicit omissions and unlocated differences. Compact feedback retains the whole section; transcripts render escaped pipes and backtick-containing code without breaking table columns.

- Done: the update dialog separates installed/available builds, packaged releases and source checkout into responsive sections. Source checkout has a native parent-folder Browse control, full-width path field, styled download action and collapsed setup instructions; the running build commit fills missing install metadata.

- Done: repeating completed deep passes binds the project ID correctly, avoiding a server error on start. Regression coverage verifies only open-function pass records in the selected project are reset; saved improvements and other projects remain intact.

- Done: progress manifests round-trip compiler assembly-local labels such as .L00100380 in symbol metadata. C function/layout names remain strict identifiers; path-like or malformed symbols are rejected before files are changed.

Agent transcript follow-ups: late release notes are retained after automatic handoff without changing
another worker's claim; continuation instructions respect claim ownership. Compact feedback omits repeated
C-line tables for unchanged instruction diffs and labels proven relocation-rendering pairs separately from
instruction mismatches. Target assembly pages provide explicit end-exclusive ranges and next-page calls.
Reference typedef extraction excludes masked preprocessor prefixes to keep supplied declarations intact.

### Source-context CPU stages and export follow-ups

- Done: bounded actual helper-inline and same-unit callee-context trials, original complete local declaration order, and combined helper/order candidates before broader source permutations. Shared C logic reaches configured source preparation on every supported processor; build-owned projects keep only candidates that preserve their owned headers.
- Done: measured MIPS saved-pointer lifetimes, explicit commented retail if/else stores backed by target symbols, and repeated neighboring-float-element binding repairs. All remain candidate hypotheses under the unchanged judge, not source-identity verdicts.
- Done: newly matched source-preparation/deep-search functions can spend their remaining bounded budget on export repair. ROM-verified strings combine with macro arithmetic/scalar references, retaining scheduling-sensitive pools; prefix normalization still needs the standalone rebuild.
- Planned: non-MIPS saved-pointer readers and constant-operand syntax; imported-build private-header publication and object-layout/export adapters. The MIPS-specific readers cover N64/PS1/PS2 ROM work; absent readers produce no candidate rather than guessed register/layout facts.
- Planned: reconstruct entirely absent retail cases and enum revisions from CFG/data evidence. Current CPU retail-branch recovery restores only explicit supplied commented conditions with available declarations; arbitrary missing control flow stays outside automatic adoption.

- Done: shared target-block/whole-function repair ranking, bounded regional follow-up
  combinations, captured single/pair output ablation, and compact agent block reports.
  Generic search and replay are shared across processors and modes; automatic iterative
  autopilot retains its existing linked-MIPS-only scope. Other modes require a copied
  evaluator for composition replay; there is no inferred C-to-instruction source map.

- Done: a measured missing target call can restore one complete leading conditional from an already supplied machine draft into a typed reference candidate. Parameter names, declarations, macros and actual prototypes are copied coherently; unknown calls, side-effecting initializers and unbounded control flow are rejected. This is a candidate under the judge, not arbitrary CFG synthesis.

Recent repair-example automation: shared source generators now offer sibling-local scope merging,
CFG-checked narrow loop-exit value reuse, typed float argument staging before integer casts,
word-sized multi-use scalar-chain inlining, and unescaped pointer updates after error returns.
Both ROM and object-project source consumers use the shared draft/local-search registry and existing
trial budgets. ROM donor reuse reserves a slot for agreeing paired HI/LO global mappings before
raw-address guesses. Object-project donor remapping still needs its existing relocation/file-context
adapter; these source families do not change that limitation or any match verdict.

- Done: N64 late-code detection completes a frame prologue accidentally included in
  alignment after the last detected return. Recovery is bounded to valid instructions,
  a matching stack-pop return and the next known ROM/RAM segment; reimport preserves
  unchanged target metadata and progress. It is not arbitrary binary-gap code discovery.

- CPU source-context follow-up: existing same-file definitions precede extern-only variants;
  measured private ABI/extra epilogue routes and implicit-int/source identity warnings are available.
  Supplied raw guard fields can use actual simple scalar record layouts. Complete source literal/target ROM-string disagreement is also advisory. Complex nested compiler-backed
  member layout recovery, source candidate ranking by string identity, and compile/extract of whole translation
  units with private entry/clobber conventions remain planned. Imported builds retain header ownership;
  their whole-unit integration must preserve their build's judge rather than the ROM single-entry path.


- Done: MIPS ROM binary-gap audits with bounded incoming-transfer and frame/return evidence,
  shared incomplete-target warnings, and a narrow migration for the retired automatic
  fall-through assembly verdict. Warnings do not pause functions or shrink the denominator.
- Planned: non-MIPS boundary readers and object-project segment adapters for gap audits;
  EE-specific instruction decoding, function-pointer-only entry evidence and code/data
  subsegment audits. Existing MIPS diagnostics remain advisory when a decoder cannot close flow.
- Planned: object-project coverage must also check callable symbols inside reported functions. A target
  generator can give a directly called entry a zero-size untyped symbol and include its instructions in the
  preceding function's size; report-to-database agreement then hides the entry. In one isolated comparison,
  correcting only the target symbol sizes exposed an eight-byte source-defined function and changed the
  preceding function's match from 85.7% to 100%, with text and relocations unchanged. Review direct calls,
  source and control flow before proposing a boundary: internal labels, shared tails and microcode are not
  automatically separate functions. A durable correction belongs in the project's target generator and must
  keep the project's own objdiff judge; do not patch its generated objects behind its back.
- Planned: the agents' `split_function` refuses, on MIPS ROM projects, a cut that leaves the first part running on
  into the second or starts the second on a delay slot (`EditMixin._split_runs_on`, through the processor's
  `boundary_instruction`); GBA (ARM/Thumb) and PS3 (PPC64) ROM splits need those instruction facts before they get it.

### Finish near matches

An explicit cancellable pass reuses iterative repair frontiers with a separate user
compile/time allowance, oldest-visit fairness, closeness ordering for fresh inputs and
matches-per-minute reporting. It skips claimed functions and resumes pending paths on
later runs. Current adapter: MIPS ROM projects. Planned: imported objdiff projects and
other ROM architectures need the same file-context/linked-feedback adapter as iterative
search; their per-function local repairs remain available. Shared candidate ranking is
architecture-independent; current-exact-caller prototype reuse requires current recorded
ROM verification and does not infer imported-build verification.

Installed-compiler comparison has an explicit per-run auto-apply option. Each completed function's
best profile is revalidated through the normal function-only apply path; changed inputs and busy
functions retain reviewable skip reasons, and applied outcomes are saved with comparison history.
The comparison action toggles to Stop while running. Its two determinate progress bars replace the
redundant loading text and animated workbar. This uses the existing ROM/MIPS compiler-map scope;
object-project compiler comparisons remain limited by their build-owned per-file adapters.

### ROM reference audits and export context retention

- Done: MIPS read-only pointer-word evidence and unowned mapped-segment interiors;
  incoming references are reported separately from pointer hypotheses. Probe limits
  are visible; no pointer or interior lead is auto-adopted.
- Done: narrowly bounded N64 direct-call, whole-gap, balanced-frame recovery;
  unchanged private compiler contexts survive reimport, including recorded-history
  recovery when the historical header is still current for its private unit.
- Done: ROM repository sync rechecks exact-attempt header alternatives and isolates
  plain independent helper bodies. Matching-only ELF32 MIPS entry extraction handles
  scattered pools; every compile is rejudged and complete-image verification remains.
- Planned: non-MIPS entry extraction and equivalent conservative import recovery for
  other consoles, richer callback/table provenance, instruction-level data references,
  overlay-bank identity and explicit reviewed adoption of weaker audit candidates.
Finish near matches now has bounded, output-preserving native-GCC def/use traces and six-candidate
traced bundles, plus verified same-unit private-helper/static-constant trials in its MIPS ROM adapter.
Stored traces also feed local repair batches. Held-out replay approvals gate experimental adaptive
boosts and broad focus promotion. Remaining: imported-unit verification/file-context adapters,
non-native/non-GCC dump readers, full translation-unit/private-clobber context, initialized arrays and
exact original physical helper-line provenance. These gaps do not permit guessed layouts or ABI types.

- Target-backed independent-address materialization is available to MIPS ROM iterative
  search, local agent repairs and the bounded pre-permuter pass. Imported project builds
  need a build-owned alias/link adapter; other architectures need their address-pair
  reader before this hypothesis can reach them. The first six-case controlled cohort
  gained one closer draft, with no newly exact function.
## Headless browser serving

Implemented: `decomp serve --port N` runs the shared ROM/imported-project engine on localhost without a native window or tray. Terminal-issued login codes grant separate, bounded HttpOnly browser sessions; host/origin/write guards and agent/project capability scopes remain in force. Sign-out revokes that session; updates preserve headless mode. Browser uploads work and local picker actions accept server-side paths instead of invoking a desktop chooser.

Planned: explicit LAN/reverse-proxy binding with TLS deployment guidance, configurable multi-user access and browser-based browsing of server directories. Native file-manager/desktop actions have no browser equivalent in this initial mode.

## Durable diagnostic evidence

Implemented: new compiler-trial records survive restart and can be read by other agents in the same
local project, with historical source/profile and optional shared-header evidence. Repair discovery
resumes cached pure stages under a cooperative budget; mutable project donors are read afresh.

Planned: transfer diagnostic trial evidence between separate room participant databases, with explicit
provenance and bounded source/header payloads. A local trial reference alone cannot retrieve remote
records or reconstruct missing imported translation-unit inputs.


### Historical recovery and conservative repair learning

- Done: explicit cancellable local-ROM saved-match reconciliation across names/units, freshly judged
  under current or recorded headers, scoped miss caching and fair candidate rotation.
- Done: minimized replay expression candidates and reviewed profile-scoped held-out validation helpers;
  ambiguous/complex changes remain investigation evidence instead of enabling a rule.
- Done: GCC failed/successful value comparison via unique unchanged source anchors, omitting ambiguous joins.
- Done: MIPS control-flow/delay-slot and explicit register-dependency region hints in iterative/frontier search.
  Existing fixed regions remain the fallback for other architectures and unsupported transfers.
- Planned: archived build-context reconciliation for imported projects; additional architecture region readers;
  demonstrate held-out retail exact-throughput gains before promoting experimental recipes.

### Saved code audit review

Done for supported ROM audit adapters: local per-project review states and evidence,
image/extent-bound identity, stale-layout rejection, and hidden-by-default confirmed /
dismissed rows. Decisions never pause functions or adopt targets. Indirect transfers
show their register/address; constant-mapping export errors show missing ranges and
sizes. Portable audit-review history, reviewed adoption, additional switch-table idioms,
and proof of callback-table consumers remain planned, alongside the existing non-MIPS
and object-project audit adapter gaps.

Source-preparation context recovery now includes actual small getters and bounded
helper definition order. ROM-mode MIPS entries can retain up to three contiguous,
already-matched predecessor definitions as compiler context after independently
rejudging every body. Matching-only entry extraction prevents duplicate exports;
PROJECT builds continue using their own translation units and build judge. Other
ROM processors will need an equivalent verified-entry exporter before this path
can be enabled for them.
### Bounded indirect-transfer evidence

Done: scalar MIPS ROM audits recognize a guarded absolute word-table pattern, cap
entries at 256 and tables at eight per candidate, reject guard-bypassing edges,
require a unique declared mapping before traversing cases and retain unresolved
paths. Established code mappings can suggest raw-data locations but cannot close
flow without review. Direct-only closure remains distinct from bounded table closure.

Done: bounded straight-line affine load-to-JALR tracing, with separate direct-cell
and indexed/mapping hypotheses; unknown instructions and control-transfer delay
slots break facts. Caps are visible. Reviewed mapping input is accepted through ROM
config `audit_data_mappings` or exported manifest `data_mappings`.

Planned: PIC/relative and 64-bit tables, other guard idioms, inter-block dominance and
alias propagation, runtime callback reachability, overlay-bank-aware mapping identity,
non-MIPS/object audit adapters and explicit reviewed target adoption.

### Evidence-led iterative combinations

- Done: bounded MIPS pairing of measured non-improving local edits, sharing existing iterative phase
  budgets, persistent candidate state, cancellation and the ordinary match judge.
- Done: equal-score measured-output reservation within the existing beam and equivalent-output caps.
- Done: source-free residual diagnosis and explicit pairs/output-diversity ablation switches in frozen
  replay, plus recovered-case and first-exact compile-cost comparisons.
- Planned: independent-target evidence of additional retail recoveries before approving learned
  priority boosts; broader local grammars and other architecture adapters need separate validation.

Callback audit now tracks agreeing scalar MIPS paths, stack spills and field-load evidence. Runtime pointer contents, interprocedural alias analysis and non-MIPS callback dataflow remain planned; no targets are automatically adopted.


### Macro-aware local pairs and discovery measurements

- Done: reuse protected macro regions for bounded local pairs, retaining unchanged directives and
  header dependencies; pass frozen headers through live iterative, replay and exported-ROM search.
- Done: source-free pair-coverage reports and capped process-local generation telemetry, including
  cache hits, wrapped generation time and first eligible proposal; authenticated developer read API.
- Verified: 19 frozen unresolved checkpoints across five compiler profiles, including an 11-case
  held-out other-game subset. No additional retail match or compile saving over main was established.
- Planned: solve the remaining context-sensitive allocation residuals and validate narrower recipes;
  larger budgets and additional independent games before promoting learned priorities.

### Private compiler-unit verification

Done for MIPS ROM entries with explicit ECOFF procedure metadata: bounded real
caller/callee units, independently exact code/data for each known body, and
freshly judged matching-only entry export. Ordinary inline-return placeholders
retain their prior prefix-normalization behavior. Other processor metadata
adapters remain planned; PROJECT mode retains its ordinary whole-project judge.

Saved-progress verification now publishes measured checked/total counters to import jobs and the
setup dialog. Saved ROM progress verification now compiles immutable source/header/compiler snapshots
in a bounded compilation pool (Settings: Background worker threads), with the global compiler-slot
limit still enforced. The pool is separate from shared background jobs that may wait for the project
lock. Normal attempts, byte/data verification, attribution and records remain serial under the existing project lock. Changed
inputs discard a prepared object and compile again; cancellation discards queued work. Already verified
matches and unchanged best attempts retain their existing skip rules. This covers every ROM console
using saved-progress restore/sync; PROJECT mode retains its whole-project build/objdiff judge and does
not use this per-function compilation pipeline.
Local N64 demo benchmark: 32 saved best attempts, two runs each, one worker averaged 8.4 s
and four averaged 2.5 s (automatic repair analysis disabled for measurement). The 32 functions
had identical statuses, scores and saved sources. Actual game import speed depends on compiler and C size.

## Source checkout runtime

Implemented: explicit clean-main Git/uv runtime handoff from Settings, with opt-in automatic main
updates. Git clones and locked dependency/import preflight run in a separate managed runtime while
agents and jobs continue. Current checkouts/environments are never pulled or synced in place. A safe
restart check holds new sessions for at most 15 seconds; if active sessions/finite jobs need longer,
all holds release and the app retries after 60 seconds. Continuous draft/permutation services park
between joined batches. Usage-limit waits are idle and provider cooldowns survive restart. Separate
development data launches without pausing current work. Managed runtime directories are retained
for recovery; automatic pruning and seamless backend replacement remain planned.

Implemented: checkout-only frontend revision polling, in-place CSS updates and debounced interface
reload for scripts/markup/assets. Project/tab, open function, disclosure and main scroll state are
restored; edited text and open dialogs defer page reload. Packaged builds do not watch files.
`DECOMP_LIVE_RELOAD=0` disables it. Backend workers/rooms stay alive; Python changes still restart.

Planned: a desktop shortcut that remembers a selected source runtime independently of the packaged
app, and coordinated idle leases for external MCP clients. Source launches remain manual handoffs.

Hosted rooms in both address and quick-tunnel modes now restore automatically with existing invites
and members, with startup/error feedback. Fixed endpoints preserve client links across restarts;
account-free quick-tunnel hostnames expire when their process exits. A named-tunnel provisioning UI
and managed stable relay discovery remain planned; no stable quick-tunnel hostname is promised.


### Deep searches alongside agent claims

Local deep searches may test the saved candidate while an agent owns the function. ROM candidates
use the ordinary byte/data judge and reject changed compile inputs before saving; PROJECT trials
use the existing tree/unit locks, restore unfinished source and preserve other matched functions.
Only improvements update the best attempt; claims remain owned by the agent until a verified match.
Compiler/private-header preparation waits until the claim is free. One deep search per function
prevents duplicate worker credentials. Room hosts use the local path; room guests still need the
host lease. Concurrent guest proposals without a lease remain planned protocol work.

### Reviewed diagnostic search roots

- Done: explicitly reviewed local-ROM compiler diagnostics, bounded shared-budget deep search, caller/input/installation invalidation, diagnostic-only signature changes, compact source/priority/negative-experiment briefs and isolated real-target replay metrics. See docs/REVIEWED_SEARCH_SEEDS.md.
- Planned: immutable per-file PROJECT diagnostic snapshots and host-authorized room guest roots (—); the ordinary PROJECT/room search paths remain available. Native GCC allocation targeting is advisory; other compiler/processor capture adapters and held-out smaller-model evaluations remain planned.

### Register-cycle lifetime search

- Done: closed MIPS register substitutions are diagnosed from physical linked operands without
  changing scores, data checks or exact-match verdicts. Deep search and iterative repairs share
  bounded lifetime candidates; ordinary project adapters retain their existing exact judges.
- Done: a 24-proposal prioritized deep-search lane, installed native-GCC actual allocation order,
  lreg reference/live-range evidence and architecture-owned GPR aliases. At most two phase
  captures per deep run spend up to four existing compiler slots. Full-input scoped cache reuse
  and compact agent summaries avoid repeated diagnostic builds. Input changes during a capture
  discard its evidence. Transient compiler failures remain retryable.
- Done: a recovered ordered instruction sequence and known matching frame can retain one
  structural alternative within a fixed two-times score ceiling. It never replaces saved C
  unless the ordinary judge measures an improvement.
- Done: conservative relocation of an existing unsigned zero-identity block, with exact scalar
  type checks, definite initialization, unescaped locals, lexical scope and braced-statement
  guards. No arbitrary padding identity is synthesized. A copied near-final compiler regression
  was recovered on candidate 1; earlier checkpoints and three other functions did not recover.
- Planned: register-cycle operand readers beyond the current MIPS notation, non-native/non-GCC
  allocation readers and imported-build phase-capture adapters; held-out game/model evaluations
  before claiming a general token or wall-time reduction. Shared ordinary C repair families and
  the existing imported-project judge remain available without these diagnostic readers.

### Recent capture automation and remaining evidence adapters

- Done: bounded shared-store constants and initialization placement, nested halfword cast
  hypotheses, target-labelled overlay aliases, ABI argument-home and known-callee forwarding
  candidates; shared by local/deep repair search, with ABI candidates also tried by MIPS autopilot.
- Done: captured same-project compiler profiles rank fresh current-header probes; unchanged-C
  context replay separately measures compiler-only and header-only combinations. No header is
  globally adopted from a capture, and fresh byte/objdiff verification remains mandatory.
- Done: repair review separates first matches, source repairs, build reports and context changes;
  function-body diffs remain the default. Automatic analysis queues new captures durably and resumes
  after restart, one bounded analysis at a time; skipped/pending counts are exposed in the dialog.
- Planned: non-MIPS argument-home/frame evidence adapters; conservative complete write-footprint
  summaries for complex escaped SDK buffers; isolated imported-project context replay requires a
  copied project build adapter (standalone captures do not include all build inputs). Ambiguous
  overlay labels need relocation/segment identity and are never guessed from a shared address.

## Transcript-driven agent efficiency

Implemented: cached-baseline batch crash regression, explicit batch execution,
shared connector/account/model configuration rejection, user claim handover,
current-versus-historical baseline messages, shorter default experiment guidance,
and global/per-agent tool presets with task usage and schema character counts.
Normal claim ownership and byte/objdiff judging remain required across both modes.

### Open-file pressure during long-running work

Done: POSIX app startup raises only its own soft descriptor limit to 8,192 when the
existing hard limit permits, preserving higher limits and tolerating denied changes.
Worker SQLite readers close immediately at thread exit instead of waiting for cyclic
GC; cancelled compiler stdout/stderr pipes close even when exception frames are retained.
These shared fixes cover both project modes; Windows retains its native handle limits.
A scratch run of 300 short-lived reader threads under a 256-descriptor limit with GC
disabled completed without errors. The app does not change machine-wide launch limits.

- Done: captured index/lifetime repair candidates shared by local repairs, agent experiments and
  deep permutation: dead unsigned scaling, pointer lifetime endings, indexed-store local reuse,
  constant-trip loops and type-preserving mask staging. Unknown syntax and macro-heavy inputs skip
  these candidates; every result still passes the ordinary mode's judge.
### Timed single-function agents

Done: the function dialog can create one configured CLI/API agent for a named function
and a 1–240 minute wall-clock allowance. Shared claim enforcement pins the function by
stable ID (including batch claims, PROJECT mode and room requests), preserving normal
leases. Busy targets wait before a paid session starts. Context rotations stay on the
same target. The app owns the claim and stops the worker on a verified match, the
configured try limit, set-aside status or an optional deadline. Try budgets and deadlines
persist across app restart; a manual agent restart grants a new allowance. The Agents card
shows the target and try count, and the function panel shows progress. The
launcher has its own Stop control. No model is started until the user clicks Start.
The function drawer groups AI and local search in matching shared collapsible boxes,
with aligned cost labels and controls in both themes and narrow layouts.


## Focused conversation continuity

Focused workers bypass ordinary 80-tool/160,000-character rotation and receive a continuous-work
prompt until match, try limit, user stop or an optional deadline. Codex and Claude persist and resume their exact provider
conversation between turns (never a global latest session), leaving native compaction enabled.
The compatible API loop removes its ordinary step/function cap for focused runs and summarizes
older context in place near its context budget, preserving instructions and the latest complete
tool exchange; summary requests are accounted and recorded. Failed summary requests fall back
to existing context fitting. Paid summarization uses the selected endpoint/model.
Other CLI connectors retain their provider's in-process context management, but exact conversation
resumption after those programs exit remains planned. API history persistence across app restarts
and provider failures also remains planned; saved candidates/experiments still survive.
- Done: project-scoped distinct improved-function totals per room member, alongside matches in the
  host/guest room dialog and room agent cards, including attribution from older attempt histories.

- Done: compiler-suggestion applications run as reusable background jobs with immediate progress,
  matched-function check counts, score-update stages and persistent errors in the UI; ROM ranges
  and source-project file ranges retain their existing regression protection.

- Done: common scaled-store offsets, immediate conditional pointer-load inlining, subscript
  reassociation in owned inline helpers and branch-tail stores are available to shared local
  repairs, agent experiments and deep permutation. Added scoped narrow-index handling and corrected
  a logical-and false positive in pointer escape checks; the normal judges remain unchanged.


ROM compiler suggestion application now rescores affected saved attempts in the existing bounded
judge pool, alongside the already parallel matched-function regression checks. Phase progress
reports checked/total counts and percentages; suggestion cards distinguish default changes
from local address ranges. All affected byte-match checks and atomic stale-input validation
remain mandatory. Broad default changes can still be expensive; narrow range suggestions
avoid rechecking functions whose effective settings do not change.


Naming upgrades preserve descriptive names when a donor proposes a `func_*` placeholder.
Cross-project name actions reject these placeholders server-side and hide their Use name controls;
automatic name inference ignores them. ROM batch/single renames and PROJECT-mode renames also
reject descriptive-to-placeholder downgrades. Source-reuse provenance comments remain intact:
they record donor history and do not themselves change a function's symbol.

- Done: a common “Join an existing room” entry in Decompile together for open projects, including
  hosting, guest, unfinished-project and room-restoration states; reuses the existing verified join
  flow with file selection and progress.

- Done: joining a room from an open project reuses its stored game automatically, with host identity
  verification and no repeated file selection. Source projects use their declared original file or
  an identity-verified program in their configured original directory; missing originals report an
  actionable error rather than selecting unrelated files.

- Done: foreground room joins expose live saved-work transfer counters, current host-checked function,
  confirmed matches and better-attempt submissions through existing job polling. Stage-aware progress
  covers connection, game checking, project setup, host approval, transfer and synchronization without
  presenting a stage's percentage as whole-join completion.

- Done: room match verification offers Retry all for the full pending snapshot, with sequential checks,
  per-item error reporting, counted progress and immediate busy spinners on retry actions.


Single-function compiler testing and the project-wide compiler search now share one progress
template and renderer. The function drawer consumes live job progress for combination count,
percentage, saved/best match, current best profile and exact-match count; project queue/result
actions are hidden in function scope. Navigation guards prevent late results updating another
function or overwriting the project-wide progress card.

- Done: project map first-paint ordering and canvas-cache reset on navigation, with stale-response
  ordering guards and lazy compiler-colour loading. Maps no longer wait for a resize after being
  measured under a hidden loading cover or display cached pixels from the previous project.
Compiler profile groups offer a read-only “Test this profile as default” diagnostic for ROM
projects. It checks saved matching C currently using default settings through the ordinary
linked-byte judge, with checked/passed/failed counts and failure reasons. Other profiles and
unmatched functions are excluded; changed inputs invalidate the conclusion. No settings or
saved scores change. PROJECT-mode per-file compiler compatibility trials remain planned: their
own build configuration needs a separate temporary-build implementation.
- Done: project map first-paint ordering and canvas-cache reset on navigation, with stale-response
  ordering guards and lazy compiler-colour loading. Maps no longer wait for a resize after being
  measured under a hidden loading cover or display cached pixels from the previous project.

ROM compiler profiles can replace the default while retaining previous-default overrides for
saved matches that fail the new profile. The guarded compiler commit rechecks affected matches
and rescores attempts before publishing. A separate read-only trial checks all non-matches'
saved C against a selected profile, reporting exact matches and unavailable sources. PROJECT
mode still needs the temporary own-build implementation described above.

Background work has a global inventory for GUI jobs, managed agents, machine drafts, the
background permuter, autopilot, twin reuse, saved-file verification, compiler surveys and room
services, plus all live app thread names. It delegates Stop to existing safe worker controls and
uses independent purpose-owned worker groups for drafts, permutation, reuse, compiler checks,
repair generation and automatic Git pushes. Active groups show project, real thread IDs,
working/queued counts and cooperative Stop; cancellation reaches nested compiler contexts.
The thread setting supplies a default width for new groups. CPU uses real active-thread counters
(100% per core); compiler-subprocess attribution remains planned work.
Automatic evidence checks and room services remain read-only here and use their project controls.

- Done: explicit ROM export **Verify, commit and push** saves all portable progress and
  verified build changes, commits only sync-owned paths and pushes the configured upstream.
  A missing upstream can publish the current branch to a sole remote and save its tracking
  configuration after success; ambiguous remotes require an explicit upstream.
  Failed pushes retain the commit for retry. Imported-project commit/push UI remains planned;
  those projects already keep their source in their own checkout.

- Done: bound ROM progress checkouts can review and commit app-saved matches, drafts,
  notes, headers and settings without a standalone build. A private Git index captures
  the checkpoint while helpers continue; later edits stay local. Unrelated files, staged
  edits, merge conflicts and concurrent Git operations remain protected. Shared ROM
  progress/Git integration is covered with homemade projects and local bare remotes.
  Recovery captures avoid implicit synchronization after reading files; rechecked
  matches rejected by the judge move to best drafts before their save is acknowledged.
  Saving, committing and successful progress synchronization remove acknowledged best
  drafts once verified selected C is present unchanged. Edited drafts and unmatched work
  are preserved. Dirty checkout errors list only unrelated blocking paths.

The background-work thread table explains registered thread roles, shows native IDs and sorts
by measured CPU, name or purpose. macOS uses proc_pidinfo(PROC_PIDTHREADID64INFO); Linux
uses /proc/self/task counters. First observations show Measuring; unsupported/failed reads show
Unavailable. Metrics exclude compiler subprocesses and do not attribute shared pool work to
individual jobs. Windows per-thread counters remain planned work.

Background activity and thread details now share one CPU-sortable table. GUI jobs record their
native thread ID; agents use their worker thread, and unique project-controller/room thread
names are associated where reliable. Associated threads appear once on their work row; shared,
unknown and ambiguous threads remain separate read-only rows. CPU totals cover listed threads
only, with no guessed attribution of shared pools or compiler subprocesses.

Completed: contributor statistics and function-map recency share revision-invalidated project history
summaries, backed by a covering measurement index. Live updates reuse cached room statistics. Slow
UI/database diagnostics identify the route/caller without recording private inputs.


Completed: live agent metrics are scoped before querying, use narrow measurement-only history,
refresh on project attempt revisions, and share concurrent refreshes. Helper-session billing lookups
have a worker-specific index. Global agent views and reset/lifetime accounting remain available.


Completed: the function drawer defers optional cross-project and SDK name similarity work to the
existing peers disclosure request, for both ROM and imported projects.

- Done: local ROM deep searches offer 1–16 compiler profiles per C candidate, default first then
  distinct profiles ranked by matched-function usage. Tests and exact-bundle verification share the
  compile allowance; misses are cached per profile. Project-wide passes remember the count and
  invalidate completed scopes when it changes. Imported-build and host-owned room profile search
  needs separate build/host support and remains planned.



Completed: deep-pass polling reuses revision-scoped queue/error checks; ROM maps cache cross-project
byte relationships; compiler display reads use covering metadata and separate automatic maintenance;
profile hypothesis extraction is compact and cached using the existing project/example index.
Optional startup console/SDK work is staggered and yields briefly to navigation. Scope invalidation,
external imported-project expiry, explicit checks and the ordinary byte judge are preserved.

- Done: batch deep-pass queue reads, bound inspector chart/note payloads, reuse function
  records, coalesce worker snapshots, move response encoding to workers with bounded
  full-map wire caching, and add opt-in request/SQL/browser timing diagnostics.

Completed: transcript-driven agent workflow improvements: structured empty-queue waiting,
shared scoped saved-C diagnostics, normalized assembly focus and inline mismatch windows,
broader unverified correctness-report capture with explicit alternative references, and
bounded asynchronous CPU handoffs with cancellation and existing repair-trial history.

- Done: batched compiler-comparison eligibility preparation with live checked/total/percentage progress,
  shared input encoding and preserved completed-comparison fingerprints. Saved best C avoids a needless
  latest-attempt lookup.
- Done: incremental agent card measurement counters with correction/reset invalidation, batched polishing
  totals, compact live sections and deferred hidden map refreshes, persistent revision-checked ROM fingerprints
  and cross-project map identities, narrow SDK naming reads with bounded unchanged-check reuse, and scoped
  autosave project/contributor reads. External progress-file checks and byte verification are preserved.

- Done: function drawers paint saved code and assembly from a lightweight preview on the small-request queue,
  then load history, drafts, calls, verification and compiler details with visible progress and retry. Both ROM
  and imported projects retain full analysis; late detailed responses preserve edits and navigation. Baseline
  evidence lookups use a function/score index and no longer materialize entire historical attempts.

- Done: pipeline deep-pass preparation and execution with shuffled lightweight identities, bounded queued turns,
  live candidate-scan progress, shared header/symbol/declaration preparation, skipped unnecessary historical
  fingerprints and fresh dispatch validation.

- Done: correction-aware incremental history and agent counters, copy-on-write summary records, incremental
  map row reads with structural fallbacks, score-independent boundary/SDK caches, indexed worker handoffs,
  covering history metadata reads and separate database connection/lock/execute/fetch diagnostics.

- Done: indexed metadata-first cross-project suggestion ranking, narrow and single-flight ROM fingerprint
  invalidation, transactionally maintained compact profile evidence, coalesced/batched room members, shared
  worker scope inputs and an LRU read cache that protects active builds from eviction.

- Done: the KMC-compatible legacy MIPS GCC pack provides a fixed, no-argument debugger
  BREAK 9 compatibility intrinsic. Submitted assembly remains rejected; ordinary C
  without the intrinsic compiles unchanged. Other MIPS compiler packs still need
  compatible, tested registrations; compiler dialects and existing intrinsic headers differ.

### Return-contract and narrow-expression recovery

- Done: bounded target-backed return candidates, caller-backed private m2c context,
  pure narrow-expression inlining with conversions preserved, and gated plain local
  float slots. Shared local/deep search composes them and redirects repeated identical
  output while retaining exploration; the exact judges remain unchanged.
- Planned: return/delay-store evidence readers beyond MIPS and multi-exit return
  analysis; imported target-text/caller-graph adapters where unavailable. Shared pure
  expression repair already reaches supported 32-bit ROM and imported projects.

### Conversion scheduling and missing hardware operations

- Done: shared local conversion scheduling candidates (multiline debug conversion
  tails, delayed narrow captures, known-zero-bit shift masks), explicit m2c BREAK 9
  repair and missing-operation frontier guidance. They reach ROM and object-project
  callers of the shared repair generator; debug-tail targeting currently requires
  MIPS `mfc1` evidence and GNU debug flags. Other processors need tested hazard/line
  diagnostics before that family can be enabled for them. Fixed debugger-break
  compiler support remains limited to the registered KMC pack.

### Measured hazard and scalar capture recovery

- Done: bounded MIPS branch/NOP line-boundary hints, range-proven low-zero masks, and
  explicit post-call narrow captures shared with local/deep search and iterative
  autopilot. Frozen private precursor replay verifies rediscovery with unchanged judges.
- Planned: hazard evidence readers beyond MIPS; imported builds without measured
  function rows cannot use that hint. Scalar families reach supported 32-bit ABIs.

### Fixed live MIPS return-address snapshots

- Done: callback-backed live return-address repairs also recognize an existing
  entry-caller builtin workaround. A bounded one-shot statement companion is judged
  atomically, retaining source lines and hardware-family priority; restored entry
  registers, no-call targets and unsupported destination widths are excluded.

- Done: a no-argument current live-link-register intrinsic in the registered KMC
  compiler template, used-template portable export selection, raw absolute-store
  evidence and a shared local repair for single-use uninitialized placeholders.
  Real compiler tests distinguish current reads after calls from saved snapshots.
- Planned: tested registrations for other compiler packs and explicit real-name
  symbol adapters for this hardware-store repair. Other processor link-register
  snapshots require their own semantics/evidence; no cross-processor guesses.

- Done: target-backed live return-address repairs can combine a fixed hardware
  read with bounded typed literal inlining or declaration staging. Shared draft
  repair consumers use the family on MIPS; other processors have no corresponding
  proven hardware reader. Ordinary linked-byte or objdiff judging still applies.

- Done: opt-in automatic exact-bundle recovery also rechecks saved deep-permuter
  source/profile pairs when the original search lacked promotion allowance. Each
  pass attempts one fresh verification; failed newer evidence no longer hides
  older untried exact pairs. Claims, input freshness and ordinary byte/data gates
  remain required; imported project builds retain their existing exclusion.

- Done: applicable target-backed breakpoint/live-register proposals retain priority
  through learned ordering and the final deep queue, ahead of generic rewrites.
  Alternate-profile exact matches update best score/percentage and improvement
  counts and discard the stale previous-profile diff.

- Done: move-on guidance includes the current release claim token, avoiding rejected first handoffs after a same-worker reclaim while preserving stale-lease guards.
- Done: shared deterministic repairs can separate a proven constant global
  pointer field argument from the pointer's later capture. The bounded proposal
  preserves helper purity, pointer types and evaluation constraints, reaches ROM
  and project repair consumers, and reproduced a private MIPS GCC linked match at
  rank 6 of 34. It leaves callee prototypes to verified source context.
- Done: independent patch batches identify all invalid variant anchors and their current revision before any trial compiles, allowing one precise correction without partial edits.

- Done: inferred candidate-local records recognize repeated aligned scalar accesses
  through initialized local byte pointers, with no other pointer uses. Shared repair
  paths retain the existing field/access bounds and ordinary judge; guards reject
  mutation, escape, shadows, unknown uses, qualifiers and preprocessor directives.

- Done: MIPS ROM target diagnostics recognize constant `0xffff`-masked low addends
  when an adjacent annotated high and raw register/address pair prove the full address.
  Older target metadata receives the same completion in the display object, preserving
  stored bytes, relocation records and ordinary linked verification. This shared MIPS
  path reaches ROM consoles; object-project judging already reads object relocations.

- Done: local repair discovery reuses its revision fingerprint across one proposal pass while retaining fresh tried-target lookups and recomputing scope on the next pass.

- Done: bounded scalar normalization scopes preserve a saved signed value while
  ending its copied-from lifetime inside one expression replacement. Shared
  draft/agent/permuter candidates reuse an existing unused scalar, preserve opaque
  unrelated macros, reject observable or out-of-scope locals, and retain the
  ordinary compiler and byte/object judge as the acceptance gate.

- Done: shared draft and agent repair searches can propose one unambiguous copied
  callee-name correction from MIPS symbolic direct calls, preserving source-owned
  prototype types and the ordinary exact judge. Other processor call-syntax adapters
  remain planned; ambiguous multi-callee remapping is intentionally unsupported.

- Done: read-only address resolution recognizes both imported `func` and legacy
  `function` symbol kinds while preserving data conflicts and overlay ambiguity.

- Done: compact batch claim queues retain each queued function's release token,
  with cheap claim-metadata recovery guidance and unchanged stale-lease protection.

### Persistent local match library

- Done: separate private SQLite library retains verified source, context and compiler variants,
  normalized function fingerprints and per-game occurrences after projects are closed/removed.
  Identical source/context blobs are shared. ROM and imported destinations retain their normal
  byte/objdiff judge; reopening inputs never turns a fingerprint into automatic acceptance.
- Done: archive scans batch saved evidence, use direct symbol lookups and reuse shared header
  analysis/text hashes. Persistent ROM input stamps survive unrelated app updates; completed
  batches remain available after Stop.
- Imported candidates whose dependencies exist only in external project headers still need those
  declarations in the destination build, as with the existing cross-project transfer adapter.

- Done: the shared native randomizer wrapper excludes artificial self-assignment
  insertion in traced and untraced jobs, preventing that family from introducing
  unchecked signed/pointer increment-decrement cancellations or self-reads.
  Historical candidates still require review; ordinary judging is unchanged.


- Done: shared draft, autopilot, agent and deep repair searches propose at most two
  discarded unsigned-byte increment spellings from a direct byte read or one unique
  dominating cached-byte load. A bounded CFG checks every path for intervening effects;
  exact byte addresses and ordinary declarations are required. Unknown qualifiers,
  aliases, macros, shadows, cycles and used assignment values skip the family.
  Compiler and ordinary byte/object judging remain unchanged across supported processors.

### Completed: bounded loop/source/profile preflight

Normal and deep ROM permuter runs share a small paired return-guard/jump-threading
search for supported old MIPS GCC bounds loops, with branch-delay diagnostics and
normal exact bundle promotion. Imported projects own their compiler settings and
do not receive this ROM-only profile probe; other architectures/compiler families
need independent evidence before receiving this specific GNU C repair.

### Compiler-mapped local storage follow-ups

- Done: bounded same-frame spill-pair and single-register-chain hypotheses, bound to
  current compiler C-line mappings; shared local experiments, CPU follow-ups, iterative
  autopilot and deep refinement retain the normal exact judges. Broad line-family
  exploration is interleaved when current rows lack scheduling/control evidence.
- Planned: residual readers beyond MIPS and source-map adapters for unsupported
  imported/debug-object formats. Missing or stale maps cannot supply targeted edits.
- Measured limit: the 22-case copied held-out sweep produced no new matches or score
  improvements. Sixteen fewer broad line trials did not reduce total trial count.

- Done: shared draft, agent and deep repair discovery includes bounded pure integer
  byte-address inline helpers, conservative if/else expression-arm scopes and adjacent
  call-line bridges. It preserves types/evaluation order, rejects opaque preprocessing
  and qualifiers, rotates bridges across accessor sites, and relies on ordinary exact
  judging; host semantic and pinned period-compiler regressions cover the supported C.

### Completed: measured-output repair diversity

- Bounded local and deep search now pivot toward storage/lifetime/control-flow families
  after six inert outputs across at least three families. Measured distinct outputs
  influence ordering; every fourth selection reserves exploration for an untried
  family. Initial sibling probes and existing deferred exploration remain available.
- Up to four shared-budget combinations (two per parent) can test individually inert,
  disjoint small edits. Unknown/cached outputs do not provide interaction evidence;
  literals, preprocessing protections and ordinary exact judges remain unchanged.
- A repeated plain local integer-array scan can stage its value in a fresh scalar or
  a CFG-dead existing temporary. Short-circuit guards stay ahead of the load; volatile,
  pointer, side-effecting and unsupported branch shapes are not rewritten.
- Validation uses private frozen failed/successful compiler-output controls and held-out
  cases, without adopting game matches or claiming measured AI-token savings.
- Measured result: at the same 24-candidate limit, a private controller checkpoint
  improved from score 330 to 225 (previous policy stayed at 330), without becoming
  exact. Five frozen held-out failures recovered 3/5 successful controls with either
  policy, using 51 candidate compiles per policy. This is evidence for the supported
  staging repair, not a demonstrated general match-rate or token-cost improvement.

### Completed: progress-aware repair selection

- Search distinguishes distinct outputs from useful score or bounded regional
  improvements. A changed-but-worse output no longer clears the separate progress
  stall counter; six nonproductive trials across three families can pivot strategy.
  Initial sibling probes and untried/deferred exploration remain available.
- Supported MIPS scan temporary reuse uses current compiler-mapped residual lines
  and CFG liveness to rank donors, retaining the original probes. It never infers a
  physical register binding from a source line or changes exact judging.
- Offline replay supports preselected harder cohorts by captured failed score,
  instruction count and distinct target/build scope. It freezes input hashes before
  compiling and reports selection metadata for policy comparisons.
- Private fixed-budget validation: eight frozen harder captures (24 candidate trials
  each maximum) recovered 2/8 controls with either policy. Candidate compiles fell
  from 164 to 160; regressed trials fell from 78 to 53, while compile failures rose
  from 2 to 5. Best scores were unchanged across the cohort. Individual recoveries
  moved from 6 to 9 trials and from 14 to 7 trials. This small comparison does not
  establish general match-rate or model-token savings; no live matches were adopted.


- Done: shared `pointer_capture_reuse` draft, agent-local and deep repair family reuses dead typed
  pointer captures without moving evaluations, with bounded independent pairs before singles.
  Exact type/constant array bounds, CFG liveness and unique sink paths exclude unknown aliases,
  qualifiers, escapes, macro effects and incoming jumps; ordinary verification remains authoritative.

- Done: importing unchanged note metadata during a source edit preserves the existing note
  rows instead of deleting and re-attributing the complete history. Explicit manifest note
  edits still replace history; source edits retain notes added concurrently after the render.

- Done: unchanged ROM rematch checks reuse the original repair example and review instead of
  enqueuing repeated automatic analyses. Different source, target, build context, failed
  baseline or attribution remains separate; every judging attempt is still retained.
- Planned: imported-project repair capture deduplication needs complete per-file build input
  snapshots; keep their captures separate while compiler/header evidence is incomplete.

- Done: exact C header history shares SHA-256-addressed zlib content across versions and
  projects, with atomic legacy migration and bounded decoded-content caching. All console
  and project-mode callers retain the historical SQL read/write interface.
- Done: Settings previews and removes only unreferenced C header versions, protecting
  current, attempt/repair, recovery and in-flight-read history; a separate cancellable
  manual SQLite compaction task reclaims physical space without changing exact judging.

- Done: An opt-in Settings checkbox creates compiler scratch in RAM at startup (a private
  1 GiB macOS RAM disk or Linux tmpfs), releases it on shutdown/restart, and reports
  creation failures with normal scratch fallback. Explicit scratch paths retain priority.
- Done: C/assembly compiler scratch follows explicit app data storage (`DECOMP_HOME`), with
  `DECOMP_COMPILER_TMPDIR` override and standalone OS-temp fallback. Host disk/quota/file
  exhaustion remains a retryable resource failure, with accurate progress diagnostics
  instead of a misleading git/permissions message or failed candidate attempt.

### Completed: investigated repair-generator failures and structural priorities

- Argument-removal generation checks one direct fixed-arity contract despite
  unrelated macros; ambiguous preprocessing, prototypes and types remain opaque.
  Narrow-store temporaries use a compound C89 statement and preserve `if/else` arms.
- Applicable array/pointer phase, inferred-record and scalar-normalization families
  receive earlier initial ranking and round-robin draft slots. Compiler refinement,
  guarded probes, measured deferral and ordinary exploration remain available.
- Six unresolved private captures received bounded edit ablation. The supported
  zero-subtraction spelling now reaches the existing normalization scope repair;
  coupled qualifier/prototype/store-order changes remain investigation evidence.
- Investigated-cohort replay (eight frozen captures, at most 24 candidate trials each):
  control recoveries increased from 2/8 to 3/8, candidate compiles fell from 160 to
  132 and compile failures fell from five to zero. The record-layout recovery took
  one trial instead of seven; the new normalization recovery took two. These cases
  informed the changes, so this is a regression result, not held-out generalization
  or a measurement of AI-token savings. No live game progress was adopted.


### Completed: selected empty-callee and incoming-copy repair

- Shared bounded `matched_zero_argument_call`, `incoming_parameter_alias` and
  `zero_argument_parameter_alias` proposals reach drafts, agent local variants,
  autopilot and deep/permuter local passes in ROM and PROJECT modes. Selected
  matched explicit empty `void(void)` C is required; source-owned declarations
  only, no callee or shared-header edits.
- Pure scalar arguments, compatible unchanged formal copies and dominating
  assignments are checked. Macros, escapes, shadowing, mutations and uncertain
  definitions block proposals. Pinned homemade compiler controls and a copied
  cartridge check confirm the measured composition. Complex expressions and
  shared interface migrations remain manual investigations.

- Done: bounded `promoted_entry_local` proposals preserve signed-int interfaces
  while representing a stable entry narrowing as a real byte/short local. Shared
  agent variants, local/deep permuters, iterative repair, donor follow-ups and
  offline replay/benchmarks receive explicit C32 eligibility from direct pinned
  GCC profiles. Unknown flags/commands, C++, conditional type contexts and
  macro-expanded recursion stay excluded. Two private decoder proposals reproduce
  score 1100 → 705 (not a new match); homemade native boundary controls verify the
  integer conversion behavior.
- Planned gap — promoted entry locals in external PROJECT builds and compiler
  adapters: their build commands may compile nominal `.c` as C++ or change integer
  widths. Do not enable this family from a filename. Supply complete current
  invocation language and target-width evidence before enabling it there; existing
  repair families remain available.

- Done: bounded unsigned shift/add staging through shared local repair generation,
  including combined sites, unchanged compiler/link judging and C32 invocation
  guards. A real copied N64 draft improves 322 to 172, not exact. External PROJECT
  compiler commands without proven C32/macro scope remain excluded, as with
  promoted-entry and pure-preheader repairs; invocation evidence is planned work.

- Done: automatic SDK naming can use unique full-size assembly identities through
  the normal guarded rename paths. Assembly classification and C queue exclusions
  are preserved; ambiguous, small, disabled-library and colliding names stay out.
  A read-only real indexed project finds four exact identities among34 assembly
  routines (three still generated names). This is naming evidence, not matching C.

- Done: bounded `component_index_capture` through shared agent/local/deep/iterative
  repair generation, with C32 invocation guards, expression-macro checks and CFG
  initialization dominance. A copied N64 draft improves357 to277; combining the
  existing debug-boundary repair gives177, not exact. External PROJECT builds still
  require complete invocation evidence before enabling this guarded family.


- Shared local zero-chain splitting now proposes two real independent stores for
  matching visible unescaped32-bit integer locals, with proven direct C32 scope.
  Copied V-Rally replay705->695 is not exact. External PROJECT commands without
  invocation-scope evidence remain excluded, as for promoted-entry local repairs;
  collect trusted language/int-width evidence before enabling this family there.


- Shared ROM/PROJECT function briefs now flag bounded explicit callback-formal
  discrepancies against selected matched definitions, without extra database
  lookups or source changes. Typedef callback types, header-only callback evidence,
  indirect calls and macro registries still need trustworthy type/dispatch evidence;
  this advisory check must not be described as a complete registry auditor.

- Compact ROM/PROJECT claim receipts and candidate reads now expose bounded
  pending quality concerns tied to the exact returned source revision. The cue
  reads only the saved report, without hydrating alternatives or the full brief;
  reviewed/historical reports do not attach to a different candidate. Reports
  remain hypotheses and never block work or automatically select source.

- Shared random and deep search reject newly introduced empty literal-zero do
  loops before judging them. Existing empty wrappers, genuine nonempty blocks
  and dynamic-condition waits remain available. This prevents alignment-only
  scaffolding from being retained as an apparent improvement; it is a bounded
  source-shape guard, not a C equivalence checker or ban on block rewrites.

- Shared local/deep repairs can sink identical plain-local product tails from
  two flat braced branches, including placement after one independent literal
  assignment. Both original copies are removed; unsafe flow/storage shapes are
  left unchanged. A private copied unmatched witness improved2238 to2043, not exact.

- Shared ROM/PROJECT local and deep repairs can normalize an actual packed-byte
  decode before widening into existing scalar carriers. The bounded family needs a
  known32-bit C profile (C++ reference calls need a different proof) and uses
  a visible byte load, rejects unsafe/unknown bindings and introduces no storage,
  reads or assignments. A private unmatched witness improved1848 to1733, not exact.

- Done: applying verified compiler-profile matches no longer skips claimed ROM functions.
  Exact-only rechecks retain input validation, release the displaced claim only on commit,
  and rotate its managed matching worker onto eligible work. CLI conversations are ended;
  API conversations switch at the next response/tool boundary without replaying obsolete calls.

- Done: the shared native-permuter initialization guard also checks newly introduced
  pointers to known integer/void types. A pointer assigned only inside a conditional
  cannot be treated as initialized after that conditional; a pointee write does not
  initialize the pointer. Ambiguous bindings still receive no verdict.


- Done: native initialization checks retain independent verdicts for introduced
  integer/pointer bindings and look through inert local scalar-record typedefs.
  Unsupported writes to one binding no longer hide a separate uninitialized read;
  complex declarations and unsupported semantics still receive no verdict.


- Done: shared ROM/PROJECT native input preparation expands supported visible
  two-argument byte-field accessors, including nested reads and assignment lvalues.
  Ambiguous preprocessing and unsupported templates stay opaque; this is not a
  replacement C preprocessor or an automatic match guarantee.

- Done: `guarded_call_value` offers bounded equality-proven local values in direct
  call arguments through the shared deterministic pipeline and agent variants.
  ROM and imported projects share the supported 32-bit C proof; unknown ABIs and
  ambiguous source remain untouched. A copied prototype-correction replay recovered
  exact bytes, without counting an additional game match.

- Done: Codex CLI sessions explicitly enable and require the app MCP transport with a
  bounded startup timeout, including focused resumes. Required-transport startup failures
  show redacted CLI diagnostics and use connection backoff before a model turn starts.

- Done: registered GNU MIPS fixed FCSR exchange intrinsic and bounded machine
  leaf seed. ROM/project machine drafting shares the source generator; imported
  projects must expose encoded assembly to that generator. Exact prepared source
  approval remains required for retained assembly; no automatic reclassification.

- Done: registered GNU MIPS fixed CP0 Count read and bounded complete-leaf seed.
  Shared ROM/project machine drafting uses the same generator where encoded
  assembly is available. Retained assembly still requires explicit normal
  verification and approval; the seed does not change its classification.

- Done: registered GNU MIPS fixed CP0 Status read with a bounded complete-leaf
  seed, ordinary/diagnostic regression checks and no automatic assembly reopening.
  Other backends and arbitrary CP0/control-register hazard sequences remain unsupported.
- Done: fixed registered GNU MIPS CP0 Compare write and bounded complete-leaf
  machine seed. Ordinary linked judging remains unchanged; handwritten provenance
  and timer-interrupt clearing semantics remain explicit.
- Done: KMC MIPS complete-leaf drafting for a fixed Status write with one
  return-branch spacing instruction, grounded in the VR4300 ITS immediate-branch
  stall warning. This does not provide full Status hazard completion, arbitrary
  inlined barriers or automatic reopening of assembly. Other backend assembler
  state policies remain unvalidated; the automatic seed is KMC-only.


- Done: caller-backed MIPS loaded-word return evidence reaches ROM machine-draft
  context and advisory hints. A load alone never enables return rewrite candidates.
- Planned: expose equivalent direct-caller consumption evidence for imported
  projects where no caller graph is currently available. Keep inference disabled
  there until such evidence exists; do not infer a return type from a scratch load.

- Done: shared, checksummed compression for large function text, reuse feedback,
  compiler evidence, transcripts, compiler settings and progress manifests. Bounded
  legacy backfill, match-library compression and two-file compaction preserve exact history.

Implemented: bounded MIPS conditional tail-dispatch advice in agent contract briefs,
including assembly review without saved C, for ROM and project modes when raw target
bytes/address are available. It asks for caller/callee ABI and compiler sibling-call
capability before variants, without changing signatures, profiles or classification.
Other processors have no reader for this instruction pattern; generalized tail-dispatch
ABI analysis and automatic source/profile selection remain planned.

- Done: deep-permuter status polls read local snapshots without repairing pass records or synchronizing progress. Room transport failures remain retryable; recovery runs in the search worker. Start/stop controls schedule local work without a saved-progress verification gate. Scope summaries batch context and omit unrelated archived source.
- Done: repair evidence samples repeated source transformations by compiler/header context;
  installed automatic rules keep one regression example and manual repairs keep three,
  with durable repeat counts and no repeated analysis scheduling. Existing evidence remains
  available; conservative capture applies when inputs cannot be grouped safely.

- Done: Settings → Database storage exposes persisted repair evidence sampling controls,
  separate automatic/manual limits (0–1000), and unlimited capture mode for future examples.

- Done: full repair evidence resides in a separate compressed, checksummed SQLite archive,
  with frozen historical inputs, resumable/stoppable legacy migration, compatible review/replay,
  database export including annotations, and multi-file compaction. Main keeps its small index.


- Done: Settings discovers active storage compression, compaction, header cleanup and transcript jobs from the server when reopened; restores progress and Stop controls without starting duplicate work.

- Done: provider-limit waits recheck wall-clock reset deadlines at most every 30 seconds, including after system sleep and clock changes. Expired waits transition to availability checks; agent cards label overdue checks and show the date for later-day resets. Retry provider now tests one waiting worker; successful retries release the observed account cooldown without deleting newer limits.

- Done: an opt-in checkbox makes one local Git commit per future ROM match using the
  matching agent's post-match function notes, or `Match <function>` when absent. The autosave
  worker drains a durable queue with frozen match evidence; commits include only that function, its required
  context/evidence and previous best-draft deletion. Failed Git operations remain
  pending with visible diagnostics and function links; commits never push automatically.
  PROJECT mode needs a per-unit commit adapter because multiple functions can share
  one build-owned source file. Synthetic ROM/Git/UI tests cover N64, PS1, PS2 and PSP.

- Done: foreground ROM judge requests can finish during saved-progress rechecks once
  the new layout and build inputs have been applied. Saved compiles wait outside the
  publication lock; each verdict retains newer foreground matches. Further imports
  and repository snapshots wait for the recheck, and external file edits invalidate
  foreground attempts. Notes/releases from the GUI use the same foreground lane.
  Controlled concurrency regressions cover N64, PS1, PS2 and PSP; PROJECT builds keep
  their existing objdiff path and do not use the ROM saved-source recheck.

- Done: a separate Settings checkbox commits future byte-verified polished functions
  through the dedicated automatic commit worker. Match and polish preferences and
  cancellations are independent; polished commits preserve exact source/header evidence
  and credit the polishing author. Imported builds still need a per-unit commit adapter.

- Done: automatic per-function commits leave unrelated modified, deleted and untracked
  checkout files untouched and uncommitted. Whole-progress manual checkpoints keep
  their existing unrelated-edit gate; staged changes still pause automatic commits.
  Matches without notes use the short fallback rather than waiting.

- Done: match commits identify their credited agent and recorded method, with compact
  exact-attempt repair-example summaries when available. Settings shows unpushed
  commits from locally fetched origin refs and a review drawer. Push commits to origin
  refreshes the remote and pushes existing commits without staging working edits,
  creating a commit, changing another upstream or force-pushing. ROM progress and
  imported project checkouts share the push-only path. Full repair archives stay local.

- Done: pulling from origin can merge linked portable save histories, keeping a saved
  match or the lower comparable score with its source and preserving both Git parents.
  Confirming a pull also checkpoints eligible uncommitted progress locally before the
  comparison. The checkpoint is recoverable if the merge needs manual review.
  Independently generated rebuildable upgrades of a shared flat save can merge when
  the local layout contains the incoming function boundaries. Rejudge C using the
  local build inputs, then compare the complete rebuilt image with the original before
  updating the branch. Repositories with edited build files still need structural review.
  Build-owned projects still need a source-unit adapter that judges competing functions
  and preserves their file and build context.

- Done: single-function deep-permuter jobs appear in the Working filter and ROM map throughout their nonexclusive search, including before any compile. Live activity and map snapshots clear the display when jobs stop, finish, fail or match without taking another worker’s lease.

- Done: non-match compiler trials read metadata first, then prepare and judge up to eight functions independently; avoid implicit saved-file synchronization and whole-project payload loading, and hash common compiler/symbol inputs once per pass.


Portable-save Git setup shares the Save location panel. Create repository adds Git metadata and an allowlist `.gitignore`; Commit saved progress creates the initial local checkpoint without unrelated files. A remembered backup is adopted for ongoing progress only after its contents agree with the current save. Imported projects can add origin and push their source checkout; creating source checkouts and per-unit automatic commits remains planned.

- Done: explicit Autopilot runs bypass the background CPU lane using dedicated coordinator and compile threads. Clicking during an automatic run promotes its existing reusable-code pass rather than queuing or duplicating it; automatic runs retain background pacing.

- Done: compiler comparison starts from DB snapshots without implicit saved-file rechecks
  or cold compiler-map builds; identity-aware linear profile counting, per-tool runtime probes,
  streamed eligibility/content batches and visible timed preparation preserve comparison reuse.

- Done: shutdown and restart preparation report flushed terminal stages, per-project final-save activity, failures and periodic elapsed-time updates; closing just the window explicitly says when background work continues.

- Done: optional automatic pushes default to ten unpushed commits, with a configurable threshold of 1–10,000. A separate background worker checks local refs and only contacts origin at the threshold. It pins the selected checkout, branch and origin, uses ordinary non-force push checks, retains failed commits locally and retries failures once a minute. ROM progress and PROJECT source checkouts share the behavior; it is independent of automatic match commits.

- Compiler comparison discovery reads only source and fingerprint inputs; assembly and seeds load only for selected compilations. Auto-apply has an explicit progress stage instead of appearing to discover remaining functions.

- Done: optional score-improvement commits batch at least ten distinct improved functions by default (configurable 1–10,000). Repeated improvements count once and use the latest saved draft. Exact matches leave the batch and retain their match-commit path. Scoped progress commits include selected drafts and required context, preserve unrelated edits, pause on staged changes and acknowledge completed checkpoints after interruption. These commits use the existing independent automatic-push threshold. Imported-build source batching needs a per-unit ownership adapter and remains planned.

- Compile throughput: scoped per-worker header/workspace and successful-object reuse, prepared target/disassembly state, lean permutation scoring with full winner diagnostics, numeric phase timings and an installed-toolchain concurrency benchmark. See docs/compile-performance.md.

- Done: persistent compiled-object cache. Successful single-function compiles that the session cache may reuse are also kept on disk under the data home, keyed by the session key plus the compiler's pinned manifest and program contents, bounded (DECOMP_OBJECT_CACHE_MB, default 1024, 0 off) with least-recently-used removal. Hits and misses are in `compile_timing.snapshot()`. Planned: fingerprint the copies that WSL and the macOS Linux VM run, so their compilers persist too; until then they compile fresh in each new session. See docs/compile-performance.md.

- Candidate overhead: share per-trial ROM fingerprints and ELF/symbol readers, batch bounded miss-only bookkeeping with read-your-writes, throttle routine progress while publishing winners immediately, and skip repeated eligible ROM candidates before persistent lookup. See docs/candidate-overhead.md.

### Search pipeline throughput

- Done: stream random variants in bounded chunks while compilation runs; batch deep-search miss lookups for captured ROM inputs; reuse bounded advisory comparisons of identical machine output; identify driver environment, launch and explicit assembly-stage timings.
- Planned: batch imported/custom-build trial preparation once external dependency revisions can be checked without repeating filesystem scans. These builds retain the ordinary fresh dependency checks and per-candidate lookups meanwhile; streaming and advisory comparison reuse still apply where their shared pipeline is used.

### Deep-permuter throughput

- Done: bounded concurrent compile-ahead for captured ROM random trials with ordered fresh judging; successful object and non-exact baseline evidence sharing across lanes; warning preflight only in the preparation owner; compact ordinary random-miss diagnostics and effect spans; one allocation diagnosis per family ranking. Existing budgets, cancellation, compiler limits and winner publication gates remain in force.
- Planned: independent build workspaces/dependency snapshots before enabling speculative compilation for imported/custom builds; profile-aware reservation before scheduling multiple compiler profiles speculatively. These retain their current build/lane paths meanwhile.

- Done: accepting waiting compiler suggestions reads the pending config snapshot directly, reports its count before per-suggestion verification, and refreshes the full overview only after processing and saving. Preparation no longer loads project-wide diagnostics or implicitly synchronizes project files.

- Done: compiler-comparison startup returns its background job ID without forcing saved-file synchronization in the request wrapper, so progress and Stop attach immediately. Synchronous compiler-map updates retain their save behavior; the comparison's fresh verification and publication guards remain unchanged.

- Done: score-improvement batch commits inherit the shared header for units without a dedicated context, preserving explicit unit headers. Revoked match jobs leave the pending commit queue, and unexpected capture failures retain local traceback diagnostics instead of a generic Git-setup warning.

- Done: agent metric reset gives immediate working/progress/error feedback and duplicate-click protection, performs database work off the event loop, reads only the selected helper's billing history, and clears confirmed card counters without waiting for a full poll. Reset boundaries protect the card from stale poll responses while preserving lifetime records and runtime.

### Guarded-return discovery from the saved checkpoint

Done: bounded MIPS return-register reaching definitions (including branch-likely slots/traps), direct-caller use summaries, diagnostic-only final-guard/partial-return plus scalar-lifetime pairs even when the first edit regresses, mapped middle quotient sites and heuristic depth ranking, scoped negative diagnostics and seed-free private replay with independent linked verification. Narrow generated void-to-word return hypotheses now use existing autopilot/deep search to stage caller declarations, verify affected linked bytes and the complete image without assembly fallback, and publish normal match bundles atomically. Ambiguous callers stay diagnostic. No new UI. See docs/REVIEWED_SEARCH_SEEDS.md. Non-MIPS return-path readers, broader private-prototype shapes, imported builds and room guests remain explicit gaps; ordinary repairs remain available.


### Rooms in Rust

- Done: a project linked to a room can be searched by the Rust deep-permute child (on by default; `DECOMP_RUST_ROOMS=off` keeps rooms on the Python search; not yet
  searched through a real tunnel against a host on another release): the judge worker holds the project's link and sends exact candidates and improvements through the
  Python `deep_room` path, and the supervisor posts the turn's note (docs/RUST_ROOMS.md).
- To do: git-source rooms (GameCube/Wii, DS, PC, forks) are still searched in Python (the child has no source-tree host protocol).
- To do: a Rust room host (`host_app`) and a Rust guest `Link` need the app's `Network` layer (claims, attempt verification, notes,
  knowledge, events, membership) in Rust first; docs/RUST_ROOMS.md says why they were not started.
- To do: search a room project through a real tunnel with a host on another release (the default is already on).

### Room match reconciliation

- Done: host-requested ROM match inventories, target/location comparison, missing source/header/compiler bundle transfer, host byte verification, per-client/function outcomes, stale pending cleanup, Stop and drawer reattachment. Online clients advertise support through the independent heartbeat; offline/older clients are reported.
- Planned: equivalent reconciliation for imported source-tree rooms using their build and objdiff verification. ROM portable bundles cannot substitute for those source trees.

### Maintenance performance

- Done: incremental saved-file content reuse and per-function match archive receipts;
  bounded UI request/event-loop delay history; explicit post-migration catalog-only compaction.

### Generated aggregate dispatch in imported builds

Safe scope cleanup, scalar argument bundles and scheduling guidance use both ROM and
imported-project search paths. The new generated aggregate-pointer helper is currently
ROM-only: imported `compile_source` deliberately accepts one definition, and its real
unit may declare the aggregate after includes. The local permuter skips this helper
shape before building. Add transactional helper placement/removal in the owning unit,
persist its prelude with retained candidates, and verify complete inlining with the
unit's object reader before enabling this family for imported builds. Existing
`edit_file` remains the manual way to add such a helper there.

### Branch-local packing and measured frame composition

- Done: bounded unsigned arithmetic/store-tail distribution across exhaustive
  braced if/else-if/else chains in shared local/deep/agent repair and optional
  m2c alternatives; cursor/count updates remain shared and raw drafts remain.
- Done: MIPS coherent memory-base register-swap evidence combined with a strict
  uniform frame/save delta; labeled inferred storage follows existing declarations.
  Independent frame/tail controls and bounded compositions use ordinary budgets.
- Planned: corresponding mixed frame/pointer evidence readers for non-MIPS
  architectures. Their supported 32-bit source-tail families already work;
  inferred frame proposals remain unavailable without an architecture witness.

### Repair analysis: remaining adapter and macro mapping gaps

Done: call-preparation guard reasons in agent feedback and frozen checkpoint
reports; opt-in installed native GCC preprocessing evidence; bounded private
exact-verdict/allocated-output recipe reduction. The shared recipe callback works
with ROM or PROJECT judges; no live adoption is performed.

Remaining: preprocessing adapters for non-GCC/custom drivers, source-span mapping
from expanded macros back to original C, and evidence-backed narrowing of the
broad header-qualifier guard. Macro-expanded pointer expressions still need alias
proof. The frozen exported-ROM CLI is MIPS-only; other targets need their copied
ordinary build/objdiff evaluator. Neither diagnostic expansion nor recipe hashes
replace that exact judge.

- Done: Settings offers a project-directory picker and machine-local remembered directories.
  Desktop users can switch between independent project catalogues at runtime through a graceful
  save/stop/reopen handoff. Files stay in place; the successfully opened directory becomes the
  next-launch default. Explicit DECOMP_HOME retains precedence, release/development histories
  are separate, unavailable drives are not recreated, and switching rotates window credentials.

- Done: bounded `halfword_store_normalization` at proven unsigned-halfword stores,
  shared by local agent experiments and ordinary repair generation. Strict MIPS
  frame-only evidence prioritizes a cheap page in deep and iterative search;
  both frontiers retain one body-correct alternative alongside the numeric winner.
  Current-input briefs name supported stores and reuse failed-trial evidence.
  Typed C generation is shared across supported 32-bit architectures; the frame
  detector is MIPS-specific because that is the measured compiler behaviour.
  A private known-match replay used one compiler trial; no general success rate claimed.

### SDK assembly verification adapters

Display identities work wherever indexed signatures can identify targets. Fresh SDK-object
code/data linking currently uses the local-ROM MIPS linker. Imported objdiff builds and other
processors need explicit adapters before receiving the verified SDK-assembly badge; signature
similarity alone is insufficient. Their ordinary assembly classifications still exclude C work.

### Full project repositories

- Done: this fork creates verified full source repositories by default, upgrades portable Git saves without replacing history/origin, ignores game images and extracted data, and retains the complete source checkout when opening a remote saved project. Saved global addresses are restored before rejudging C. Initial full-image proof is required; unsupported exports never fall back to progress-only Git repositories.


### Builtin-safe source names

- Done: local ROM GCC renames retry known builtin names with per-name suppression and
  a per-function `-fno-builtin` fallback, persisting only exact linked-code results.
- Planned: compiler-specific builtin suppression adapters for imported project builds,
  custom commands and non-GCC toolchains. Existing regression checks still reject unsafe renames.


### SDK assembly detection before agents

- Done: N64 local-ROM import classifies exact, self-contained libultra bcmp/bzero
  byte variants before claims and names unique entries. Active existing projects
  receive classification/display-name backfill without replacing source symbols.
- Done: N64 imported projects identify the same exact SDK bodies in sized ELF reference
  symbols without relocations. Matches, user reopenings and agent claims stay untouched;
  a proof is rechecked against the reference object when read.
- Planned: additional independently verified reference-free SDK bodies and other-console
  adapters. Relocated code still needs the full linker proof; partial SDK signatures
  never establish handwritten assembly.

Asset discovery now records automatic layout/decompression checks, comparisons with
static loader extents and independent worker critiques. Use at least two discovery
agents for both stages; same-model reviews are labelled. The review dialog can
find structurally similar data regions, with pageable results and no automatic
label propagation. Parser success and static references remain evidence rather
than proof of intended use. Human acceptance is unchanged. These features share
the ROM Explorer adapter on all supported ROM consoles; project-mode object/data
mapping remains planned before these tools can reach project-mode consoles.

### Coordinated sibling parameter transfers

The similar-code ROM pass can reuse current matched siblings within a project as well
as compatible imported ROM projects. Aligned MIPS register/control-flow shapes with a
positive signed-division reciprocal, threshold and negative coefficient adjustment can
suggest a bounded group of C parameter edits before broad repairs. All trials still
use the destination's ordinary byte judge. Other reciprocal forms and processors need
instruction readers; project-mode object relocation/context adaptation remains planned
alongside the existing automatic-similar-C gap in the feature table.

Similar-source ROM searches now have a separate bounded budget in both manual full
passes and automatic reuse waves. New verified matches can propagate to their own
active project; busy projects defer their notification until the owning pass finishes.
A bounded nearby-sibling reservation precedes the global donor shortlist cap. The
manual MIPS ROM search covers the eligible queue in subprocesses and ranks more donors
and repair variants per function, including donors built with different compilers. It tolerates
wider differences in function length and instructions, and aligns shifted relocations.
An exact result under an alternate installed compiler is shown as a compiler lead for
review. Similarity-based transfer for imported projects still needs per-file source and
relocation adaptation. Full discovery/adoption replay is available for self-contained
private fixtures and a synthetic real-compiler regression.

The model browser also recognizes self-contained PD3V models inside embedded ZIP
archives, checking CRCs, complete mesh extents, material indices and triangle/quad
references. Search, sortable counts, recorded function links and mesh selection
share the rotatable viewer. Loader-script links now resolve supported texture packs and
coordinate companions, stored car transforms assemble static meshes, and supported
scenery triangle/quad commands render from split XZ/Y streams. Textured, vertex-colour
and wireframe modes share static glTF export, including embedded PNGs and named parts.
Animation, runtime lighting and special strip commands remain planned. Missing/ambiguous
texture links are explicit. Model-focused agents can propose bounded raw-model parser
recipes; structural checks, independent critique and human acceptance guard local use.


### Grouped releases and revisions

Initial local ROM grouping, independent target state, many-to-many logical function
identities, checked shared C/header revisions, conditional defines and separate
implementations, durable job results/Stop/reattachment, and multi-variant repository
builds are implemented. Two distinct N64 regional releases rebuild byte for byte
from isolated project copies, preserving their saved work and history. Export reports
per-function progress and retains assembly when a saved optional compiler is unavailable.
See [ROM variants](docs/ROM_VARIANTS.md).

Planned adapters: PROJECT-mode object identity and objdiff/build/export; team rooms;
overlapping overlay-bank export; grouped portable Save/Open manifests; automatic
identity recovery after a reimport replaces concrete function IDs. Validate the
remaining ROM export adapters with their demo games before marking their columns.


### Port build diagnostics preserve saved source

The generated WebAssembly build can reconcile a compiler-proved redundant scalar extern with a more-qualified
shared header, keeping the header's const/volatile behavior and leaving saved C unchanged. Other type changes
still fail. The N64 static recompiler can isolate and confirm a body-level native crash, retain an explicit stub
reason and translate the other bodies. Global crashes, resource kills and unproved interactions remain errors;
probes are cancellable and bounded. Synthetic compiler/recompiler regressions cover these paths.

ROM port placement also preserves compiler-declared call targets with data-style names. Repeated helper context
gets a private identity per module, retaining the caller's own helper body and original pointer addresses while
leaving the public owner function authoritative. The linker still rejects unresolved duplicate ownership.

### Recorded-call checks for additional consoles and imported projects

Extend the open-candidate behavior check to consoles and imported builds as
they gain compatible record/replay and isolated candidate runners. Sampled
behavior remains advisory for the exact judge.

## Playthrough agent effectiveness

Playthrough agents now take conditional inputs (`until(gSymbol==2;max=600):A`, `+30:A`), sample ranges, a
`probe_input_effect` tool that names the RAM a button changes, stuck-game warnings, milestones that must read the same
twice (and can be cross-checked on the other target, a mismatch becoming a port-debugging note), kinded notes
(`goal`, `blocked`, `timing`, `input`, `state`, `softlock`, `mismatch`) and a limit on retries of one milestone.
Still planned:
- Savestates: snapshot the emulator (mupenRE) and the port at each verified milestone so a test starts from there
  instead of replaying the script from boot. Needs save/load state in both runners (`emulator.run` and the port host);
  until then every run replays from VI 0 (conditional waits cost one or two replays per 256 VIs).
- A render-free fast mode for the port when only RAM is sampled (the port runs in real time today).
- Contact-sheet frame diffs against the previous sheet, to spend fewer images on a screen that has not changed.
