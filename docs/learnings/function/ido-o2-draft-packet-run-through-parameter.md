---
title: IDO -O2 run of constant display-list packets, stepped through the parameter itself, one line each
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 100-instruction N64 leaf that writes 19 two-word texture-setup commands through its cursor parameter and returns the
cursor. The project's default profile is `-O1 -mips1`, where 145 attempts had left the saved best at 6395 (with some
first words stored to the wrong packet). The target has no frame, starts `move $a1, $a0`, steps a register by
`addiu rN, rM, 0x8` for every command, interleaves the `lui`/`ori` of one packet with the next one's step, and holds the
two words it uses twice in `$v0` and `$v1`: that is `-O2`. `-mips1` and `-mips2` are both exact (no load); `-mips2` was applied.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` under `-O2 -mips2`, then the app: 0.

```c
Packet *f(Packet *gfx) {
    { Packet *g = gfx++; g->w0 = 0xE7000000; g->w1 = 0; }    /* one of these a command, each on one line */
    ...
    return gfx;
}
```

| source | score |
|---|---|
| saved best under its own `-O1` | 6395 |
| saved best under `-O2` | 13135 |
| m2c's draft (`temp_a3 = temp_a0 + 8; FIELD(temp_a0, 8) = ..`) under `-O2` (18750 under `-O1`) | 14160 |
| one packet block a command, on one line | 0 |
| the same on m2c's untyped parameter: `{ u8 *p = arg0; arg0 += 8; ..; }` | 0 |

decomp-repair #4358, rule `m2c_packet_run_param_cursor`: the draft to 0 in one child under `-O2`.

Failed experiments that would otherwise be repeated:

- The packet over four source lines instead of one: 4900 (the same under `-mips1`); only the second word
  on a line of its own: 1015.
- A local cursor copied from the parameter (`Packet *gfx = (Packet *) arg0;`) with everything else exact: 13530.
- `arg0 = (void *) (p + 8)` instead of `arg0 += 8`: 12205.
- The exact shape under `-O1`: 16120, worse than the saved best, so a search under the default profile never keeps it.
- `fast_judge.py --replace-flags='-O2 -mips2'` without the rest of the profile's flags adds `$gp` rows (600): repeat them all.

What is controlled evidence and what is one function:

One function. The line layout, the local cursor and the step's spelling were each changed alone on otherwise exact source.
Why a copied cursor folds the packets into offsets from it is a hypothesis (uopt's copy propagation); IDO's source is not available.
