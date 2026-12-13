---
title: The pinned IDO 7.1 never builds a jump table for a four-case switch; a cfe changed to four does
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 37-instruction dispatcher in an IDO-built N64 game (C++ built with IDO 7.1 NCC): `switch` on a `u8` global with
cases 16..19, each calling one function with a field of its argument. The target reads `addiu $t6,$v0,-0x10;
sltiu $at,$t6,4` and jumps through a four-word table. Flags as above.

The source change, and the measured result before and after (scores, the judge used):

None reaches the target. Written plainly (cases 16..19) the pinned IDO 7.1 emits a `beq` chain (1940, app judge).
A fifth case (`case 20: break;`) gives a table, but of five (`sltiu 5`, 185). The saved best that scored 10 had
remapped the values (`idx = g - 0x11; case -1 ... case 4:`, six entries) so that its table *size* differed by one
operand, but it calls the wrong function for most values: the jump table's data is not part of the score, so that
10 was not a near-match. It was replaced by the faithful source.

Controlled snippets (`compile_snippet.py ido-7.1`): 4 contiguous cases never give a table (any base, `int`, `u8`,
`s16`, `unsigned`, `long long` or enum selector, with or without `default`, `break` or `return`, -O1/-O2/-O3, -g);
5 contiguous cases always do (`sltiu 5`). NCC (`edgcpfe`) run directly on the same switch as C++ gives the same
`beq` chain, so the threshold is in the shared back end, not the front end.

In this game 25 functions end in an `sltiu ...,4` range check before a table; none is matched, while functions with
5-7 entry tables are. The game's own compiler build evidently tables four cases; the pinned one cannot.

Every installable build, checked 2026-12-13 on a second 4-case dispatcher of the same game (cases 0..3 on a `u8`
field, the target `sltiu $at,$t6,4` + table; app judge, read-only): ido-7.1, ido-6.0, ido-5.3 and ido-5.2 all emit
the same `beq` chain (1645); ido-4.1 does not compile the C. Flags on ido-7.1, all still a chain: `-mips1` (2195),
`-mips3 -32` (1840), `-Olimit 3000`, `-g3`, `-cckr`, `-signed`, `-KPIC`, `-fullwarn`, `-Wo,-nosched`,
`-Wo,-loopunroll,0`, `-Wb,-O1`, `-Wb,-O3`. GCC is further off (KMC 2.7.2 and GCC 2.8.1: 3257, SN 2.8.1: 4206).
The game's 55 open functions scoring 60 or less score exactly the same under ido-6.0 as under ido-7.1; ido-5.2 matches
ido-5.3's few gains (32 -> 2, 57 -> 7, 25 -> 20), none exact. So the build that tables four cases is none the app
pins (perhaps a 7.0 or a patched 7.1).

Later the same day the remaining SGI builds were tried on the same switch: IDO 6.2 (ido-static-recomp v1.5, native
macOS) emits code identical to IDO 7.1, and MIPSpro 7.4.4 (`mipspro-7.4.4`, IRIX emulation; `-O2 -mips2`, with and
without `-32`) emits the same `beq` chain; IDO 5.3 cfront with the source compiled as C++ also chains (1540). So
every SGI compiler known to be available, IDO 4.1 through MIPSpro 7.4.4, keeps the 4-case threshold, and an unknown
compiler build is now the less likely explanation. More likely the game's source is not a plain `switch` on these
values (another construct that the back end lowers to a bounds check and a four-word table, not yet found) or the
objects were altered after compiling. The next step is to compare the 22 functions for a shared source shape.

Later still, constructs and front ends (2026-12-13, IDO 7.1 `cc -O2 -mips2 -G 0 -non_shared`, objects compared
directly):

- The rule in IDO's C front end, `cfe`: a table needs at least 5 labels over a dense range. A fifth label the selector
  type cannot hold (256, 0x1000 on a `u8`) does not count and only makes the switch sparse; -1 or -2 widen the table
  (`addiu`, `sltiu 5/6`). uopt passes `Uxjp` through unchanged (cadmic/ido's decompiled uopt), so the decision is in
  `cfe`, which nobody has decompiled. 21 C shapes still chain: `& 3`, `>> 6`, a 2-bit bitfield, `u16`, `long long`
  and `s32` selectors; `default` first, middle or with code; merged labels, large arms, fall-through, return values;
  the switch in a loop, in an `if`, a case label inside an `if`, `goto` arms; an explicit `if (t < 4)` around a
  5-label switch keeps both checks. 17 front-end options (`-ansi`, `-xansi`, `-ansiposix`, `-cckr`, `-float`,
  `-prototypes`, `-wlint`, `-Xfullwarn`, `-dollar`, several `-Wf,...`) change nothing.
- IDO's Pascal front end (`upas`, shipped with IDO 7.1 and 5.3) does table four cases: `case a^.kind of` over a
  packed record reproduces the first dispatcher's 31 instructions, table, block order and delay slots, all but one
  register. The selector is loaded into `$v0`; the target and every C switch load it into `$t6`, at 4 and 5 cases
  alike, and 23 Pascal spellings (casts, a local, `with`, subranges, `-O1`/`-O3`, ido-5.3's upas) keep `$v0`.

So the game's code has C's register pattern with Pascal's threshold: C compiled by a `cfe` that tables four cases.

Found (2026-12-13): the threshold is a constant in `cfe`. In IDO 6.0's `cfe` the function at 0x470834 groups the
case labels into runs and keeps a run as a table only when `sltiu $at, count, 5` (0x470b94 and 0x470de4; the ucode
`Uxjp`, opcode 0x8c, is written by the function at 0x46fa04 that it calls). With both immediates changed to 4 and
nothing else, the toolchain `ido-6.0-tables4` (IDO 6.0's pinned archive, its part's `edits`) builds the game's
dispatchers byte for byte: six of the 22 open functions with four-entry tables matched through the app's own compile
path (the plain four-case switch, and five whose saved C had gained a fifth case label to force a table, with that
label deleted). Stock IDO 6.0 misses all six by 26 to 631 instructions. No released IDO is known to have the 4.

Failed experiments that would otherwise be repeated:

Selector casts and local copies, `default:` arms, `return` arms, every optimisation level, IDO 4.1/5.2/5.3/6.0/6.2,
MIPSpro 7.4.4, the flags above, GCC, NCC and cfront as C++. The IDO driver's `-t`/`-h`/`-B` do not swap in another
`cfe`; `TOOLROOT` does, but the guest's `/work` cannot execute a copied pass, so the change is made at install.
For an IDO game whose four-case switches table: try `ido-6.0-tables4` as the function's compiler profile, and delete
any case label that was added only to force the table.

What is controlled evidence and what is one function:

The threshold (4 cases: chain, 5: table) is controlled, by snippets, on every SGI build above, and so is the changed
`cfe` (4 cases: table). Six functions of one game match with it; the other 16 with four-entry tables have rough
saved C and still differ for other reasons.
