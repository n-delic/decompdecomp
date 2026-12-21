---
title: IDO, a float read through a number cast to a pointer takes a $t register; the target's $at is a literal or a named global
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

Two 63-instruction field initialisers of an N64 game (stores of constants, table words and floats through one pointer),
built by IDO 7.1 with `-g3 -O1 -mips1`. The saved C read three floats at bare addresses, `*(f32 *)0x8014D250`. IDO
builds such an address itself, in the next expression temporary (`lui $t4, 0x8015` / `lwc1 $f4, -0x2db0($t4)`); the
target has the assembler's own expansion, `lui $at` / `lwc1 $f4, ...($at)`. IDO hands out `$t` registers in rotation,
so three such reads also shift every later temporary: 25 register rows, all from three lines, and nothing else wrong.

The source change, and the measured result before and after (scores, the judge used):

`= *(f32 *)0x8014D250;` became `= 0.2f;` at the three sites (the words are 0x3E4CCCCD). 285 is the app's record, 125 the app's judge run standalone, 0 both:
- 285 as saved, under the profile they had before;
- 125 with only the profile changed to `-g3 -O1 -mips1`;
- 0 with the profile and the three reads. Both functions the same.

Named externs (`extern f32 D_8014D250;`) are byte-identical too. The library's `absolute_address_symbol` writes them:
`prove_chain.py --families absolute_address_symbol` with the full flag set went 125 -> 0 in one step on both, so no new
repair was needed. The literal is the better source where the word is a plain constant nothing else reads.

Failed experiments that would otherwise be repeated:

None. Settle the profile first: the register rows are only readable once the instructions agree.
A data reader may show code bytes at the address when another overlay shares it; the constants are in the function's own
overlay (the `dlabel` lines of its segment's assembly).

What is controlled evidence and what is one function:

Two functions of one game, twins of each other. That a literal and a named global both use `$at` and a cast address
does not is measured on both; the rotation of `$t` registers is read from the rows, not from the compiler's source.
