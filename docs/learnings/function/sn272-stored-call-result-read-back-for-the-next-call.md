---
title: A call's result stored into a field and read back for the next call, behind a fence and the wrong compiler
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction N64 list append: it checks a table slot, walks to the end of the slot's list, and fills either a new node
or the slot itself, storing a checksum call's result and passing the same value to a debug print. The project's
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` stopped at 80 after 56 attempts. The remaining rows: `lui; addiu` of the
table in `$a1` instead of `$v1`, and `move $a1, $v0; sw $a1, 0xc($s0)` where the target stores first
(`sw $v0, 0xc($s0); move $a1, $v0`). It is exact under `sn-n64-272-0006` (and `-0004`) with three edits.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge, each edit made on the saved best:

| edits | kmc | sn-n64-272-0006 |
| --- | --- | --- |
| saved best: `t = sum(a, n); node->sum = t; node->next = 0; do { log(s, t); } while (0);` | 80 | 200 |
| the `do { } while (0)` fence opened | 215 | 215 |
| `node->sum = sum(a, n);` and `log(s, node->sum)`, in the fence | 360 | 180 |
| `log(s, node->sum)` alone, fence opened, `t` kept | - | 10 |
| all three | 200 | 0 |

The last row under KMC is one instruction: `lw $a1, 0xc($s0)` where the target has `move $a1, $v0`. KMC reads the field
again after the store of zero to another field of the node, and the SN builds know its value is still in `$v0`. So one
`lw` for a `move` after a source that reads a stored field back is a sign of the sibling compiler, not of a wrong source.
The app recorded the match through a `compiler_experiments` trial applied with `suggest`, for this function only.

decomp-repair's `stored_field_call_argument` had the read but stopped at the fence's brace and never dropped the
local. It now offers the whole rewrite as its first child (200 -> 0 from the saved best in one step under
`sn-n64-272-0006`).

Failed experiments that would otherwise be repeated:

- Under KMC: the result in a local, in a block local, or assigned inside the next call's argument: 260 to 280 (`sw` after the
  `move`; 12 spellings, two scores). A local of its own for the table address: 120 fenced, 260 unfenced.
- Under `sn-n64-272-0001` the exact source is 200, as under KMC: the 0001 build reads the field again too.
- `t` had held the table's address earlier in the function. Keeping it for the result as well costs two register rows (10).

What is controlled evidence and what is one function:

One function. The table is controlled (one edit or one compiler changed at a time). SN's compiler source is not public, so
that its cse keeps the stored value across the second store is read from the output, a hypothesis about the pass.
