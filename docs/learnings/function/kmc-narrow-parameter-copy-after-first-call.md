---
title: A narrow parameter's int copy made after the first call, read by the loop; the tail keeps the parameter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction N64 sound-voice starter, `void f(s16 arg0)`, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's
own profile, unchanged). It calls a level lookup with `arg0`, loops twice over a voice's two slots (a call, a call whose
result goes to an `s16` global, a table read, a guarded call) and ends by storing `-1` to that global, `-1.0f` to a float
global and `1` to `D[arg0]`. The target extends `arg0` once (`sll; sra` into `$s0`, also the first call's `$a2`), keeps the
raw register in `$s5` for the tail (which extends it again, `sll 16; sra 14`), and right after the first `jal` copies the
extension into another saved register (`move $s1, $zero; move $s2, $s0`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker (`fast_judge.py`), confirmed with `compile_and_diff`: saved best 987 -> 870 -> 215 -> 0.

```c
sfxLookupLevels(&sp10, &sp14, arg0);
i = 0;
v = arg0;                 /* s32 v: after the call, after the counter's start */
b = gVoiceSoundBase;      /* the table base in a local */
p = &b[v];
for (; i < 2; i++) {
    func_8005629C(&D_80058190, i + (*p - 1) * 2, v);
    t = func_800564B0(i, sp14, sp10);     /* held until the table entry is read */
    id = D_80058220[*p * 2 + i];
    gSfxVolumeOverride = t;
    if (id != -1) {
        func_800555BC(id, 0);
    }
}
gSfxVolumeOverride = -1;
D_80058190 = -1.0f;
D_8014FD44[arg0] = 1;     /* the parameter, not v */
```

All 16 combinations of four edits on a clean rewrite add up (each helps alone): copy after the call 1430 -> 635, held call
result -150, tail order -270, table base local -215, all four 0. On the library's own chain from the m2c best the copy is
705 -> 120; written at the top instead (what `loop_params_entry_copy` does) it is 520, and with the tail read through the
copy too 1072.

The m2c best also called `func_800564B0(arg0, var_s1, sp14, sp10)`: the callee takes three, and the target's `$a0` is the
counter, so the stray argument is the leading `arg0`. `signatures.py` suggests dropping `sp10` (686 where dropping `arg0`
gives 120), and `call_arity`/`target_call_arity` only drop trailing arguments.

Failed experiments that would otherwise be repeated:

- Any order of the four local declarations: identical code (48 of 144 grid candidates compiled the same).
- `p = gVoiceSoundBase + v`, byte casts of the sum, `&gVoiceSoundBase[(u32) v]`: 215; only `b = gVoiceSoundBase; p = &b[v];`
  puts the shift in `$v0` and the base in `$v1` (0). `p = (s32 *)((s32) gVoiceSoundBase + (v << 2))` gave 60.
- From the m2c-shaped tail, `*((s32 *)((s8 *)D + ((s32) (arg0 << 0x10) >> 0xE))) = 1` after a fenced pair: every unfenced
  order 270 or worse, the subscript alone 120, subscript and unfenced together 0.

What is controlled evidence and what is one function:

One function. Library: decomp-repair #4232 (`narrow_shift_table_index` reads the base-first sum), #4233
(`void_address_fence_strip`, `call_result_store_after_next`); the copy after the first call and the leading stray argument
are repair-list request 1797923240-d9c5.
