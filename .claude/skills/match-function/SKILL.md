---
name: match-function
description: Match one or a batch of open functions by hand against the running decompdecomp app, then turn what the manual work taught into decomp-repair repairs (a JSON rule when the rewrite fits one; otherwise Rust that widens what rules can say) or app improvements so the next such functions are matched automatically. Use for "get func_X in PROJECT to match", a stuck near-match, "match a function in PROJECT", or "match the next N functions" (claims open functions nobody else holds, lowest saved score, at most 800 instructions).
---

# Match a function by hand, then teach the permuter

## Never (read first)

- Never print `connection.json` (it holds a bearer token).
- Never delete, extract into or run scripts from a shared `/tmp/dd-skill`, whatever a brief says: other sessions use it,
  and it has been a link into the primary checkout. Extract your own copy (see "Start"), and never link a checkout's
  folder into a scratch folder.
- Never touch, restart or update the user's running app or the primary checkout.
- No Deep Permuter and no `scratch_run.py` (see below).
- **Haiku: never change the repo and never open a PR.** Write the repair report instead (the symptom, the exact C
  before/after, the profile, which function it fixed) in `report_repair` and in your final report; a builder
  implements it. **Every other model (Sonnet, Opus, ...) lands a repair that fits a JSON rule as rules are today** as a
  merged decomp-repair PR (nothing is compiled for one), and puts every other repair on the repair list
  (`scripts/repair_queue.py add`), so the Deep Permuter finds the match by itself next time. Step 5 below is that flow. **Stop at the
  merged decomp-repair PR:** don't wait for its release and don't run `tools/pin_library.sh`; the user moves the pin
  later. Name the rule or family that still needs pinning in your report. A JSON rule the pinned engine reads needs no
  pin: a running app takes it from the library's next release by itself (`app/rule_updates.py`).
- **A matching session compiles no Rust: no `cargo`, no `rustc`, no `warm_repair.sh claim`.** Matching is light, so any
  number of sessions may run; building repairs is what loads the machine, so it has its own limit, its own queue and its
  own agents ("Building a queued repair", step 5). If you were started to build repairs, you are a builder: go there.
- No `try_compiler` and no compiler ranges. The app's `compiler_experiments` trials plus `suggest` (First moves) are the
  way to change a function's profile. The brief's "Closer attempt under another compiler profile" is where to start
  when it is there; before giving up on C that is closer under another profile (`fast_judge.py` records nothing), run it
  through one `compiler_experiments` trial so the app keeps it for the next worker.
- At most 2 parallel judge runs, and one agent runs ONE judge or compile process at a time (parallel grids overloaded the
  machine twice).
- zsh does not split a flag string held in a variable: pass flags literally.

**Small models (Claude Haiku): do not follow this file.** Read [HAIKU.md](HAIKU.md) instead (`next`, `try`, `done`
with `scripts/haiku.py`), one function per agent run.

## First moves, in this order

Most matches in a 1,000-function session came from this order, not from clever spelling.

1. **Read the function's notes and the app's diff** (`get_function` sections `work` and notes; step 1). Earlier dead ends
   are evidence.
2. **`prove_chain.py --slug S --function F --families all --children 40`**, then **`prove_chain.py ... --fp-flip`**. Cheap, and it
   closes many near-misses by itself. Each run judges at most 400 variants and says when it stopped there and how
   many it left; raise that with `--max-judged N` only on purpose (`--children` is just the batch size).
3. **Float constants.** Float pool words in the target (`lui; lwc1` of data) are float literals in C: read the ROM value
   with `read_data` and write `1.5f`. Then try the app's `compiler_experiments` trial with
   `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32` when the target never uses odd float registers
   (two-thirds of the N64 functions in the last project needed this per-function profile).
4. **Other compilers.** The target ends `jr ra; nop` (gcc-2.8.1 always fills that slot), or the stretch was built by SN GCC
   2.7.2: try the `sn-n64-272-0001`, `-0004` and `-0006` trials (`-G8 -mips2 -O2`, or `-G0 -mips2` / `-G0 -mips3`).
   libultra and other SDK code: KMC 2.7.2 `-G0 -mips3 -O2 -mgp32 -mfp32`.
   **An IDO function: try `-g3` added to its flags before anything else** (`fast_judge.py BEST.c --toolchain ido-7.1
   --replace-flags='-g3 -O1 -mips1 ...'`, the rest as they are): order-only rows, above all a call's constants (`li $a0;
   jal; li $a1` in the target, the other way round in ours) or an epilogue that restores `$ra` after the result's load.
   No spelling gives them; a dozen near-misses of 20-180 were exact with no C change
   (docs/learnings/finding/ido-g3-keeps-codegen-order.md). `-g` is not `-g3`: it turns the `-O` level off.
   A target with a `nop` right after a load (`lw $t0; nop; ...`, outside a branch's slot) is `-mips1`, whatever its flags say: swap `-mips2`
   too, or no level and no spelling is exact (docs/learnings/finding/ido-load-delay-nop-tells-mips1-from-mips2.md).
5. **Then hand edits** from the fix catalog below.

Rules for the trials:
- The exact flag set matters: `-G8 -mips2 -O2 -mfp32` scored 110 where `-G0 -mips3 ... -mfp32` was exact.
- The app's trial is the truth. In `fast_judge.py`, `--flags` ADDS to the function's own profile; to judge another
  compiler or level pass `--toolchain ID` and `--replace-flags='-O2 ...'` (also after a match changed the function's
  profile). Its `judged with` line (stderr) says what the score is of.
- **An exact trial is applied with `suggest(function=FUNC, trial_id=ID)` WITHOUT `review_only`.** The user has allowed
  compiler-setting changes without asking. (Haiku agents once left seven exact trials queued.) Then check
  `get_function(section="summary")` shows the profile and `matched` 0, and report the profile change.

## Fix catalog (symptom, then the fix)

One line each. Detail is in `docs/learnings/` (`python tools/learnings.py search "<symptom>"`) and in section 3 below.

- **The draft has an extra or missing call argument.** Drop arguments the target never sets up. Add one the callee's
  matched C reads: a register still holding a value at the call is an argument; a float in an integer register is a
  missing argument; a `bnel` where you wrote `bnez` hints an argument already in `$a0`. (`signatures.py`.)
- **A discarded call statement (`f(x);`) just before a call whose arguments are calls, one call too many:** it was one
  of those arguments; the target's `jal` order and the saved registers the results wait in give the order. Write it in
  place of the guessed argument (`h(a, f(x), f(x), s, g())`, 250 -> 0, IDO -O1; decomp-repair
  `discarded_call_argument_fold`, docs/learnings/function/ido-o1-discarded-call-is-a-logging-argument.md).
- **IDO `-O1`, m2c's draft of a large function in the thousands, its frame far too large, with dozens of `temp_*` locals:** don't tune
  it. Write it once from the target with records, one local per named slot in descending `spXX` order, `for` loops, a
  `switch` where `$s0` holds only the tested value, and `*p->track[i].cur++` (1331 instructions: 12033 -> 1335 on the first
  compile, then 0; docs/learnings/function/ido-o1-sequence-player-typed-rewrite-and-draft-shapes.md).
- **IDO `-O1`, a call given `$sp + K` in `$a0` whose `$v0` is never read, and a callee whose matched C ends `*(T *)arg0 = v; return
  arg0;`:** it returns a record: `v = f(x);`, or the call written straight in a by-value argument (`h(f(x), g(x), k(x))`, whose
  temporaries sit at the frame's bottom). With it: the register pointer declared first and narrow register locals last, a
  word-array copy target as a byte record, a `u16` return for `k(x) & 0xFFFF` (1458 -> 0; decomp-repair #4152's rules,
  docs/learnings/function/ido-o1-record-returning-calls-and-register-homes.md).
- **A `void` function whose target ends `move $v0,reg`** returns the object: give it the return type.
- **An unfilled delay slot before the epilogue means `$v0` is live:** declare `s32` and return nothing.
- **IDO `-O1`, every instruction right but the frame larger than the target's:** each declared local takes a frame home
  of its width, so m2c's word `register` temporaries for byte values (`t = a + 3; t &= 0xFF;`) and for call results
  summed in the `return` are the excess: `register u8` without the masks, the calls written in the sum with a `u8`
  return, and any `s32` pointer parameter or global typed as what it points to (`ido_register_byte_frame_retyped`;
  docs/learnings/function/ido-flood-fill-byte-register-frame.md).
- **IDO `-O1`, the frame too large with `register s32` locals that hold bytes or nothing (pads keeping `$s2..$s4` free)
  and an unused word between stack slots:** homes follow declared width and order: `register u8` for them (the masks
  dropped), and the register pointer's declaration moved down into that slot; two `|` words written the other way round
  only pay off together (IDO rotates temporaries). decomp-repair `ido_register_byte_home`, `or_operand_commute_pair`
  (82 -> 65 -> 0; docs/learnings/function/ido-display-list-register-byte-homes.md).
- **IDO `-O1`, a `u8`-subscripted global byte pointer or a row/column byte sum whose `addu` has the base second:** a
  same-type cast on the base (`((u8 *)D)[arg1]`) loads it first; the sum `(D + r * 0x4B0) + c * 3` is a record index
  `(u8 *)&((Rec *)D)[r].e[c]`; m2c's `register s32` counters stepped as `(v + 1) & 0xFF` are `register u8` with `v++`
  (an unused `register s32` too). Only together (40 -> 25 -> 0): decomp-repair `ido_register_byte_counter`,
  `ido_record_element_index` (docs/learnings/function/ido-list-builder-byte-counters-record-index.md).
- **IDO `-O1`, a byte read into a `register` temp that lands in `$a2` where the target keeps it in `$t8`:** the
  original was one statement, `cur = *(u8 *)(data + pos++);`; write the loop's `while ((a < b) != 0)` as
  `while (a < b)` with it (each alone worse, together 35 -> 0; decomp-repair `byte_temp_postinc_store` #3478,
  docs/learnings/function/ido-bit-reader-byte-postinc-store.md).
- **IDO `-O1`, a `void * volatile` parameter (or `* volatile *` casts) and a block-local copy `void *p = arg0;` in a
  saved best whose `if (A && B) { ... }` is the whole body:** the source had guard clauses, `if (!A) return; if (!B)
  return;` (the label after each `return` makes ugen reload), with a plain parameter and no copy (each alone worse,
  together 100 -> 0; decomp-repair `ido_guard_return_split`, docs/learnings/function/ido-o1-guard-returns-reload-parameter.md).
- **IDO `-O1`, one whole-body `if (A && B && G != NULL)` and a single row where the body reloads a parameter the tests
  read (`lbu $a2, 0x3b($sp)`; the saved best has `*&arg0` for it) while it keeps the global's register:** the leading
  tests were one guard, `if (!A || !B) return; if (G != NULL) { ... }`, and the reload is the narrow read the tests
  use (`(u8) arg0 - 1`); each alone worse, together 200 -> 0 (decomp-repair `ido_guard_prefix_return_narrow`,
  docs/learnings/function/ido-o1-parameter-guard-prefix-narrow-reload.md).
- **IDO `-O1`, register rows only, m2c's `register` temp stored to one global and then read as `temp + k`, and a global
  array spelled `D + k` several times:** the array was a `register T *base = D;` local and the temp was the global
  read back (`G = load; ... G + k`); each alone worse, together 145 -> 5 -> 0 (decomp-repair
  `ido_register_base_global_forward`, docs/learnings/function/ido-o1-register-base-global-readback.md).
- **IDO `-O1`, every instruction right but the frame 8 bytes too large, and m2c scalars (`f32 sp90;`) whose offsets fall
  inside a frame struct (`Mtx sp60` covers 0x60..0x9F):** they are its members; write them as named members of a flat
  view (`sp60.m30`; `sp60.m[3][0]` is addressed through a register at -O1), lay a one-line body out one statement per
  line first (as1 orders by line), then declarations in descending `spXX` order (119 -> 59 -> 53 -> 0; decomp-repair
  `packed_body_layout`, `frame_scalar_aggregate_member`, docs/learnings/function/ido-o1-matrix-translation-row-named-members.md).
- **IDO `-O1`, a global byte pointer's sums `D + i * K + C` (an assignment and guard reads in one block) with the
  counter's and the global's loads in each other's temporaries:** they are one record element past a pad, all written
  at once as `((R *) D)->e[i].b` (+ the read's offset) with `typedef struct { u8 pad[C]; Bytes e[1]; } R;`; each site
  alone is worse (270 -> 0; decomp-repair `byte_offset_record_element`,
  docs/learnings/function/ido-o1-padded-record-element-shared-address.md).
- **IDO `-O1`, register rows only at a counted loop's tail, the pointer stepped by the store (`*p++ = v; } while (++i <
  N);`) and the target reloading the counter first:** the steps go in written order, counter first: `for (i = 0; i < N; i++,
  p++) { ...; *p = v; }` (or `} while (++i, p++, i < N);`), 185 -> 0; decomp-repair `do_while_post_step_for`
  (docs/learnings/function/ido-o1-counted-do-while-pointer-step-for.md).
- **IDO `-O1`, one `lui $at` then two constants then two stores to adjacent globals, where ours has a `lui $at` each:** a
  record defined in the unit (no `extern`), stored directly, the `lui`'s own symbol's member first (`BytePair G; G.b = 0xFE;
  G.a = 0xFF;`); the order alone is worse (515 -> 190 -> 0; decomp-repair `tentative_global_pair_direct` then
  `allocation_lever`, docs/learnings/function/ido-o1-defined-byte-pair-second-member-first.md).
- **IDO `-O1`, a display-list cursor's base stored to a global and to its home before the `addiu 8`, and two pointer globals
  through one `lui $at`:** `gfx = D; G = gfx; pkt = gfx; gfx += 8;` (not `gfx = D + 8; G = gfx;`), the globals one record
  defined in the unit, locals in `spXX` order with no blank line between them; single edits are mostly worse, together 285 -> 0
  (decomp-repair `published_base_before_cursor_step`, `pointer_pair_defined_record`, `ido_sp_declaration_order`,
  docs/learnings/function/ido-o1-published-cursor-base-and-pointer-pair-record.md).
- **IDO `-O1`, one missing `move $s0, $tN` between an `andi` and the compares of `if (E != A) { if (E == B) .. } else ..`:** a
  `switch` on the expression (`switch (p->b & 0xF)`), the `==` arm's case first (475 -> 360). A later `and` whose operands are
  the wrong way round and won't exchange: `(1 << i) & *G` reads a record's first member (155 -> 0; decomp-repair
  `nested_ne_expression_switch`, `bit_test_first_member`,
  docs/learnings/function/ido-o1-switch-on-masked-field-and-first-member-bit-test.md).
- **IDO `-O1`, the arms of m2c's `if (v != A) { if (v != B) { if (v == C) {..} } else {..} } else {..}` in another order than the
  target's, extra saved registers and a larger frame:** a `switch` on the expression, C's arm first and the others in the order
  of their labels; then the `register` locals written where they are used (`f() % (c ? 7 : 9)`, `if (G-- == 0)`, `g(p, f(r) * K)`:
  each alone may be worse) and dropped (2450 -> 0; decomp-repair `nested_ne_three_case_switch`, `saved_call_result_argument_inline`,
  `row_product_before_column_index`, docs/learnings/function/ido-o1-three-case-ladder-and-undeclared-saved-values.md).
- **IDO `-O1`, register rows nearly everywhere with every opcode right, and `(A == p[0]) && (B == (s8)p[1]) && (C == p[2])` on a
  byte pointer whose loads come out the other way round:** the pointer is a record's; read named members (`p->y`; an array
  member or `*(s8 *)(p + 1)` changes nothing), and take a counted list's row as an element (`&list->e[list->n]`), not
  `(*a * 4) + (u8 *)a`. Alone each is worse, together 755 -> 385 -> 0 (decomp-repair `byte_conjunct_member_reads`,
  `counted_row_base_first`; docs/learnings/function/ido-o1-path-search-record-member-reads.md).
- **IDO `-O1`, a packed word's fields load both halfwords before the bytes where the target loads `lh x; lbu w; lh y; lbu h`:**
  the reads are record members, not `*(s16 *) (p + 2)` and `p[0x15]`, in the SDK macro's order (`op | x << 12 | y`); each alone
  worse or no better, together 615 -> 0 (decomp-repair `texture_rect_member_fields`). Writing the whole display list from the
  SDK macros on a record parameter was exact at once: try that before tuning a searched best
  (docs/learnings/function/ido-o1-texture-rectangle-member-fields.md).
- **IDO `-O1`, a call's 64-bit result (`$v0`/`$v1`) stored to the stack right after the `jal` where the target subtracts from it
  directly, and the frame 8 or 16 bytes too large:** the value read after the call is a record member, not `*(s64 *)(p + K)`,
  with the call inline and `+=` kept: `p->total += osGetTime() - p->start;` (996 -> 0; decomp-repair rule
  `int64_call_difference_member`, docs/learnings/function/ido-o1-int64-call-difference-member.md).
- **IDO `-O1`, `jal __ll_mul` (`0, K`) then `jal __ull_div` (`0, D`) after a call's `$v0`/`$v1`, and m2c's halves as `sp` locals in a frame
  too large:** one 64-bit expression, `p->t = (osGetTime() + a + b) * 64 / 3;` (`OS_CYCLES_TO_NSEC`); an `sra 31` high half is an `s32` operand,
  a zero one a `u32`. A word behind `extern u8 X[]` is a scalar extern, named plainly (4307 -> 1142 -> 1051 -> 1 -> 0; decomp-repair
  `ido_int64_split_scaled_quotient`, `byte_array_extern_word_scalar`, `block_pointer_copy_as_outer_local`,
  docs/learnings/function/ido-o1-scaled-u64-call-quotient.md).
- **IDO `-O1`, an arm that calls and returns sits after the loop's `bne` where the target has it before the counter's step:** m2c's
  `goto` loop with the test inside one arm; write `do { ..; if (c) { .. } else { ..; return i; } i += 1; } while (T != K);`
  (755 -> 5). An `addu` with the scaled index before the base in a loop test that steps the counter: a subscript, `p[++i].flags`,
  not a byte sum (5 -> 0; decomp-repair `goto_loop_else_return_do_while`, `preincrement_offset_record_index`,
  docs/learnings/function/ido-o1-goto-loop-returning-else-and-preincrement-element.md).
- **IDO `-O1`, the same misplaced arm where the loop's exit is `if (i < 0) { return e; } goto loop;`:** `do { ..; if (c) { .. } else { f();
  return i; } i -= 1; } while (i >= 0);` and one `return e;` (580 -> 20). `addu` with the product first for `((char *) (&p[i * K])) + off`
  on a byte pointer: a record element or `(&p[0])[i * K]` (20 -> 0; decomp-repair `goto_loop_else_return_do_while`,
  `char_cast_row_subscript_base_first`, docs/learnings/function/ido-o1-goto-loop-exit-return-and-cast-row-base.md).
- **IDO `-O1`, a draft with `unset_tN` and a bare call `f((f32) x);` where the target has `cfc1; ctc1; cvt.w.s; ... andi 0x78; andi 0xFFFF; sh`:**
  m2c lost `p->v = (u16) (f((f32) x) * (f32) q->m / 16.0f);` (`q->m` a record member: a cast read keeps the result in `$f20`); put it back
  first, the other edits only pay off after it (19718 -> 7864 -> 0, or 1130 at the first typed compile, then `lo + (hi << 8)`; decomp-repair
  #4642's rules, docs/learnings/function/ido-o1-voice-handler-lost-conversions-and-sum-order.md).
- **A compressor or decompressor (byte hash, `andi 0x3FFF`, distances against `0x801`/`0x4001`/`0xC000`, `-0xFF` steps) whose saved best is in
  the thousands:** name the library first and write its published structure (LZO's LZ1X-1: 13539 -> 0 at the first compile), locals in the
  published order, which is the order of the stack homes. IDO `-O1`, `xor; sltu $t4, $zero, $t4; bnez` in registers and then stored at the
  frame's bottom: not flags but `if (m[3] != *p++ || m[4] != *p++ || ...)` (decomp-repair `postinc_verify_ladder_or_chain`,
  docs/learnings/function/ido-o1-lz1x-compressor-published-shape.md).
- **IDO `-O1`, the target saves `$s0` and only a copy loop uses it (`move $s0, $t7; addiu $t3, $t7, -1; beqz $s0; sw $t3`):** no value lives
  across the calls; the loop is `while (n--) { *d++ = *s++; }` (`while (n-- != 0)` gives `sltu $s0`). A pad in the saved best then stands
  in for the `$s0` save: drop it, and count with the `for` loops' own local when both have one home (1645 -> 0; decomp-repair
  `guarded_countdown_postdec_while`, `guarded_do_mid_step_for`, `declared_start_to_for_header`, `unread_narrow_scalars_frame_record`,
  docs/learnings/function/ido-o1-postdecrement-copy-loop-and-shared-counter-home.md).
- **IDO `-O1`, register rows at an inner loop's tail where a pointer steps, or `beq` operands that no swap of `v != p[1]` turns round:**
  the step belongs in the `for` header after the counter's (`x++, p += 3`; the other order changes nothing), and the compare reads a
  record's named member (30 -> 5 -> 0; decomp-repair `counted_for_cursor_step_to_header`, `byte_compare_member_read`,
  docs/learnings/function/ido-o1-window-scan-cursor-step-and-member-compare.md).
- **IDO `-O1`, a float squared three times through m2c copies (`t1 = v * v; v = t1; t2 = v * t1; ...`) where the target saves
  `$f20`/`$f22` and stores all three products to one slot:** `v *= (v *= (v *= v));`, the temporaries' declarations dropped; then
  `x /= f(..)` for `x = x / f(..)`, and the parameter reused as a bit loop's exponent as a local of its own (1520 -> 0; decomp-repair
  `ido_float_power_nested_compound`, `ido_parameter_bit_loop_own_local`,
  docs/learnings/function/ido-o1-nested-compound-float-power.md). Audio library code: write it from the SDK's shape first.
- **IDO, every instruction right but nops before the dead epilogue after a `while (1)`:** the epilogue is 32-byte aligned in
  the object; put the function's matched contiguous predecessors' C in front, back to the nearest one at 0 mod 32 (up
  to seven: a thread entry's was six back), prototypes and data types reconciled; the judge accepts the unit
  (`predecessor_context`). The Deep Permuter's `predecessor_units` lane
  offers it; frame homes from m2c's `spXX` names with pads for the holes are decomp-repair `ido_sp_frame_gaps` (8888 -> 0,
  docs/learnings/function/ido-fault-thread-frame-pads-and-predecessor-context.md).
- **IDO `-O1`, neighbouring constant stores to one stack record swapped in pairs (`sb 0x21; sb 0x20; sh 0x24; sh 0x22`):** each pair
  shares a source line; and `sll 2; subu; sll` whose last shift goes to another register is `(x * 3) << 5` or `[x * 3 + k]`, not
  `x * 0x60` (1689 -> 0; decomp-repair `split_block_copy_rejoin`, `stride_product_two_shifts`,
  `frame_bytes_halfwords_record_pairs`, docs/learnings/function/ido-o1-split-palette-copy-and-record-store-line-pairs.md).
- **IDO `-O1`, `lwl/lwr` from a record and `swl/swr` into `0x4..0xC($sp)` before a `jal`, where ours has one `lw` an argument:** not word
  reads: two-halfword records passed by value, `f(p, *(Pair *)(q + 0xE), ..)`, the callee's parameters typed (7465 -> 2778; then
  `x + x * 3` as `x * 4`, one pointer for `arr[1 - i]`, the register locals declared first: 0). decomp-repair
  `word_read_pair_arguments_by_value` (docs/learnings/function/ido-o1-word-reads-are-pairs-by-value-panel-swap.md).
- **IDO `-O1`, a very large message thread whose best is in the tens of thousands (m2c's `loop_1:` with a queue read, two jump
  tables):** size is no reason to release it: records for the state and each message, one local per `spXX` slot, unused words
  declared where slots are missing (1780 instructions: 17538 -> 2304 at the first compile -> 1275). Then two registers exchanged
  from one place on: turn round the comparison just before the first row (`G > n` for `n < G`; 0). From the best the library now
  gets there alone (decomp-repair #4621, docs/learnings/function/ido-o1-controller-pak-thread-records-and-draft-steps.md).
- **IDO `-O1`, a drawer of a thousand instructions that writes packets through a pointer to the cursor (`s32 **arg0`), its best a `switch` with no
  case labels:** `#define PKT(a, b) { Packet *g = (*gfx)++; g->w0 = (a); g->w1 = (b); }`, a block's `g` a packet (each takes its own
  descending frame word), an image record, `(w - 1) << 2` and never `* 4` (1786 instructions: 0 at the first compile). Look for a matched
  sibling drawer first. From m2c's draft: 41269 -> 0 (decomp-repair #4632's rules,
  docs/learnings/function/ido-o1-tile-image-drawer-from-packets-and-draft.md).
