---
title: A register copied just before its use is a field read back after another store (reload_cse), not a local
kind: finding
compiler: sn-n64-272-0004 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

## Symptom

An 82-instruction N64 free-list allocator: a loop looks for a block that holds `[start, start + size)`, takes two
records and stores the sum `start + size` into two fields of the second. The best stood at 70 after 39 attempts, with
the frame and every opcode right and one `move` in the wrong place:

```
target                                  ours
addu $s3, $s4, $s1                      addu $s3, $s4, $s1
                                        move $a0, $s3         (before the loop)
sltu $v0, $v0, $s3   (loop's test)      sltu $v0, $v0, $a0
sw   $s3, 8($s1)                        sw   $s3, 8($s1)
sw   $s3, 0xc($s1)                      sw   $s3, 0xc($s1)
move $a0, $s3
subu $v0, $v0, $a0                      subu $v0, $v0, $s3
```

## Source change and measured result

```c
/* 70 */ end = start + size;  do { if (... >= (start + size)) { ... b->at = end; b->cur = end; b->len = r->at + r->len - end;
/*  0 */                           if (... >= end)            { ... b->at = end; b->cur = end; b->len = r->at + r->len - b->at;
```

| edit | score |
|---|---|
| the loop's test reads the local | 105 |
| the subtraction reads `b->at` back | 105 |
| both | 0 |
| both, but reading `b->cur` (the field stored last) | 105 |

Scores from the isolated judge; the app recorded 0 for a clean version with the sum written out everywhere and the
same read-back (105 without the read-back).

## Why (read from the `-da` dumps and the compiler's source)

- `b->cur`, the last store: cse still knows the field holds the sum's register, so the read becomes that register and
  no instruction is left (`subu` with `$s3`).
- `b->at`: the store to `b->cur` is a store through a varying address, and cse.c's `invalidate_memory` then drops what
  it knew about the other fields. The load stays through every dump up to `.lreg`, with a pseudo of its own.
- After register allocation the load has become `move $a0, $s3` in `.greg`. reload1.c's `reload_cse_regs` does that: a
  load of memory a hard register is known to equal becomes a move from it.
- The other half: the sum spelled out again in the loop's test is a second value moved out of the loop, with a register
  and a `move` of its own before the loop.

So a `move` from a saved register to a scratch one, used by the next instructions as an ordinary operand, says the source
read a field (or global) back that was stored from that register with **another store in between**. Read back the field
stored earlier, not the last one.

## What failed

A separate local for the sum inside the block, the sum written out at every use, `>= end` alone, casts on the operand,
`-O1` rewrites (1443 and worse) and the subtraction split in two (818): none leaves the copy in the block. Seven clean
spellings, the read-back of the last-stored field among them, compile to identical code (105).

## Repair

decomp-repair `stored_sum_readback` offers both edits as one child, each half alone, and the read-back of a stored sum
that has no local. From the old best, from its form with the local written out, and from two clean rewrites its first
child scores 0. None of the 847 children the library offered before held either half. One function so far.
