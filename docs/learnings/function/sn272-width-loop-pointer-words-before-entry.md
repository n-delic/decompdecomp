---
title: three data pointers left before a leaf's entry, and a width loop whose saved best scored better under the wrong build
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 17-instruction N64 text-width loop (it adds a font's glyph width plus one per byte up to a zero or a newline),
imported as 20 instructions: its first three words disassembled as `lb $t2, -0x50($zero)`, `-0x70($zero)`,
`-0x90($zero)`, after the function before had returned. The profile was build 0004 with the same flags.

A word `0x80xxxxxx` read as code is `lb $rt, off($zero)`; with a negative offset it reads an address no N64 game maps.
Several of them stepping by a fixed amount (here 0x20) are a table of RAM pointers, not instructions: the real
entry is after them.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, the final 0 recorded by the app's judge:

| source | extent | build 0004 | build 0006 |
|---|---|---|---|
| m2c's draft with the search's fences and a `goto` into the `else` | 20 words | 345 | not run |
| plain loop below | 20 words | 360 | 300 (only the three data words) |
| m2c's draft with the fences | 17 words | 45 | 245 |
| plain loop below | 17 words | 60 | 0 |

```c
s16 width(s32 font, u8 *text) {
    s16 width;

    for (width = 0; *text != 0;) {
        if (*text == '\n') break;
        width += *(u8 *)(font + *text++ - 0x1F) + 1;
    }
    return width;
}
```

`while (*text != 0 && *text != '\n')` is exact under 0006 too. Under 0004 the plain loop's only difference is the
pointer's step scheduled later, so the draft (45) looks closer than the right source (60) there: judge the plain form under
both builds before tuning the draft.

The trim is `propose_change` with `trim_start` (release the claim first: it is refused while one is held). The
library reaches the match from the draft once the extent and the build are right: `prove_chain.py` went 245 -> 45
(`temporary_hoist_block`) -> 0 (`fence_open`).

Failed experiments that would otherwise be repeated:

- `u8 *font` indexed as `font[*text++ - 0x1F]` with an `s32` width: 565 under 0006 and 1830 under 0004 (20-word extent).
- `-O1`: 1110 to 1945 for every form under either build (20-word extent).

What is controlled evidence and what is one function:

The table is one function. The automatic start fix skipped it because it rates a lost load as soft evidence and the
entry is a frameless leaf nobody calls directly; that change is on the repair list.