- **IDO `-O1`, one row left, `lw $t0, K($sp)` where the target has `move $t0, $tN` for a `switch` on the value just compared:** the size tests in
  front are a guard, `if ((w <= 0) || (h <= 0)) { return; }`, not `if ((w > 0) && (h > 0)) { .. }` (300 -> 0). A searched best whose packet
  pointers lost their `spXX` names: declare each in its packet's own block (33454 -> 0 by the library; decomp-repair #4643's rules,
  docs/learnings/function/ido-o1-scaled-tile-drawer-guard-return-and-packet-blocks.md).
- **IDO `-O1`, thousands of instructions, all state in word globals, and an m2c draft of `t = G + f(..); G = t; g(.., t, ..)` and `do { ..
  } while (t < K);`:** no size to release it for: rewrite the whole draft with one script (`G += f(..); g(.., G, ..)`, `for` on the global,
  no `(u8) G` where the target loads the word into `$aN`, the early exit's arm last, the arms' shared tail after the `switch`); 5608
  instructions: 85307 -> 20007 at the first compile -> 0 (decomp-repair #4665's rules,
  docs/learnings/function/ido-o1-file-list-screen-large-m2c-draft-by-rules.md).
- **IDO `-O1`, a frame hole of one word above or below a frame record:** it is the home of a `register` local declared there, not a pad;
  `$s0..$s7` follow declaration order too, so the register numbers and the holes together give every declaration's place. With it: a
  table behind a header word is `G->e[c + r * 10]`, `swl/swr 0x4($sp)` before a `jal` is a halfword record by value, a scan's steps are
  `p++, i++` in the `for` header (3236 -> 0, a typed rewrite judged 39 at once; decomp-repair #4268's nine rules,
  docs/learnings/function/ido-o1-square-registration-typed-records.md).
- **IDO `-O1`, a draft whose `s32 spXX` at an odd offset the target reads with `lbu`/`lhu`, and count-downs testing the decremented value beside
  `or $s0, $tN, $zero; addiu $tM, $tN, -1`:** the slots are members of a record a callee fills through `&spYY`, the loops `while (n--)`. Write
  the records and it is nearly exact at once (an 843-instruction bank loader: 11974 -> 1125 at the first compile, then the byte sum's high half
  first, 0); from the draft decomp-repair #4622's rules and the older families do it (12054 -> 0,
  docs/learnings/function/ido-o1-sample-bank-loader-from-draft.md).
- **IDO `-O1`, a function everybody released as too large (3939 instructions, best 102682):** size is no obstacle at -O1, where a wrong
  statement costs its own rows and the register round after it. Read the whole target once and write it typed: records for the arrays, the
  `sw` homes in descending order as the declarations, `for`/`switch`/`return` for the gotos (15368 at the first compile, rules to 0). Then: a
  pointer and field loaded again after a test is `if (c) { WORK } else { return; }`, not a leaving guard; `andi $s4, $v0, 0xFF` is a `u8` callee.
  Before reading a large best's diff, check that its `temp_sN` pointers are `register` (102682 -> 45523;
  docs/learnings/function/ido-o1-menu-screen-drawer-typed-from-target.md).
- **IDO `-O1`, a value just tested is read from the stack again for the next test (`beqz $t7; nop; lw $t8, K($sp)`):** a block starts there.
  `if (E && E == K) { WORK }` is `if (E == 0) { } else if (E == K) { WORK }`, and a loop body `if (A && B) { WORK }` is a `continue` guard (7749 instructions:
  a typed rewrite 13182, decomp-repair #4684's rules to 0; docs/learnings/function/ido-o1-name-entry-screen-typed-from-target.md).
- **IDO `-O1`, a best stuck in the tens of thousands and an m2c draft full of `var_s0_2`, `(v + 1) & 0xFF` and `goto loop_N`:** start from
  the draft: every `var_sN`/`temp_sN` is a `register` local, the webs of one register one `register u8` (31709 -> 12587 alone), declared in `$sN`
  order above the stack locals; then byte `for` loops, `sp58[i]` for `M2C_FIELD((sp + i), ..)`, `!(x % 4)` for `(x % 4) == 0` (0; decomp-repair
  #4573's rules, docs/learnings/function/ido-o1-register-webs-byte-loops-from-m2c-draft.md).
- **IDO `-O1`, `$t1`/`$t6` rows through a whole display-list drawer and one missing `addu $a3, $a3, $tN` in a branch's slot:** m2c dropped a
  parameter's step that nothing reads again: write it after the other parameter's step (`arg7 += n; arg3 += n;`). Fix the missing and
  extra rows before any register row; each edit alone may be worse (1075 -> 100 -> 0; decomp-repair
  `packet_word_constant_middle_dropped_parameter_step`, docs/learnings/function/ido-o1-tiled-drawer-dropped-parameter-step.md).
- **IDO `-O1`, only stack rows left and the target's frame larger:** the hole is unused locals: a pad between two `spXX` homes, or
  above the first one up to the frame's top (`s32 pad[10]; s16 sp1E;`), with the draft's never-read scalars dropped (16 -> 0
  twice, 27 -> 0; decomp-repair `ido_sp_frame_gaps`, docs/learnings/function/ido-frame-top-gap-and-unread-scalars.md).
- **IDO, a block copied to `$sp` itself (`or $t3, $sp, $zero`, a word loop), then `$a3`..`$a0` loaded from `0xC`..`0x0($sp)` right
  before a `jal`:** a record passed by value, `f(G);`, not a frame buffer and its first four words (2092 -> 210, 2280 -> 0;
  decomp-repair rule `record_argument_by_value`). m2c drafts it as `M2C_MEMCPY_ALIGNED(sp, &G, 0x50)` and four unset
  `subroutine_argN` locals; a record local only gives a frame too large, with the copy at `$sp + 0x20`. A function exact but for nops before its dead epilogue waits on an open predecessor: match that
  one next; the file starts at the epilogue's address mod 32
  (docs/learnings/function/ido-o1-record-argument-by-value-and-epilogue-start.md).
- **IDO `-O1`, `$tN` rows from one missing `lbu` on, where the target compares a stack byte with a global and reads it again to store it
  (`beq; nop; lbu; sb`):** an empty arm, `if (G == b) { } else { G = b; }`, not `!=`. With it: `(s8 *) p + 0xE214` for a word pointer's
  byte offset, and a `register` local's word of frame counted into the buffer below it (4622 -> 3122 -> 2195 -> 0; decomp-repair
  #4514's rules, docs/learnings/function/ido-o1-end-screen-empty-arm-reload-and-register-difference.md).
- **IDO `-O1`, the frame 8 bytes too large and a word stored in the slot of a `bnez` (`bnez $t5; sw $t5, 0x40($sp)`) below every
  local:** an `||` value, `G = A || B;`, not m2c's `w = A; if (w == 0) { w = B; } G = w;` (its slot lies below the locals), with a
  `register s32` that takes `(A < B) & 0xFF` as `register u8`; each alone worse, together 5 -> 0. A `$t6`/`$t7` exchange from the first
  comparison on is its operand order, `v = x > D[2];` (170 -> 0). A tail `L: S` with a `goto L` and an `else { S }` is S once after
  the `if` (2214 -> 849). decomp-repair #4174's rules (docs/learnings/function/ido-o1-shared-tail-short-circuit-slot-and-second-pointer.md).
- **IDO `-O1`, `$tN` rows one register round from a wait loop on, `sw` pairs through one `lui $at` for a 64-bit global, a stub copied to
  `0x80000000`..`0x180`:** libultra's initialisation: `while (f(x))` without `!= 0`, `u64 H;` defined in the file with `H = H * 3 / 4;`, four
  `*(Rec *) 0x80000000 = stub;` copies, registers as `*(volatile u32 *) 0xA4500008 = 1;`, under `-mips2` though the best scores worse there (5803 -> 0;
  decomp-repair #4359's rules, docs/learnings/function/ido-o1-sdk-initialise-vectors-clock-and-registers.md).
- **IDO, a function that reads `$s0..$s6` it never sets or saves (or skips an argument register):** not assembly: a `static` helper
  of a file built `-O3`, whose arguments sit where its callers' registers suit. Put it, `static`, in one source with every
  caller, `ido-5.3 -O3 -mips2` first even in a `-mips1` game (audio library: the published bodies, unchanged; 4858 -> 0), and
  send it with `suggest(function, compiler, flags, source)`. Stores above its frame are argument homes: `(offset - frame) / 4`
  is the parameter's number from 0 (docs/learnings/function/ido-o3-static-decode-chunk-saved-register-arguments.md;
  libultra's `%f`/`%g` layout helper, called once and saved at 32520, was 0 at the first compile from the file's three
  bodies: docs/learnings/function/ido-o3-static-float-formatter-called-once.md).
- **IDO `-O2`, only stack rows left: the frame too large and a passed matrix's `addiu $sN, $sp, K` too high:** scalars have frame homes
  at `-O2` too, in declaration order from the top, though they live in registers. Declare the array after every scalar, and
  size it as what it is (`[16]`, not what fills the frame); 3 -> 0 (decomp-repair `ido_local_array_declared_last`,
  `ido_passed_word_array_matrix_size`, docs/learnings/function/ido-o2-passed-matrix-declared-last.md).
- **IDO `-O1`, `sll 2; addiu 4` where the target has `addiu 1; sll 2`, and register rows after each:** an exclusive edge is shifted, not multiplied:
  `((x + 1) << 2)` (18 sites, 5878 -> 468). Then one pointer local per packet at function level in place of a shared one and a pad array, scalars
  in the order they are set, and the inner `&&` test as a guard with `return;` when a `switch` reloads what the target moves (0; decomp-repair
  #4564's rules, docs/learnings/function/ido-o1-scaled-sprite-drawer-shifted-edges-and-packet-locals.md).
- **Scaffolding in a saved best** (`if (0)` goto ladders, loop-weight wrappers, phantom locals, `do { } while (0)` fences):
  strip it (`plain_best.py`). An unused `buf[N]` sometimes really sizes the frame: test before deleting.
- **A branch slot filled from the target where the target fills it from the fallthrough** (GCC 2.7.2 reorg): a slot copy
  (`do { v = i + 1; } while (0);`) above a later guard leaves a USE that marks its register live at the earlier
  branch's target; write the copy once after the label it feeds (`label_copy_sink`,
  docs/learnings/finding/reorg-use-of-slot-copy-makes-target-live.md).
- **One missing `lw` of a spilled value just after a store to it (ours reuses the spill register):** reload inherits a
  stored spill until a label; write the `if` before the reload as an `if`/`else` whose `else` starts the use
  (`default_expression_into_then`; docs/learnings/function/spilled-limit-reload-after-else-label.md).
- **KMC GCC 2.7.2, a straight-line float matrix leaf (cofactors, inverse) whose m2c draft is 60 `spXX` and 70 `temp_*` locals:** write it from
  the maths, `f32 m00 = m[0]; ...` for every input (a store through the output makes GCC forget fields read in place), one statement a
  store, the statements in the order of their lowest spill slot, not of the `swc1`s (50867 -> 0 at the first compile;
  docs/learnings/function/kmc-cofactor-matrix-input-locals-column-stores.md).
- **IDO, a float leaf that spills loaded fields to unnamed slots and multiplies right after the `lwc1` (a determinant, a long sum of
  products), stuck in the thousands under `-O1`:** it is `-O2 -mips2`, and the sum is one statement per term started from zero,
  `det = 0.0f; det += a * e * i; det -= ...;` (the single `return` 1997, without the zero 42, with it 0; decomp-repair
  `float_sum_return_accumulated`, docs/learnings/function/ido-o2-determinant-zero-started-accumulator.md).
- **IDO `-O2 -mips2`, a matrix inverse or normalise (three `div.d`, `sdc1 $f20`, loads spilled to unnamed slots, one slot used for two
  fields) stuck in the thousands:** no local holds a field: `a = m->m00 * m->m00 + ...; b = ..; c = ..; a = 1.0 / a; b = ..; c = ..;`,
  named members, one statement a zero store (15886 -> 0; decomp-repair `row_reciprocals_from_field_sums`,
  docs/learnings/function/ido-o2-orthogonal-inverse-squared-lengths-first.md). A lower score of wrong C under `-mips3` is no evidence.
- **IDO, a store's address built `lui $v0; addiu $v0` (uopt's `$v0`/`$v1`) in an `-O1` function, each value stored
  twice:** the function is `-O2` and the stores are chained, `G2 = G1 = arg0;` (each alone worse; one trial: 90 -> 0;
  decomp-repair `same_value_store_chain`, docs/learnings/function/ido-o2-chained-store-setter.md).
- **IDO `-O2`, a display-list builder that returns its cursor, order rows around each `jal` (the target steps the cursor in the delay
  slot):** each packet is one macro on ONE source line, `Gfx *g = gfx++; g->w0 = A; g->w1 = f(x);`, on the parameter itself, and a
  list pointer steps in the `for` header after the counter (`count--, s++`). The same statements on separate lines gave 360, on one
  line 0 (from the saved near-match 380 -> 100 -> 20 -> 0; decomp-repair `packet_statements_line_join`,
  `counted_for_cursor_step_to_header`, `parameter_copy_drop`, docs/learnings/function/ido-o2-returned-cursor-packets-one-line.md).
- **IDO `-O2`, every instruction right but nearly every register one off, in a function that writes packets through a global display-list
  cursor:** step it with `++` on its own type, `{ Packet *g = cursor++; g->w0 = A; g->w1 = B; }`; `g = cursor; cursor = g + 1;` is the same code with
  other registers (1171 against 80). Dead locals and empty `if (d) {}` tests that improve such a function stand in for it. Judge under `ido-5.3` too
  (m2c's draft 2040 -> 0 there; decomp-repair #5098's rules, docs/learnings/function/ido-o2-strip-sender-global-packet-postincrement.md).
- **IDO `-O2`, a text drawer (glyph lookup, then `0xE4`/`0xE1`/`0xF1` packets on a returned cursor) kept in the thousands under `-O1`:** write it from
  `gSPTextureRectangle` under `-O2 -mips2`: one line a packet on the parameter itself, `_SHIFTL`'s masks even where they change nothing (`(r & 0xFF) << 24`,
  `((s << 5) & 0xFFFF) << 16`), globals by name (no `p = &G`), the string stepped as the parameter (50 at once; then the two stores each arm shares in the other
  order, 0). From m2c's draft the library goes 3915 -> 0 in six steps (decomp-repair #4388's rules,
  docs/learnings/function/ido-o2-text-drawer-returned-cursor-from-draft.md).
- **IDO `-O2`, one allocation carved into many objects, each address made from the last (`addiu $t3, $v0, 0x80; addiu $v1, $t3, 0x100; ..`) where
  ours folds them all to the block, and `or $a0, $zero, $zero; jal; addiu $a0, $a0, K`:** one byte cursor that IS the call's result
  (`p = alloc(size); if (p == NULL) ..; a = p; p += sizeof(A); b = p; ..`; a copy of it folds, 8867), stepped past the last object too
  (2731 -> 0), and `size = 0; size += sizeof(A); ..` part by part (105). With it: a frame-kept value's store goes where its reload is
  (decomp-repair #4550's rules, docs/learnings/function/ido-o2-one-allocation-carved-through-one-cursor.md).
- **IDO `-O2`, `sb $zero` to a global, three more off the next byte's own symbol (`2`, `1`, `0($v0)`), then `swl`/`swr` pairs and a
  terminator byte:** one buffer: `u8 *ptr = G;` (declared before the record), `for (i = 0; i < 4; i++) { *ptr++ = 0; }`, the record copied
  whole through the cursor, `ptr += sizeof(rec); ptr[0] = 0xFE;`, a `u8` parameter (libultra's serial packets; 4190 -> 0; decomp-repair
  `serial_packet_draft_record_copy`, `cleared_channels_cursor_loop`,
  docs/learnings/function/ido-o2-serial-packet-behind-cleared-channel-bytes.md).
- **IDO, a frameless leaf that writes constant display-list commands (`move $a1, $a0`, then `addiu rN, rM, 0x8` a packet) and returns
  the cursor, stuck in the thousands under `-O1`:** it is `-O2`: `{ Packet *g = gfx++; g->w0 = A; g->w1 = B; }` a command, one line each,
  stepping the parameter itself (a local copy 13530, four lines 4900, this 0; decomp-repair `m2c_packet_run_param_cursor` from m2c's
  draft, docs/learnings/function/ido-o2-draft-packet-run-through-parameter.md).
- **IDO `-O2`, a loop with two literal counters and two copies of its body (`j = -16, k = -14; k != 18; j += 4, k += 4`):** one loop with a
  counter by one and its scaled value, `for (j = 0; j < 16; j++, p++) { .. (f32)(j * 2 - 16) .. }`, the cursor stepped in the header.
  `j += 2` is not enough (2005; 0 with the unit counter). A `div.s` by a power of two is `/ (f32)16`: `/ 16.0f` becomes a product, and a local
  for it swaps `$f0`/`$f2` (docs/learnings/finding/ido-o2-unit-counter-second-induction-variable.md).
- **IDO `-O2`, `andi 0x3; negu; beqz` before a loop and then four copies of a body with an `if`/`else` in it (`*d = bit ? *s++ : 0.0f`), and a
  record pointer stepped in place (`addiu $a2, $a2, 8; bnel ..; lw $a2, 8($s0)`):** one `while (n != 0)` with an `s32` mask, and one local for
  the pointer, stepped, stored back and read again through (18582 -> 0 from m2c's draft by library steps alone; decomp-repair #4553,
  docs/learnings/function/ido-o2-bit-select-copy-unrolled-with-if-else.md).
- **IDO `-O2`, a loop written as the target shows it, unrolled twice (`if (n & 1) { i = 1; BODY } do { i += 2; BODY BODY } while (i != n);`):**
  one `for (i = 0; i < n; i++)`; its record pointer read again for each record and the reads written as members (`v->x += d->x`, not
  `v->x = *(f32 *)(o + 0xF0) + d->x`); then two registers exchanged in every row is the order of the two loads before the loop (list
  pointer before the count). 2965 -> 325 -> 0 (decomp-repair `unrolled_pair_loop_for`, `repeated_block_order_swap`,
  docs/learnings/function/ido-o2-unrolled-pair-loop-member-updates-and-setup-load-order.md).
- **IDO `-O2`, a field tested and relocated with one load but a skipped temporary (`lw $t9; beqz $t9; addu $t1, $t9, $s1`: no `$t0`) where
  ours has it in `$v0`:** tested as a pointer, summed as a word: `if (*(u8 **) &h->f != 0) { h->f = h->f + base; }` (490 -> 60). A counted-down loop
  round a call: the pointer's step after the counter's in the `for` header (60 -> 0). m2c's draft reaches 0 by the library alone (decomp-repair
  #4511, docs/learnings/function/ido-o2-bank-header-relocator-pointer-tests-and-count-first-step.md).
- **IDO `-O2`, only `$tN` rows from a colour word's `lbu`/`sll 24`/`sll 16`/`sll 8` on, the target's numbers skipping:** the word is the SDK
  macro's, each channel masked, `((r & 0xFF) << 24) | ... | (a & 0xFF)`: a byte's mask leaves no `andi` but takes a temporary. With
  it, a pointer per packet and no local for a command word (375 with these two, the masks 0; decomp-repair rule `gbi_packet_macro_words`,
  docs/learnings/function/ido-o2-packet-words-shiftl-masks-number-temporaries.md).
- **IDO `-O2`, a colour word of four `cfc1; ctc1; cvt.w.d; andi 0x78` conversions (m2c: `(((s32) ((f64) x * temp_fs2) & 0xFF) << 0x18) | ..`):** `u8 r, g, b;`
  set from `x * 255.0` before the first packet, the alpha `(u8) (a * 255.0)` in the word (7982 -> 30). Two saved registers exchanged through the whole
  function may be a call's output read as `sp[0]`: read a record's members (5003 -> 33). m2c's draft 34782 -> 0 (decomp-repair #4559's rules,
  docs/learnings/function/ido-o2-billboard-drawer-loaded-matrix-and-scaled-colour-bytes.md).
