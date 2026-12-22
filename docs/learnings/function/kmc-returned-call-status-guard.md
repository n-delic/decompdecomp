---
title: A stored call status the target branches to the epilogue on is the function's return value (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 69-instruction N64 controller-pak save-slot delete: `osPfsFileState(pfs, fileNo, &states[fileNo])`, its status
stored to a byte table and tested, then `osPfsDeleteFile(...)`, its status stored and tested the same way, then the slot's
file number cleared and a refresh call. Saved best 525 (an m2c draft searched by the autopilot): every test was
`if (v == 0) { ... }` with a final `return 0;`. The target's rows: `sll 24; sra 24; bnez $v0, L` where `L` is the
epilogue (`lw $ra`) and the branch's delay slot leaves `$v0` alone (`addu $a0, $s3, $zero`, then `nop`), where ours had
no `sra` and `move $v0, $zero` in the slot; `addu $a2, ...` for the state pointer where ours set `$a1`; `$s2`/`$s4`
exchanged.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), each on the saved best unless said:

| edit | score |
| --- | --- |
| saved best | 525 |
| `osPfsFileState`'s missing middle argument `arg1` (the target never sets `$a1`: the parameter passes through) | 525 |
| callee prototypes `s32` instead of m2c's `s8` | 525 |
| both | 525 |
| the inner status test as the guard `if (v2 != 0) { return v2; } { ... }` | 225 |
| both status tests as guards | 660 |
| both guards, the `temp = ...; temp_s3 = temp;` copy collapsed | 165 |
| ... and the argument | 190 |
| ... and the `do { } while (0)` fences opened | 0 |

Written plainly from the target it was exact at the first compile: `ret = status[slot] = osPfsFileState(pfs, fileNo,
state + fileNo); if (ret != 0) return ret;`, the same for the delete, then `if (fileNo != fileNos[slot]) return 0;`,
with the tables declared `s8` (the `sb` then `sll/sra` is the assignment's value narrowed to `s8`). The function
returns the failing status: the `bnez` to the epilogue with `$v0` untouched says so, and a constant return puts the
constant in the slot instead.

decomp-repair's rule `tested_status_return` (#4185) offers the guard form for each status test whose target branches
like that; from the saved best prove_chain then takes 525 -> 225 in one step, where no family improved on 525 before.
The rest of the chain is existing families: `spill_slot_copy_collapse` with the rule's other site 165, `fence_open`
60, `untouched_slot_passthrough` 0.

Failed experiments that would otherwise be repeated:

- The argument and the `s32` prototypes, alone or together, change nothing (525) while the function still returns 0.
- Both status tests rewritten at once on the saved best are worse (660) until the `temp`/`temp_s3` copy is collapsed.
- prove_chain with `--combine 10` from the saved best (rule available) reaches 5 through `param_copy_label_guard`'s
  unfaithful `if (arg0 != 0) flag = *(int *) arg0;`: a dead end (adding the argument there gives 85). Take the faithful
  path above.

What is controlled evidence and what is one function:

One function, matched in the app (69 instructions, linked bytes identical). The return-value reading of
`bnez $v0, <epilogue>` with an untouched slot is the compiler's ordinary code for `if (v != 0) return v;`.
