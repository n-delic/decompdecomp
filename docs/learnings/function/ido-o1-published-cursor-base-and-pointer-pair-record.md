---
title: IDO -O1, a cursor published before its first step, and two pointer globals through one lui $at
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
families: [published_base_before_cursor_step, pointer_pair_defined_record, ido_sp_declaration_order]
---

What the function looked like: an N64 puzzle game's camera and display-list setup (181 instructions). It fills a camera
record, stores a buffer's address and a display list's address to two adjacent pointer globals (`G4`, `G8`), then
writes nine two-word packets through a stepped cursor. The saved best (285) was a search's: `dead = D; gfx = D + 8;
G4 = gfx; pkt = D;`, so it published the list 8 bytes too far. The target stores the base itself, then steps:

    lui $at, %hi(G8); ...; sw $t0, %lo(G8)($at); sw $t1, %lo(G4)($at); sw $t1, 0x34($sp); addiu $t2, $t1, 8

The source change, measured from the saved best with the app's judge (the C that reached 0 was then recorded as a match):

| edits | score |
|---|---|
| locals in `spXX` order | 280 |
| dead copy dropped | 855 |
| `gfx = D; G4 = gfx; pkt = gfx; gfx += 8;` | 485 |
| `G4`/`G8` one record defined in the file (`PtrPair G4;`, no `extern`) | 310 |
| the last three together | 5 |
| all four | 0 |

- The two pointer globals share one `lui $at` only as members of a record defined in the unit; an `extern` record
  scores as the two scalars do (280). The `lui` names the member stored first, here the second one.
- `G4 = gfx = D`, `gfx = G4 = D` and two separate assignments of `D` compile the same: -O1 keeps the base in its register.
- decomp-repair: the rules `published_base_before_cursor_step` (285 -> 285, with the dead copy) then
  `pointer_pair_defined_record` (-> 5) reach it; `tentative_global_pair_struct` passes pointer types by.
- The last 5 rows are the frame homes. `ido_sp_declaration_order` sorts them, but it stopped at a blank line a search had
  left between the declarations: delete it first (5 -> 0).

One function, each edit controlled as above. That `as1` shares `%hi` only for a symbol defined in the unit is a
hypothesis from these probes (IDO's source is not available).