- **IDO `-O2`, a display list written packet by packet with every instruction right but stores, cursor steps and masks in another order:** a
  composite macro is ONE source line: `gDPLoadTextureTile`'s seven packets, `gSPTextureRectangle`'s three (1225 -> 0). With it: corners as `x << 2` (`x * 4`
  9469), `u32` words, the colour word's last channel `((u32) a & 0xFF)`; a target with `bnel` and no 64-bit instruction under a `-mips3` profile is
  `-mips2` (11080 -> 0). From m2c's draft 22268 -> 0 (decomp-repair #4407's rules,
  docs/learnings/function/ido-o2-tiled-background-composite-macros-one-line.md).
- **IDO `-O2`, a call passing float zero twice, `addiu $a1, $zero, 0` and `mtc1 $zero; swc1` in the target, ours one `mtc1 $zero, $f0; mfc1 $a1, $f0`:** the
  two zeros are spelled differently in the source, `f(m, 0, w, h, 0.0f, ..)`, with an `f32` prototype; alike they are one constant (610 -> 0). A tile drawer over a
  vertex grid whose cursor is the second parameter goes from m2c's draft 27262 -> 0 by rules alone (decomp-repair #4582's `m2c_vertex_tile_grid_loops`,
  `m2c_packet_run_second_param_cursor`; docs/learnings/function/ido-o2-vertex-grid-backdrop-second-parameter-cursor.md).
- **IDO `-O2`, a render-state writer (geometry, colour, cycle and render mode compared with the state last sent, a packet in many arms, the cursor returned)
  kept as a stub under `-O1`:** write it from the SDK macros with every `_SHIFTL` mask, one `r, g, b, a` for both colours, locals in the blocks that use them
  (2052 at once, then 27 -> 2 -> 0). `lwl/lwr; mtc1` is a packed record's float: `*(__unaligned f32 *) &m->r`. `ori $t, $zero, 1` is `G |= 1` after `G = 0`. m2c's
  draft reaches 0 by the library (54655 -> 0; decomp-repair #4605's rules, docs/learnings/function/ido-o2-material-state-writer-packets-in-arms.md).
- **IDO `-O2`, a pointer read twice in one block sits in `$v0` where the target has `$a2`, and every register after it is one too low:** its
  local is also set in an earlier loop: `w = p->tab; p->cur = w; v = w;` there, a copy that leaves no instruction (425 -> 0; 40 spellings
  of the later block did nothing). Four `andi 1; beqz` tests with a `sra 1` between them are one unrolled `for`, and m2c's `var_tN` and
  `var_tN_2` are one local (decomp-repair #4414's rules, m2c's draft 12265 -> 0;
  docs/learnings/function/ido-o2-keyframe-setup-bit-select-loop-and-shared-search-start.md).
- **IDO `-O2`, `lbu $v0` just after a call with an unused result where ours has `$v1`:** the callee is `void`, not `s32 f();` (15 -> 0). Two
  bytes summed, then four a pass, each masked `andi 0xff`: one `for` over the byte array with a `u8` sum (count 4n + 2). `$v0` tested and
  `$a3` returned after every call: one status local (2253 -> 243 -> 43 -> 15 -> 0; decomp-repair `peeled_byte_checksum_for`,
  `block_tail_same_return_drop`, `status_pair_one_local`, `unused_result_callee_void`,
  docs/learnings/function/ido-o2-pak-id-read-void-callee-checksum-and-status-pair.md).
- **IDO `-O2`, a loop over a stack buffer that adds its counter to the buffer's address each pass (`addu $v0, $a3, $v1; lbu 0($v0)`), with
  `addiu $a3, $sp, K` in branch slots, where ours steps a pointer to an end address:** the element is `*(&buf[0] + i)` or `p[i]` on a pointer
  local, not `buf[i]` (1540 -> 0; decomp-repair `accumulated_element_address_sum`, from m2c's draft
  `m2c_frame_bytes_or_unrolled_for`; docs/learnings/function/ido-o2-buffer-element-address-sum-keeps-counter.md).
- **IDO `-O2`, `$v1`/`$t0` where the target has `$t0`/`$t1` for values kept across a call whose result is switched on (every `$tN` after one too low),
  spill slots 8 bytes off, no `andi` anywhere:** the callee returns `u16` (287 -> 29); then its result in an `s32` local with an abs written as a ternary in
  the comparison, and zero stores as one chain (0). A lower score at `-O3` was a dead end (decomp-repair `switch_subject_callee_u16`,
  `switch_call_local_float_abs_ternary`, docs/learnings/function/ido-o2-switched-result-u16-callee.md).
- **IDO `-O2`, a callback table's pointer in `$v1` and its scaled index copied to `$a0` (`move $a0, $t0; beqz $v1; jalr $v1`) where ours has
  `$v0` and `$v1`:** no function pointer local: `if (T[r.type] != NULL) { T[r.type](p); }`, at every callback at once (90 -> 0). `$v0` left
  out after a call whose result is unused means a callee that returns a value, even if its own C is `void` (decomp-repair
  `callback_table_local_inlined`, `callback_table_shared_index_split`, `global_sum_argument_staged`,
  docs/learnings/function/ido-o2-asset-loader-callback-tables-read-twice.md).
- **IDO `-O2`, m2c's `M2C_UNK sp60; u16 sp54; s32 sp50;` where `sp60` and `sp54` only end pointer walks from `&sp50`:** one record read into
  the frame, its names compared with `for (i = 0; i < 16; i++) { if (dir.game_name[i] != arg3[i]) { fail = 1; break; } }`; the ends are
  IDO's, not locals (libultra's pak file search; 718 for 71 attempts, the SDK's shape 0 at once, from the draft 674 -> 619 -> 18 -> 0;
  decomp-repair `m2c_directory_entry_name_scans`, `guarded_goto_block_step_for`, `m2c_masked_halfword_parameters_u16`,
  docs/learnings/function/ido-o2-pak-file-search-directory-record-scans.md).
- **IDO `-O2`, a halfword copied to the frame (`lhu $at; sh $at, 0($s2)`) and read back as `lhu K($sp)`, `lbu K($sp)`, `lbu K+1($sp)`, in a loop
  unrolled twice:** a two-byte unit assigned whole in one `for`, its type a union of a `u16` and a record of two NAMED bytes (`u8 b[2]`
  4950, named 15), the member first in `!=` (0); a word and its `andi 0xFF` copy as the outer counter is a `u8` (libultra's pak checker;
  from the draft 5120 -> 2534 -> 350 -> 150 -> 0; decomp-repair `unrolled_byte_pair_unit_scan_for`, `goto_masked_counter_byte_for`,
  `unrolled_field_clear_shared_counter_for`, `delay_slot_masked_last_argument_u8`,
  docs/learnings/function/ido-o2-pak-checker-two-byte-unit-scan.md).
- **IDO `-O2`, the same halfword unit in a loop whose exit test is at the top with a plain `b` back to it (m2c: `u16 sp34`, an unset
  `unksp35`, a goto loop):** `for (;;) { if (unit.half < first) { break; } .. unit = page[unit.b.page]; }`; a `while` is rotated (1400).
  libultra's pak file state, from the draft 4299 -> 0 in one child (decomp-repair `m2c_directory_page_chain_walk`,
  docs/learnings/function/ido-o2-pak-page-chain-walk-top-test-loop.md).
- **IDO `-O2`, m2c's 64-bit times in halves (`sltu` borrows, `__ll_mul`, `__ull_div`, `__ull_to_d`, a minimum compared half by half):** `u64` record
  members and plain arithmetic. With it: `(u32) f` where the target has `cfc1; ctc1; cvt.w.s`, and a row picked by the record's own byte as
  `idx = p->index; p->rows[idx].x` (the local puts the byte in `$v0`, the subscript the base first). One missing `beqz $sN` at a later loop's
  entry, on a counter set to a constant above: `(y & 0xFFFFFFFF)` keeps the test uopt folds (9714 -> 0; decomp-repair #4439's rules,
  docs/learnings/function/ido-o2-profiler-bars-u64-halves-and-kept-counter-test.md).
- **IDO, adjacent words cleared from registers holding 0 (`addiu $t9,$zero,0` twice, then `sw $t9,4(p); sw $t8,0(p)`) where ours
  stores `$zero`:** one `u64` member (1065 -> 75; decomp-repair `ido_zero_word_pair_u64_store`). And judge a "closer attempt under
  another profile" under the ISA the target shows first: one kept at 480 under `-mips1` was exact, unchanged, under `-mips2`
  (docs/learnings/function/ido-o2-zeroed-word-pairs-are-u64-members.md).
- **IDO `-O2`, `sb $zero` to a global, then to 2, 1 and 0 of the byte after it, then unaligned word copies from the stack:** an unrolled
  `for (i = 0; i < 4; i++) { *ptr++ = 0; }` and one record copy through that cursor, from a record local (libultra's EEPROM
  packets; 3545 -> 0; decomp-repair `unrolled_clear_cursor_record_copy`, `stack_bytes_record_local`,
  `cursor_fill_do_while_indexed_for`, `global_cursor_set_first`,
  docs/learnings/function/ido-o2-eeprom-packet-unrolled-clear-cursor.md).
- **IDO `-O2`, a stack buffer filled through a cursor (`addiu $v0, 1; sltu; bnez; sb -1($v0)`) and again four bytes a pass, and
  `osSetTimer` with `lui $a3` but nothing in `$a1`:** two `for (i = 0; i < 32; i++) { temp[i] = K; }` with one `i`, body on the `for`
  line, buffer declared last; two `u64` arguments; the tail's stores in the order of their `$tN` numbers, not the listing's (3226 -> 0;
  decomp-repair `byte_buffer_fill_cursors_to_index`, `timer_wide_arguments`, `saved_argument_store_first`,
  docs/learnings/function/ido-o2-buffer-filled-twice-and-u64-timer-arguments.md).
- **IDO `-O2`, a loop's global stored `lui $at; sh $v1, %lo(G)($at)` each time where ours has its address in a saved register:** a
  `static` declared inside the function (at file scope it changes nothing). Then hoisted addresses right but in the wrong
  `$s1`..`$s3`: the source had a never-taken arm that used the first one (libultra's `if (first)` clock arm), whose flag is set
  before the loop (2070 -> 774 -> 149 -> 10 -> 0; decomp-repair `extern_scalar_function_static`, `clock_accumulate_dead_first_read`,
  `global_masked_step_tested`, `passed_local_third_frame_word`,
  docs/learnings/function/ido-o2-function-static-counter-and-dead-first-tick-arm.md).
- **IDO `-O2` leaf, only the `addiu $sp` rows differ:** the frame ends at the deepest declared local that has a home, so words declared
  above an address-taken local push it down even when they live in registers: leave `(frame - home - size) / 4` words above it (2 -> 0;
  decomp-repair `ido_addressed_pair_home_order`). A 16.16 matrix-to-float loop with a `volatile s32` word is libultra's punned
  `q = *(s32 *) &e;` shape (1072 -> 0; `ido_fixed_matrix_words_punned`,
  docs/learnings/function/ido-o2-fixed-matrix-words-punned-and-deepest-home-frame.md).
- **IDO `-O2`, float-register rows only, and the target reloads a float parameter after a call into a register that a later `mov.s` and
  `cvt.s.d` write again:** the parameter holds every step: `arg0 = fabs(E + arg0);`, `arg0 = arg0 - 0.5; return 1.0 - 2.0 * arg0;`, not
  m2c's temporary and one-expression `return` (55 -> 25 -> 0; decomp-repair `dead_param_inplace_reuse` then `local_stepped_in_place`,
  docs/learnings/function/ido-o2-float-parameter-stepped-through-falloff.md).
- **IDO `-O2`, float-register rows from a test on, and one saved register (`$f20`) that holds a promoted value before the calls and another
  after them:** one `f32` local for both, and for each arm's scale factor: `h = p->s; if (h <= 0.5) { h = h * ..; } else { ..p->s..; h = ..; }`, the
  `else` arm reading the field again. `mul.d` operands that no swap turns round need record members, not `a[1]` (1055 -> 40 -> 0; from
  m2c's draft 1661 -> 0, decomp-repair #4427's rules, docs/learnings/function/ido-o2-hsl-to-rgb-shared-float-local.md).
- **IDO `-O2`, a matrix routine with the target's instructions but float registers and sum operands in another order:** matrices
  read only by constant subscripts are records with a named member an element, `t.m12`, not `t.m[1][2]`, the frame's and the
  parameter's together (420 -> 0; decomp-repair `constant_matrix_elements_named_members`). m2c's run of `f32 spXX` with
  `addiu $aN, $sp, X` before a call is one record per passed address, every address an argument (17160 -> 90,
  docs/learnings/function/ido-o2-matrix-concat-frame-records-named-members.md).
- **IDO `-O2`, a matrix's translation row of `x - (a sum of products)` where the target ends the second sum's `add.s` before the
  first `sub.s`:** the three sums are locals set before the first store, and angles scaled by one constant are read first and
  scaled in place after (`a *= K;`). Start from m2c's `-O2` draft, not a tuned `-O1` best (6208 -> 2344 -> 384 -> 0; decomp-repair
  `float_fields_read_before_shared_scale`, `pivot_dot_sums_before_stores`, docs/learnings/function/ido-pivot-matrix-from-m2c-draft.md).
- **IDO `-O2`, a 4x4 float matrix built on the stack and copied out three words a pass (m2c: sixteen `f32 spNN` and
  `M2C_MEMCPY_ALIGNED(arg, &sp2C, 0x3C)`):** one record assigned whole, `*arg1 = mtx;`; a slot loaded, stored and read back is
  a local stepped from itself; the locals kept in registers are declared above the first `spXX` (11983 -> 0 from the draft;
  decomp-repair #4410's rules, docs/learnings/function/ido-o2-look-at-matrix-copied-frame-record-from-draft.md).
- **IDO `-O2`, a node or model updater (matrices in the frame, block copies, a callee m2c calls with one argument while `$a1` holds a frame
  address):** the callee fills that buffer, `f(p, &m)`; two float-looking integers in front of a call's `&m` are `$f12`/`$f14` leftovers; a
  record's pointer is read again at every use (`p->data->m30 *= K;`, a local for it 3486 against 1032); two loops share one counter (520).
  Exact at the first compile from typed records; from m2c's draft 14898 -> 0 by the library (decomp-repair #4592's rules,
  docs/learnings/function/ido-o2-model-updater-matrices-from-m2c-draft.md).
- **IDO `-O2`, a float element loaded, stored to the frame and loaded straight back (`lwc1 $ft0, 0($a0); swc1 $ft0, 0x20($sp); lwc1 $ft3,
  0x20($sp)`), homes going down in the order of the reads:** no locals: those words are common subexpressions uopt had no register for. Read and
  write the elements in place as named members of a record (`a->m00 *= s1;`; `a[0]` 1290), one local a row for the sum and then its
  reciprocal (11128 -> 0; decomp-repair `matrix_rows_normalised_in_place`, then `inferred_record_layout`,
  docs/learnings/function/ido-o2-matrix-rows-normalised-in-place.md).
- **IDO `-O2`, float products shared by several stores, computed in the target just above the store that first reads each, and
  register rows everywhere:** the products' frame homes read downwards (the first `swc1` of each) are the order of their
  statements: write them all in one block before the first store, in that order (7311 -> 0; decomp-repair
  `ido_quaternion_products_before_matrix`, docs/learnings/finding/ido-o2-shared-product-homes-give-statement-order.md).
- **IDO `-O2`, a float leaf whose arms each return a difference of two products (a cofactor), the loads of a pair the wrong way
  round and `neg.s` after a `mul.s` instead of before it:** write `a * b - d * c`, and `c * d + b * -a` for `-a * b + c * d`, in every arm
  at once (1850 -> 0; decomp-repair `float_product_pair_return_order`,
  docs/learnings/function/ido-o2-cofactor-product-pair-order.md).
- **IDO, `lui; ori 0xA4600010; lw; andi 3; bnel`, then four handle bytes compared and stored to `0xA46000NN` in two arms:** the SDK's
  raw cartridge read, write or DMA (`EPI_SYNC`) under `-O2 -mips2`. From m2c's draft decomp-repair `ido_epi_sync_domain_guard` gives
  it in one child (5180 -> 0; a sibling with its arms as a `switch` also needs `one_case_default_switch_if_else`). By hand: no
  address temporary left, the same casts on every register store, the handle's type byte `volatile` if it is a record's member
  (docs/learnings/function/ido-o2-epi-sync-domain-guard-from-m2c-draft.md). Once one of the three is matched, write the others from its
  C (the DMA 0 at once); a draft that already reads a record type needs `ido_epi_sync_domain_guard_member` (5290 -> 0;
  docs/learnings/function/ido-o2-epi-sync-dma-from-record-draft.md).
- **IDO `-O2`, register rows only, a record pointer in `$v1` where the target has `$t0` and every `$tN` after it one too low:** the last
  read in the run goes through its owner, `v = cell->mesh->vtx;` after `mesh = cell->mesh;` (240 -> 115), a local holds the element's
  address, not the table's base (5), and a float divisor is read in place (0). Then try `ido-5.3` again: at 240 it scored the same as 7.1
  (decomp-repair #5093's rules, docs/learnings/function/ido-o2-plane-height-owner-reread-element-pointer.md).
- **IDO `-O2`, a constant two expressions share is in `$v1` where the target has `$t6` and a `move $at, $t6` after a division's
  overflow check:** m2c spread a product out, `(x * -0x100) + 0x1F400`; write `(500 - x) * 256` (165 -> 0; decomp-repair
  `scaled_difference_numerator_factored`). A target with `bnel`/`bgezl` is `-mips2`, whatever flags the brief's neighbours line
  gives (docs/learnings/function/ido-o2-fog-range-numerator-product.md).
- **IDO `-O2`, a record initialiser's long run of constant stores with two adjacent `lh` and later `sll .., 6` in argument registers, then unrolled
  count-down loops:** start from m2c's draft, not the `-O1` best. Its order is as1's: set the cursors and read the unscaled fields before the
  stores, scale at each store, put the last zeros after the loaded constant (17476 -> 1959 -> 1304 -> 13 -> 0; decomp-repair
  `ido_scheduled_field_reads_rewind`, `ido_late_zero_float_run`, docs/learnings/function/ido-o2-record-initialiser-scheduled-draft.md).
- **GCC 2.7.2, a call's result stored to a field and passed to the next call: `sw $v0, x($s0); move $a1, $v0` in the target,
  ours `move` first (a local) or `lw $a1, x($s0)` (the field read back):** the read-back is the source and the `lw` is the
  KMC compiler's; judge it under `sn-n64-272-0004`/`-0006` with any fence opened (80 under KMC -> 0; decomp-repair
  `stored_field_call_argument`, docs/learnings/function/sn272-stored-call-result-read-back-for-the-next-call.md).
