---
title: IDO -O2 display-list command on a parameter cursor keeps its copy and steps the parameter
kind: function
compiler: ido-5.3 -O2 -mips3 -32 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-20
---

What the function (or case) looked like and the exact compiler and flags:

A 34-instruction matrix loader in an N64 puzzle game (IDO 5.3, this function's own profile `-O2 -mips3`; the
project's default is `-O1`). It picks one of two 0x40-byte matrices in an object by a flag bit, converts a float
matrix into it with `guMtxF2L`, writes a `gSPMatrix` (`0xDA380003`, the matrix's address) to the display list it was
given and passes the list on to the next builder. After the call the target reloads the parameter, copies it and
steps the original:

```
lw    $a0, 0x20($sp)      # the display-list parameter
...
move  $v0, $a0            # the command's own pointer
sw    $t3, 4($v0)
sw    $t1, 0($v0)
jal   next
addiu $a0, $a0, 8         # the parameter, stepped past the command
```

and the flag-derived index lives in `$v1` (`move $v1, $zero`, `addiu $v1, $zero, 1`, spilled around the call).

The source change, and the measured result before and after (scores, the judge used):

m2c had folded the cursor into offsets from the parameter:

```c
*(s32 *)((s8 *)arg0 + 0) = 0xDA380003; *(s32 **)((s8 *)arg0 + 4) = (s8 *)arg1 + (var_v1 * 0x40);
func_800AD2FC((s32 *)((s8 *)arg0 + 8), arg1, arg2);
```

That compiles the stores through `$v1` (the reloaded parameter), with no copy, and the index takes `$v0`: 150 in the
app's judge, every remaining row a register. The original copied the cursor and stepped it first (a `gSPMatrix(gfx++,
...)` on the parameter):

```c
cmd = (s8 *)arg0;
arg0 = (s8 *)arg0 + 8;
*(s32 *)((s8 *)cmd + 0) = 0xDA380003; *(s32 **)((s8 *)cmd + 4) = (s8 *)arg1 + (var_v1 * 0x40);
func_800AD2FC((s32 *)((s8 *)arg0), arg1, arg2);
```

App judge (`fast_judge.py`, then `compile_and_diff`): 150 -> 0. The same with a typed record (`GfxW *g = arg0++;
g->w0 = ..; g->w1 = ..;`) is also 0 with the two stores on one line; on two lines it is 20 (the stores come out `w0`
first) and with `w1` written first 30 (the constant's temporaries renumbered). The copy and the step on one line or
two make no difference. A copy that is *not* followed by a step (`g = arg0;` and the call given `(s8 *)g + 8`) is
still 150: what matters is that the parameter itself is advanced.

Failed experiments that would otherwise be repeated (67 attempts by eight earlier agents, all 150-270):

- The two stores swapped (165), `register s32` for the index (160), the index as a `?:` (160), the `var_v1 = 0`
  initialiser dropped (165), `var_v0 = arg0` with the `else` removed (270): every one leaves the cursor un-stepped.
- An `(unsigned int)` word (the SDK's `Gfx` spelling) adds `dsll32`/`dsrl32` around the address under `-mips3`: keep
  the words `s32`.

What is controlled evidence and what is one function:

One function. Hypothesis (IDO has no source): the step `P = P + 8` makes the parameter a value redefined after the
call, so uopt keeps the command's pointer as a separate live range (the copy) and allocates it `$v0`, pushing the
index to `$v1`. decomp-repair `command_cursor_post_step` (RetroReversing/decomp-repair#3740) proposes it for a top-level
run of constant-offset stores through a pointer whose every later mention is an offset at least the run's size; its
first child of the saved best is the exact source above. Its second declares the copy before the other locals: 2 (the
spilled index's frame home moves from 0x1C to 0x18, so declaration order still sets homes at -O2). `prove_chain.py --families all` on the saved best had found nothing before it (191 children,
none below 150).
