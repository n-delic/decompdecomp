---
title: a byte clamp m2c read as a sign-bit test, a stepped byte cursor, and a draft string past its NUL
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: a 130-instruction N64 player-select setup (counts the connected pads into a byte table,
then five `sprintf` labels per player count with a CPU count clamped at zero, then a "1 2 3 " digit string). The saved
best was 2028, permuter output on the m2c draft; written plainly from the target it was exact on the first compile.

The source changes, each measured from the saved best (app judge, the function's own profile, no profile change):

- The clamp: m2c wrote `if ((i - (u8) n) & 0x80) { c = 0; } else { c = (i - (u8) n); }` for an `s8 c`. The source is
  `c = i - n; if (c < 0) { c = 0; }`. Build 0006 compiles that to `subu; move $s1,$v0; sll $v0,$v0,24; bltzl $v0; move
  $s1,$zero` (the zero in the likely slot). Alone 2028 -> 600. decomp-repair rule `sign_bit_clamp_if`.
- The digit writer: m2c's `M2C_FIELD(p, s8 *, 0) = x; M2C_FIELD(p, s8 *, 1) = ' '; p = p + 1 + 1;` is
  `*p++ = x; *p++ = ' ';`: the target steps the cursor between the stores (`sb; addiu $a0,$a0,1; sb 0($a0)`) and again
  in the loop branch's slot. Alone 2028 -> 1628, after the clamp 600 -> 200. Rule `m2c_field_byte_cursor_pair`.
- The digit loop: m2c's guarded `do { ... t = i + 1; do { i = t; } while (0); ... } while (t < n);` is
  `for (i = 0; i < n; i++)`. Alone it is worse (2028 -> 2063); after the two above 200 -> 1. Rule
  `guarded_fenced_step_do_for`.
- The last point: the draft's last format string ran past its NUL through about 200 bytes of other functions' strings
  up to the next named symbol (the judge says "your data for s_..._800B91B0 differs from the ROM"). Cutting it at the
  first `\0`: 1 -> 0. Strings are blanked for rules: on the app's repair list (1797886562-07a5).

Records read as `T[i].member` through declared types (`{ u8 pad[3]; u8 status; } T[]`, a 0x34-byte label row with
`char *text[5]` at 4) also match, as does `u8 T[][4]` with `T[i][3]`; a `u8` counter instead of `s8` is 4000.

What is controlled evidence and what is one function: one function, each edit measured alone and in every combination
(the three code edits plus the string: only all four are 0).