- **GCC 2.7.2 (SN build 0006), register rows only: the target clears a pointer with `move $a0,$zero` where ours copies a register
  that holds another local's zero (`move $a0,$a1`):** that local has another width in the source. Retype it with every
  local copied to or from it (`u16` for `& 0xFFFF` reads), and drop call arguments m2c read out of their stale `$a1`/`$a2`
  (each alone no better, together 10 -> 0; decomp-repair `masked_copy_web_narrow`,
  docs/learnings/function/sn272-word-copies-masked-read-stale-arguments.md).
- **Two calls where the target has one:** one call per branch (cross-jumping merges the tail).
- **GCC, register rows only: a pointer in `$a0` where the target has `$v1` (`lw $v1; lhu x($v1); lw $a0, y($v1)`), read in
  the arms of an `if` tree that picks a call's arguments into locals:** the pointer dies in the load that sets the
  argument local and takes over its `$a0` preference (global.c `expand_preferences`). Write the call in each leaf with the
  values themselves, no locals (20 -> 0; decomp-repair `leaf_assigned_call_arguments`,
  docs/learnings/function/sn-menu-loop-call-in-every-leaf.md).
- **SN GCC 2.7.2, register rows in the prologue only, and the target copies one argument register into two saved ones**
  (`addu $s1,$a2,$zero` in the prologue, `addu $s4,$a2,$zero` in the entry guard's delay slot): the parameter is narrow and
  so is the local copied from it (`s16 startX` with `s16 x = startX;`); the parameter alone 600, the local alone 45, both
  0 (decomp-repair `narrow_parameter_copy_pair`,
  docs/learnings/finding/narrow-parameter-and-its-copy-both-read-the-argument-register.md).
- **Jump table one entry larger than the cases:** an empty `case`. A switch on a call's result inside a switch: an inner switch.
- **A few stores or loads in the wrong order:** a store-order grid (`grid.py`). More than 8 statements: a move-one-line hill
  climb, not a full grid.
- **The target reads a just-stored field back:** write the read-back.
- **GCC, a base pointer reloaded before every store, register rows only: the sum and a value read through it have each
  other's registers** (target `addu $v1,$a1,$v0; lhu $v0,0($v1)`): set one shared local before each statement,
  `it = c->items; it[i].r = 0;`, at every site at once (25 -> 0; decomp-repair `shared_base_reload_local`,
  docs/learnings/finding/shared-base-reload-local-unties-load-from-sum.md).
- **A temporary the target keeps in one register across blocks:** reuse one local across the blocks. A local assigned twice
  moves address and constant builds.
- **Raw offset accesses (`*(T *)((u8 *)p + 0x10)`):** retype as one struct per pointer family. Struct field versus plain
  global alias is a real source difference.
- **`extern u8 X[]` read as `(*(T *)X)`, or array externs under `-G8`:** match the target's gp-relative or `lui` form by
  the declared type.
- **GCC, a loop that starts with a `move` of its narrow index, steps the copy and moves it back** (`move $v1,$a2; sll; sra;
  ...; addiu $v1,$v1,1; move $a2,$v1`) where the best has `t = i + 1; i = t;`: the read was `s[i++]`, with the search's
  fences opened in the same edit (each alone worse, together 40 -> 0; decomp-repair `index_step_temp_postinc`,
  docs/learnings/function/sn-text-width-loop-narrow-index-postinc.md).
- **`p[i]` versus a pointer walk:** try both; loop.c reduces `p[k]` itself, so write the index form first.
- **GCC 2.7.2, the target copies a counter's register into another saved one between constants hoisted out of the loop
  (`ori $s2; addu $s3,$s1,$zero; lui $s4`), and the best has `mark = count;` before it:** the copy is a literal (`kind ==
  1`): loop.c hoists it in place and reload takes the register already holding 1 (90 -> 0; decomp-repair
  `constant_local_restore`, docs/learnings/finding/copy-of-a-counter-is-a-hoisted-literal.md).
- **`abs()` and `sqrtf`:** builtins give the target's inline form; a hand-written `if` does not.
- **A loop bound the target keeps in a register:** put it in a local.
- **`cvt` after an int in a float loop:** `x = (f32)i; x *= K`.
- **Float literals versus keeping `extern f32`:** under `-G8` the target reads small-data floats; write the form that gives
  `lwc1 ...($gp)` or `lui; lwc1`.
- **String literals:** a `lui; addiu` pair with a rodata address is a literal, not a symbol.
- **Callee address `(s8 *)&f + 8`:** the target jumps past a prologue; write that call (it also shows the real entry
  offset).
- **A strided table:** one record array (`Row t[]`), not parallel byte tables.
- **`slti` versus `sltiu`:** signed versus unsigned compare; fix the type.
- **An extra `andi rX, rY, 0x1f` feeding `sllv`/`srlv`/`srav`:** a masked shift count (`x << (n & 31)`); MIPS shifts read
  only five bits, so drop the mask (`shift_count_mask_drop`; docs/learnings/finding/mips-shift-count-mask-is-an-extra-andi.md).
- **Wrong global types and stale offsets in a saved best** are real source errors: fix them, the score may rise first.
- **A twin matched already:** adapt its C, then re-read every constant and callee in yours.
- **Known library code (zlib, libultra, libmus, libgcc):** write it from its reference source, then adjust.
- **A decompressor stuck in the thousands (m2c: "Flowgraph is not reducible"):** name the format from its constants and write it from
  the public source. LZO1X: first byte against 0x12, tokens split at 0x40/0x20/0x10, 0xFF a zero byte, distances from 0x801 and
  0x4000 (6751 after 100 attempts -> 0 at the first compile; docs/learnings/function/ido-o1-lzo1x-decompressor-from-source.md).

## Claims, submissions and notes

- **Finish a function before releasing it.** `setup.py` refuses to re-claim a function the same session released.
- **Submit EVERY candidate that beats the app's saved score** with `setup.py try` so the progress is kept. Never submit
  an unfaithful source (for example a sign-flipped function that scores lower by coincidence): it cannot be removed from
  the record.
- **Notes** (`add_note`, field `text`) only on functions you hold, and never test notes.
- **`report_repair` after each match.** A profile-suggested match may be refused: that is fine.
- After `suggest`, check `get_function` shows `matched` 0.

## Triage: boundary and SDK

Do not grind these; say so in the note and release.

- **Boundary problem:** a stray word before the prologue, a `break 7` left by the previous function, padding words, a
  first-word branch outside the extent, or an end that swallows the next function. Note the body, release with a
  "boundary" verdict. The user fixes boundaries in Review function boundaries.
- **Probably SDK or hand-written assembly:** a short leaf that reads a hardware status register with unfilled delay slots.
  Say so in the note.
- **Callbacks stored as `func_X + 8`** reveal a real entry offset.

## Tool gotchas

- `passes.py`, `handoff.py`, `dumps.py` and `explain_regs.py` work for every SN profile (sn-n64-281 and the 2.7.2 ones) as for
  the GCC ones: the app runs cc1n64.exe under wibo with `-da`. One command gets everything the old hand-rolled recipe did:
  `passes.py CAND.c --slug S --function F --save DIR` prints the allocation table (priority, refs, live insns), preferences,
  conflicts, both scheduler orders and the loop optimizer's notes (hoists "moved to", bivs, givs combined or refused), and
  writes `DIR/F.i` (preprocessed C), `F.s` (final assembly), `F.{rtl,jump,cse,loop,cse2,flow,combine,sched,lreg,greg,
  sched2,jump2,dbr}` and `F.report.txt`. `preprocess.py` prints the `wibo cc1n64.exe -quiet <flags> IN.i -o OUT.s` line to rerun
  with other dump flags (`-dl -dg -dS -dR -dL -ds`). The gcc-2.8.1-pm native cc1 is still a stand-in for 2.8.1 only apart
  from byte compares and branch delay-slot fills; it is NOT a stand-in for 2.7.2.
- `grid.py` has no `--flags` option: patch a copy.
- **Probing another profile (`fast_judge.py --flags=-mfp32`, `prove_chain.py --fp-flip`)? Dump that compile too:**
  `passes.py`, `explain_regs.py`, `dumps.py` and `alloc_roles.py` take the same `--flags` (and `$DD_EXTRA_FLAGS`). Without it they
  dump the function's own profile, and under `-mfp64` every float register they name is another compile's.
  To read the dumps of a *candidate* profile before changing the function's (another compiler, other flags), they take
  `fast_judge.py`'s `--toolchain ID` and `--replace-flags='-G0 -O2 ...'` too (`passes.py`, `explain_regs.py`, `dumps.py`;
  `alloc_roles.py` takes only `--flags`): `passes.py CAND.c --slug S --function F --toolchain sn-n64-272-0001
  --replace-flags='-G0 -mips3 -O2 -mgas -meb -mhard-float' --save DIR` runs that SN64 driver's cpp and cc1n64.exe under wibo
  with the dump flags and prints stderr's "judged with ..." line first. No hand-run `cppn64.exe` + `cc1n64.exe` needed.
- A long store list (over 8) needs a move-one-line hill climb, not a full grid.
- `report_repair` categories: `mcp.py <holder> report_repair --help` prints the valid ones.


In Claude Code, use `/match-function PROJECT [FUNCTION]`. In Codex, use
`$match-function PROJECT [FUNCTION]`. Both clients load this file and use the same MCP tools.
For persistent Codex goal tracking, start with `/goal` and include the skill, the project and the
optional function in the goal. The completion condition is a recorded score of 0 and every permuter
improvement found during the run merged as a JSON rule or put on the repair list.

- Keep working toward that condition while there is a useful next step. When an approach stalls,
  read the diff again, check other compiler profiles and nearby matched sources, or test repair
  families on the current best. If further work genuinely needs user input or external access,
  report the exact blocker and the current verdict.
- **Keep a visible plan and say what you are doing in a line** when you start a long run, so a user following along
  can see the loop is alive. Long runs go in the background.
- **Never start, wait on or reconfigure the Deep Permuter, and never run `scripts/scratch_run.py`.** The user's
  runs use most cores and they check permuter changes themselves. Use the saved results to identify a gap, then
  call one repair directly and score it with `fast_judge` (step 4). The deliverable is a JSON rule that
  reproduces the measured gain, or a request on the repair list that a builder can work from.
- **Every step must be a faithful program.** Never add stores to wrong addresses or values, dead blocks or phantom
  locals (an unused `long long`) just to improve the score; prefer source a developer could plausibly have written.
  When a match relies on scaffolding anyway (a `+ (t & 3)` zero term), say so in the report and the notes.
- **Do not tidy a matched source.** Once the judge says 0, stop: do not spend compiles or time renaming, retyping,
  commenting, reordering or otherwise cleaning it up. Polishing does that afterwards (`app/readable.py`), and the app
  accepts a later exact source for a matched function anyway, keeping the previous one in history. Your job is only
  that each step stays a faithful program (above) and that the scaffolding a match relies on is reported.
- Keep a private checkpoint with the latest live verdict, the measured search seeds and their scores, pending
  MCP calls, the next experiment, and open PRs. Resume from it across context changes.
  A plateau calls for a different experiment. Keep the claim while working on the match.
- Report success after the judge records 0 and (Sonnet, Opus and other non-Haiku models) each repair from step 5 is merged as a JSON rule or on the repair list; a Haiku agent reports the repair instead.

The aim is two things, and a run that delivers only the first has not finished:

1. **The function matches** (the app's judge says byte-identical), or you can say precisely what blocks it.
2. **The app gets better at it.** Every manual step that worked (or that the permuter should have found and
   didn't) becomes a JSON rule you merge, or a request on the repair list for a builder, so the permuter finds it
   itself next time.

## The order of work: permuter first, then keep hunting until it matches

The permuter improvement comes **before** the match, not after it, so every other user gets it while you work:

1. Orient (step 1), name the mismatch, and try a few quick hand ideas (steps 2-4). Do not sink an hour in here.
2. **As soon as you know what the permuter lacks** (a rewrite it has no form of, a family that never fires on this
   shape, a cap or budget that cut the search, a bug in a run), pass that on *first* (step 5): a JSON rule you
   merge, or a request on the repair list; don't wait for a builder. This happens even though the function is not
   matched yet. A permuter run that failed to reach the near-match is itself the lesson: find out why and fix it.
3. Then go back to the function and **keep hunting until the judge says 0**: re-read the diff, call the improved
   repair families directly on the new best (never a Deep Permuter job), try the next idea.
4. Every time a hunt turns up another thing the permuter could do, repeat 2 before continuing 3. Each loop adds a
   rule or a request, so the permuter improves for everyone as you go.

Keep hunting while there is a useful next step (see the completion condition above). "Score unchanged after N ideas" is not a reason to stop or ask. If you have no idea the permuter lacks yet,
that is step 5's question to answer honestly (what would have found the near-miss's last row?), not a licence to
skip it: a near-match that the permuter cannot close is always a permuter gap.

The permuter's rewrites live in the decomp-repair library (AGENTS.md, "Agents": change it there; the release and the
pin follow by workflow, step 5). What runs candidates stays in `src/decompnet/app/`. Read that section first.

## Start: `setup.py` makes the session and ends it

Scripts live in `.claude/skills/match-function/scripts/`; extract the latest from origin/main into a new folder of your
own, without touching the primary checkout:

    git -C <primary checkout> fetch -q origin && D=$(mktemp -d /tmp/dd-skill.XXXXXX) && git -C <primary checkout> archive origin/main .claude/skills/match-function/scripts | tar -x -C "$D" && echo "$D"

Then run `python3 <that folder>/.claude/skills/match-function/scripts/setup.py SLUG [FUNC] --repo <primary checkout>`
(the folder is the one printed; write it out, since a shell variable does not outlast the command, and leave it in
place while the session runs). It picks a holder, builds `/tmp/dd-<holder>/` with a worktree off origin/main (`repo/`, detached:
`git switch -c <type>/<name>` there) and a private venv (synced to that worktree's lock file; after you `git pull`/rebase there, run `setup.py sync <holder>`; never `uv sync` the primary checkout; if setup's sync fails it now prints the `uv sync` error (rerun `uv sync` by hand in the session's repo, with the private `UV_PROJECT_ENVIRONMENT`, to see more); the sync sets `DECOMP_BUILD_GATEWAY=0` and `DECOMP_BUILD_RUST=0` so no session compiles the Rust gateway or library, so do the same if you sync by hand), creates the project-scoped MCP connection (token in
`connection.json`, mode 0600, never printed), claims once (when none is given: the nearest open function, lowest saved score first, of at most 800 instructions;
`--max-size N` changes the cap, 0 for any size; `--random` takes a random one instead) and renews the claim
every 5 minutes until it matches. It prints the environment; use that worktree's own `scripts/` and venv python from then
on. In Codex, use `mcp.py` and `setup.py try` with your holder; they already use the session's MCP connection.
**Matching sessions have no limit unless the user set one** (`setup.py slots` lists the sessions and the limit). With
one, a session too many waits 90 seconds, then `setup.py` prints NO MATCHER SLOT YET and exits 75 having built and claimed
nothing: run the same command again with the same `--holder` (your place in the queue is kept for 15 minutes) until it
starts; never match without a session, and never change the limit yourself.
If configuring a client directly, read its connection details privately. Finish with `setup.py stop <holder>`: it stops the renewal,
revokes the connection (that frees the claim even with no compile yet) and removes the whole folder. Release with notes
through MCP first when you learned something.

**A boundary or set-aside fix (agents decide these):** `mcp.py HOLDER propose_change '{"function": F, "action":
"trim_start", "end": "0x...", "evidence": "...", "apply": true}'` applies it now through the app's guarded code (undoable
from the proposals list or Repair history). When the function is set aside or nothing is claimable, open the session with
`setup.py SLUG --no-claim` first, then `reclaim` what the change opened.

**Submitting to the app: `setup.py try <holder> CAND.c`** (add the function name as a third argument for another claimed
function). It calls `compile_and_diff` over the session's own MCP connection, the one that holds the claim, and prints the
app's verdict. Use it for every submit and confirmation; do not write your own gateway client, and do not use `judge.py try`
in a session (its claim belongs to the connection, so it answers HTTP 400). `judge.py try` is for a claim made with
`judge.py claim` only.

**Check the claim: `setup.py check <holder>`** (also `status`) asks the app now whether this session still holds its function
and exits 1 when it does not. Run it **every 20 minutes** and **before any long isolated work** (a `grid.py` or
`prove_chain.py` run, a long `fast_judge` search): a claim lapses when the app is slow, another session then claims and
matches the function, and isolated scoring never notices. The renewal retries a failed renewal within seconds and, when
the app says someone else holds the function (or it is matched), writes a `LOST` file in the session folder; from then on
every `setup.py` command, `fast_judge.py`, `prove_chain.py` and `grid.py` print a boxed **CLAIM LOST** warning, and
`setup.py try` refuses to submit. A function this session matched itself is not a lost claim: it is said once,
quietly. **On a lost claim stop working on that function**: if `check` says it is free,
`setup.py reclaim <holder> FUNC` (reread the saved best first: someone may have changed it); if someone else holds it or
it is matched, `release` your notes through `add_note`, then `setup.py release <holder>` and `setup.py reclaim <holder>`
for another function. Never keep working "in the isolated judge" on a function you no longer hold.

**Any other MCP tool: `mcp.py <holder> <tool> ['{"json":"args"}']`** (`get_function`, `get_candidate`, `get_assembly`,
`last_diff`, `report_repair`, `add_note`, ...) over the same connection, printing the result. `mcp.py <holder> --list` lists
the tools; `mcp.py <holder> <tool> --help` shows a tool's arguments with their allowed values (for `report_repair`, the valid
categories, read from the app's own schema; a wrong category is refused with them). It repeats a "still running" reply for
you and never repeats an "accepted ... do not repeat" one. Do not write your own MCP caller or gateway client.

**The session's environment: `setup.py env <holder>`** prints `export UV_PROJECT_ENVIRONMENT=... DECOMP_HOME=...
DECOMP_PORT=...` (the token is never printed); `eval "$(setup.py env <holder>)"` in a new shell, and `setup.py` itself ends with the same line.

The other scripts, run with that venv's python (`$UV_PROJECT_ENVIRONMENT/bin/python`): `fast_judge.py FILE.c --slug S
--function F [--diff [--rows N|all]]` (score, and the app's differing rows: 60 by default, then a "... N more rows" line; `--rows all` shows every row; a session's worktree off an older origin/main may lack `--rows`: `git pull --rebase` there and `setup.py sync <holder>`), `passes.py FILE.c --slug S --function F` (allocation
priorities, register preferences, scheduler orders), `prove_chain.py --slug S --function F --families a,b|all` (greedy
chain of library families, scored), `families.py [words]` (the library's families, one line each), `similar.py SLUG FUNC` (matched look-alikes and their saved C; step 1), `callers.py SLUG FUNC` (every call site with the instructions around it, and whether the callers read a result: the return type; step 1), `grid.py FILE.c --slug S --function F` (every combination of marked alternatives and statement orders, scored; `--by-rows` ranks by the differing rows; step 2), `shared_types.py list|add SLUG` (the shared header's types; propose or add one, step 2), `regions.py` (a large function region by region, step 2),
`tools/learnings.py` (evidence entries; `search "<symptom>"` ranks them by symptom, step 3).

## Connect through the Rust MCP gateway

Use the running app's decompdecomp MCP tools for claims, saved candidates, judging and release.
`setup.py` (above) creates the dedicated connection and claims over it; what follows is what it does, and the manual way.
If the app started this client as a helper, use its existing connection. Otherwise, use a dedicated
project-scoped connection for this session. In the app, open **Agents & models → Connect another AI
tool with MCP**, select the requested project and use the configuration it provides for the client.
Use the Streamable HTTP URL on the Rust gateway's MCP port, with the connection's bearer credential.
The app keeps that port in `.decomp/mcp-gateway.port` in its data home. Let the client supply the
credential. If the gateway or project connection is missing, report which dependency is missing
and continue read-only investigation or isolated scoring while setup is pending. Do not send claims
through the window API or restart the app.

If the app is running without an accessible window, create the same dedicated connection through its local
configuration endpoint: read `port` and `secret` from that home’s `.decomp/server.json`, then POST JSON
`{"action":"create","slug":"PROJECT_SLUG"}` to `http://127.0.0.1:PORT/api/manual-mcp` with
`Content-Type: application/json`, `X-Decomp: 1`, and `User-Agent: decompdecomp-window/SECRET`.
The response contains the project-scoped bearer token. Keep the response and secret private (a scratch file
with mode 0600 if needed); do not print them. Use the separately advertised Rust gateway port for every MCP
call, including claims and judging. This endpoint only creates the connection; it is not a claim or judge API.
If the app or gateway is unavailable, do not start or restart it; continue read-only or isolated work.

