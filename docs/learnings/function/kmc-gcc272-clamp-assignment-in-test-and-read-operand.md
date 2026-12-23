---
title: Clamps as an assignment in the test, a clamp over a memory read, and a spilled signed byte parameter (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's per-player engine-sound update, 431 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`.
A loop over the players with every saved register in use (`$s0..$s7`, `$fp`), so both parameters live in spill slots
(`sh $a0, 0x16($sp)`, `sb $a1, 0x1F($sp)`) and a hoisted constant (0x380) is rematerialised by reload (`addiu $a3, $zero,
0x380` before each use). Three clamp shapes: `speed >> 10` limited to 0x150 into a global halfword pair (stores in each arm
through an address register hoisted out of the loop, `sh $a0, 0($s7)` / `sh $v0, 0($s7)`, with `move $a0, $v0` copying the
shifted value before `slti`), `abs(x)` held between 0x1FF and 0x3FF into a record (one store at the join, the record's index
computed before the tests), and `speed >> 8` limited to 0x380, whose copy is read again by a later `< 3` test.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`). Edits in order:

| edit | score |
|---|---|
| saved best (m2c draft) | 23333 |
| typed rewrite from the target: records for the racer, the lead-slot table and the sound slots; a `for`; callees with their matched arities | 12546 |
| each clamp a conditional expression stored into the global or record (`L = (v > K) ? K : v;`, `s32 v`) | 5805 |
| `u16 speed` (an HImode local: the float conversion goes through `$v1` then `move $s3`, and every use is `andi 0xFFFF`) | 5580 |
| one `s16 v` for the clamped values, the abs clamp nested as `(t < A) ? A : ((t > B) ? B : t)` | 5425 |
| the abs clamp written over the read itself, `rec.b = (abs(p->x) < 0x1FF) ? 0x1FF : ((abs(p->x) > 0x3FF) ? 0x3FF : abs(p->x));` | 1535 |
| `s8` second parameter (its reload is `lbu $a3, 0x1F($sp); sll $v0, $a3, 24`) | 1430 |
| `L = ((v = speed >> 10) > 0x150) ? 0x150 : v;` with `s16 v` (and the same for `>> 8` / 0x380) | 0 |

Why, from the GCC 2.7.2 source (fold-const.c, expr.c):
- `(v > K) ? K : v` on an `s16` local folds (after the operand swap) to `MIN_EXPR`, which `expand_expr` computes into a
  register and stores once. On an `s32` local the conversion to `short` is pushed into the arms instead and the
  COND_EXPR stores into the MEM in each arm, which takes the address into a register (the loop then hoists it), but with
  no narrow copy. With the assignment inside the test the compared operand is no longer the arm's operand, so there is
  no MIN fold, the arms store `v` (an HImode copy) and combine compares the unextended shift: exactly the target.
- A COND_EXPR whose condition reads memory is not `safe_from_p` the MEM it is stored to, so it gets a register
  temporary and one store at the join, and `expand_assignment` has already computed the store's address. Over a local
  the arms store straight into the MEM and the address is computed after.
- The sign rule is a hypothesis: a spilled narrow parameter is reloaded with a zero-extending load whatever its sign, and
  only the signed type is then shifted for its test (`lhu; sll 16` for the `s16` first parameter as well).

Failed experiments that would otherwise be repeated:

- `s16` locals with `(v > K) ? K : v`, `(v < K + 1) ? v : K`, `(v >= K + 1) ? K : v`, `? (s16) K : v`: all fold to MIN (one
  store through a register, address not hoisted): 11955-12180.
- `if (v > K) { L = K; } else { L = v; }` with `s16 v`: the copy is right but the stores use `%lo` directly (no address
  register): 8085-8710.
- The clamp over the expression twice without a local (`(speed >> 10 > K) ? K : speed >> 10`): `sltiu` (unsigned
  compare): 6195.
- A grid of 39 type/form combinations for the three clamps on the 5805 source: none better.
- `prove_chain` from the plain `v = E; L = (v > K) ? K : v;` source reached 1440 (it widened `v` to int); from the abs
  clamp over a local, 1640 (an `__repair_inline` helper). No family changed `u8` to `s8` (105 stayed 105).

What is controlled evidence and what is one function:

One function. The three steps are now decomp-repair rules `narrow_clamp_assignment_in_test`,
`clamp_read_operand_inline` and `spilled_narrow_param_signed` (decomp-repair #5003); each rule's child from the C before
its step is the matched source. The `u16` local step is the library's `cast_reads_narrow` (235 -> 0).
