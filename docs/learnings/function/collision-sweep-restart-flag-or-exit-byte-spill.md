---
title: collision sweep from 87987 to 0 under -O1 (restart flag, or-exit, byte spill slot)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An 884-instruction N64 collision sweep (KMC GCC 2.7.2): it pushes a segment's end point out of every triangle of an
object's collision model it crosses and restarts the entry scan after each push, then records whether the end point
lies in the model's box. The saved best (87987) was an empty stub under the project's `-O2`. The brief's two compiler
checks were right: the prologue stores every saved register before copying the parameters (no second scheduler) and
11 of 12 matched neighbours, including a sibling sweep with the same globals, were built with `-O1`. Exact under
`-G0 -mips3 -mgp32 -mfp32 -O1`, applied for this function only with `compiler_experiments` + `suggest(trial_id)`.

The source change, and the measured result before and after (scores, the judge used):

Plain C in the matched sibling's style, judged with `fast_judge.py --toolchain gcc-2.7.2-kmc --replace-flags=...-O1`:
14905. Then, one edit at a time:

1. `restart: again = 1; while (again) { again = 0; .. goto restart; }` -> `again = 1; restart: while (again) { ..
   again = 1; goto restart; }` (14905 -> 5450 together with step 3's first form). The target's `j` lands on
   `li; sb; lbu; beqz`: the flag's test after its set is not folded, so the label is a join below the set; jump2
   cross-jumps the copies before each `goto` back into the one above the label. Alone on the final source: 6614 -> 0.
   decomp-repair `restart_flag_label_sink`.
2. A real layout fix (`Result` had an `f32` at 4 before x/y/z), `extern const f64` for the hoisted 0.1, and the
   plane offset as its own statement: 5450 -> 1649.
3. The entry kind read once into a `u8 id` (1649 -> 1514) and `if (!all && (id == 1 || id == 3)) continue;` as
   `if (!all) { if (id == 1) continue; if (id == 3) continue; }` (1514 -> 254). fold merges the two equality tests
   on a simple operand into a setcc `|` whatever the spelling; the target branches on each. decomp-repair
   `or_exit_split` (1260 -> 0 alone on the final source).
4. The `u8 again` declaration moved above the `Mesh *` pointer: spilled values take frame slots in declaration
   order (254 -> 245; 9 -> 0 alone). `spill_declaration_order` swaps word/halfword locals only; decomp-repair
   `byte_spill_declaration_order`.
5. The rodata doubles and the debug string as literals (`0.1`, `1.0 / len`, `depth + 1.0`,
   `"### l=0 Error! ###\n"`): 245 -> 135 (the library's `double_literal_global` finds the 0.1).
6. One `scale` local for `1.0 / len` and then the plane offset `-(n . p0)`, as the sibling does: 135 -> 0 (the
   library's `float_local_merge` finds it).

Failed experiments that would otherwise be repeated:

`if (e->id != 2 && (all || (e->id != 1 && e->id != 3)))` and `!(all || ...)` both give the setcc run (1649); the
literal-free `extern f64` doubles leave the 0.1 unhoisted.

What is controlled evidence and what is one function:

One function. Each library family was run on the matched source with only its step undone and reaches 0 there.
