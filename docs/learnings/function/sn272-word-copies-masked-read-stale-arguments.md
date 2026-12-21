---
title: A pointer cleared with a copy of a counter's zero means the counter and its flag are halfwords
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

## Symptom

A 41-instruction N64 list check: it walks two linked lists, compares each node's back link with the node before it and
prints a message when one is wrong. The best stood at 130 after 46 attempts under its own profile (build 0004 at `-O1`)
and at 10 under build 0006 at `-O2`, with two register rows, one before each loop:

```
TARGET                      OURS
move $a2, $zero             move $a2, $zero      flag = 0
move $a1, $a2               move $a1, $a2        count = 0
move $a0, $zero             move $a0, $a1        prev = NULL
```

The flag's tests are `andi $v0, $a2, 0xffff`, and `$a1`/`$a2` still hold the count and the flag at the first print, where
the target sets only `$a0`.

## Source change and measured result

```c
/* 10 */                                      /* 0 */
s32 count;                                    u16 count;
s32 bad;                                      u16 bad;
...                                           ...
if (bad & 0xFFFF) {                           if (bad) {
    print(MSG, count, bad);                       print(MSG);
}                                             }
```

Isolated judge, from the saved best:

| edit | 0004 `-O1` (the function's own) | 0004 `-O2` | 0006 `-O2` |
| --- | --- | --- | --- |
| saved best | 130 | 275 | 10 |
| arguments dropped | 130 | 295 | 10 |
| both locals `u16`, arguments kept | 290 | 440 | 170 |
| both locals `u16`, arguments dropped | 120 | 290 | **0** |
| both locals `s16`, masks kept, arguments dropped | 120 | 290 | **0** |

Only the flag `u16` (count `s32`), arguments dropped: 10 under 0006. The app recorded 0 with the profile set for this
function only.

## Why (read from the RTL dumps)

The three zeros are `(const_int 0)` sets in every dump up to `.lreg`, in both versions. In `.greg`, after reload, the
later ones read a hard register that already holds the value: `$a1` from `$a2`, and with word locals `$a0` from `$a1`.
The substitution follows the mode: with halfword locals the first two sets are `HImode`, so they still share one zero
(`move $a1, $a2` is in the target), and the pointer's `SImode` zero stays a constant. (Hypothesis, SN publishes no
source for this build: it is the hard-register cse after reload that later GCCs call `reload_cse_regs`.) That is also why
both locals must change: one word among them leaves an `SImode` zero to copy.

A halfword passed to an unprototyped or variadic function is converted first, so the arguments m2c read out of the stale
`$a1`/`$a2` cost an `andi $a1, $a1, 0xffff` each. The target has none: they were never arguments (and the message has
no conversion for them).

The symptom to look for: `move $aN, $zero` in the target where ours copies a register that holds zero. The variable
whose zero ours copies has another width in the source.

## Failed experiments

- `count = bad = 0;`, `count = bad;`, `prev` cleared first or inside the guard: 10, 10, 20 and 655 (notes of earlier
  agents). No order or spelling of the zeros gets a second `SImode` zero.

## Automation and scope

decomp-repair family `masked_copy_web_narrow` (#3839) retypes locals joined by plain copies together and drops the call arguments
whose registers the target never sets, in one child: 10 -> 0. None of the 984 children the pinned library offered for
the 10 improved it: `masked_reads_narrow` and `masked_read_local_narrow` take one local at a time and decline a plain
copy and an unmasked argument. Evidence is one function.
