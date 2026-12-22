---
title: IDO -O2 returned display-list cursor, each packet one source line and the list stepped in the for header
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 52-instruction N64 display-list builder that takes the cursor and returns it: one segment command in each arm of an
`if`, then one call-list command per entry of a pointer list, every second word a call's result. The project's default
profile is `-O1` (`-mips1`), where the saved best stood at 2451. The target has no `nop` after a load whose value is
used at once and reuses saved registers for disjoint values (`$s0`, `$s2`), which is `-O2 -mips2`. There the saved near-match was 380
after many attempts, with order rows around each `jal` and the cursor in the wrong saved register.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0. From the near-match, each packet written in the SDK macro's order on one line:

```c
head = cur; cur += 2; head[0] = CMD; head[1] = f(p[8]);          /* was: head[0]; t = f(..); cur = cur + 2; head[1] = t; */
for (; count != 0; count--, s++) { dst = cur; cur += 2; dst[0] = CMD; dst[1] = f(*s); }   /* was: count--) { ... f(*s++) } */
```

| edit | score |
|---|---|
| near-match | 380 |
| first arm's packet alone (taken from the parameter) | 260 |
| second arm's alone | 320 |
| the loop's alone | 380 |
| all three, the first arm's from the cursor as well | 100 |
| and `s++` in the `for` header after `count--` | 20 |
| and the parameter itself as the cursor (no `cur = arg0`) | 0 |

Written from the assembly on typed records (`Packet *g = gfx++; g->w0 = CMD; g->w1 = f(..);`), the function was 360 with
one statement per line and 0 with each packet on one line: the statement order was right, only the line layout was not.
With the packet over several lines the `addiu` of the cursor stays above the `jal`; on one line it fills its delay slot.

decomp-repair (#4178): `packet_statements_line_join` (380 -> 100 in one child; 360 -> 0 on the record form),
`counted_for_cursor_step_to_header` (100 -> 20), then the older `parameter_copy_drop` (20 -> 0).

Failed experiments that would otherwise be repeated:

- The first arm's packet left on the parameter (`head = arg0; cur = arg0 + 2;`) with the other two joined: 200, not 100.
- `counted_for_cursor_step_to_header` before the packets are joined: 380 -> 420.
- `-mips1` with the record form, one statement per line: 690 (360 under `-mips2`).
- From earlier attempts: `register` on the locals and their declaration order changed nothing or made it worse.
- `prove_chain --families all` without a cap stopped at 260 before those two rules were extended.

What is controlled evidence and what is one function:

One function. That a packet's line layout alone decides its order was measured on otherwise identical source (360
against 0). Why (as1 scheduling by source line) is a hypothesis; the compiler's source is not available.