Call `project_info` and verify that the connection is scoped to the requested project. Use the same
connection throughout the run so the app keeps attempts and claims under one identity.
If the endpoint disappears, check the running app's advertised gateway port and verify
`project_info` again before sending mutations. An app restart can retire a temporary endpoint.
In a session, `mcp.py` (above) sends the requests; only a client with no session writes raw ones: use a distinct JSON-RPC ID for each request, including retries.
The gateway deduplicates pending calls by connection, tool and arguments.

## Claim one function

- On a reused connection, start with `get_claims` to recover existing work. If it holds this
  function, resume it. If it holds unrelated work, use a separate project connection. A newly
  created connection that has made no claim can go straight to the first claim.
- `setup.py` makes the first claim (once) and renews it. By hand: with your own holder name; **only a project given**:
  call the near-match claim (`claim_function(strategy="nearest", max_insns=800)`) exactly once and use the name the app
  returns; never loop on it. Near-misses are where a hand session finishes and leaves a family behind; take a random one
  (`strategy="random"`, `setup.py --random`) only when asked to, or when nothing under the cap is left (the claim answers
  that nothing is left: raise `max_insns` once). `judge.py claim SLUG --nearest --max-size 800` is the same for a window
  holder.
- **The claim is renewed at least every 10 minutes** (`setup.py` does it every 5; by hand, `claim_function(function=FUNC)`
  again). A lapsed claim lets other agents take the function.
- **An enormous function** (well over ~1000 instructions, or a best in the thousands with no near-miss rows) may be
  released once and another claimed: `release_function` it (with its claim token, `move_on=true`), then
  `setup.py release <holder>` (the renewal must stop renewing it, or it claims the function back every 5 minutes), then
  `setup.py reclaim <holder>` for the next one (the nearest; or `reclaim <holder> FUNC`, `--random`, `--max-size N`;
  it removes the previous function's `start/` files).
  If you keep it, work it with the large-function method (step 2).
- **A function given**: call `claim_function(function=FUNC, fallback=false)` when the tool exposes
  `fallback`. If someone else holds it, report the conflict and continue in the isolated judge.
  Older app versions may assign a different function when a named claim fails. If that happens,
  release the replacement with its own claim token, `move_on=true`, and a note that the named
  task did not include it. Wait for the requested function to become available before retrying.
- If the gateway replies **still running**, repeat the identical tool call with the same arguments and
  connection to collect its result. Keep other experiments local while a claim or compile is pending.
  If it replies **accepted** and says not to repeat, let the app finish and read the notice on the next reply.
- `setup.py` and `mcp.py` do that waiting for you (up to 30 minutes per call, `DD_CALL_WAIT_SECONDS`; progress goes to
  stderr; a dropped connection or 503 from an overloaded app is repeated too). A slow claim at start never tears the
  session down: if the app is still busy when the wait ends, `setup.py` keeps the worktree, venv and connection and
  tells you to run the same command again (same `--holder`), which collects the claim instead of claiming twice. Do
  not re-run setup without `--holder`, and do not `stop` a session just because a claim was slow. `setup.py try`
  keeps a submission that is still in flight (`try-pending.json`) and, on the next `try` with a different source,
  collects the earlier verdict first: a second source is never sent while one is running.
- If the client loses the response without a gateway receipt, recover with `get_claims` for a claim
  or the recorded verdict and history for a submission before retrying. Keep the canonical name and
  current claim token, and wait for the claim to be confirmed before submitting.
- Keep the claim across submissions. A compile renews it. If it expires, reclaim the same
  function when available. If the app ends the claim for low progress, continue in the isolated judge
  during the retry cooldown. Reclaim for a measured candidate once the app allows it.
- On completion or stop, check `get_claims`. If the claim is still held, use `release_function`
  with its current token. Follow the tool's release guidance if the claim has no compile yet.

## Rules that keep other people's work safe

- **Never restart, update or quit the running app, and never `uv sync` under it.** Other agents use it. If it
  quits or says "shutting down", wait for it; do not start another. Work on a copy for anything destructive.
- Local compiler probes need an isolated Python environment with decompnet. If a probe needs
  game data, identify the app's data home as described in AGENTS.md and read the project files there.
- Game data (ROMs, extracted code) is read only and never copied into the repo or a PR.
- Use the scratchpad for experiments, a worktree + branch + PR for repo changes (AGENTS.md workflow).
- **Builders only: a decomp-repair change in Rust starts from a warm slot, never a fresh worktree** (a JSON rule compiles
  nothing and takes no slot: step 5, "Checking a rule"). A few repairs are built at once on this machine
  (`warm_repair.sh limit`, 4 unless the user changed it) and the rest queue: `claim` waits 90 seconds, then prints NO
  REPAIR SLOT YET and exits 75; run the same command again (the place is kept for 15 minutes) and never build in a
  worktree of your own instead. `dr=$(scripts/warm_repair.sh claim
  feat/<name>)` gives a worktree on that new branch from the latest origin/main whose release build is already compiled
  (incremental, so a one-module edit rebuilds in seconds of CPU; a fresh worktree compiles the whole library, ~27
  CPU-minutes, and several at once saturate the machine). Edit and build in `$dr`, but run every git command there
  through `scripts/warm_repair.sh git "$dr" feat/<name> <git args>` (commit, reset, checkout, push): it refuses once
  the slot is no longer yours, so you never move another session's branch. Once its PR is merged,
  `scripts/warm_repair.sh release "$dr" feat/<name>`. The slot's holder is a keeper process `claim` starts itself and
  that lives until `release`; never register your own pid (`DECOMP_REPAIR_HOLDER_PID` is ignored: a claim-renewal pid
  exits at the match, and slots were taken over with modules still uncommitted). A held slot is taken over only when
  its claim is stale: older than a day, made before the last boot, its branch's PR merged or closed, or its keeper
  gone; `warm_repair.sh list` says why. Even then a slot with uncommitted files or unpushed commits is never taken:
  `claim` prints `refused slot N ...` with what is in it and moves on, and only a person frees it
  (`warm_repair.sh abandon <dir>`, which keeps that work on `stale/<branch>-<time>`). `check` and `git` restart a
  keeper that was killed. Never kill a keeper or any process by pattern (`pkill -f "sleep 86400"` killed other
  sessions' holders): kill only a pid you started. Never `git add -A` (or `git add .`) in a slot: add the files you
  changed by name, so another change or build output never rides along. If `warm_repair.sh check "$dr" feat/<name>`
  fails, claim a new slot and look for your work on `stale/feat/<name>-*`. Don't copy a slot's `target/` elsewhere or set `CARGO_TARGET_DIR`: the
  incremental cache only works at the slot's own path.
  Slot builds and the app's own build of the library share a few rustc tokens (one per 16 GB of memory at most, whatever
  `DECOMP_REPAIR_RUSTC_MAX` says: a compile takes about 11 GB) and run at low priority (the slots' cargo config names `rustc-wrapper.sh`,
  which `claim` writes): a build that seems to stall is waiting for another slot's compile, not hung, so don't kill it
  or bypass the wrapper (`RUSTC_WRAPPER=`); three unthrottled release builds at once took the load to 60.
- **In the primary checkout, never `git pull`/`checkout`/`stash`, `uv sync`, or create branches**: the user's live
  app runs from its `.venv`, and a pull leaves the source ahead of it (the app's judge-worker then failed to import
  decomprepair). Read the latest skill with `git fetch -q origin && git show origin/main:.claude/skills/match-function/SKILL.md`.
  Work in the session's worktree and private venv (`setup.py` makes them; by hand: `git worktree add` off `origin/main` and
  `UV_PROJECT_ENVIRONMENT=<private dir> uv sync`); run `fast_judge.py` or a judge-worker from it.
- On macOS, BSD `sed -i` needs `sed -i ''`. For long commands, use the client's background
  execution tools. In Claude Code, use `Monitor` when available. In Codex, poll the running command
  or session with its process tools.

## 1. Orient (5 minutes, do not skip)

Read `get_function(function=FUNC, section="work")` for the current C, mismatch and recent
measurements. Use `get_candidate(function=FUNC, base="saved_best")` when you need the saved best C
and write it to a scratch file for local probes. Use `get_assembly` for the target instructions.

- **Is it the project's compiler, and is the function's per-function profile right?** Check the compiler and flags
  and the function's current profile (`get_function` summary). IDO idioms mean `ido-7.1` (some twine functions were
  built with IDO 7.1, not KMC GCC); `lui $at; addu $at,$at,off` table access with stepped saved registers means
  `-fno-strength-reduce`; a function wrongly set to `-fno-strength-reduce` makes strength-reduced counter multiples
  unreachable. Report any per-function profile change you make. Before any source shape, read the target's idioms and ask which compiler writes
  them (this is the cheapest question and the one that cost most when skipped: 243 attempts under the wrong
  compiler). Signals that name another compiler: a byte or halfword load shifted with `sra` (IDO writes it; every
  GCC here folds it to `srl`, whatever the casts, types or flags), register moves written `or rd,rs,$zero` (SGI) versus
  `addu` (GCC). Test it, don't assume it: write the idiom as a few lines of
  C and run `scripts/compile_snippet.py TOOLCHAIN snippet.c` for each installed toolchain, or the whole candidate with
  `--asm` to see how many instructions agree. The deep pass probes other profiles (`move_fingerprints`), but only a
  candidate the other compiler can build and whose shape fits it will ever match there.
- **Scoring version 2** charges 150 for a wrong address, constant or callee, so scores may look higher than the old
  scale. A brief may warn the saved best looks suspicious and offer the decompiler's draft as a second start: try
  both. Earlier agents' frame, `volatile` and scratch-array workarounds in saved bests are often worth removing.
- Read `best.c` and the **diff of the best source**, not the score. Group mismatches: register choice, instruction
  order, missing/extra instructions, branch shape, stack frame. Say which group dominates.
- **Look at matched look-alikes first**: `similar.py SLUG FUNC` (a session's python) lists matched functions with
  similar instruction patterns (the app's `find_similar`) with their similarity and prints the saved C of the best
  three (`--sources N`, `--out DIR` writes files, `--all` adds unmatched ones). Their spelling is a lead to adapt; judge it.
- **When the return type or the arguments are unclear, read the callers**: `callers.py SLUG FUNC` (the app's
  `get_callers`) lists each call site with the instructions around it and a verdict. A caller that reads `$v0`/`$f0`
  after the call proves the function returns a value (a void function leaves it unread); a matched caller's C is
  exact; callers that all drop the result only weakly say `void`. Write that result type, then judge.
- Read the function's notes and history with the corresponding `get_function` sections. Earlier agents' dead ends are
  evidence; repeat none of them.
- Keep a newly improved candidate as a private search seed even if it contains a suspicious read.
  Record the issue and keep the prior candidate as a control. Compare the exact judge diffs and, where
  supported, the compiler's allocation and scheduling dumps to find what the edit changed. An identical-arm
  float guard can affect floating-point live ranges before the compiler merges the arms, so removing
  the guard immediately can also discard useful allocation evidence.
- Work from the improved seed. Try one named repair family at a time against it and measure its
  children. For an uninitialized float guard, test alternatives that retain the useful guard or
  lifetime shape while supplying an initialized value, and measure which other repairs combine with it.
  If generation or routing misses the improvement, add a regression that starts from that seed and
  test the emitted child with the exact judge. A lower score alone does not establish source behavior.
- **Saved sources go stale when symbols are renamed.** A source using a name that no longer exists doesn't link
  ("not a known symbol") and scores terribly. Rewrite to the address names the assembly shows (`D_80102EFC`).
- **Edit the current best; don't rewrite the function from scratch.** Start from `best.c` (or the app's draft) and
  reach the match by a list of small, named edits: sink this assignment, swap this operand order, make this store
  `u8`, wrap this call. Keep that list (with each step's score) in your notes as you go. Each edit is a candidate
  permuter rewrite, so the list is step 5's to-do list; a clean rewrite that matches teaches the permuter nothing,
  since nobody can tell which of its hundred differences mattered. If a large restructure seems needed, do it as
  the smallest edit that shows it, and when a from-scratch source does match, diff it against the best and reduce
  it to the minimal set of edits before writing any rewrite.

## 2. Work fast and locally

Use `scripts/compile_snippet.py` for quick compiler probes. Confirm the best candidate with
`setup.py try HOLDER CAND.c` (that is `compile_and_diff` as your session) and use `last_diff` to page the submitted trial's diff.

```bash
.venv/bin/python .claude/skills/match-function/scripts/compile_snippet.py ido-7.1 cand.c --asm FUNC.s
.venv/bin/python .claude/skills/match-function/scripts/compile_snippet.py gcc-2.7.2-kmc idiom.c -- -G0 -mips3 -mgp32 -mfp32 -O2
```

It prints how many of the target's instructions agree and where the first differences are (registers and
immediates normalised; the callee's address ignored). When a candidate reaches 1.000 it still has to pass the app's
judge: `compile_and_diff`. A candidate that looks better locally has to beat the best in the app.

An exact `compiler_experiments` trial under another profile: keep its trial ID and frozen source/flags, then apply it
with `suggest(function=FUNC, trial_id=ID)` (no `review_only`: the user allows compiler-setting changes without asking, see
"First moves") and verify `get_function(section="summary")`. Use `review_only=true` only when a brief says to queue
trials for review.

**For a search, use the app's own judge standalone.** `decomp judge-worker` returns exactly the app's score (a
source judged 1090 in the app judged 1090 here) in about 0.1 s, needs no claim, runs beside the app without touching
its state. `scripts/fast_judge.py FILE.c --slug S --function F --diff` needs no ROM path or offsets (it takes the target, the
project header and the function's own compiler from the app) and prints the app's differing rows after the score (the first 60; `--rows all` or `--rows N` with it for more); in a
loop, reuse one `Judge(slug, name)` worker (`.score(source)`, `.judge(source, diff=True)`).
**Do not search on an approximation**: a home-made scorer (opcode alignment plus register counts) ranked candidates
wrongly: a 1000 → 680 local improvement was 1090 → 1030 in the app. Confirm any result once with `compile_and_diff`.

Before searching, reproduce the live baseline with the same source, effective compiler, flags and
project context. Resolve a score discrepancy before ranking variants. Measure children against the
seed they came from and keep the earlier control so the effect of a questionable edit stays visible.

### Shared types: put a real game structure in the project's header

A type you worked out for a structure that more than one function uses (a Gfx-like command record, the one-member
record around a global, `Vec3`, a record layout from `guess_struct`) belongs in the shared header, so later claims and
m2c/`redraft` drafts start with it; a type only this function needs stays in your candidate (a header edit is
re-checked against every matched function, so don't spend it on a local helper). `shared_types.py list SLUG` shows what the
header declares; write the definitions to a file and `shared_types.py add SLUG TYPE.h` checks them and prints the proposal
(it refuses a name the header already declares, identical or different, a name a macro or variable uses, and members of
an undefined type); `--apply` appends it with the app's `edit_context` (`edit_file` with `--file PATH` for a public-decomp
project). The app then re-compiles every matched function with the new header and rejects the edit, naming them, if
any stops matching: adding a type must not break anyone's match, and the app is the judge of that, not this script.

### Large functions (over ~1000 instructions): one region at a time

`regions.py FILE.c --slug S --function F [--size 40] [--show N]` splits the diff at the target's basic blocks into
regions of at least 40 instructions, with each region's differing rows by kind and an estimated score, marks the
regions that already match and the first one to fix; `--show N` prints one region's rows.
1. **Fix the frame first.** A frame size that differs (`addiu $sp` and every `s` row) shifts every region; get region
   0's prologue and the stack slots right (locals' count, size and order, spill slots) before anything else.
2. **Then region by region from the top**: the first region that still differs, until it reads "match", then the
   next. A fix above shifts registers and order below it, so don't polish a later region while an earlier one
   differs; re-run `regions.py` after each accepted change and check that no matched region broke.
3. **Prove each region's family**: when an edit makes a region match, say which library family (or which missing
   one) does it (`prove_chain.py` on the before/after, step 4), so the large function's fixes become permuter steps.

## 3. What has worked (extend this list when you learn more; it is the permuter's to-do list)

**Search the recorded evidence by symptom before reading this list:** `python tools/learnings.py search "register swap"` (also "delay slot",
"store too early", "frame size", "hoisted constant", ...) ranks every `docs/learnings/` entry and the older
`COMPILER_MATCHING_LEARNINGS.md` sections by those words (with synonyms) and prints each one's title, the paragraph that
says the fix and the library families it names; try those families with `prove_chain.py --families`.

- **Base-relative stores.** `*(s8 *)((char *)&sym + off) = v` stays `off($sN)` only when the first use of the
  symbol's address is wrapped in `do { call(&sym + k); } while (0);`; without the wrapper the compiler folds them
  to absolute `lui/sb` pairs. (3185 → 1760 on one function.) The library has the wrapper (`call_one_shot_scope`)
  but not the search that pairs it with base-form stores.
- **Literal constants in a loop, and the one-shot wrapper on the right call.** Constant locals (`c2 = 2;`) stay where
  they are set; literal stores in a loop are hoisted by loop.c and float up to the nearest do-while(0) fence. A
  function at 120 matched once the loop's constants were literals and its wrapper moved one call earlier (120 → 60
  → 0). The library has both (`single_use_inline`, `call_one_shot_scope_shift`, decomp-repair 0.5.269).
- **Natural loop forms beat m2c's gotos only when the target's registers agree.** A clean `for` loop hoisted array
  bases into registers the target recomputes with `lui $at`. Keep the form that gives the target's addressing.
- **Recompute, don't cache.** If the target recomputes `n & 1` at the use site, a `temp = n & 1` local is wrong.
- **Entry copies that aren't folded** (`andi $s0,$s5,0xffff` before the loop) mean the loop variable is assigned at
  the top of the body from the counter, not initialised from a constant.
- **Loop constants** (`li $s7,2` hoisted) land where the scheduler's priorities put them, not where you assign
  them; reordering or moving the assignments changed nothing. Unsolved: what makes the target's scheduler put them
  early. If you solve it, write it down here.
- **A `do { } while (0)` is a scheduling boundary for GCC's second scheduler** (a display-list tail, `gcc-2.7.2-kmc`,
  60 -> 0). When the first scheduler's output (`cc1 -dS`; `-dR` is the second; run the compiler's own `gcc -E` first)
  already has the target's order and the final output hoists an add above a store, wrap the second half of the run,
  through the final call, in the loop, and copy the call's global arguments into locals *before* it. `goto`, empty
  `while (0)` and `if (0)` vanish before scheduling and do nothing; inline `asm` is refused by the judge. The wrapper
  can swap `$s0`/`$s1`: keep the call inside it. decomp-repair `scheduling_scope` proposes it.
- **m2c's shared colour/flag block (`v = K; if (c) { ..; v = D; goto L; } else { L: use(v) }`)**, KMC gcc 2.7.2: the
  value belongs where the *join* is, not before the `if`. The early assignment gives `v` its own register and
  removes the `li` from the branch delay slot; sunk to the label, written as its literal (not a search-made constant
  local) with `u8` stores (an `s8` store of 0xFF is `li -1`), it was exact. The polarity of the `if` (which arm holds the
  `goto`) decides which arm is out of line: read it from the target's delay slots. Library: `join_initializer_sink`,
  `branch_polarity`.
- **A pointer set at several arm heads sits first in every block; one pointer per arm sits beside its use.** A table
  address that the target loads with a `lui $s0` at the entry and at each arm head (`lui $a2; lh $a2; li $a0; move $a3;
  sw $s0; lui $s0` in the first block) is a single-set pseudo in each arm: the first scheduler places a pseudo's only set
  late. One `base` variable assigned at every arm head is a multi-set pseudo and its `lui` comes first in each block (the
  one remaining row difference, 1140 in a save-slot state machine). Write the continuation the arms jump to out in each
  arm, each with a pointer of its own; cross-jumping after allocation merges the identical tails again (1140 -> 0).
  decomp-repair `goto_run_copy` (0.5.604) copies a label's run per goto and splits the pointer by assignment web.
- **A store that should sit between two loads of a pointer chain, and a float add with its operands' registers
  swapped** (KMC 2.7.2, both read in the source): the insn after a loop note depends on everything before it
  (`sched.c`), so end the opening `do { } while (0)` between the two loads, the copy whose store belongs between them
  last inside; and `flow.c` weights references by loop depth while `local-alloc.c` breaks equal priorities by birth
  order, so stage the product and put the add (with a neighbouring copy) in a scope of its own. 70 -> 10 -> 0 on an
  851-instruction ray test; decomp-repair `entry_scope_split` (0.5.614).
- **`local_flow` declined on any `volatile` in the text** until 0.5.604, so a saved best with `*(volatile T *)&global`
  reads had no variants from the ~40 flow-based families. Only a volatile local still declines; check
  `local_flow.analyze(source, name)` is not None before concluding the permuter has nothing.
