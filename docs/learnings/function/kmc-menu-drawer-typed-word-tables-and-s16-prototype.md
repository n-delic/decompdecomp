---
title: m2c's unknown-size word tables are typed rows, and a narrowed call argument is the callee's s16 parameter
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 519-instruction N64 menu drawer (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It draws a title pair and a list of
32-byte records, centring each string with a helper that takes the centre as its second argument. The saved best was
m2c's draft at 3887 after 39 permuter attempts. m2c had declared the page-indexed string tables `extern M2C_UNK D;` and
read them as `*(s32 *)((u8 *)&D + (gMenuPage * 8))`. It read a halfword index table as a word, cached `nextMenuState`
in a local across calls, passed stray fourth arguments, and added byte offsets to an `s32 *` record pointer. A search
had also left a narrowed copy of the centre, `__repair_narrow_temp_x = (s16) x;`, for the helper's argument.

The source change, and the measured result before and after (scores, the judge used):

A clean rewrite in the style of the matched neighbour scored 292 at once (app judge, `fast_judge.py`). The neighbour is
the drawer just before it, with `s32 T[][2]` tables, `getCenteredTextX(s32, s16)` and ternaries for the colour selects.
Two more edits made it 0: the tag buffer sized 16 (the record's 4-byte tag is copied into it; one byte or 8 bytes leave
the frame at 0x98 instead of 0xA0), and `y = 0x5A;` after the call it precedes (it fills the `jal`'s slot;
`statement_sink_past_call`).

From the draft, each edit was measured alone and with the others. Ten edits, two of them alternatives:
- typed tables: `extern s32 D[][2];` read as `D[gMenuPage][0]`, and `s32 D[]` as `D[gMenuPage]`. Missing from the
  library until decomp-repair #4465, `m2c_unknown_word_table_rows`: 947 -> 0 from the state with every other edit.
  Only one of eleven tables mattered, the one a block reads twice. Under the cast form, KMC keeps its address in a
  saved register (`lui/addiu $s0` and a 0xC8 frame); the declared array gives `lui; addu; lw %lo` at each read.
- the centre helper's prototype `(s32, s16)`, the copy and casts dropped. The target shows it as `jal f; sra $a1, $s6,
  16` inside the loop and no extension outside, where combine knows the value fits. Missing from the library until
  #4465, `callee_s16_param_sra_narrow`: the prototype alone is 765 -> 500, then `reread_temporary_inline` 0.
- already in the library: `pointer_byte_offset` (`(u8 *) rec + 0xE`, one site per step), `callee_arity_trim` (stray
  arguments), `indexed_symbol_records` (the halfword index table), `symbol_arg_local_inline` (reread the global),
  `statement_sink_past_call`. The frame closes either with a `for` loop instead of m2c's `if (n > 0) do { } while`
  (KMC's pre-test loop keeps 8 more bytes), or with the 16-byte buffer. The library reaches 0 from either state
  another way (`index_2d_flatten`, `late_constant_local`).

Failed experiments that would otherwise be repeated:

- `((s32 *) &D)[i]`, `((s32 (*)[2]) &D)[i][0]`, a flat `D[i * 2]` on `extern M2C_UNK D[];`, and the externs retyped as
  arrays with the cast reads left: all 947, the same as the draft. Only the two-dimensional declared table works.
- `(s16) x` at every call with the prototype left `(s32, s32)`: 65 (a `move $s0, $fp` out of place). The callee's own
  matched C takes `(s32, s32)`, so the prototype evidence is the callers' (the matched neighbour) and the `sra`.
- dropping m2c's narrowed copy without the prototype: 1432, worse than the draft.

What is controlled evidence and what is one function:

One function, judged by the app. The table finding is controlled: each table was typed alone, and only the twice-read
one moved the score (947 -> 22). The pre-test loop's 8 frame bytes repeat an earlier observation (SKILL.md, "Frame size").