- **A scratch local assigned in every arm of a switch (registers only differ, `packet`/word pairs in `$a0`/`$v1` swapped
  in all of them).** One top-level name for the cursor and the command words is one global pseudo with a huge reference
  count, allocated before the short per-arm pseudos the target has; one local per arm gets the target's registers, but
  each arm alone is worse (its tail stops cross-jumping with the others'), so all 24 webs go at once (365 -> 0).
  decomp-repair `local_web_split` offers it as one child; a chain of one-arm children never finds it
  (docs/learnings/function/display-list-arm-locals.md).
- **A copy `move rX,rA; addu rX,rX,rIdx` in a loop that every spelling of the store folds into one `addu`** (about 400
  tried: casts, helpers, pointer locals): cse leaves `q = base` but combine folds it into its add only inside one basic
  block (flow.c's LOG_LINK) and cross-jumping runs after allocation, so write the add in both arms of an identical-arm
  `if (g) { q += i; } else { q += i; }` on a long-lived local the loop does not assign: the copy stays and jump2 merges the
  arms. A guard on a pointer the loop increments lifts its priority and swaps registers (30); a long-lived one gave 0
  (230 -> 0 on a 300-instruction text-entry handler). decomp-repair `store_copy_arm_split`; `fast_judge.py --flags` probes
  a profile (`-fno-strength-reduce`) without changing the function's.
- **A saved best full of search scaffolding (union around a pointer and an integer, `if (x) { S } else { S }`, identity
  inline, copies of one cast, word locals every use truncates) is a dead end for a greedy chain**: each removal is neutral or
  worse alone (145 -> 240 on a 129-instruction list insertion, then 240 -> 0 with a loop key copy). decomp-repair
  `scaffold_strip` writes them out together and offers the child with `loop_invariant_key_copy` (`scaffold_strip_key_copy`);
  if `prove_chain` finds nothing on such a best, check that family fires first, then rewrite by hand and chain from there.
- **Frame slots: an address-taken scalar is allocated at its first `&`, an array when its scope opens.** Five `s` rows
  with the scalar's slot below the arrays' in the target mean the arrays belonged to a block after the call: declare
  them in a block opened after it, in the target's order (no `volatile` needed). decomp-repair `late_aggregate_scope`;
  the m2c `(flag = p != NULL, a) || (flag = p != NULL, b)` then `flag && q` guard sinks with `boolean_guard_operands`
  (220 -> 5 -> 0 on a 418-instruction function; docs/learnings/finding/address-taken-scalar-slot-after-block-arrays.md).
- **A `switch` whose arms meet at an m2c `block_N:` label (`case A: v = 1; block_4: if (t == v) { case 6: ... return 1; } return 0; case B: v = 2; goto block_4;`).**
  The compiler lays the block directly after the arm that falls into it, so which arm holds it, and the arms' order, are
  bytes (570 -> 0 on a 31-instruction predicate); no whole-arm reorder moves the block. `switch_join_host` moves it and
  tries the orders (the target's jump table, `tables`, names the host arm); `switch_join_values` exchanges the constants of
  two arms that reach one join. A **score of 1 with no differing rows** is the jump table's data: `fast_judge.py --diff` now
  prints "Linked jump-table differences" (case | target | compiled) and `prove_chain.py` hands them to `linked_switch_labels`
  (docs/learnings/finding/switch-join-block-host-and-order.md).
- **Several changes that are each no better alone** are the normal shape of a late match. Offer the combination as
  one child, and keep non-improving children for a second step (`operand_order_pass`'s combined step).
- **A copy that lands in the wrong register (`$v1` for `$v0`) beside a `goto blockN` join.** m2c writes `v = s;`
  before the inner guard *and* at the label; the early one occupies the register. Merge the guards and put `v = s;`
  at the end of each arm (both stay: one definition is folded away). `join_copy_sink` and `shared_result_copy` in
  decomp-repair do it. A library family only helps when `app/draft_repairs.py` calls it and the installed library is
  current: if the app didn't offer one, check both before writing a new rewrite.
- Declaration order, `register` and integer width hints often produce identical RTL: test one, don't grid them.
- **Statement order is worth a grid; declarations aren't.** When the diff is a few loads/stores in the wrong order
  (global address loads, a flag store, a byte read-modify-write), permute those 3-4 statements with `fast_judge.py`
  (a few dozen compiles, seconds): one switch case went 610 -> 420 -> 240 -> 0 that way, where reordering by eye stalled.
  Don't edit variants by hand: mark them in the source (`/*{*/a/*|*/b/*}*/` for alternatives, `/*permute{*/ ... /*}permute*/`
  around one statement per line) and run `grid.py FILE.c --slug S --function F` (`--count` first; it refuses over 5000
  candidates, runs 3 judge workers, prints the top scores, `--diff`/`--out` for the best; `--base` writes the unmarked file).
  A byte global updated as `b = g; b &= ~1; g = b;` (m2c's split form) versus `g &= ~1;` changes the order too;
  decomp-repair `compound_global_update_repairs` offers both (0.5.237).
- **A commutative op whose constant must come first** (`and $v0,$v0,$v1` with the mask in `$v0`, the target's registers
  all right and only the operand order swapped). cse always puts a known constant second, so no spelling of
  `x & mask` gets it; hide the constant from cse with `(x & mask) | mask`, which combine folds back. Found by dumping
  cc1's passes (3b); the family is `mask_operand_order` (decomp-repair 0.5.201). Same shape may exist for `or`/`xor`/`add`.
- **Register swaps between saved registers (`$s1`/`$s2` exchanged, everything else right): read the priorities,
  don't guess.** Compile the candidate with `cc1 ... -dl -dg` and read the `.lreg`/`.greg` table (uses, live length,
  priority, register; `app/allocation_priority.py` parses it). GCC 2.x gives saved registers in order of
  `floor_log2(uses) * uses / live_length`, so the fix is a use more or less, or a shorter range, for the pseudo that
  must rank higher. A KMC 2.7.2 function with three array loops (180 -> 0): index each loop by the counter
  (`base + i * 0x18`, not m2c's separate byte-offset variable), guard each loop on the counter (`if (i < n)`, not
  `if (n > 0)`: one more use), give a value m2c had stored in a reused counter name its own temp, and use one counter
  for all three loops; that lifted the counter's priority 0.82 -> 0.94 past the offsets (0.93). Then trim m2c's frame
  union to the target's frame (`measured_trim_frame_view`). decomp-repair `guarded_offset_index` (0.5.238).
- **IDO bit-packed unpackers** (an N64 audio-header function, `ido-7.1`, exact; the evidence is in
  COMPILER_MATCHING_LEARNINGS.md). The shape that matched: a `u8 *` parameter; stack arrays declared highest frame
  offset first (IDO lays the first-declared highest); one `for (i = 0; i < N; i++)` writing `a[i]`, `e[i*13+k]` from
  `p[i*7+5+k]`. Explicit induction pointers (`*pa++`) and a walked `q += 7` did not match: IDO places the
  induction-variable updates itself, and only the all-index form put them where the target has them. IDO evaluates
  the operand written first first (`(p[0] & 0xF) << 2 | (p[1] >> 6) & 3` is not `(p[1] >> 6) & 3 | ...`). IDO refuses
  `void *` arithmetic; GCC accepts it. Bit-field structs never produced `lbu`/`sra` at all.

- **A loop whose every access is `lui $at,%hi(sym); addu $at,$at,$sN` (no pointer per table).** The target was built
  with `-fno-strength-reduce` (this project's per-function profile) and the source indexes by byte offset; under the
  default profile the same source is strength-reduced and every step scores worse, so profile and source must be
  changed together (cc1 `-dL` prints the givs "not worth while" alone and reduced once combined). Measure each step
  under the profile, not the default. decomp-repair `strided_table_loop` (0.5.363) has the nine steps and `probes()`
  the joint child; the notes in COMPILER_MATCHING_LEARNINGS.md give the order.
- **`do { } while (0)` adds loop-depth weight** to a variable's references at no instruction cost, which reorders
  register allocation. Wrapping a counter's start several times raises it; removing a wrapper also works (hypothesis:
  it double-counts the references).
- **Stray call arguments m2c leaves on one-argument callees** change sched1's order elsewhere: drop them all at once.
- **A copy-back (`B = A;` after `A = B;`) that emits nothing** can fix ordering by making a variable multi-set.
- **A table address the target loads fresh inside a guard, where every spelling gives a hoisted, spilled copy
  reloaded into `$s7`** (KMC 2.7.2): loop.c moves a constant's set unless it is a user variable set where the loop may
  not reach it (`maybe_never`) and used in a later block, and never moves registers made by an inner loop's
  optimisation. Set a pointer in the guard (`u32 *tp = T;`) and read the loop through it; one pointer assigned in
  several guards is never moved at all. `-dL`'s `done move-insn matches` lines show the merge that hoists it.
  decomp-repair `guard_symbol_pointer`, `guard_alias_pointer`, `stepped_cursor_index` (290 -> 230 on a bit-stream
  decoder; docs/learnings/function/bit-stream-decoder-guard-pointers-and-loop-made-registers.md).
- **Two arms building one word from a command's bytes, the bytes and the shared pointer one register round** (SN 2.8.1):
  anonymous byte reads are block-local and local-alloc colours them before global.c gives the arms' shared values theirs.
  Hold the reads in locals both arms assign (global pseudos), put each arm's packet pointer back in its own block, and
  give the arms one statement order (365 -> 0 together). decomp-repair `arm_operand_share`
  (docs/learnings/function/modify-vertex-arms-shared-byte-locals.md).
- **A goto loop stops loop.c hoisting constants** (do/while/for loops get the loop pass's treatment).
- **Copy a short block in place of a `goto` to it** to give a value an extra use (cross-jumping merges the copies back).
- **`const` pointer parameters** change the prologue's load order.
- **A struct of `volatile` fields in an m2c draft** is usually just spilled registers: make them plain locals.
- **Frame size: use loops, not scratch arrays.** Each pre-test `for` loop keeps 8 extra frame bytes in KMC GCC 2.7.2
  (hypothesis).
- **Leaf functions: temporaries in `$v0`/`$v1`/`$a0..`, decided by two allocators.** Pseudos that live in one basic block
  and die once go to local-alloc.c (by `floor_log2(refs) * refs * size / life`, a copy to `$v0` first), and it *ties* the
  output of an insn to a first operand that dies there (`and`'s result takes its first operand's register); pseudos that
  cross a block, or die twice, go to global.c (priority as in the `-dl -dg` table). A register exchange between two locals
  with no loops: count weighted references from the source (a reference is 1 plus its loop depth; the table agrees to the
  digit) and wrap the statements that name one and not the other in `do { } while (0);` (one more reference each),
  deeper until the order flips: decomp-repair `call_weight_ladder`, `local_weight_ladder` (85 -> 15 on a heap
  allocator). A complement (`~mask`) computed before a two-arm branch that only one arm reads is a global pseudo; sunk
  into the arm as its first statement in a scope it is a local that heads the arm and fills the branch's delay slot
  (`arm_invariant_sink`, 115 -> 85). Reusing one variable for a sum and its result gives it two deaths (global) and
  breaks the tie. The delay slot takes an arm's first one-word insn, or one from above the branch, never a later one.
  Correction (same allocator, 15 -> 0): reorg does take a later insn when nothing it skips is a `volatile` load; the
  complement after the sum keeps the mask live into the sum (no shared register), and a sum variable shared with a
  disjoint local of another block is global, so the `and` ties to the complement instead (`complement_late_plain_reads`,
  `disjoint_local_merge_swap`; docs/learnings/function/heap-bump-arm-complement-tie.md).
- **Identical arms the target keeps apart, and a shared pointer that swaps registers** (a tile lookup, KMC 2.7.2, 6175 -> 0;
  docs/learnings/finding/tile-lookup-arm-chains-and-crossjump.md). The final `jump_optimize` cross-jumps two jumps to one
  label whose preceding insns match (commutative ops in either operand order, same hard registers) all the way back to the
  conditional jump, *unless the label was made during that pass* (`jump_chain` partners are searched only for labels older
  than the pass): give each arm its own copy of the shared tail and the first tail merge makes the new label, so the arms'
  chains are never compared (`label_run_copy`). A pointer set in several arms (`goto L; L: return *p << 7;`) is a global
  pseudo, coloured after every arm's local quantities, which swaps `$v0`/`$v1` and also changes reorg's delay-slot choice
  for the `return 0` test (`bnel` with a private pointer, `bne` shared: `shared_return_split`). Make the index term the
  pointer operand (`(u8 *)(i * K) + (int)bank`) to tie the sum to it, put a `do { } while (0);` around the row product to
  outrank the index chain, and read a masked parameter through a `u8` copy (`tile_arm_chains`).
- **A byte copied into a scratch that cse then merges back (`temp = kind;` both `s32`), a counter incremented inside its own
  test, a loop bound that becomes `move $t0,$a2`, a narrow comparand's extension that comes out after the bound's load**
  (KMC 2.7.2, 655 -> 0 on a 154-instruction save-slot handler, docs/learnings/function/narrow-copy-web-save-slot-rank.md).
  A copy kept in a local of the byte's own type is another machine mode, so cse leaves it (`narrow_copy_web`); `if
  (temp++ != i) {..}` becomes `if (temp != i) {..} temp++;` so there is no copy of the old value
  (`postincrement_after_test`); a bound the target loads as `lw $t0,-0xc($t0)` off the register that holds another global's
  address is `limit = ((s32 *) &H)[-3];` as the do body's first statement (`sibling_symbol_offset_read`, evidence from the asm);
  and `idx = index;` before it puts loop.c's movables in the target's order (`loop_body_key_copy`).
- **m2c's join copy (`joined: check: near = force;`) that cse folds away, kept by an arm that copies for itself** (KMC 2.7.2, 640 -> 0
  on a 148-instruction object handler): a copy whose destination is first referenced at the join is deleted (`make_regs_eqv`); copy it
  in the arm that jumps to `check` (`near = force; goto check;`, `check:` after the join's copy) and put each arm's `force = 1;`
  after its early-`return` guard. Each alone is worse (700, 1150); decomp-repair `join_copy_arm_anchor_sink` offers the combination
  (docs/learnings/finding/join-copy-arm-anchor-and-flag-store-order.md).
- **Flag words and widths:** bit-field structs for flag words; `u8`/`u16` widths keep or drop masks; overwrite a
  parameter after copying it (`arg = arg_in; arg_in = 0;`).
- **A second pointer written beside the first (`q = p + 2`, `q[-1]`, `q[0]`, `q += 3` beside `p += 3`, or `q[i * 3 - 1]` for the
  loop counter) is the loop pass's own work, not the game's.** loop.c reduces every `p[k]` (constant `k`) to a pointer of
  its own and combines the offsets, and puts that pointer's increment just before the biv's; a user cursor orders its own
  steps differently and costs a register order. Write plain `p[1]`, `p[2]` with one `p += 3` where the cursor's step was.
  An opcode byte tested in a loop and switched on wants one `u8 op` local (`lbu $a0; andi $v1, $a0, 0xff` before the
  compare). A switch arm with a dead reload followed by an overwrite is unfaithful: give each loaded value a block-scoped
  `u8` local. decomp-repair `cursor_lockstep_fold`, `dispatch_byte_local`, `arm_reload_restore`
  (docs/learnings/function/interpreter-derived-cursors-and-opcode-local.md: 550 -> 0, seven chained steps).

- **A table walk whose per-iteration pointers (flag, name, code, raw record) are locals set at the top of the loop body: the
  preheader and increment order is the reverse of the order loop.c meets the givs.** A match at 195 with only those rows and
  three registers left was 0 once the pointer locals were written into each arm as the expression (`gTable[i].name`) and a
  one-use local was set right before each constant-offset store (`p[16] = 0`: `express_from` needs a literal additive part, so
  only a replaceable local is addressed `0x10($s1)`). The record typedef matters (`(char *) sym + K + i * 24` spellings were
  far worse). decomp-repair `loop_giv_local_arm_inline`
  (docs/learnings/finding/giv-locals-set-at-loop-top-vs-in-the-arms.md); `cc1 -dL` prints the giv list in emission order.

- **Volatile step cursors, `if (n > 0) do { } while`, and the loop's frame hole** (KMC 2.7.2, 922 -> 0 on a 529-instruction
  function, docs/learnings/function/volatile-cursors-to-guarded-loops.md). Stepped `volatile` locals are the loop pass's own
  givs (`i * 3`, `i * 6`), spilled: write them off the counter, and the spill area's slots then fall where the target has
  them (the 8-byte hole is the dropped mult-2 giv; a `for`'s copied entry test leaves stale pseudos that take slots too).
  The counter must out-rank the argument copy (`floor_log2 (refs) * refs / live`, refs weighted by loop depth): a `for`
  with the plain bound did it, a `do { } while (0)` around its start raised the givs as well. Library: `volatile_step_for_loop`,
  `counter_offset_local`, `guarded_cursor_do_loop`, `load_add_in_place`, `sequential_cursor_split`, `scope_unwrap_rewrap`,
  `adjacent_init_swap`; `prove_chain` reaches 0 from the saved best with them.

- **Typed one-member field reads that sit too early, two neighbours the scheduler swaps, and a block of exactly three
  local quantities** (KMC 2.7.2, a 603-instruction state machine, 1695 -> 0; docs/learnings/function/state-machine-volatile-pin-and-plain-field-reads.md,
  docs/learnings/finding/local-alloc-three-quantity-block-sort.md). `((Rec *) p)->value` reads hoist above a store to a scalar
  global (sched.c `true_dependence` treats the member load as a different object): write all of them as plain casts
  (`record_member_plain`, 1370 -> 415). Two accesses through one base are free to swap unless both are `volatile`: mark exactly the
  two (`volatile_access_pin`, 120 -> 60 -> 0). A block with exactly three local quantities is sorted by a buggy exchange in
  local-alloc.c, so the spelling that makes one of them global (the mask written into the shared result local,
  `rmw_result_local`) flips the allocation. One scratch local reused by two goto ladders gets a name per ladder
  (`region_local_split`, 1675 -> 1370); `a = b = c = 0.0f` instead of a zero local in a `do { } while (0)` fence
  (`float_literal_chain`); m2c's mask-and-shift word updates as `p->field |= K` on a bit-field typedef (`field_rmw_bitfield`).

- **A frame 8 bytes larger than the target's with every spill at the target's offset: look for a table read twice as bytes.**
  Two straight-line reads of one symbol through byte arithmetic (`FIELD(table, s32, e * 24)`, `*(T *)(table + e * 12)`,
  `table[i * 24]`) leave a stale address-sum pseudo that reload gives an unread slot; the byte table counted in a loop also
  has its `la` hoisted into a register the target doesn't spend. Typed rows (`Row table[]`, `table[e].f0`; a loop's table
  `u8 table[][24]`, `table[i][0]`) fix both (2028 -> 1015 on a 445-instruction picker). decomp-repair `record_slot_rows`
  (docs/learnings/finding/byte-arithmetic-table-reads-leave-a-frame-hole.md). Check `.frame ... vars=` in cc1's output before
  chasing the frame by hand.
- **Hoisted invariants (a literal compared twice, three symbol pointers) take registers in pseudo-creation order, ranked by
  references over live length.** A literal held in a counter the function has finished with (`n = 3;` before the pointers,
  which are assigned afterwards) takes the counter's high-priority register and is emitted first; the same literal as a new
  local ranks last. A product written back into one of its operands (`d = call() * d`) has the destination's register first
  in the `mul.s`; write it to another float that is free there. decomp-repair `loop_constant_holder`,
  `float_product_retarget` (685 -> 0 together); `guard_load_split` (the load before a float guard's last test plus the loop
  bound assigned after the guard, 1015 -> 705 only together) and `switch_join_condition` (705 -> 685).
- **A switch whose arms `goto` labels inside it (m2c's `goto set_kind_flags`), a parameter that loses a saved register by one
  priority step, and four small edits that are each worse alone** (KMC 2.7.2, a 713-instruction object spawner, 2420 -> 0;
  docs/learnings/function/spawner-label-arms-and-flag-scope-2420-to-0.md). The shared `var_v1`/`kind_mask` locals of the
  merged tail are function-wide pseudos that global.c ranks first; each arm needs its own copy of the run with block-local
  scratch values, literals folded and the word update as `v = X; v &= M; v |= K; <the arm's earlier statements> X = v;`
  (`switch_label_arms`, `_mixed`). A parameter read once for a flag test (`if ((a15 << 0x18) != 0)`) is 0.071 against a
  parameter the arms read five times (0.083): compute the flag in `do { f = a15 << 0x18; } while (0);` and test `f`
  outside it (`parameter_test_scope`; the scope around the whole `if`/`else` turns the arms through jump.c's "if (foo)
  bar; else break;" rule). Also `narrow_return_compare` (a `volatile short` callee widened and `3 < (x + 1)` as
  `x >= 3` together), `switch_range_trim` (the aliases of `default:` outside the target's `addiu`/`sltiu` range) and
  `volatile_cast_unpin` (a volatile load cannot fill a delay slot, and the `nop` moves every later table entry).

- **A display-list builder whose draft has two pointer chains (`var_t0 = var_t1 - 4`, `temp_t0 = var_t0 + 8`, `M2C_FIELD(temp_t0, s32 *, -4)` /
  `(prev, s32 *, 8)`) and a cursor advanced by `+ 0x38` / `+ 0x18` per arm** (KMC 2.7.2, a 369-instruction N64 sprite-tile
  builder, 10891 after 340 attempts -> 0): that is the loop pass's own reduction of one cursor written as the SDK macros on
  `Gfx *_g = gfx++`; write the macros (`gDPSetTile`, `gSPTextureRectangle`, ... on `gfx++`, the format field as the argument
  itself, the rectangle whole in each arm with its operands `a * 4`, `b * 4`, `s * 4`, `t * 4` as locals before the hi-res
  branch) and gcc gives back the second register, the -4/0 stores and the chunked increments. A hand-written
  `g->w0 = ..; g->w1 = ..; g++` without the `_g` copy gives one register and a worse score. decomp-repair
  `gbi_loop_cursor` writes the macros and `hoisted_invariant_inline` the invariants back (docs/learnings/function/display-list-local-cursor-macros.md);
  the clamp order, signed `x1`/`y1`, in-place operands and the `for` header after them are still by hand.
- **A cursor walk that kept an extra saved register (`$fp`), a byte copy that must survive in one arm, a global read that
  must stay a temporary** (KMC 2.7.2, a 384-instruction sound-entity starter, 2696 -> 0, nine library families;
  docs/learnings/function/sound-entity-starter-narrow-copy-and-counter-forms.md). loop.c reduces a pointer stepped beside a
  counter into a giv of its own when two or more address uses exist, so the cursor and the parameter it started from take two
  registers; write the walk as `(arg + i * 8)` with the counter stepped last and the parameter keeps its register
  (`walk_counter_for`). One counter variable per width gives the allocator one pseudo with every loop's references
  (`loop_counter_unify`). A byte read into a wide local and read in both arms of an `if` shares one address sum through the
  branch's delay slot; a narrow (`u8`) copy that the first arm reads is another machine mode, so cse keeps it and combine
  makes it a `move` (`arm_byte_copy_split`). `t = G; G = f(t); v = t;` keeps the copy after the store where `v = G;` folds it
  (`global_read_store_copy`). A saved register's value read once more after a call-free loop wants a copy before the loop
  (`post_loop_copy`); a call argument m2c rotated one iteration ahead is `f(i & 0xFF)` (`loop_argument_inline`); a store
  address staged in a local with the value's `|` chain left-associated (`store_address_stage`) and a literal local above the
  loop's initialisations (`loop_literal_local`) each pay off only with their partner edit. `reach.py`-style check: the app's
  proposal code offers every child of the state before an edit, and the edit is a gap when none of them moves the score.

- **A 795-instruction object spawner, 3693 -> 0 (KMC 2.7.2; docs/learnings/function/object-spawner-arm-and-join-rewrites.md).** A clean
  rewrite from the target's assembly, then one named edit at a time (each now a library family): constants an arm sets after its calls
  assigned at the arm's head so they cross the calls and take saved registers (`arm_constants_to_head`); a call after the
  `if`/`else` written in each arm so jump2 cross-jumps the two `jal`s (`call_into_each_arm`); a pointer local assigned twice split
  per lookup (`local_pointer_web_split`); `local + 1` named once (`shared_sum_local`); an `s16` parameter's masks as `(u16) id`,
  which stops cse sharing the extension and lets combine fold the index shifts (`narrow_param_mask_cast`); a call's result written
  through its field (`result_field_reread`); a word update as `w = F; w &= M; w |= K; F = w;` with a temporary per site
  (`rmw_compound_temp`); and a table slot staged `ex = (s16) id; tab = T; p = &tab[ex];` so the `la` sits between the index's
  halves (`table_base_stage`). Sched/regalloc rows near the end were closed by `grid.py --by-rows` and a random hill-climb over
  statement order and spelling alternatives (ranked by differing rows: 635 -> 180 -> 120 -> 60 -> 0), not by the score. A parameter
  copied in a different order at entry means the original parameter was narrow (`s16`): its conversion insn is emitted last.

- **Two loads in the wrong order in one block, every statement order the same: the one that is set once is boosted.**
  `sched.c` schedules backwards and launches an insn whose destination pseudo is set exactly once
  (`birthing_insn_p`, the `7f000001` priority in the `;;` lines of the `-dS` dump) as soon as it is ready. A masked update
  written `p->w = (u32)((p->w & M) | O)` loads into such a pseudo and goes ahead of a float load into a register that has
  several sets; written as a local updated by separate statements (`w = p->w; w &= M; w |= O; p->w = w;`, the local declared
  one place above the last) the load is not boosted and the target's order comes (60 -> 0, decomp-repair
  `rmw_user_local_steps`; docs/learnings/function/player-update-routine-chain.md). A 25-line program with the same few
  statements reproduces the order in a second: do that before spelling variants on the real function.

- **A 1133-instruction effect spawner, 7905 -> 2930 in nine steps (KMC 2.7.2; docs/learnings/function/effect-spawner-switch-slot-counter-goto-loop.md).**
  m2c's `if (n != 2) { if (n >= 3) { if (n < 5) B } } else if (flag) A1 else A2` is a `switch (n)` (the dispatch is
  `beq`, `slti`, `slti` with the single-value arm first: `embedded_if_tree_switch`); a record member read twice in a loop
  block is a pointer local at the head of that block, inside the `if` (`member_slot_pointer_local`: above the `if` it
  becomes the loop's induction variable); a constant word store where the target has `sb` is `u8` (`narrow_store_width`);
  a literal stored after a `(u32) f` conversion is a local set before the float arithmetic, stored first
  (`constant_store_early_local`); a later loop counted with the first loop's counter, read after it, shares one pseudo
  (`loop_counter_reassign`); a call result tested and used throughout the arm is copied at the arm's head
  (`call_result_arm_local`); a `do { } while` whose literals the target does not hoist is a goto loop (`loop_goto_form`,
  4035 -> 3555); and a local update (`x += K;`) goes below a statement with a call that does not name it
  (`statement_slide` past a call). A hill-climb that swaps adjacent statements must check that they commute: one
  accepted a read before its set (60 points "better"). Run the library's children over **all** of them (`prove_chain`
  stops at 400 judged variants, of ~2700 children here, unless `--max-judged 0`): a chain of the best child, scored in full, found 5 more steps (-1900).
  Continued 2930 -> 70 (docs/learnings/function/effect-spawner-loop-index-forms-2930-to-70.md): m2c's cursors back to the
  index loop (`markers[i]`, `base + 0x438 + i * 16`, the call's arguments inline); a loop's computed table index named
  in a local so the symbol is not hoisted (`loop_table_index_local`, 1875 -> 810); a stray argument on a callee the
  project renamed (signatures.py reads old address names now); a double kept in `$s4/$s5` as a literal (GAS `li.d`:
  `lui $at; lw; lw`, `double_literal_global`); a flags update as a local in steps (`rmw_user_local_steps` on m2c's
  cast form, 470 -> 185); parallel `D_ADDR` field tables as one record array (`record_field_array`); `<< k` for scaled
  record offsets (`index_shift_spelling`); a no-op copy-back dropped (`copy_back_drop`); a shared temporary holding
  the word with the mask at its use (`temp_operand_stage`); a constant set apart from its copy, since cse swaps an
  adjacent `A = K; B = A;` when B lives longer (`statement_slide`, docs/learnings/finding/cse-swaps-a-constant-into-its-adjacent-copy.md). Left: two float pairs whose
  copies the target keeps in the switch arms though never read, and local-alloc's `optimize_reg_copy_1` comparing a
  clamp on its copy.

- **SN64 GCC 2.8.1: two pointer tables read with one index in a loop, the wrong table's address hoisted** (the target's
  rematerialised `lui/addiu $t0` is the other table): loop.c moves an address only when `threshold * savings * life >=
  insn_count`, and `&T[m]` lives 2 insns (never desirable). A user pointer `tt = T;` at the body's top is the one moved;
  then one slot pointer per table, loads after both slots (`ts = &tt[m]; vs = &V[m]; tri = &(*ts)[k]; vtx = *vs;`):
  55 -> 0 and 195 -> 0 on two triangle walkers; decomp-repair `loop_table_slot_pointers`
  (docs/learnings/finding/loop-hoists-the-table-a-user-pointer-names.md).
- **A display-list texture loader whose target ORs registers holding 0 into a SetTile word (`move $s5, $zero` ...
  `or $v0, $s5, $fp`), or whose mip loop keeps zero copies of its counter, with a frame 8 bytes larger than ours:** the
  SDK's gDPSetTile clamp fields as locals, `cmt = cms = 0;` set once at the top and `((cmt & 3) << 18)`,
  `((cms & 3) << 8)` written into every `0xF5...` command's word. cse folds them only inside the block that follows the
  set, so a join (the `x < 0x800 ? x : 0x7FF` clamp) and the loop's hoisted invariants keep the registers. Look for a
  matched sibling loader first: its spelling (`G`, `CALC_DXT`, the ternary clamps) was the rest (7532 -> 0 with four
  statement-order grids; decomp-repair `settile_clamp_locals`, docs/learnings/function/texture-loader-settile-clamp-locals.md).
- **SN64 GCC 2.8.1: a loop local stepped by a constant (`y = 0x37; ... y += 0xE` in both arms) whose `li` sits first in
  the preheader where the target has it after loop.c's pointers:** write it as a giv of a zero-based row counter,
  `y = row * 14 + 0x37;` at the top of the body and `row++;` before the counter's step (bivs are reduced newest first),
  60 -> 0; decomp-repair `stepped_constant_row_giv` (docs/learnings/finding/stepped-constant-local-li-first-in-preheader.md).
- **A `move` the target keeps before a value's uses (a count copied for an allocation size), every plain copy merged
  away:** cse2 rewrites a block-local copy's uses to its source and local-alloc ties it; a variable the later loop uses
  (its counter, or a byte offset stepped beside it) lives across blocks and stays apart: `loop_offset_copy_reuse`
  (150 -> 0, docs/learnings/finding/count-copy-kept-by-loop-variable.md).
- **`if (G == 1)` with the load and the constant in each other's registers, three local quantities in the block:**
  local-alloc's fixed three-way exchange lets the short-lived constant win; load `G` into a local in a two-deep
  `do { } while (0)` (`compare_load_weight`, 15 -> 0, docs/learnings/finding/three-quantity-block-constant-outranks-load.md).
- **SN64 GCC 2.8.1: a literal the target loads once, late, in the register reload uses (`li $t6` beside `mflo $t6`), with
  the block's other values one register round:** the original's constant got no register at all. One local per field
  (`r = g = b = a = 0xFF;` as four statements at the entry), each a low-priority global pseudo live across the calls, finds
  the saved registers taken and caller-save unprofitable, so reload rematerialises it (470 -> 82; with the vertices
  written field by field 0). decomp-repair `constant_channel_locals`
  (docs/learnings/function/display-list-channel-constant-locals.md). A leaf has no such path.
- **SN profiles (sn-n64-281, 2.7.2):** `passes.py ... --save DIR` is the one command (see Tool gotchas). By hand it is
  `cppn64.exe -P -undef -nostdinc -D_LANGUAGE_C -D__GNUC__=2` then `cc1n64.exe -quiet <flags> -da FILE.i -o FILE.s`, both under
  wibo; the dumps land beside the `.i` as `FILE.i.lreg` etc. (consoles/n64/sn64.py has the exact commands).

## 3a. The fast tools (use them before writing variants by hand)

- **Read the `levels` line first.** `plain_best.py` judges the saved best at each other -O level. When one is far closer
  (`closer under ... -O1`), the function was built at that level: write plain C from the target (typed records, a real
  `switch`, no fences) and judge it there; do not tune the old best.
- **A claim starts with several sources.** `setup.py` prints the saved best, its plain form (`plain_best.py`:
  decomprepair `scaffold_strip.plain`, fences opened and scaffolding stripped) and the levels of decomprepair
  `clean_rewrite` (`clean_rewrite_structure.c`: m2c's gotos as loops, `if`s, `break`s and returns;
  `clean_rewrite_scaffold.c`: also inline helpers, `__repair_` literals and m2c's deref spelling written out;
  `clean_rewrite.c`: also field views, fences and `scaffold_strip`) with their isolated scores, in
  `/tmp/dd-HOLDER/start/`. When prove_chain stalls on the best, chain from the others. A clean level rarely scores
  below the best (the search tuned the best's spelling) but it is the readable start for a rewrite by hand
  (docs/learnings/experiment/clean-rewrite-start.md).
- **Matched neighbours.** `setup.py` also prints `neighbours.py --slug S --function F`: the closest matched functions
  (callers, callees, the functions beside it in its file, ones reading the same globals, look-alikes) with the start
  of their matching C. Their temporaries, loop shapes and prototypes are the cheapest evidence there is; helpers get
  the same section in their brief. Given the saved best (setup.py passes it) or `--source CAND.c`, it also lists
  matched functions whose assembly holds the *mismatched region's* instruction shape (the same clamp, cursor write
  or helper idiom), with their C around that place: someone already found the C for that idiom.
- **Call signatures: `signatures.py --slug S --function F [CAND.c]`** (`setup.py` prints it for the saved best). Each
  call is checked against the callee's matched C, the header's prototype and (MIPS) the target's call site: an
  argument the callee never takes (kept, and said so, when the target loads its register for the call), a missing one, a narrow return type the header gets wrong, a result the target
  reads that the C ignores (or the reverse), and the function's own parameters against its matched callers. Make
  those edits first: a stray m2c argument moved a display-list builder's cursor sums (55 -> 0 by dropping it) after
  twelve spellings of the code around it compiled identically.
- **Edits that are each worse alone: `prove_chain.py ... --combine 8`.** A stalled step then ranks the non-improving
  children by differing rows, merges pairs and triples of different families (decomprepair `compose`), and judges the
  children of the best three (`--lookahead`). It only combines what the library offers: when it finds nothing, check
  whether each half of your combination is a child at all (`--list`); a missing half is a repair to write (a JSON rule first, step 5), not a
  search to widen (docs/learnings/experiment/combined-step-compose-lookahead.md).
  With `--combine` it also demotes children that leave one more value to global.c than their parent (a block-local
  value given a second death: the dead-end shape of the retired `volatile_rmw_counter_share`); `--no-dead-end` skips
  that check (one diagnostic compile per ranked child).
- **Register rows: `explain_regs.py CAND.c --slug S --function F`.** For each register pair the rows swap it names the
  pseudo in the candidate's register and the one in the target's (refs, live, priority, block-local or global, deaths,
  copy preferences, C lines) and the rule that decided it (a hard conflict, a pseudo allocated first, a lower-priority
  pseudo's preference skipped by find_reg, its own copy preference, local-alloc's block order), then `cause:` lines
  naming the instruction that made each conflict or preference, its kind and C line ("call-argument copy: ... into
  $a1 for the call to helper, argument 2, C line 5"). Read it before reordering declarations; a call-argument cause
  sends you to that call (its arguments, signatures.py), not to the code around it.
- **Many register rows in a large leaf: `alloc_roles.py CAND.c --slug S --function F --whatif 8`.** It reads, for every
  pseudo, the register the target has where ours has the pseudo's (its role), replays global.c's colouring from the greg
  dump (it reproduced 84 of 85 allocnos on a 681-instruction decoder) and names the priority changes that would put the
  misplaced ones in their target registers. An inner loop's temporary shown in a long-lived variable's target register
  was that variable in the original: write it as that variable (decomp-repair `block_temp_role_merge`; 1240 -> 585 on
  the decoder, docs/learnings/function/bit-stream-decoder-frame-slot-and-allocation-simulator.md). Apply role edits
  together and grid their subsets: one at a time they usually score worse.

## 3b. Out of hand-written shapes? Trace the compiler instead of guessing

Three or four structurally different sources landing on the same score (or the same missing/extra instruction) means
the shape is decided by a compiler pass, not by how you spell the C. Stop writing variants and find the pass.

**Invariant spellings mean the cause is elsewhere.** When distinct spellings of one block compile to *identical
instructions* (grid.py and fast_judge.py with several files print a `hint:` line when three do), the compiler
normalises that block: no fourth spelling moves it. Look at what feeds or consumes it instead: the call arguments
next to it (`signatures.py`: a stray argument decided a cursor block twelve spellings could not), values live across
it (`explain_regs.py` `cause:` lines), the matched neighbours' C for the same idiom, and the statements just before
and after it.

**Routine: read the dumps at 20 minutes.** After about 20 minutes on a function whose remaining rows are register or
order rows, run `dumps.py BEST.c --slug S --function F` once before any more spelling search: it prints
explain_regs.py's register pairs with their `cause:` lines, greg's conflicts and preferences, and both schedulers'
orders for the same source. Act on the cause it names (a call argument, a copy, a value live across a call) first.

1. **Dump the compiler's own intermediate code.** The pinned GCC `cc1` is a native binary you can run directly
   (`<toolchains>/gcc-2.7.2-kmc/cc1`; the folder is `~/Library/Application Support/decompnet/toolchains` on macOS,
   `~/.local/share/decompnet/toolchains` on Linux). Run it in a scratch folder on a candidate with the project's flags
   plus dump letters, and read the files it writes beside the source:

   ```bash
   cc1 -quiet -O2 -G0 -mips3 -mgp32 -mfp32 -dr -dj -dl -dg -dL cand.c -o cand.s    # cand.c needs the typedef prelude
   ```
   `cand.c.rtl` (after expansion), `.jump` (after jump optimisation: where a branch was inverted, threaded or a block
   merged), `.cse`, `.loop`, `.greg` (after register allocation), `.sched`/`.dbr` (scheduling, delay slots) are
   the stages. Diff the dump of your best candidate against the dump of a variant that moved the difference: the
   first stage where they differ is the pass that decides it. For the target, you can't dump it, but its
   instructions tell you which stage's output they are (a `li; j` pair in a branch's fall-through is jump-optimiser
   output, an extra move is register allocation, a nop is delay-slot filling).
2. **Read that pass's source.** The compilers here are GNU GCC builds: 2.7.2 is public (`jump.c`, `cse.c`, `loop.c`,
   `local-alloc.c`/`global.c`, `sched.c`, `reorg.c`, `stmt.c`/`expr.c` for how C turns into RTL). Reading the pass
   tells you which *input* it keys on (a label's use count, whether a block is reached by a fall-through, whether
   a constant is a CONST_INT in a register or an operand, a variable's `REG_USERVAR_P`), and that is the C you
   must write. The app installs each free compiler's source with it, in the toolchains folder as `<id>-source`
   (`toolchains.source_for("<compiler>")` gives the path, and `compiler_passes` prints it); IDO, Metrowerks, SN's own
   builds and Visual C++ have none. That one shared folder (macOS `~/Library/Application Support/decompnet/toolchains`,
   Linux `~/.local/share/decompnet/toolchains`) is the only copy: read it there, read-only. Never install a scratch copy;
   if a source you need is missing, say so in your report instead. Don't search the whole filesystem for
   `sched.c`/`loop.c`/`cse.c`.
3. **Turn the finding into a rewrite.** The pass's rule is the permuter's guide: a repair in decomp-repair (a JSON rule
   before a Rust module) that produces the source shape the rule needs (step 5). Record the rule, not only the spelling, in
   a `docs/learnings/` finding ("jump.c inverts `if (x) goto A; goto B;` unless an insn sits between them" is
   reusable; "this function needed `goto`" is not).

4. **Register-only rows: dump priorities, not passes.** `passes.py CAND.c --slug S --function F` prints the allocation
   priority table (refs, live length, priority, register), each pseudo's register preference and both schedulers'
   instruction order with the project's compiler and flags, and where the compiler's source is; compare with the
   target's register order and change uses/live ranges (above, in 3). The raw `-dl -dg` dump is the same thing by hand. To run cc1 by hand, get the `.i` from `preprocess.py CAND.c --slug S --function F -o CAND.i`: it preprocesses exactly as the app does (the function's flags, includes and the project's header) and prints the cc1 command line to add `-dl -dg` to. Never run the bundled `cpp`/`cccp` yourself and never hand-expand macros: GCC 2.7.2's own predefined-macro list is malformed, so the bare program aborts (exit 134) on every file, even `int f(void){return 1;}`; only the `gcc` driver (which passes `-undef` and its own defines) works. `passes.py` does all of it for you. It also lists the hard registers each pseudo is live with (`;; N conflicts:` minus the pseudos): a register missing there is free for it, so a pseudo that lands on another one lost it to a *copy* preference (a plain move to an argument register, global.c `find_reg`; a `subreg`/extend source is only a plain preference and loses to a lower-numbered register: a `u8` result local took `$v0` instead of `$a3` that way). `passes.py --sched-verbose` prints the first scheduler's launch priorities and set-count notes: no patching compiler_diagnostics.py. An empty `.lreg` means cc1 didn't get the
   flag or failed to parse: preprocess with `preprocess.py` first.

**Stuck near 0:** no long blind or random searches. Decode the rows, read the cc1 dumps (`-dl -dg` allocation
priorities and preferences, `-dS -dR` scheduling), and run the recent repair families on the best first.

## 4. Test one repair at a time

1. Name the mismatch and the repair family that could change it. Use the function's saved Deep
   Permuter results to see whether the family already ran and what it emitted.
2. Run that family directly on the saved seed and score only the variants that test the hypothesis.
   Start with a small batch and score serially through one local judge worker. If using MCP
   `try_local_repairs`, pass exactly one family and a small explicit `max_trials`. A call with no
   family selects repairs automatically.
3. Compare the exact diff to the seed. Use `compile_and_diff` to confirm a measured
   improvement or exact candidate. Score ties and regressions in the isolated judge to preserve the
   live claim's compile budget.
   If the family misses the shape or routing skips it, prove the missing behavior with a regression
   and pass the fix on in step 5. When results plateau, read the diff and choose a new hypothesis.

`prove_chain.py --slug S --function F [SOURCE.c] --families a,b|all` applies the best-scoring child of those families
(including the diff-gated ones the Deep Permuter calls with the judge's rows) step by step (bounded: one judge, capped steps, and at most 400 judged variants in the whole run, `--max-judged N` to raise it and 0 to remove it; `--children` is only the batch size; a run the cap stopped says how many were left; `--list` shows which families produce children) and prints
each step's family and score (a step first judges a few children of every family, so a late family's large step is
seen before a small one is taken): the cheap answer to "would the library have reached this from here". When edits are each
worse alone, `--combine 10` merges a stalled step's 10 best children in pairs and triples (off by default: it found
none on three three-edit functions, whose edits ranked far below the 10 best; narrow `--families` first).
The Deep Permuter does the same after its operand pass (`Search.repair_pair_pass`, `app/pair_search.py`: the best 30 children
from different families composed in pairs, judged by a pool of two workers).

Never start or wait on a Deep Permuter run, a sweep, `scripts/scratch_run.py`, or an equivalent broad search,
even for one function, and leave the running jobs' settings alone. Test a repair by calling it directly and scoring
its children with `fast_judge`.

## 5. Teach the permuter (pass it on first, then continue hunting)

For each manual step that moved the score, answer: **could the permuter have done this?**

- Yes, but it didn't: find out why (cap, ordering, budget, a rewrite that never applies to this shape) and fix it.
- No: write the rewrite or the search guide, as a **JSON rule first** (below); anything in Rust or Python has a test that
  fails without it.
  Prove it by running it on the function you just matched: starting from the state *before* your fix, it must reach
  the fix.
- **A new repair is a JSON rule, not a new Rust module.** The library had over 3,000 `src/modules/*.rs` files and
  three rules: each module is compiled, released and pinned, and most are one C shape rewritten as another, which is
  exactly what a rule says. A rule is one file, `rules/<id>.json` in decomp-repair (schema 1: `rules/abs_idiom.json`
  is the worked example, `src/rule_files.rs` and `src/modules/rules.rs` are the schema and engine, and
  `src/decompnet/app/guide/repair-rules.md` here explains each key). What a rule has today:
  - `gate.asm_has`: instructions the target's assembly must contain;
  - up to 8 `sites`, each a multi-line regex on the function body (comments and strings blanked, `@IDENT@` and
    `@INTEGER@` expanded) with named groups and a `replace` template (`{group}`, `{group:strip}`);
  - `where` guards per site: `group_equals_any`, `group_differs`, `declared_type` (integer), `asm_matches`;
  - `prepend_unless_declared` for a prototype, and `children` (`all`: every site in one child, `each`: one per site).
  **A matcher does 1 and 2 only when they change nothing but a file of `rules/`.** Everything else (3, 4, an existing
  Rust module, a fix in the app) goes on the machine's repair list, and you go back to matching:
  ```bash
  scripts/repair_queue.py add --project SLUG --function FUNC --title "one line: the shape and what it becomes" \
      --report REPORT.md --before BEFORE.c --after AFTER.c
  ```
  `REPORT.md` is what the builder starts from, so write what you know: the differing rows, each edit with its score
  alone and together, the compiler profile, the compiler's reason if you found it, the families you checked
  (`families.py`), and what a JSON rule lacks for it. The list keeps its own copies, so your session may end.
  Decide in this order, and say in the PR (or the report) which one applied:
  1. **An existing rule or family nearly does it** (`families.py <words>`, `decomprepair rules list`): extend that
     rule's sites or guards. Do not add a second repair for the same shape.
  2. **It fits a rule as rules are today**: write `rules/<id>.json`, and nothing else (the library's build ships every
     file of `rules/`). Offer steps that only pay off together as one combined child (several sites, `children.all`).
     **Compile nothing and run no cargo test for it**: that is what rules are for. "Checking a rule", below, is all.
  3. **It does not fit, because rules lack something** (a guard that reads a declaration's type other than integer,
     a count of uses, a check on the header or the flags, a site that reads the nearest enclosing block, a template
     that renames a fresh local): **add that one capability to the rule engine**, in `src/modules/rules.rs` and
     `src/rule_files.rs`, then write your repair as a rule that uses it. Name the capability for what it checks or
     writes, not for your function, so the next repair reuses it; build it on the shared parse (`src/index.rs`,
     `csource::find`, `integer_repair_support::view`) rather than a new scan. Keep it additive: schema 1 rules must
     load unchanged, and an unknown key or guard must still be refused with a sentence. Give the engine change its
     own unit tests (the guard accepts, refuses, and its validation sentence), document the key in
     `rules/abs_idiom.json`'s neighbours' style and in `app/guide/repair-rules.md` here, and raise the limits
     (`MAX_SITES`, `MAX_WHERE`) only with a reason.
  4. **Only when the rewrite is a real analysis** (walking blocks or scopes across the whole function, liveness,
     reading the target's code to compute what to write) is a new module right. Before writing one, write down in
     the PR which rule capability you considered and why it cannot carry this; "a regex would be long" is not a
     reason, and "it needs the judge's diff rows" is. A module is then one file, `src/modules/<family>.rs`
     (`REPAIR_META`, `variants`, `dispatch`, a `#[cfg(test)]` test; never a `.py` twin, never the generated table
     by hand).
  **Checking a rule: no cargo build, no cargo test, no warm slot.** Use a `decomprepair` that is already built, in any
  light clone of decomp-repair (`git clone --filter=blob:none`; a `--depth 1` clone
  conflicts when you rebase onto a main that moved) for the branch and the PR:
  ```bash
  # scripts/ is this skill's own folder (the copy you extracted), not the clone or the session worktree
  tool=$(scripts/warm_repair.sh tool)                 # a built binary; a note names any rule of main it is too old for
  "$tool" rules check rules/<id>.json                 # its problems, or ok
  DECOMP_REPAIR_RULES=rules "$tool" run rule:<id> FILE.c --function F --asm TARGET.s   # its children, from the C before your fix
  ```
  **Pass the target's assembly (`--asm`) when the rule reads it** (`gate.asm_has`, `asm_matches`): without it `run`, and
  `propose FILE.c --function F --asm TARGET.s --arch mips --only rule:<id>` alike, find no instructions, print no
  children and exit 0, which looks like a rule that does not fit. Pass the whole `asm/nonmatchings/**/FUNC.s`, never
  `get_assembly`'s answer: that is one page, and sites guarded by the rest are skipped without a word. The listing writes shift amounts in decimal and float
  registers by name (`sll $t6, $t3, 16`, `$ft3`), not as the diff view does (`0x10`): write the guard in its spelling.
  **A changed copy of a rule the binary already ships is not what runs**: the compiled-in rule keeps the id, and your
  file is skipped (`rules check` still says ok; `rules list` says "already used by builtin:..."). When you extend a
  rule, try it from a copy outside `rules/` with a scratch `id` (`<id>_scratch.json`, in a folder of its own named by
  `DECOMP_REPAIR_RULES`), then move the change back into the real file.
  Run it on the C before your fix (the child must be the fix, and `fast_judge` must give it the score you got by hand)
  and on C without the shape (no child). Put both in the PR, say that nothing was compiled, and merge: the library's
  `release` workflow tests every shipped rule before it tags. If `tool` finds no binary recent enough, a matcher
  puts the rule on the repair list with its JSON in the report; a builder builds the binary once in
  a slot (`cargo build --release --bin decomprepair`) and every later rule uses that.
  **An engine change or a module is Rust, so it is compiled and tested**, in a warm slot, one cargo command at a time:
  ```bash
  cargo test --release --test rule_files       # a change to the rule engine
  cargo test --release --lib -- <module>       # a module: its own unit tests
  cargo test --release --test golden           # only when you changed an answer the recorded corpus holds
  ```
  **Never run the whole suite (`cargo test --release` with no `--test NAME` or `--lib`) in a slot**: it compiles the
  library's unit tests and all fifteen integration tests at release level, and seven agents doing that at once held
  the machine at a load of 85 for half an hour. The slots' compiler wrapper refuses it and prints the lines above.
  The library's CI runs the whole suite: the PR's `check` when that workflow is enabled (then `gh pr checks --watch`
  and merge only once it passes; "no checks reported" means it is off, so merge), and always the `release` workflow
  after the merge, which tests everything before it tags. A release run that fails on your merge is yours to fix.
  **`propose` without `--only` runs no JSON rules, and leaves some registered modules out too** (`byte_sign_test`,
  `float_local_merge`), so it can make an existing rule or family look missing: look for one with
  `decomprepair rules list` and try it with `--only rule:<id>`. For a Rust module, `--only` takes the module's name, not the family's: an unknown
  name proposes nothing and says nothing, so 0 children there is no evidence that a step is missing.
  A rule is registered as `rule:<id>` and its families are ordinary
  families: `prove_chain.py --families <family>` and `decomprepair propose ... --only <family>` run it like a
  module's. A change that alters an answer the golden corpus records is deliberate: regenerate those lines as
  `tests/golden/README.md` says. The app discovers shipped rules and `REPAIR_META` modules alike through the
  library's registry and `app/library_registry.py` (draft pass, Deep Permuter beam, local lane, agent family list),
  so **there is no app wiring to write**.
  To try a rule in the running app before the library ships it, save it with the MCP tool `add_repair_rule(function,
  rule)`: it goes to that home's rule folder and is kept only if it makes a child on the function. That is a trial,
  not the deliverable: the rule still lands in decomp-repair's `rules/`, so every install gets it.

### Building a queued repair (builders, not matchers)

A builder is an agent of its own, started by a coordinator or the user, with no matching session. One request at a time:

1. `scripts/repair_queue.py take <your name>` gives the oldest request, or exits 75 when none waits: then stop, don't
   wait. `list` shows them all; when one missing rule capability would answer several, `take <your name> ID` those too.
2. Check decomp-repair's main first (`families.py`, `decomprepair rules list`): a family that has it already ends the
   request (`drop ID --why "..."`).
3. Build it in the order above. Only a change that touches Rust claims a slot (`warm_repair.sh claim`, which queues). To score
   a child, open a session that claims nothing (`setup.py SLUG --no-claim`) and use its `fast_judge.py`; a request comes
   from a function that is usually matched by now, so never submit to the app.
4. Prove it on the request's `before` C, run the targets the change touches, merge the PR, `warm_repair.sh release`, then
   `repair_queue.py done ID --pr URL`. If you must stop, `back ID` puts it back.

### Batch mode (matching N functions per batch, e.g. 10)

When the user asks to match a batch of open functions that survived the Deep Permuter:
1. **Select & verify locally first:** Query open functions from the project DB strictly with `?mode=ro` (lowest saved
   score first, skipping jump tables if the local linker stubs ROM reads). Compile and link each candidate locally
   (`compile_source` + `link` with the exact compiler/flags) until all N functions verify `exact == True` (`score == 0`).
2. **Present the batch + proposed repairs:** Show a concise table of all N verified matches (before -> after
   score and key insight) plus the 3-5 reusable `decomp-repair` repairs they teach (each marked rule, rule plus engine capability, or module with its reason), and wait for user approval
   if requested.
3. **Land repairs in one PR:** Add all new JSON rules in a single `decomp-repair` PR and merge it; a repair that needs Rust goes on the repair list (step 5). Don't wait
   for the release or bump the pin: a running app takes JSON rules its engine reads from the release by itself; the user
   moves the pin later for engine changes and modules; name the families that need that in your report.
4. **Batch-submit to the running app:** Start one lightweight holder (`setup.py <slug> <first_func> --no-sync --holder batch-sub`),
   loop `mcp.py <holder> claim_function` + `mcp.py <holder> suggest` (with the exact `compiler`, `flags`, and `source`)
   for all N functions, then `setup.py stop <holder>` and remove any temporary worktrees.
- **Label compiler explanations not confirmed in the compiler source as hypotheses**, in docstrings and docs.
- Test the specific repair on the saved source and, when relevant, the draft. The saved source can
  spell the same operation differently from m2c. Add a unit test, verify that the permuter lane
  offers the candidate, and use the exact judge to measure it. After merging, check the live verdict
  with `get_function(section="summary")`. Describe the isolated evidence in the PR.
- Record the evidence as its own file: `python tools/learnings.py new function|finding|experiment NAME --compiler "..."`
  (`docs/learnings/`; never append to `docs/COMPILER_MATCHING_LEARNINGS.md`, whose shared edits made PRs conflict): exact
  compiler and flags, the source change, the measured before/after, and failed experiments. Say which are controlled
  results and which are one function.
- A change here needs its PR (AGENTS.md): branch `<type>/<name>`, test, `uv run ruff check`, merged after creation.
  Say in the PR which features you ran and how. **Never tag the library or bump its pin yourself.** Merge the library PR
  (CI runs the whole test suite; you ran only your change's targets), with no version bump and no tag; its release workflow tags the merge. **Then you are done with it: don't wait for the
  release and don't run `tools/pin_library.sh`** (release runs cancel each other when several agents merge, and agents
  sat idle waiting); the user moves the pin later, so name the family that still needs pinning in your report. Once
  the pin is on origin/main the app runs the rule or module by itself
  (`git fetch -q origin && git show origin/main:pyproject.toml | grep decomprepair`). Run the module in the app's own
  paths from your worktree after `setup.py sync`. While CI runs, keep the next independent local experiment ready
  without changing a worktree used by an active judge. A run's "No module named decomprepair.<x>" means the pinned
  release predates your module.
- After the first 0, read `get_function(section="summary")` again and verify the function is recorded as matched
  with a best score of 0. If it still shows open, check the compile result before resubmitting.

Step 5 is merged *before* you continue hunting, not saved for the end. If you still cannot match the function
afterwards, leave its note with the evidenced blocker.

## 5b. Mistakes this method has already made (each cost a run or an hour)

- **Decode the target's own assembly before writing shapes.** The project's `asm/nonmatchings/**/FUNC.s` has the
  offsets and delay slots; the short mismatch summary may omit them. Reading delay slots (`bnez` with `li` in its slot, a `j` whose
  slot is the other path's value) gave the branch *polarity* in minutes after an hour of spelling variants that all
  had it backwards. Do this in step 1 whenever the diff is a layout difference, not only when stuck.
- **A search's own scaffolding is part of the diff.** `__repair_constant`-style locals and `s8 *` stores of constants
  above 0x7F (`li -1`, not `li 0xff`) look like m2c output and are not the game's: write literals, `u8` stores.
- **Never `git stash`, `git checkout` or `uv run` in a worktree whose venv a run uses.** `uv run` re-syncs the
  environment to whatever `pyproject.toml` says at that moment: a stash that reverted the pin silently downgraded
  the library, and a run failed at its first step with "No module named". Run `python -c "import decomprepair.<your module>"` in the run's own interpreter before starting.
  Resolve merge conflicts in a separate `--detach` worktree, not the one a run is using; never remove that worktree.
- **Merges and rebases: grep every changed file for conflict markers (`<<<<<<<`, `=======`, `>>>>>>>`) before
  committing AND before pushing**, and never merge a PR whose diff contains them.
- **Other sessions share the machine.** The scratch port and the library's `main` move under you. Use a free
  `--port`; kill a run by its pid, never `pkill -f` on a script name (it kills other sessions' runs and any monitoring commands whose command lines contain the name).
- **The app you judge through can disappear** (the user quits it). Don't start one. Score locally with
  `compile_snippet.py` (it needs the file's own typedefs: `f32` is not in its prelude) against the project's
  `asm/nonmatchings` file; a candidate that scores the same as a known-exact source is exact. Judge in the app when
  it is back.
- **One manual step is often several permuter gaps.** Here the match needed three changes at once (sink, literal, `u8`);
  each alone left the score unchanged or worse, so a one-step-at-a-time search cannot see them. The rewrite should
  emit the whole combination as one child, and its test should assert the combination, not the parts.
- **The saved function can omit the project's typedefs** (`u8`, `f32`, its structs). Fed to
  `fast_judge.py` or `compile_snippet.py` as is, it fails to parse and the score comes back `None` (looks like "no
  verdict", not an error). Build one header once (typedefs plus the externs) and prepend it to every candidate; and
  test scores with `is None`, never `score or BIG`, which turns an exact 0 into a failure.
- **`fast_judge.Judge` needs the target bytes**. If you use it on a ROM project, read the function's offset,
  size and address from the read-only project metadata and slice the ROM in place. Use the MCP judge when
  that local metadata is unavailable.
- **Check what already exists before writing a rewrite.** `passthrough_argument` already did the argument fix and
  `symbol_width_repairs` was one regex away from the cast fix; ten minutes of grep over the library's docstrings
  found both. `families.py <words>` is that grep (family, module, purpose, one line each, from the installed library); run
the existing families on the saved best first (`prove_chain.py --list`): what they don't produce is the gap.

- **Edit the best, keep an edit list, and score each row** (edit, score alone, score combined). It worked: the
  180 -> 0 table above came straight from it, and it showed which edits only help together (guard on the counter
  alone went 60 -> 193). Sharpen it: when an edit makes it worse, keep it in the list and test it again after each
  later edit, rather than dropping it; and say for each row which compiler fact it changes (addressing, a priority,
  the frame), so the rewrite you write in step 5 emits the whole set as one child.
- **zsh doesn't word-split `$VAR`**: a `for f in $FILES` or a flag string in a variable passes one argument. Wrap the
  judge in a shell function (`fj(){ ... "$@"; }`) or a small Python driver that keeps one `fast_judge.Judge` open.
- **m2c reuses one variable name for unrelated values** (a counter later holding a call's result). That ties their
  registers together; split the name before reading any register diff.

## 5c. Handing off (only by the clock, never early)

**The strongest model never hands off.** The clock exists so a weaker model (Sonnet) passes a stalled near-match
to a stronger one (Opus). An Opus agent would only hand off to another Opus, so it doesn't: it never waits for the
clock and never stops to hand off. Out of ideas, it goes back to step 1 with a new angle (another compiler profile
through a `compiler_experiments` trial, the pass that decides the rows, grids over combined edits). The one exception is its own
context running low: then it writes the note with `handoff.py` so the next agent starts from its evidence.

Persistence is the default: a near-match nobody finishes is worth more than three abandoned ones. A hand-off is allowed
only when `clock.py <holder>` (or `clock.py --slug S --function F --agent NAME --since T`) prints **"hand-off allowed"**:
at least 45 minutes on the function **and** 45 minutes since your last improvement, read from the app's attempt history,
not judged by you. Submit every new best to the app (`setup.py try <holder> CAND.c`) as soon as `fast_judge` finds it, or the clock
can't see it. Before that verdict, or while the score still improves, keep going (step 1 again: read the diff). Even
with the verdict, hand off only when you are near 0 and stuck on the last rows, or can state the stall precisely
(a compiler behaviour with no known source shape); a run that is still learning keeps working.

A near-match under about 60 that stalls is exactly what to hand off when the clock allows: the coordinator gives it
to a stronger model, which needs your evidence, not your conclusions. Don't keep it for hours past the clock.

To hand off:
1. Write the note and release in one command (it makes `add_note` and `release_function` with every argument they
   need, claim token included, then `setup.py release`):
   ```bash
   handoff.py <holder> --source BEST.c --tried "dropped the index cast: 45" --tried "cursor temp: 40" ... \
       --findings "sched2 keeps the load first; greg: pseudo 80 prefers $a1"
   ```
   The note carries the best score, the remaining differing rows, the register pairs and `cause:` lines from
   explain_regs.py, every `--tried` approach with its score (one per approach: all of them, failed ones included),
   your findings and the source's path. `--dry-run` prints it without calling anything; check it reads complete.
2. Merge any JSON rule it produced and put its other repairs on the repair list (step 5), as on a match.
3. `setup.py stop <holder>`.
4. Report **"handed off"**, with the clock's line, the best score and the note's summary, so a stronger agent resumes
   from the history.

## 6. Finishing (the goal is met)

Confirm these results before reporting success.

- the app records the function as matched with a best score of 0 (`get_function(section="summary")`), and
  `judge.py diff` re-read shows "matched best 0";
- the `docs/learnings/` entry is written (step 5; skipped until reminded in one run); and
- each repair from step 5 is merged as a JSON rule or on the repair list (`repair_queue.py list`), and your final message gives the before/after
  evidence. Do not run `scratch_run.py`; the user tests the repair in their app.

A long search with no new idea is not progress, and not a stopping point: when the score stops moving, go back to
step 1 and read the diff again before spending more compiles.

Release any remaining claim through MCP, then `setup.py stop <holder>` (it removes the worktree, venv and scratch folder
of the session). Remove any other worktree, clone, scratch folder and private venv you made, and
never write game-derived source under `~/Documents` (scratch in `/tmp`). Then report the score, what matched the
function, every PR number and repair request, any per-function profile change, any scaffolding the match relies on, and any remaining
permuter gaps.
