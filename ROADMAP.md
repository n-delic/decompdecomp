# Roadmap

What's planned for decompdecomp, roughly in order, and why. Every item keeps the rule that matters most: a match is
byte-identical after linking (ROM mode) or objdiff 100% (fork mode). Nothing here accepts code that only does the
same thing.

Every console gets every feature it can: one pipeline, ROM mode and project mode alike. A "—" in the table below is
a gap to close, each with its item here (CONTRIBUTING.md, "Every console gets every feature").

Want to work on one? Open an issue first, so two people don't build the same thing. CONTRIBUTING.md has the rest.

PS2 compiler packs now run on macOS: Sony EE-GCC 2.9/2.96/3.2 through an optional
local Linux runner, SN Systems EE-GCC and CodeWarrior through wibo. Physical Intel
Mac and retail-game verification remain planned; Apple Silicon checks use the
homemade PS2 demo. Arbitrary imported Make/Ninja builds in the VM remain planned.

## What works where

Each feature and the platforms it covers today. A — is a gap: pick one up (the notes under the table say where to
start). Keep this table true when a feature ships or reaches another platform. Each column's code is its console's
folder, `src/decompnet/consoles/<id>/`; a new console adds a column (CONTRIBUTING.md, "Consoles").

| Feature | N64 | PS1 | PS2 | PS3 | PS4 | PSP | GBA | Android | GameCube · Wii | Windows PC | Xbox | DS | Public decomps |
| :-- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Status | recommended | beta | beta | beta | beta | beta | beta | beta · native ARMv7 | beta | beta | beta | beta | the project's own |
| Start from your own copy | ✓ | ✓ | ✓ | ✓ decrypted EBOOT.ELF | ✓ decrypted ELF | ✓ unencrypted or decrypted program and modules (ISO, CSO, CHD) | ✓ ROM | ✓ APK, XAPK, shared ELF; largest ARMv7 library with sized symbols | ✓ | ✓ | ✓ default.xbe, .xiso or Redump .iso | ✓ | fork by address |
| Judge | link · compare | link · compare | link · compare | link · compare | objdiff | link · compare | link · compare | link · compare (common PIC/GOT, PLT, Thumb-2; unknown forms refused) | objdiff | objdiff | objdiff | objdiff | objdiff |
| Compact patches and reversible recipe previews | — | — | — | — | ✓ demo | — | — | — | — test written; needs its tools | — test written; needs its tools | — test written; needs its tools | — test written; needs its tools | shared project engine |
| Machine drafts (m2c, Ghidra for x86) | ✓ | ✓ | ✓ | — | ✓ Ghidra | ✓ | ✓ (m2c `gba-gcc-c`) | ✓ Ghidra | ✓ | ✓ Ghidra | ✓ Ghidra | — (no assembly to read) | by architecture |
| Autopilot: free matches from drafts | ✓ | ✓ | ✓ | twins only | — | ✓ | ✓ (demo: 34 matches) | ✓ tiny shapes and compilable Ghidra drafts | ✓ | ✓ exact drafts of tiny shapes (32-bit); Ghidra's made compilable | ✓ as PC | twins only (no drafts yet) | — |
| Drafts follow the header, made in the background; `redraft` | ✓ | ✓ | ✓ | — | — | ✓ | ✓ (m2c and `redraft`) | ✓ Ghidra | — | ✓ Ghidra's | ✓ Ghidra's | — | — |
| C++ methods drafted as `Class::method` | — | — | ✓ | — | — | ✓ | — | — | — | ✓ (RTTI, and classes from the vtables constructors store) | ✓ (RTTI, vtables) | — | — |
| Twins: free matches from identical code | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ (ran; no pairs in demo) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Permuter on near misses | ✓ | ✓ | ✓ | ✓ | — | ✓ | — | — | ✓ | ✓ | ✓ | ✓ | ✓ |
| Hand-written assembly set aside | ✓ | ✓ | ✓ | ✓ (`sc` stubs) | — | ✓ | ✓ (`_call_via` helpers, `svc`/`swi` stubs) | — | ✓ | Visual C++'s exception-handling stubs (64-bit: the funclets its exception data names) | Visual C++'s exception-handling stubs | BIOS call stubs, pieces of functions | MIPS, PowerPC, ARM's BIOS stubs and pieces of functions |
| Source splitting (`split_file`) | — | — | — | — | — | — | — | — | ✓ | ✓ | ✓ | ✓ | by project |
| Pieces of functions joined to their function | — | — | — | — | — | — | — | — | — | ✓ (`scratch.merge_pieces`; 64-bit: .pdata's extents, none to join) | ✓ (`scratch.merge_pieces`) | ✓ (`recover.merge_pieces`) | — |
| Agents' verdict "no C makes this" (3 agents of 2 models: set aside, red in the map) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Check again (and before helpers start, once after each update) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | partly: code no C makes set aside; no new analysis yet | ✓ | ✓ | ✓ | ✓ |
| Kernel stubs set aside and named | — | set aside (BIOS calls) | ✓ | ✓ import stubs (NIDs) and `sc` calls | — | set aside, named by library and NID | set aside (BIOS calls) | — | — | ✓ import thunks | ✓ import thunks, named from the kernel export list | — (BIOS calls set aside, not named) | — |
| Function-end reports (`report_boundary`) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ (2-byte boundaries) | ✓ instruction boundaries, including Thumb-2 | — | ✓ (agents agree, the rebuild checks) | ✓ | — | — |
| Your own compiler (Setup: another build of one it has) | ✓ | ✓ | ✓ | ✓ your SDK | — | ✓ | ✓ | — | — | ✓ your Visual C++ (x86 and x64 copies): 32-bit and 64-bit games the pack's build doesn't match exactly | ✓ your XDK | — | the project's own build |
| Compiler ranges and suggestions | ✓ | ✓ | ✓ | ✓ (ps3dev GCC, your SDK's) | — | ✓ | ✓ (agbcc, old_agbcc) | ✓ NDK r10e Clang 3.5, GCC 4.8 / 4.9 | from scratch: per source file (`try_compiler`, Settings); else the project's build | per source file (`try_compiler`, Settings) | per source file (`try_compiler`, Settings): Visual C++ .NET 2002 (7.0) / .NET 2003 (7.1), your XDK's own | from scratch: per source file (`try_compiler`, Settings); else the project's build | the project's build |
| Flag search (`search_flags`) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ (agbcc's and old_agbcc's own flags) | ✓ | — (the project's flags only) | per source file: every Visual C++ flag that changes code, by version (`consoles/pc/clflags.py`), swept or named (`flags=`) | per source file (the PC's catalogue) | — (the project's flags only) | the project's build |
| Find better compiler settings from saved C | ✓ | ✓ | ✓ | ✓ | — project mode | ✓ | ✓ | — | — project mode | — project mode | — project mode | — project mode | — public builds |
| Compiler map and the judge's survey | ✓ | ✓ | ✓ | — | — | ✓ | — | — | ✓ from scratch: per source file (its own compilers, nearest first); else the project's build | ✓ per source file, Rich header | the XDK build's compiler (no Rich header: one per game) | ✓ from scratch: per source file (its own compilers, nearest first); else the project's build | — |
| Range checks: a range applies after its neighbours confirm it | ✓ | ✓ | ✓ | — | — | ✓ | ✓ (the judge only) | — | ✓ from scratch: per source file; else the project's build | ✓ over source files | ✓ | ✓ from scratch: per source file; else the project's build | — |
| C++ classes from the code (`get_class`) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | ✓ (named by RTTI where the program has it) | ✓ (RTTI where the program has it) | — | — |
| Struct layouts from loads and stores (`guess_struct`) | ✓ | ✓ | ✓ | — | — | ✓ | — | — | — | ✓ | ✓ | — | — |
| The game's own debug symbols: names, types, prototypes | — | — | ✓ symbol table, STABS, DWARF 1; the compiler of each object file | names (types and prototypes: —) | — | ✓ symbol table, DWARF 1 | — | names only · sized ELF symbols | — | ✓ PDB (Visual C++ 6.0's PDB 2.0, MSF 7.00), linker map, COFF symbols (64-bit games': untested) | — (an XBE has none) | — | — |
| Twins across your games | ✓ | ✓ | ✓ | ✓ | — | ✓ | — | — | ✓ (between project-mode games; not run on two GameCube games yet) | ✓ (between PC projects) | ✓ (as PC's; not run on two Xbox games yet) | ✓ (between project-mode games; not run on two DS games yet) | — |
| Named Claude accounts, assigned per helper; recorded usage per account | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Shared knowledge (two models agree) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Tidy each source file once it's polished (shared types in one header, names, dead declarations) | — | — | — | — | — | — | — | — | ✓ | ✓ | ✓ | ✓ | ✓ |
| Polish matched code (still matching) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Real names for the game's symbols (`rename_symbol`) | ✓ | ✓ | ✓ | ✓ | ✓ functions | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | dtk and ds-decomp projects |
| Save and restore (`progress/`, Open a saved project); remember each project's save destination | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ native library progress | partly: the project's git, best attempts saved; a new copy starts without them | partly: the project's git, best attempts saved; a new copy starts without them | the project's git; best attempts saved; the PE view made again from your XBE or disc | partly: the project's git, best attempts saved; a new copy starts without them | the project's git; best attempts saved |
| Saved README preserves notes, with completion bar and function map | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Reimport: a new split, matched work kept (Settings) | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | — | ✓ (Ghidra again, the newest rules) | ✓ | — | — |
| Rebuildable export | ✓ | ✓ | ✓ | — | — | ✓ | ✓ | — | the project | the project (`ninja rebuild`) | the project (`ninja rebuild` writes your default.xbe back, byte for byte) | the project | the project |
| Progress bars for foreground jobs | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ shared import job | ✓ | ✓ | ✓ | ✓ | ✓ |
| Public project build prerequisite hints | — | — | — | — | — | — | — | — | — | — | — | — | ✓ (observed missing cross tools; Make-specific checks) |
| Verified objdiff references for public Splat projects | — | — | — | — | — | — | — | — | — | — | — | — | ✓ N64 and PS1 simple code splits; — overlays and nested builds |
| Find a game in a local library by declared SHA-1 | — | — | — | — | — | — | — | — | — | — | — | — | ✓ N64, including supported original ROM versions and byte orders; exact-file splat; — dtk, configure and whole-disc PS |
| Rooms: decompile together | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ same native library | ✓ | ✓ | ✓ | ✓ | ✓ |

Where to start on a gap:
- **PS4**: Linux x86-64 imports decrypted ELF and judges with strict objdiff. Synthetic tests cover leaf functions and same-file,
  cross-file and import calls, including rejection of incorrect callees and code. The checked rows are covered by the demo
  conformance tests. Other rows stay “—” until exercised through the real PS4 engine: twins, permuting, polishing,
  `saves/README` cards, rooms, shared knowledge, Check again and verdicts need console-specific validation. Autopilot,
  header-aware drafts, compiler switching/surveys, source splitting, piece joining, class/structure recovery, reimport and
  whole-game export remain implementation gaps. Encrypted SELF/PKG and PRX modules are unsupported.
- **Long C++ names in exports and Windows paths.** Progress saves shorten source filenames to fit a filesystem
  component, but ROM exports still write the full symbol name (`rom/export_build.py`), and the save change does not
  account for Windows' 260-character path limit. Extend the same safe naming and path handling to exports and check
  complete paths on Windows.
- **C++ method drafts on N64 and PS1 (#232).** Their packed compilers build C only, so their briefs keep m2c's C
  instead of a `Class::method` draft that can never compile. Packing a C++-capable build (its `cc1plus`) and marking
  it `cplusplus` in `toolchains.toml` would give them method drafts, as the PS2's compilers already do.
- **Android native beta (#133):** APK/XAPK import currently selects the largest `armeabi-v7a` shared library and
  requires sized ELF function symbols. Add explicit library selection and multiple-library projects, stripped-code
  discovery (Ghidra/EHABI with validated boundaries), ARM64, DEX/Java, and asset-aware APK rebuilding and signing.
  iOS/Mach-O and BB10 are separate future targets. The native progress percentage covers only the selected library.
  Extend the ARMv7 judge beyond its common GOT/PIC, PLT, Thumb-2 branch and MOVW/MOVT forms to TLS and other
  unsupported relocations, preserving symbol and original-data verification. Support more NDK versions and
  user-supplied NDKs. Add C++ methods/classes, struct layouts, compiler-map/survey readers,
  automatic piece joining, assembly/kernel-stub classification, ARMv7 permuter weights, cross-game twins and
  finding better compiler settings from saved C (not yet run on Android). Source splitting (`split_file`) divides a
  project-mode source file; an Android library is one ROM-mode unit with each function's C kept on its own, so it needs
  source files first (from the library's `STT_FILE` symbols or debug lines, where it has them), as the other ROM-mode
  consoles do. Data a stripped library keeps no size for can't be shown to be whole, so C that defines it is refused
  and has to name it by its address: reading its extent from the code that uses it would lift that.
  These gaps account for the Android column's — entries; this beta does not rebuild a whole app.
- **Public project build prerequisite hints** run in `ForkProject.run` for public checkouts. The other columns
  describe starting a game from scratch and do not use public-project setup.
- **PowerPC (GameCube, Wii) and ARM (DS) readers.** For these processors, class recovery and struct layouts would
  work on a project's objects in fork mode, not on a ROM; the readers are the part to write (CodeWarrior's vtable
  pointer is often not at offset 0). x86 has its reader (`arch/x86_fields.py`): PC classes and struct layouts come
  from it (`Console.classes`, `Console.structs`); PowerPC and ARM readers (`arch/ppc.py`, `arch/arm.py`, their
  `Arch.field_accesses`) would give GameCube, Wii and DS the same through those parts.
- **Xbox** shares the Windows PC column's code (`consoles/xbox/` only makes the program); a gap there is usually
  a PC gap.
- **Windows PC**: autopilot's Ghidra drafts compile, but rarely match beyond the tiny shapes exact drafts cover:
  Ghidra drafts a delinked object without its callees' prototypes, so a method call loses `this` and a callee's
  arguments are guessed (a draft fed the project's headers, through a Ghidra script that applies them, is the next
  step). Games built with Visual C++ 6.0 to 2010 and 2017 can match; 2015's and 2019 and newer's build with 2017's,
  2012-2013's with 2010's, a 64-bit game with 2017's 64-bit compiler or, for any other build, your own x64 copy: Newer
  Windows games, below, is the plan for the packs' own compilers. A class’s constructors are one real name
  (`CFoo::CFoo`), so of two at two addresses (a copy constructor) only one can be written as a constructor:
  names.py would need the mangled signature in "names". A game's own DLLs come along when its folder or .exe is
  given by path; a dropped .exe comes alone (a browser doesn't hand over the folder), a project made before can't take
  its DLLs in yet (Reimport analyses the programs a project has), a project restored or cloned asks only for the .exe
  (`ForkProject.needs` names one file: the DLLs go in `orig/` by hand, as its README says), and a game whose .exe
  can't start (for ARM, a 64-bit game built mostly with /GL, protected) can't start from its DLLs either. Visual C++
  2017 inlines a file's small functions into their callers, defined before them or after: a project's file that holds
  two of the original's (about 4 KiB of functions each) needs `split_file` where the second starts before its callers
  match (the guide says so).
- **Windows PC debug symbols** (`consoles/pc/debuginfo.py`): Ghidra's function boundaries stay Ghidra's, though a
  PDB gives each function's size; CodeView embedded in the program (NB09, NB11: Visual C++ 4-5 with /PDB:NONE)
  and Visual C++ 4's 16-bit type records aren't read; a class's methods aren't written into its struct (C++ calls a
  method only through a declaration in the class), and optimised code's register locals (2005's S_LOCAL ranges)
  aren't listed. A game's PDB has to be beside its program, or dropped with it, at import: a project made before
  can't take one in yet.
- **Compiler comparison in project mode** needs a source-file trial and an objdiff-backed apply path for each project
  console. The current saved-C comparison panel runs on ROM projects, including GBA and PS3.
- **Function-end reports** cut MIPS, ARM/Thumb and PPC functions (`engine._cut`) and, in project mode, a console's own
  (`Console.cut_function`: PC's functions.json). DS and GameCube/Wii projects need theirs, so their agents aren't
  offered `report_boundary` yet.
- **Tidying a ROM project**: its C is the database's, one function at a time, with one shared header per segment
  (`edit_context`), so there's no file to tidy (`app/readable.py`, `_untidy`). The header is the place to start: its
  types and names, then the functions' C that uses them, each still matching.
- **Struct layouts** read MIPS and x86 loads and stores (`arch/mips_fields.py`, `arch/x86_fields.py`); another
  processor adds its reader as its `Arch.field_accesses`, and structs.py does the rest. Still open on MIPS: the PS2's
  fifth to eighth arguments (t0-t3), and a pointer into the middle of a struct handed to a callee (`&this->pos`). On
  x86: an element of a global array reached as `[index + address]` (every address the code names is a global of its
  own, `D_<address>`, so the array's fields past the first aren't the element's type), edx's __fastcall argument,
  and the sign of a field the code only or's and tests.
- **Twins across games** and **restoring a save** work on ROM projects (`app/twins.py`, `app/saves.py`). In project
  mode a project's matched C is its git repository; twins across games pair two projects' target objects
  (`Twins._across_projects`), the same path for every project-mode console (PC proved it; GameCube, Wii and DS use
  that code, but weren't run on two of their games); what's missing is opening a save's best attempts in a new copy
  of the project.

## Recently done

- **PC games built with whole-program optimisation (/GL, /LTCG).** A 32-bit PC game whose compiled files were built
  with /GL (counted from the Rich header, or said by the import's LTCG question) starts and builds in harness mode
  as an Xbox LTCG game does: each unit gets a driver skeleton in `harness/`, and builds plain until its driver
  defines `HarnessEntry`. From then on the unit compiles with /GL and its own Visual C++ flags (/Ob1 unless the file
  has an /Ob of its own), links with /LTCG through the pack's linker under wine, and its functions are cut out for
  objdiff (forks/ltcg.py, `tools/ltcg.py`). A game with only a few /GL files starts the same way; a mostly /GL game is
  no longer refused. Tested on a real 2008 SP1 game: 25 small functions from 9 of its units, picked by hand and none
  calling another, matched through their harness links; and a synthetic 2005 SP1 /GL program imported and matched
  end to end.

- **Files split off before split_file kept their flags.** An analysis step (WindowsPC.on_start step 9) reads the
  frames again, as step 6 did: a file with no entry in file_flags.json whose functions keep an ebp frame gets /Oy- (in
  practice the files split off before #346), and one whose functions don't say follows the nearest file up its chain
  of splits that does (the project's Split commits name them). A file with an entry, with matched code or with flags
  search_flags chose keeps its flags; Xbox projects get the step too. A Reimport reads the frames of the source files
  it adds, as the import does.

- **decompdecomp on a server: `decomp serve` and its TUI.** A machine with no desktop runs the whole app (the
  server, the agents, the autopilot, updates) with no window and no tray icon, in the foreground of a terminal
  (`screen` or `tmux`). In the window's place: a text front end in that terminal (projects, the function map with
  search, the agents at work and the log; read-only in this first version, docs/TUI.md), and the full GUI in your
  own browser, paired once by a one-time link through an SSH tunnel. The app still listens on 127.0.0.1 only; a link
  works once, within 15 minutes, and a session ends with the app. An update restarts it as `decomp serve` again;
  `kill` or the terminal going away stops it as Quit does. `tests/test_tui.py` runs the TUI against the real app, so
  an API change that breaks it fails there. Why: long-running agents belong on a machine that stays up, and
  decompdecomp refused to start without a display.

- **Browse compiler profiles.** Group applied ranges by compiler and arguments, compiler family, or address;
  sort by range count, verification status, compiler name, or address. Expand profiles and the default settings to see function links,
  argument lists and verification details. ROM profiles can be compared with the default, tested as a replacement,
  or tried against saved unmatched C; changing settings rechecks affected matches before publishing.

- **Agents & models controls.** Collapsible sections show installed agent apps, prompt templates, optional tool
  visibility and recorded usage, manual project-scoped MCP connections, and saved API endpoints. Global and
  per-helper prompt and tool choices take effect on new sessions; disabled tool calls are rejected immediately.
- **Portable Windows app.** A release ZIP bundles a relocatable `decompdecomp.exe`, Python and app dependencies. It needs the Microsoft window prerequisites already installed. CI extracts the ZIP to a different path and checks the EXE, server import and isolated startup/Stop.

- **64-bit Windows games (x64).** A 64-bit program (PE32+) imports like a 32-bit one and builds with Visual C++
  2017's 64-bit compiler, the packs' only one: a game built with 2015, 2019 and newer, or 2005 to 2013's 64-bit
  compilers builds with it, and the import says how near that is; a build the pack doesn't have exactly reaches
  your own x64 Visual C++ copy (kits/visualcpp.py) when you've added one, as a 32-bit game reaches your x86 copy. Its
  functions come from the program, not
  Ghidra's guesses: the exception directory (`.pdata`) has the start and end of every function that uses the stack
  (a function's chained parts joined to it, its jump tables in it), and the leaf functions between them are read
  from the code, one after another (on the 64-bit demo Ghidra finds 7 of 18 functions; a test compares the two).
  The funclets of C++ exception handling are set aside exactly, as the functions' own exception data (FuncInfo, or
  `__try`'s scope table) names them. Its relocations are x64's: rip-relative (REL32 to REL32_5), image-relative
  (ADDR32NB: a switch's tables and some arrays, read through `__ImageBase`) and 64-bit addresses; the project's
  objects are AMD64 (functions.json's `"machine": "x64"`), its names undecorated and 9 digits or more
  (`func_140001000`), its rebuild check reads PE32+ and moves a DLL by DIR64 relocations. RTTI is read the 64-bit way
  (RVAs, 8-byte vtable slots) and the struct and class reader follows x64's calling convention (rcx is `this`,
  rdx, r8, r9 the next arguments). Demo Quest built by 2017's 64-bit compiler (`build.py 14.16-x64`) imports with
  every function at its exact extent, all of it matches from its C, and it rebuilds byte for byte; a small real
  64-bit C++ program (exceptions, /GS, /MD, virtual classes) imports with its funclets and import thunks set aside,
  its classes named by RTTI, and its functions match from their C++. The drop zone takes a 64-bit .exe and
  offers its pack.

- **The project's owner chooses which functions helpers take first (#205).** Beside the instructions, a project's
  Agents tab picks Default (the helper's own choice), Smallest first, Largest first, Closest to matching first (the
  near misses), or Not yet tried first (a first pass over every function nobody compiled, then the smallest). The
  server applies it to claims without a function, so a helper's own `strategy` can't override it; a function asked
  for by name still comes, and the release, waiting and model-routing rules stay ahead of it. ROM and project mode
  alike, rooms through their host, and saves and progress folders keep the choice.

- **Named Claude accounts (#45).** Add accounts under Claude Code → Additional accounts in Agents & models, sign in with a separate configuration
  directory, and choose the account when starting helpers. Restarts retain the assignment. Finished sessions keep
  their account identity and recorded usage across projects, including after a helper or account is removed.
  Remaining subscription allowance and automatic account switching are separate work.

- **Games built with Visual C++ 2017 (and 2015, 2019 and newer, with it).** The import's block for 2017 and newer is
  gone: 2017's Rich builds lead to the pack's `14.16` (build 27027 is its very own; another 2017 update's builds with
  it, said as the closest). A game of a version the packs don't have builds with the nearest by year, and the import
  says so: 2015's with 2017's (the same toolset's next version), 2019 and newer with 2017's, with a line that their
  compilers' own code can't match until they come, 2012-2013 with 2010 SP1 as before. A 32-bit game never builds
  with or is offered the 64-bit compiler (a compiler's target): not in the import's list of compilers, which refuses one for
  another processor, nor in Settings, try_compiler "all", suggest or the agents' project info. The drop zone offers the
  pack the import will ask for from the server's table, so a new pack needs nothing in its script. Demo Quest built by
  2017 and linked by its own linker under wine (`projects/demo-pc/build.py 14.16`) imports with every function,
  rebuilds byte for byte, and all of it matches from its C but the hand-written `_ftol` (split where `game.c` starts: 2017
  inlines a file's functions into each other). What 2017 showed, fixed for every game: code before the first function
  Ghidra found (a function inlined everywhere, first in `.text`) is a function too; a `catch (...) {}` block (only
  `mov eax, <where to go on>; ret`) is joined to its function; from 2015 on, the int3 after a call that never returns is
  the function's own; 2017's exception handlers that check the function's /GS cookie first are set aside as stubs; a game
  that imports its C runtime from DLLs (vcruntime140, the Universal CRT) builds with /MD, so the runtime's calls go
  through its imports; and a split moves a PC program's functions with their rows (they were added anew, their names
  ending in `'`). A project made before gets the handlers and the catch blocks at its next start (analysis step 7); the
  leading function and the int3 are read from Ghidra's list, so they reach it by Reimport. Which packs run through wine
  is each pack's own (toolchains.toml's `wine`, given to the build as `$DECOMPNET_WINE_PACKS` beside wine itself), not a
  version number, so a 2012-2013 pack can run under either. Visual Studio 2017's release defaults (/GS, /Gy, SSE2,
  thread-safe statics) are what the project's flags give 2017's compiler (a test checks each).

- **Your own compiler on every ROM console.** N64, PS1, PS2, PSP and GBA games can be built with your own copy of
  a compiler they use, a build no pack has (an EE-GCC, a CodeWarrior PS2, an SNC, a PSP GCC, a KMC GCC, an IDO, an
  agbcc): Setup, Compilers & tools, "Your own PS2 compiler" (one per console, in its group), given the folder it's
  in, laid out as the pack's is (`kits/owncompiler.py`). It runs exactly as the pack does (the pack's command, wibo,
  the PS1's maspsx and assembler) from your folder, which is never copied; its compiler id starts with the pack's, so
  each console’s flags treat it as that compiler. Checked on the N64, PS1, PS2 and GBA demos (a copy of each one's
  pack imported, matched and refused wrong C) and, per pack, byte for byte against the pack's own object
  (`tests/test_kits.py`); PSP's packs weren't on the machine it was checked on. GameCube, Wii and DS: see "Your
  own compiler for GameCube, Wii and DS".

- **Visual C++ 2017 for Windows PC, through wine.** The `msvc2015` pack (proprietary, installed after the user
  accepts it, 220 MB): Visual C++ 2017's last toolset (14.16, cl 19.16.27027.1) and the Windows 10 SDK it was used
  with (10.0.17763), from ojdkbuild's copies of the Build Tools, pinned by sha256. The SDK's headers are a toolchain
  of their own (`winsdk-10.0.17763`) that the pack names, so a later pack that uses the same SDK shares one copy
  (each version's folder says where it is: `includes.txt`). An install made from a toolchain's earlier entry (other
  archives, or its files laid out another way) counts as not installed, and Compilers & tools offers to install
  it again from the archives already downloaded; installs made before installs recorded their entry are judged by
  the archives they record. Two compilers, chosen per file in Settings or tried by try_compiler: `MSVC/14.16` (32-bit)
  and `MSVC/14.16-x64` (64-bit, the 32-bit host's program database DLLs beside it, so it runs by itself). wibo can't
  run them (under a patched wibo a hello world exited 99 and `#include <windows.h>` failed without a word), so on
  Linux and macOS they run through wine, which the user installs; the pack says how before downloading (`wine.py`).
  The app keeps its own prefix beside its toolchains and a wine server for it between compiles (0.2 s a compile instead
  of 2.7 s; it leaves ten minutes after the last one, or when the app quits). A build finds wine when a 2017 file builds
  (the app's build steps say where: `Console.build_env`), so a project configured before wine or the pack was
  installed builds one as soon as they are, and no older configure.py is given an argument it doesn't know. The build
  passes every path as `Z:\...`, and wine's output goes through a file: the services the first wine program starts
  outlive it and, given the build's pipe, held the build open for as long as the server ran. The older packs stay on wibo.
- **PSP.** A UMD image (read in place, also as a CSO) or the game's program, with its title and product code from
  PARAM.SFO. A PRX is placed at 0x08804000 the way the PSP loads it, then split by splat like any MIPS program; its
  import stubs are set aside and get the system functions' names (`sceIoOpen`) from the open-source PSP SDK's NID
  list, 2,491 functions in 91 libraries (on a PSP game with debug symbols it names 268 of its 274 stubs, all as the
  game's own symbols do; a NID it doesn't know keeps `<library>_<NID>`). The disc's other PRX modules come with it,
  each a segment laid out after the main program (that game: 28 modules, 9,508 more functions to decompile, 36,002
  more stubs set aside), their functions matching with CodeWarrior 3.0.1 too. The game's own debug symbols come with
  it: the symbol table and CodeWarrior's DWARF 1 (source files, prototypes, types, also for CodeWarrior PS2 games). Diffs
  read the Allegrex’s VFPU and its own instructions through rabbitizer. Compilers: CodeWarrior for PSP 3.0.1 (11 builds), the
  PSP SDK’s GCC 3.3.3 (1.3.1 and 1.7.1) and SN's pspsnc (known by its code, which moves registers with `or`: the demo built
  with it imports, matches at -O2 -G8 and rebuilds byte for byte). On a PSP game with debug symbols: 2,465 functions,
  2,458 named, CodeWarrior 3.0.1 matching its functions byte for byte. Every row of the table was then tried on the PSP
  demo and that game: autopilot matched 251 of the game's 1,968 open functions from drafts and twins 19 more, and its
  export with those 270 in C rebuilds byte for byte, from a fresh clone too. What that turned up is fixed for every
  console: the permuter now reads autopilot's drafts, get_class reads GCC 3's and SNC's vtables, SNC's C++ names
  match, a save keeps what was set aside, the export keeps switch cases in their function and links branches into
  other functions. Small data is read from each program's code, not its gp value (every module's info has one): that
  game keeps none, and the compiler test's drafts of 60 of its functions match 23 with it off against 12. Its export
  with all 28 modules (47,975 functions, 491 in C) rebuilds byte for byte in two minutes, from a fresh clone in four:
  the assembly between C functions is assembled a run at a time (1,216 objects; one per function kept ld busy for
  over 40 minutes), and 8-byte data as words (GNU as moved a module's doubles).
- **Autopilot on Windows PC.** Autopilot didn't run on PC: its free matches come from drafts that compile, and
  Ghidra's didn't (undefined4, in_ECX, a method's `this` dropped). Now it tries, for each function, exact drafts of the
  tiny shapes Visual C++ makes from a line or two of C, read straight from the code (getters, setters, constants, a
  global object's constructor call, thunks, vtable stores, float static initializers: `consoles/pc/drafts.py`), then
  Ghidra's draft made into C++ that compiles in the project (ghidra.h for its types, `this` for a method, callees
  declared by their calling convention). Each is judged like an agent's attempt. On a Visual C++ 6.0 game of 7,090
  functions, 670 have an exact draft and 524 matched for free (517 exact, 7 from Ghidra's drafts). The same drafts
  are made in the background (`app/drafts.py`, a source file at a time), follow the project's headers (a class that
  declares the function, a global's type), and `redraft` remakes one with an agent's declarations.
- **Windows PC: the frame pointer, per source file.** About half of a Visual C++ 2010 game's functions keep an ebp
  frame (/Oy-), which no C matched under the project's /O2. The import reads each source file's functions and builds
  the files that keep frames with /Oy- (`config/<version>/file_flags.json`, `scratch.frame_flags`); projects made
  before get it when the app starts, but for files with matched code. `search_flags` tries a file's flags (every
  Visual C++ flag that changes code, by version and target: `consoles/pc/clflags.py`; one choice changed at a time
  within a time budget, or the ones an agent names) and keeps what matches, as `try_compiler` keeps a compiler.
- **Windows PC games bring their own DLLs.** Only the .exe was read, but many games keep much of their code in
  DLLs of their own (#12: a 2010 racing game's .exe is small; an engine and its game logic are two DLLs). Given by
  path, a game's folder or its .exe brings the DLLs beside it (two folders down, not in a launcher's or tool's own folder):
  each is a program of the project, its source files in `src/auto/<its name>/`, its functions named from its export
  table (functions.json's "names"), built with the Visual C++ its own Rich header names (the compiler per source file),
  its calls into other programs through its import table. DLLs are relocatable and many prefer 0x10000000: the first
  keeps its address, a later one that would overlap is moved by its base relocations, as Windows moves it (`delink.py`
  does the same at build time), so `func_/D_<address>` stay names no two programs share. `ninja rebuild` and the
  rebuild check put each DLL back together against that DLL, and the import's other steps (thunks by its own import
  table, its debug symbols, classes, Reimport) read each program. Left out, each with why in the import's log: the C
  runtime, Windows' own names (a wrapper's ddraw.dll), middleware, copy protection, ASI plugins, ones the import
  can't start, and ones built a year or more after the program (mods). `consoles/pc/scratch.py` (find_modules),
  `Console.program_in` (a game that is a folder).
- **A Windows PC project rebuilds the whole game.** A PC project compiled each function and compared it with the one
  cut out of the user's .exe, but nothing put the program back together: its export was "—". `ninja rebuild`
  (tools/rebuild.py, standard library only) writes the whole .exe again, every function at its address from what
  `src/` compiles to where that is the game's code once its relocations are filled in from the project's symbols
  (a constant of its own, a string or a float, where the game has the same bytes), else from the delinked function,
  and the rest (headers, data, imports, resources) from the user's copy, and compares it byte for byte. It's the
  project's rebuild check too, so "Rebuild the game and compare" and every check of a join or a new analysis test
  the whole program with the matched C in it. On a Visual C++ 6.0 game of 11,846 functions it comes out identical
  with its six matched functions from C (constructors, destructors and exception handling), in under a second, and
  from a fresh clone of the project. Not a linker: the program's data isn't delinked, and Visual C++'s LINK.EXE would
  have to place every object, library and resource as the original did (and 2005's and later stop in wibo 1.2.0),
  so the code goes back where the game has it; moving code is the modding-ready check below.
- **A Windows game's own debug symbols.** A PC game that shipped its program database (.pdb), its linker's map or
  COFF symbols imported as if it had none. The import reads them now (Visual C++ 6.0's PDB 2.0 and the MSF 7.00 of
  .NET 2002 on, read by decompdecomp itself, no new dependency), using a PDB only with the build whose CodeView
  record names it: its functions and data get the game's names (functions.json's "names", methods as
  `Class::name`), its object files become the project's source files, and from a PDB its types, globals and free
  functions go into include/debug_types.h and each function's brief gets its prototype, parameters and locals. The
  demo built with 6.0's /Zi and /DEBUG imports with all 19 names and its two files, and C written with the game's
  own names and types matches. A .pdb or .map dropped with the game goes with it. No agent time; nothing leaves
  your computer.
- **The right Visual C++ pack at the drop.** A game of 2005-2010 was offered the 6.0-7.1 pack, and its import then
  asked for 2005-2010's: the page reads the program's Rich header (or its linker's version) as the import does.
- **Windows PC: reimport, and twins in and across your games.** Settings' Reimport works on PC projects: the
  program is analysed by Ghidra again and read by the newest rules (`scratch.reanalyse_program`), every function
  going to the source file that held its code, new code to files of its own, each matched function keeping its
  extent whatever the new analysis says there, names and each file's compiler kept, and the whole kept only when
  the code still rebuilds byte for byte. Twins never worked on PC: the targets are COFF objects, which twins read
  as nothing. They're fingerprinted now (`coffobj.py`), with names as C writes them, and code matched in one PC
  project is tried on its identical functions in another, where both files are built by the same Visual C++. A
  Visual C++ 6.0 game has 523 groups of identical functions (8 bytes or more) in itself; it and another PC game of
  the user's (a 2002 game whose program names no compiler) share no function of 32 bytes or more, so across games
  is proven on two hand-made projects only.
- **Windows PC: the compiler map, the judge's survey and range checks, over source files.** A PC game mixes
  Visual C++ versions (a 2010 game's Rich header counts files of 2010 SP1, 6.0, 7.0 and 2008), and each source file
  can have its own, but nothing measured which. `compiler_map` now works where a project's files each have a compiler
  (`app/filecompilers.py`): what the program's Rich header says built it (`Console.program_compilers`), matches by
  compiler, and the survey, which builds each file with agents' C with every compiler the program names
  (`ForkEngine.file_scores`, the file keeping its own): a function that matches with another and not its file's
  confirms it. The map spreads confirmations over neighbouring files (compilermap.build, a file for a function),
  and a run becomes a suggestion; a suggested compiler for a stretch of files, an agent's or the map's, applies only
  after a second file confirms it, walking out from the first and stopping at a file whose matches need its own
  (`rangecheck.evaluate`); refuted on both sides it's a quirk, with a note; a file nobody can tell goes to an agent.
  The Settings answer shows the survey and checks. On the demo, the file holding a function matched with 6.0
  refutes 7.1, built for real, and keeps 6.0; a Visual C++ 6.0 game's header names five 6.0 builds, so its survey
  has nothing else to try. DS has the code path (its files each have a CodeWarrior); where the ROM names no compiler
  the survey tries the project's own versions, nearest first, but a real DS game hasn't been run.
- **Windows PC: function-end reports.** Ghidra sometimes runs a function on into the data after its return, or
  into the next function. `report_boundary` works on PC projects: once three agents of two models give the same
  end (an address, or an offset into the function), the function ends there and the rest becomes a function of its
  own, open to agents when it reads as code and set aside with what agents said when it doesn't
  (`scratch.cut_function`). As a join is, it's kept only when the game's code still rebuilds byte for byte, never
  touches a matched function, and one that doesn't hold is remembered. Cutting off only the padding Visual C++ puts
  in the function's own section is refused. ROM projects still ask the user. API helpers have the tool now too.
- **Windows PC: import thunks named and set aside.** A call to a DLL's function declared without
  `__declspec(dllimport)` goes to a `jmp [__imp__Name]` the linker adds. Ghidra marks those as thunks and the
  import left them out, so their bytes became one function with the code before them, and calls to them read as
  calls into its middle (`_D_0062F7A6`). Each is a function of its own now, named after its import (`_RtlUnwind@16`
  where Ghidra knows the import's arguments), set aside with why, and its import's name is its real name, so a
  caller's brief and draft read `RtlUnwind(...)` and C that declares it either way pairs with it
  (`scratch.name_import_thunks`). Projects made before get it at start, never touching a run a matched function
  calls into. On a Visual C++ 6.0 game: 22 thunks (WinSock, DirectX, Video for Windows, KERNEL32), 21 of them cut
  out of two functions of an older project, whose code still rebuilds byte for byte.
- **Windows PC games of 2005 to 2012 build with their own Visual C++.** A game built with Visual C++ 2005 or later
  imported but built with 7.1, so nothing of it could match. The `msvc2005` pack (proprietary, installed after the
  user accepts it) has 2005, 2005 SP1, 2008, 2008 SP1, 2010 and 2010 SP1, from the decomp community's archives, and
  each runs through the pinned wibo (2010's with the redistributable's `msvcp100.dll` beside it). The import builds a
  game with the build its Rich header names (`RICH_BUILDS`), or the closest of its version and says so, and tells a game
  whose compiler isn't installed which pack to install. The demo builds with each (`build.py 10.0SP1`), imports with
  that build, and agents' C matches. Functions inlined everywhere are found one by one between the int3s these
  compilers pad functions with: the demo built with 2010 had 14 of its 19 functions found, the five in the gaps run
  together. On real games: a 2005 game without a Rich header (its linker says 8.0) builds with 2005 SP1, its 28,777
  functions rebuild byte for byte, and 8 of 9 small functions written by hand matched on the first try; a 2010 SP1
  game builds with 2010 SP1, 27,023 functions, 6,583 exception-handling stubs set aside, and 4 of 8 matched at once
  (the rest: two return types guessed wrong, a function compiled with frame pointers, which `#pragma optimize("y", off)`
  gives, and a C runtime function built for size). That game keeps an ebp frame in about half its functions: if all of it was
  built with /Oy-, a project flag would serve better than a pragma per function.
- **PC projects get the newest build tools.** A PC project kept the `tools/` it was made with, so a newer names.py
  (constructors and destructors paired by their class) or delink.py never reached one. The template's tools have a
  version (`scratch.tools_version`, the manifest's "tools"): a project with another gets them when the app starts
  (`WindowsPC.on_start`, `scratch.write_tools`), keeping its compiler and flags, in one commit and feed line, kept
  only when the rebuild check stays as it was and every matched function still matches (a unit that didn't build
  before doesn't count), and tried once per version, unless they were taken back because the project didn't build
  without them either or objdiff couldn't measure it: then again at the next start. A DS project's tools step
  checks its matches the same way. Agents' sources are never touched. A demo project made by the previous release
  got them with its rebuild identical.
- **Windows PC: `split_file`, and a compiler per source file.** A PC project's source files are runs of about 4 KiB
  of functions, so one can span two of the game's files, or two compilers (a game's Rich header often counts objects
  of Visual C++ 6.0 and 7.1). `split_file` divides one (`WindowsPC.split_source`: a unit of functions.json), kept
  only when the rebuild check stays identical and every match holds; each file can have its own Visual C++
  (`config/<version>/file_compilers.json`, which tools/configure.py reads), switched by `try_compiler` and the
  Settings panel as on the DS. On the demo, a file whose matched function 7.1 compiles otherwise stays with 6.0.
- **Newer PC games get source files of many functions.** From Visual C++ 2005 on, the linker aligns every function
  to 16 bytes with int3, and the import ended a source file at any gap between functions: a 2005 game got 19,028
  source files for its 20,863 functions, and a first build of 20 minutes. A gap that is only the padding the program's
  linker puts before most functions no longer ends a file (`consoles/pc/scratch.py`, `linker_padding`): the 2005 game
  gets 1,286 files, a 2010 one 1,324 (its Rich header counts 855 compiled files), and a Visual C++ 6.0 game, whose
  compiler pads its own functions, keeps its 1,851; the rebuild check stays identical. Projects made before keep
  their files.
- **A PC game's import says what it is and whether it can match.** A newer game said only "expect little to match",
  and a 64-bit one was refused at the drop with "decompdecomp starts PC games from their 32-bit x86 .exe". The import
  reads the program's headers (`consoles/pc/scratch.py`, `describe`): the Visual C++ version and build that compiled
  the game's own code (the Rich header's compilers, the build its linker shares; without a Rich header, the linker's
  version), how many files were built with whole-program optimisation (/GL), 32 or 64-bit, and the DRM or packer
  its sections show (SteamStub, SecuROM, SafeDisc, StarForce, Themida, VMProtect, Enigma, Denuvo, UPX), only named,
  never removed. 64-bit games built mostly with /GL and wrapped ones aren't started, each with what it means (a 32-bit
  game built mostly with /GL starts in harness mode: item E, Recently done; games built with Visual C++ 2017 and newer
  were too, until they built with 2017's: see above); a game of a version the packs don't have imports with the
  nearest they do, told what can't match until its compiler comes.
- **C++ classes on Windows PC, by their own names.** A program built with `/GR` keeps each polymorphic class's
  name (`.?AVClassName@@`) next to its vtable, through the RTTI Complete Object Locator. decompdecomp reads it:
  `get_class` lists the classes (templates and nested names written as C++), each with its vtable, virtual functions,
  base classes and the functions that store its vtable (constructors, destructors); `get_function` names the class
  of a virtual function, and Ghidra's draft of a method reads `Class::func_<address>(...)` with `this`. Methods
  written that way match, and a renamed one still does. A 2008-era game: 1,522 classes, 3,517 methods drafted as
  `Class::method`; a 2014 rebuild of a 2004 game: 557 classes, 2,940; a game of about 2000 built without `/GR`:
  only the 34 classes of its MFC library. Their fields, and the classes of code built without `/GR`: next item.
- **Struct layouts and class fields on Windows PC.** x86 has its reader of what each function does with pointers
  (`arch/x86_fields.py`): `this` in ecx, the arguments on the stack (through esp, followed across pushes, calls and
  `__chkstk`, or an ebp frame), the words loaded from them, globals. `guess_struct` and the brief's layout lines
  work on PC projects as on MIPS games (a struct through `this`, arg0-arg3, what a function returns, a global), and
  `get_class` shows each class's fields (offset, type, which functions use them), merged across its methods, with its
  bases' inherited. Classes of code built without RTTI come from the vtables its constructors store, named
  `Class_<vtable address>` until the vtable gets a real name. The demo's entity struct comes out field for field
  (bar one written only as an array element); a C runtime's FILE comes out as FILE is. A game of about 2000 built
  without `/GR`: 458 classes (424 from its code), 4,917 of its 11,696 functions with a layout for an argument; a 2001
  game without RTTI: 38 classes (every vtable its code stores), 2,544 of 4,793; a 2008-era game: 1,980 classes (458
  of code built without RTTI), 15,632 of 20,863; a 2014 rebuild of a 2004 game: 593 classes, 11,664 of 24,784, its
  entity classes' position, matrix and model index where the community's headers have them. Reading a game takes 5
  to 15 seconds, once per change to the program or its functions' extents (a rename reads only the names again).
- **Constructors and destructors on Windows PC.** A Visual C++ game's small exception-using functions are often
  constructors and destructors, and a class's two are at two addresses: named after an address, only one paired, and
  a destructor written so (`func_004D9DD0::~func_004D9DD0`) was refused outright. An agent now writes
  `CFoo::CFoo` for one function and `CFoo::~CFoo` for another; the attempt gives each that real name, and names.py
  pairs `??0CFoo@@...` and `??1CFoo@@...` with the original's symbols, calls from other functions included.
- **Windows PC: exception-handling stubs are out of agents' way.** C++ built with Visual C++'s `/GX` puts the code
  that destroys a function's local objects during an exception, and its handler, in `.text$x`, which the linker puts
  after all of the program's code. Ghidra takes each stub for a function, the smallest in the project, so agents were
  handed them first. The import now sets aside the stubs in the run that ends the code (`scratch.exception_stubs`),
  with why (functions.json's `generated`), and projects made before get it at start. On a 2000s Visual C++ 6.0
  game, 4,677 of 11,877 functions, every one in that run and none in the main body or the C runtime; on a 2000s game
  rebuilt with Visual C++ 2008 tools, where dynamic initializers follow the run, 6,581 of 24,843. Hand-written
  assembly on PC isn't recognised yet (x86 has no `asm_reason`).
- **Pieces of functions joined on Windows PC.** Ghidra starts some functions in the middle of others: a lone
  epilogue after a call it took for one that never returns (`throw`), a catch block or an `__except` filter after
  the function's return. Neither part could match. Code that reads or restores ebx, esi, edi or ebp before saving
  or setting it is joined to the function before it when that one runs on into it, set up the ebp frame it reads,
  or jumps into it with a short jump (`arch/x86.piece`, `consoles/pc/scratch.merge_pieces`): on a PC game of about
  2000, 181 of 11,877 functions. MSVC's exception-handling funclets at the end of the code read their parent's
  frame too, and the first follows a function with a frame of its own: they're set aside first, and no join takes one.
  PC projects have a rebuild check now: the program's code put back together from the delinked functions
  (`scratch.check_code`). It found two older analysis faults, fixed for new imports: functions found in gaps lost
  the zero bytes their last instruction ends with (`ret 8`), and a jump table running into the next one had its
  entries relocated twice. Older projects get what the import learnt when the app starts or on Check again, one
  step at a time (the manifest's `analysis`): the repairs, the stubs set aside, then the pieces joined, never a
  stub; each step that changes code is kept only when the code still rebuilds byte for byte (on that game: 23
  tables, 390 functions, 179 pieces). Agents' `join_functions` works on PC too.
- **Save destinations belong to each project.** Settings restores the project's last successful manual save
  destination when it opens again, in ROM and project mode. A restored ROM project starts with its linked save
  folder selected. Paths stay local, failed saves keep the old choice, and a backup does not move autosave.
- **Saved guides keep your notes.** Saving creates a basic README only when one is missing. Later saves update
  counts and visuals inside hidden comment pairs, preserving the rest of the guide. A local SVG progress card
  shows completion, platform and a function map in ROM and project mode; it contains no game code.
- **Real names on Windows PC.** A PC project names functions and data by address (`func_0041B470`, `D_0066DDA4`),
  and `tools/names.py` pairs them with the original's symbols by that address, so rename_symbol refused them. A real
  name is kept by address in `config/<version>/functions.json` ("names"), and names.py takes it as that address in C
  and C++ (a method's too): the function and its callers still match. The report keeps the original's symbol, so the
  function's row does too, and agents find and call it by its real name.
- **The compiler of each object file, from a PS2 game's symbols.** Games linked by CodeWarrior's linker are often
  GCC's code with CodeWarrior's C library: the three with symbols had GCC's mark on 91-93% of their object files.
  The one that built most of the code is the game's, and SN's GCC is told from Sony's by its own code; the others'
  object files get their ranges at import, and Check again suggests them to older projects through the range check.
- **Polishing reaches every function, then tidies each file.** A floor of 8 instructions and a ceiling of 400 kept
  polishing off a game's smallest and biggest functions for good: every size comes now, the middle first, and a
  function three tries didn't make readable is left. Once a source file's functions are all readable, a helper tidies
  it: types it shares with other files in one header, fields and classes named, the globals it still knows by
  address named (read_data first), dead declarations gone, one naming style (`tidy_done`).
- **Every compiler of the console, then the test of them all** (N64, PS1, PS2). The import offers to install the
  console's missing compilers, and a project page offers it until the first match; the compiler test then tries
  every one. A guess from the program alone can miss: one game's GCC code leaves its return delay slots empty as
  often as CodeWarrior's.
- **PS2 programs splat couldn't read** (#44): one without section headers, one whose DNAS block is marked as
  register info, one whose sections have no names, one with an empty section below its code. All import now.

- **A CodeWarrior version per source file on GameCube and Wii** (#26). A project started from scratch builds a
  source file with its own version when its `Object(...)` names one (`mw_version="GC/1.2.5"` in configure.py, which
  dtk-template reads): `try_compiler` switches a function's file, or tries them `"all"`, and Settings switches a
  file, a range or the whole game, keeping every file whose matches still hold. An agent found a file whose code
  matched only with GC/1.2.5 and GC/1.1 where the project built everything with GC/1.3.2; a file that mixes versions
  is split first (`split_file`), then the new file switches. Public decomp forks still build with their project's
  own compilers.
- **Visible progress while waiting.** Saved projects, room setup, exports, project checks, compiler changes and
  installations show a labelled work bar beside their logs. The bar clears on completion or failure; saved-project
  cancellation clears it too. Each action says when it starts and finishes, or why it stopped. Upload percentages
  still measure bytes transferred.
- **Names in project mode.** rename_symbol renames a function or a global in a project too: in the game's symbols
  (DS: ds-decomp's symbols.txt; GameCube, Wii: dtk's) and in every source and header file, kept only when the game
  still rebuilds byte for byte and every match holds. Polishing's names were local only before (func_0205d0f4,
  data_0222f194 stayed). Windows PC's names come from addresses (`names.py`): it says it can't rename yet.
- **Polishing on every console.** Helpers that make matched code readable (real names, types, a comment) worked on
  ROM projects only: a DS game at 57% had nothing to choose. In project mode a rewrite goes through the project's
  own file and is judged like any compile of a matched function: committed when it and the file's other matches
  still match, else the file is put back. Helpers there keep the function's name and describe types in the project's
  headers (edit_file).
- **Agents join what the rules miss** (project mode). `join_functions(function, with_function, reason)`: once 3
  agents of 2 models say two functions are one the analysis cut, the console joins them (DS: `recover.join_functions`,
  across two source files too), checked as an analysis is (the game rebuilt byte for byte, else taken back), never a
  matched function; a refused join is remembered. Check again only ever joins, so what agents joined stays. A
  console that can't join yet (GameCube/Wii) isn't offered `join_functions`, and a join is refused before any votes
  are recorded, so nothing goes into `joins_refused`.
- **What no C makes is out of agents' way, and progress counts the rest.** On a DS game 159 of 557 open functions
  were pieces of others (ds-decomp's symbols in the middle of functions: a lone epilogue, a register save running on
  into the next symbol, a lone `bx ip`), each given up on by five to seven agents in turn. ARM code that pops pc
  without having pushed, jumps through a register its caller set, uses r4-r11 before saving them or never returns
  is set aside (`arm.piece`), and a
  DS project joins such pieces to the function they belong to (`recover.merge_pieces`, checked by dsd): on that game
  119 joined, 4 functions matched at once with the C agents had written, no match lost, the ROM still identical.
  What shapes can't tell, agents can: `release_function(..., not_c=true)` with the reason, and once 3 agents of 2
  models agree the function is set aside, red in the map, until the user gives it back. Percentages and counts leave
  set-aside code out. **Check again** (About this project) looks at a project with what the running version knows;
  it also runs before helpers start, once after each update.
- **PlayStation (PS1) games from your own copy** (beta): a disc image (BIN, ISO or CHD; SYSTEM.CNF says which
  program it boots) or its PS-X EXE, with the disc's overlays. Functions are built as PSY-Q games were: GCC 2.5.7,
  2.6.0, 2.6.3, 2.7.2 (or its CDK build), 2.8.0, 2.8.1, EGCS 2.91.66 or GCC 2.95.2, then maspsx, which does what
  Sony's assembler ASPSX did, then GNU as; the import tries them on the game’s code. BIOS call stubs and GTE
  code are set aside as assembly. The demo game matches function by function and rebuilds byte for byte; no real
  game is tested from start to end yet. A disc whose boot program is a loader gives the program it loads
  (`exe.loaded_program`), and where splat's guess at the code misses the entry point (a loader that is mostly a
  picture: 1 function found), .text is where the code's returns and frames are (137). Overlays inside an archive file (a
  game's areas, each with its code, one after another) are found too (`overlays.embedded`): on one PS1 game, 77
  overlays in a 68 MB file, 26,483 functions besides the program's 2,398.
- **Nintendo DS games from your own copy again** (beta, #23): a ds-decomp project for the ROM, as in 1.0.2, now with
  all 24 CodeWarrior for DS versions and a version per source file (`config/<version>/arm9/file_compilers.json`, as
  DS decomps keep it). `try_compiler` switches a function's file to another version, or tries them `"all"`, and
  keeps the one it matches with when the file's other matches still hold: a game whose code mixes 1.2 and 2.0
  (1.2's `ldmia {..., lr}; bx lr` epilogue) no longer sticks at 80-95%. Machine drafts are the gap: a ds-decomp
  project keeps no assembly for m2c to read.
- **DS functions only pointers reach.** dsd's analysis follows calls, so callbacks, state tables and everything they
  call stayed outside any function (77% of one game's main program), and functions calling across those gaps never
  reached 100%. `consoles/nds/recover.py` finds them by their starts, adds their calls and pointers, and drops what
  dsd refuses to delink: 1,784 more functions in that game, every match kept. Projects made before it get them once
  when the app starts (`ForkEngine.reanalyse`): kept only when the rebuilt ROM is unchanged, and the project's
  activity says so. dsd also ended `.text` at the last function it found, and the 45 KB of code after it was
  `.rodata` to it, its 19 calls from `.text` unrelocated: `.text` now ends where that code does
  (`recover.extend_text`), with 207 more functions and 13 source files of their own. 2,987 functions in all.
- **A DS game rebuilt byte for byte.** The link stripped what nothing points at, and nothing points at an overlay
  holding only data (the game loads it by number): those came out empty, every overlay after them moved, and the
  rebuild differed in 209 overlays and every pointer to them. It links everything now (`-nodead`), and the header
  gets the copy's secure area checksum (of the area encrypted, which a dump no longer is; dsd left it 0). The game
  that differed rebuilds identical, its 1,784 recovered functions included. Projects made before get their build
  fixed at start (`scratch.write_tools`, kept unless an identical rebuild stops being one).
- **The permuter's real rewrites in forks.** decomp-permuter got no header in a fork, so it refused every
  function ("Syntax error in base.c": `u16` was no type it knew) and only the six simple rewrites ran, in every
  fork and on DS. It now reads what the function's file includes and declares.
- **Model routing.** Each model's share of its claims that matched, in the project, tells the models at work
  apart (on an N64 game free models matched 14-25% of what they claimed, stronger ones 42-77%). A model well behind
  the strongest one at work leaves functions given up on three times to it, and the strongest takes those first;
  near misses already go to the permuter. Nothing changes until two models have 20 claims each.
- **Helpers' effort.** The launcher's Effort, opencode's until now, is every helper's: Claude Code's (`--effort`,
  Low to Max with Extra high), Codex's (`model_reasoning_effort`, Minimal to Extra high) and the API helper's
  (OpenAI's `reasoning_effort`, Minimal to High, for servers whose models reason). A model at another effort is a
  helper of its own (`claude-opus-xhigh-1`), so its matches and spend are counted apart.

- **Agents try before they release, and say what a function waits for.** On a large x86 game agents released
  functions seconds after claiming them, untried (12,565 releases, median 5 s). release_function now answers a
  release before compile_and_diff's move-on rule once with what to do; a release without a compile doesn't count
  against the session; `needs=<function>` records a prerequisite: the function waits (claimed last), the one it
  needs goes first and is handed over, and the match brings the waiting one back first. Notes saying "already
  matched" on a function that doesn't match are marked out of date.
- **Rooms that say what's happening** (1.0.4-alpha). A guest waiting for the host sees "Waiting for the host to let
  you in" over the project, not an empty one and a red "Room offline"; then "Getting the host's work", counting down.
  A new guest starts at the room's newest event instead of replaying its history into the feed and notifications,
  and one that was away catches up a page at a time (the sync started from nothing at every start). Each computer
  has a colour on its agents' names, the same on every screen, and the Agents tab lists what the room's other
  computers' agents are on. A git project's join waits to be let in (with approval on, it failed), and a declined
  or removed guest is told so.
- **Room presence during slow syncs.** A separate heartbeat keeps members online while importing the host's work
  or rebuilding a source project. Sync failures and recovery are logged, and syncing continues automatically
  after a temporary connection failure. Applies to ROM and project rooms on every console.
- **Bring saved ROM progress into a room.** When joining with a game already imported, saved matches the host has
  not matched yet are submitted for the host to verify. Better unfinished attempts are shared when both projects
  use the same compiler settings; functions whose layout or name differs are skipped.
- **A standalone app.** Its own window (GTK and WebKitGTK) and a tray icon, so closing the window doesn't stop
  helper agents; **Quit** ends everything the app started. Only helpers the app starts work on projects: the old
  `decomp mcp` bridge is gone, and the first start removes its registrations from your agents. A development copy is
  a separate app (`~/Decomp-dev`) that never touches the installed one.
- **Helpers that restart by themselves**, with backoff; on a usage limit they wait until it resets. The API helper
  (any model with an API key) is the main helper: the app runs its whole loop.
- **One notification centre** (the bell) for every project, and **Report a problem** on every page.
- **Save and restore** (ROM projects): the work as plain files in `progress/`, every few minutes; **Open a saved
  project** rebuilds it on another computer from your own copy, and judges every function again.
- **Reimport a ROM project** (Settings): replace the split from a newly selected copy, keeping matched C only where
  its target is unchanged, plus notes, settings, saves and the names agents gave (functions are paired by address).
  A matched function the new split doesn't have keeps its C in a note. PC projects reimport too (Ghidra again);
  other project-mode consoles can't yet: their project's own analysis makes the functions (DS's Check again redoes
  what decompdecomp adds to it; GameCube/Wii's doesn't yet: Next).
- **Polish matched code** (ROM projects): helpers give matched functions real names, types and a comment; a change
  counts only when the function still matches. The project shows matched and readable.
- **Shared knowledge**: what agents learn about a game reaches every agent once helpers of two different models
  agree on it.
- **Twins across your games**: code matched in one of your games is tried on the identical functions of the others
  (libraries, the compiler's runtime). No agent time; nothing leaves your computer.
- **A real permuter**: decomp-permuter rewrites near misses on the parse tree, weighted per compiler, on spare
  cores at a low priority. On nine near misses made from the demo ROM's functions it matched all nine, the old
  regex rewrites five. They stay as the fallback, for C decomp-permuter can't parse.
  A user can also start a bounded deep search for one unmatched function. It shares the background worker pool,
  honours the time and variant limits, and records only improvements that pass the normal judge.
- **Better drafts**: m2c drafts every function in the background, from the header declarations its code uses, and
  again when they change; `redraft` runs m2c with an agent's own declarations; methods of known C++ classes are
  drafted as `Class::method`. On GTA San Andreas, 37 of 40 sampled drafts read the header (none did before).
- **Flag search** (`search_flags`, MIPS): each flag of the compiler changed once, up to 12 builds; an agent can
  name the ones to try (`flags=`), from that same list. PC and Xbox games started from scratch: per source file,
  over every Visual C++ flag that changes code, by version and target (`consoles/pc/clflags.py`).
- **PS2 debug symbols** (#3): names and sizes from the symbol table; from STABS the source files as units,
  prototypes, parameters and locals in the brief, every type and global in the header; the same from the DWARF 1
  CodeWarrior writes (.debug, .line), with the line each function starts on. Big headers: the brief
  carries only the declarations the function uses.
- **PS2 kernel calls named**: the stubs (`addiu v1, N; syscall; jr ra`) get the kernel call's name: 154 in GTA San
  Andreas, 129 in Ridge Racer V.
- **Consoles as packages**: one folder per console (`consoles/<id>/`), a template and a conformance test. PS1 and
  GBA were public decomps only after the rewrite; PS1 has its package, and GBA's is back with its header check,
  its demo, its splitter, its judge and its export.
- **macOS app**: a native Cocoa/WKWebView window with the private window user agent,
  native open/save panels, downloads, Edit/Reload/Quit menus and the page's close confirmation. A uv source installer
  creates a Finder app in `~/Applications`. Intel and Apple Silicon CI exercise portable regressions and the hidden
  native window (Intel without the N64 demo's linker: Homebrew builds no Intel bottles). KMC GCC/binutils require
  Rosetta on Apple Silicon; unavailable Linux-only compilers remain unavailable. PS1 GCC 2.6.3 builds natively from
  pinned source on Intel and Apple Silicon Macs with Xcode Command Line Tools; GCC 2.7.2, 2.7.2 CDK and 2.8.1 use
  pinned native Apple Silicon builds with maspsx; the other PS1 GCCs and EGCS 2.91.66 need Linux, or Windows through
  WSL 2. The assembler helper uses the app's Python rather than Apple's older system Python. Mac workers use
  per-thread QoS so they don't lower the whole app's priority.
- **Linux packages**: a `.deb`, an `.rpm` and an AppImage with their own Python, built for each release.
- **Windows native app**: a WebView2 window, Start menu and desktop shortcuts, and a native tray icon.
  A custom native caption follows the app's theme, with Windows resizing, snapping and drag-to-restore. Scrollbars
  follow the page's theme too. Closing asks whether to keep helpers working. Kernel jobs end helper children after
  a session or an app crash. Tools have pinned Windows builds; Linux-only compilers use WSL 2 with Linux-side tool
  and build caches. Windows CI checks the native and portable code beside the existing Linux checks.
- **Struct layouts from loads and stores** (MIPS: PlayStation 2, N64; x86: Windows PC, Xbox). Every load and store
  through a function's pointer arguments, the pointers loaded from them and globals, made into types along the call
  graph: the brief names each pointer argument's likely fields (offset, width, how many functions agree),
  `guess_struct` writes the struct as C, says where else the type flows and which name matched code already gives it.
  Checked against the structs agents gave matched functions on GTA San Andreas: 95% of the offsets it proposes from
  other functions are right. x86's reader is `arch/x86_fields.py`; PowerPC and ARM need theirs (`Arch.field_accesses`).
- **Range checks** (MIPS ROM projects). An agent's "this range was built by another compiler" is a hypothesis: the
  judge tests the functions next to it (their matches, agents' attempts, the survey, habits), and where nothing
  settles it the nearest neighbour goes to an agent as a task. A range applies once a second function matches only
  with its compiler; refuted neighbours on both sides make it a quirk (dismissed, with a note on the function). The
  applied ranges are checked again the same way, by themselves. On GTA San Andreas's 72 ranges: 12 confirmed, about
  25 resting on one function, about 36 with no function whose C needs their compiler.

- **Compiler map** (MIPS: PlayStation 2, N64): which compiler built each part of the game. Measured on
  GTA San Andreas, compilers' habits only rule compilers out (-G0 code never reads through `$gp`; its CodeWarrior
  code never uses branch-likely), so what rules a compiler in is the judge: the survey builds agents' C for unmatched
  functions with each compiler the project uses, and C that matches with another compiler (and not today's)
  confirms it. Confirmations spread over their neighbours (one object file is one compiler) up to the furthest
  evidence; a run big enough becomes a suggestion, checked against every matched function. The ROM map shows it
  (Compiler view); agents read it with `compiler_map` and in `get_function`.
- **C++ classes from the game's code** (MIPS: PlayStation 2, N64). Constructors store their class's
  vtable into the object; from those stores decompdecomp finds each class, its virtual functions, its base class and
  every field its functions touch (offset, type). Agents read them with `get_class`; `get_function` names the fields
  of `this` a function uses. On GTA San Andreas: 507 classes, and the recovered entity layout (position at +4, matrix
  pointer at +0x14, model index at +0x22) is the one found by hand. Why: functions with virtual calls matched 7% of
  the time against 62% for the rest, because agents guessed the layouts.

## Next

### Your own compiler for GameCube, Wii and DS

Their projects (dtk-template, ds-decomp) take CodeWarrior by version from the community's compilers archive, which
holds every build known, so no game has needed one of its own yet. When one does: the project's build gets a
compilers folder of the user's beside the archive's (dtk-template's configure.py reads one), and the console lists
its versions (`Console.kit_compilers`), as Windows PC does for Visual C++ through `--own`.

### GameCube, Wii and DS: the rest of the table (#232)

PC got these first; these are the columns still short. In progress this round: a DS autopilot that says why it has
no drafts, and the DS latest/best attempt switch (PR #254). The rest:

- **Drafts in project mode** (`app/drafts.py`, `app/forkengine.py`). The background drafter starts only for a ROM
  project or a console whose `own_drafts` is set (PC), and `redraft` refuses a project-mode console that isn't PC: a
  GameCube or Wii m2c draft is made once and never follows the headers, and DS has no draft at all, because
  `forks/drafts.py` looks for assembly in the project tree and a ds-decomp project keeps only delinked objects. Make
  the drafter cache and remake m2c drafts when a header changes, let `redraft` pass an agent's declarations to m2c
  (`seeds.generate_from_asm`), and for DS read the unit's target object (`ForkProject.unit(...).target`) or write a
  temporary `.s` for m2c. The DS autopilot's "no drafts" guard is in progress this round.

- **C++ methods as `Class::method` on GameCube, Wii and DS.** The rewrite is `Arch.method_draft`, which only x86 has
  (`arch/x86.py`), and the class reader is MIPS and x86 (`classes.py`); both need the PowerPC/ARM readers in "C++
  classes and struct layouts for PowerPC and ARM" below. Then `_method_draft` (`app/forkengine.py`) and the brief's
  class lines work without a console-specific branch.

- **Check again and Reimport on GameCube/Wii; Reimport on DS** (`Core.recheck`, `Console.on_start`,
  `Console.reimport`). Check again calls the console's `on_start`; GameCube/Wii's only sets aside, once, the library
  code dtk's signatures name (`GameCube.on_start`), and `reimports` is PC's alone. Give `consoles/gc_wii/scratch.py`
  an analysis step like DS's `consoles/nds/recover.py` (dtk's splits and assembly, through `ForkEngine.reanalyse`),
  then a reimport that runs dtk again and pairs functions by address; DS's reimport runs `dsd` and `recover.py`
  again.

- **Compiler map, survey, range checks and flag search on GameCube, Wii and DS** (`app/filecompilers.py`,
  `app/rangecheck.py`, `ForkEngine.search_flags`). The map and the judge's survey work over source files where
  `Console.file_compiler` is set: a GameCube, Wii or DS program names no compilers, so the survey tries up to six of
  the project's own versions, nearest its own first, and range checks use the same candidates; a public fork's build
  decides alone. Their agents are offered `compiler_map`. `search_flags` is not offered, because `Console.file_flags`
  is `None`: start with per-file flags in dtk's `configure.py` and DS's build config, then `file_flags`/`flag_variants`
  as PC's.

- **Pieces of functions on ROM projects and GameCube/Wii** (`Console.join_functions`, `rom/split.py`,
  `arch/mips.py`, `arch/ppc.py`). DS (`recover.merge_pieces`) and PC (`scratch.merge_pieces`) join what their
  analyzers cut, and their agents are offered `join_functions`; N64, PS1, PS2 and GameCube/Wii have neither a piece
  rule nor a join (GameCube/Wii refuse one before any votes and don't offer the tool), though a saved layout can be
  joined (`rom/split.join_saved_functions`). Add `Arch.piece` for MIPS and PowerPC, then a ROM project join that
  keeps the split's layout and rebuilds; GameCube/Wii join in `consoles/gc_wii/scratch.py` as DS's does.

- **Kernel and SDK library code set aside and named (N64, GameCube, Wii, DS)** (`Console.sets_aside`,
  `consoles/*/scratch.py`, `arch/arm.py`). PC and Xbox set aside the code their compiler and libraries generate, and
  GameCube and Wii the library code decomp-toolkit's signatures name (the part its 140 signatures cover,
  `consoles/gc_wii/dtklib.py`); the rest of their SDK, and everything on N64 and DS, needs signatures or a hash list
  made from the user's own SDK libraries (`Console.library_candidate`, `kits/` for SDKs). DS's BIOS calls are set aside
  as assembly without their names; its `svc` numbers would be named as PS2's syscalls are
  (`consoles/ps2/syscalls.py`).

- **The game's own debug symbols on N64, PS1, GameCube, Wii and DS** (`Console.debug_info`/`debug_of`,
  `consoles/ps2/debuginfo.py`, `consoles/pc/debuginfo.py`). PS2 reads STABS/DWARF 1 and PC its PDB, map and COFF
  symbols; these consoles return nothing. Start with a map or SYM file the user's copy has (the common retail
  formats carry none), then the DWARF a full ELF or development build keeps, and give the function's brief its
  prototype and types through `debug_brief`.

- **Saved best attempts in a new copy (project-mode games)** (`app/saves.py`, `_save_best` and `_judge_saved`). A
  project's save writes each open function's closest attempt, but restoring a save judges the matches and leaves
  `best/` behind. Open those attempts in the new copy too, by function name, and keep them as the functions' best.

### PlayStation 3 from your own copy

ROM mode, as the PS2 and PSP: you give decompdecomp the game's program decrypted (EBOOT.ELF: a SELF is refused, it
never decrypts anything), it splits it (the module descriptor's functions first, then calls and prologues), and the
judge links each candidate at its address and compares what each instruction refers to (`arch/ppc64.py`: TOC slots,
function descriptors, the call-site TOC restore). Its imports are named from their NIDs and its kernel calls from
their numbers (PSL1GHT's lists, MIT), and their stubs set aside. It builds with the free ps3dev GCC (the demo) or your
own SDK's compiler (the `ps3sdk` kit: the game's `.comment` stamp picks the copy). Every feature of the table ran on
its demo (`projects/demo-ps3`), and a decrypted retail game (22,482 functions, SDK 2.5.0) imported whole: its module
descriptor (Sony's 8-byte pairs), its import stubs (all 194 named), its nameless sections and its SDK read as they
are, and its functions matched through the judge with Sony's GCC rebuilt from its GPL source (SDK 2.5.0, the
game's own), a getter of a global among them: that game reached its globals through GCC's minimal TOC (r30), which
the import reads off the code and builds with (`-mminimal-toc`), and its linker didn't narrow any TOC load. What's left:

- **The period compiler without an SDK.** `packaging/ps3-gcc/` rebuilds Sony's `ppu-lv2-gcc` (SDK 1.9.0, 2.5.0, 2.7.0) from
  the GPL parts of its published source; its `toolchains.toml` entries wait for it to be published.
- **Drafts.** m2c has no PPC64 target: a ROM-mode Ghidra draft (as PC's) would give PS3 drafts, autopilot's draft
  phase and `redraft`.
- **The processor's readers.** `arch/ppc64.py` has no field accesses (`guess_struct`), class reader (`get_class`),
  piece rule or compiler map yet; the unstripped program's DWARF types and prototypes aren't read either.
- **Later:** the rebuildable export, PRX modules, SPU programs.

### Xbox: what's next

The original Xbox is a beta PROJECT-mode console: decompdecomp reads your default.xbe (or an .xiso / Redump .iso),
makes it a Windows program at the same addresses, and from there it is the PC path (Ghidra, COFF objects, objdiff,
`ninja rebuild`, which writes your default.xbe back byte for byte). With your own XDK set up in Setup (a kit:
`kits/`), its library code in .text is set aside and a game of an early XDK builds with that XDK's own Visual C++.
On Windows a game of Visual C++ 7.1 needs your XDK: the msvc pack's 7.1 doesn't start there, the XDK's copy does.
Three retail games imported and rebuilt byte for byte (thousands of functions each). All three were built with
link-time code generation (/GL, /LTCG), as most Xbox games were: the import tells it from the program (or the import
dialog says), units build in harness mode (`tools/ltcg.py`: the unit, a driver calling its functions as the game's
call sites do, and stand-ins, linked /LTCG by the compiler's own linker through wine), briefs show each function's
convention, `standins_for` writes a starting harness, and a register-convention function of a retail game matched
through its driver. Briefs also say when a function is a member function (its `this` in any register) and of which struct,
and an attempt whose function got another convention than the original's says which registers differ. What's next is
real games: a whole one rebuilt from C, then the console's status can say recommended.

### Game Boy Advance from your own copy

ROM mode, as 1.0.2 had it: luvdis (MIT) finds the functions, agbcc (pret's GCC 2.95 rebuild, built from source on macOS) compiles the C, the
ARM/Thumb judge links each candidate at its address and compares the bytes, and the export rebuilds the cartridge.
The console, its header check, its demo, the luvdis splitter, the ARM/Thumb judge, editing and the export are back
(`consoles/gba/`, `projects/demo-gba`): the demo imports, all 123 functions are found after splitting/adding the
merged ones, 107 of the 114 with C match through the engine, and the export rebuilds it byte for byte with 71
functions as C. What's left:

- **Compilers and ranges.** The console lists `agbcc` and `old_agbcc` (some early games, and the SDK's sound
  engine): `try_compiler`, `search_flags`, the compiler comparison and suggestions can give a function or an address
  range `old_agbcc`, and the export builds each function with its own. A suggested range is checked on its
  neighbours with the judge (on the demo, set to `old_agbcc`, an `agbcc` range from one function was confirmed by 7).
  `search_flags` tries the flags each compiler takes: neither takes GCC's `-fno-schedule-insns` or `-G`, and only
  `agbcc` has `-fprologue-bugfix`. Still missing: `agbcc_arm` (ARM code) as a selectable compiler, and the compiler
  map, whose habits that rule a compiler out read MIPS code only. The local saved-C compiler comparison works in ROM
  mode on GBA, but project mode does not yet have this comparison panel.
- **Free matches.** ARM/Thumb look-alikes and twins, and the permuter's GBA weights (`agbcc` and `old_agbcc` now map
  to GCC's weights, but it wasn't run here); twins across games need the per-function Thumb mode too.
- **Code readers.** C++ classes (`get_class`), struct layouts (`guess_struct`, no `Arch.field_accesses` for ARM) and
  the game's own debug symbols aren't GBA readers yet.
- **Pieces.** The analyzer finds pieces (`arch.arm.piece`), but ROM projects have no join tool; `report_boundary` and
  saved-layout joining work at 2-byte boundaries.
- **Tidy** a source file is project mode only; a GBA ROM project's C is the database's.

Only agbcc's free tools are needed; the BIOS, Nintendo's SDK and the cartridge logo never are (the demo's logo is
blank).

### Newer Windows games (Visual C++ 2012, 2013, 2015 and 2019+; 64-bit)

PC projects build with Visual C++ 6.0 to 2010 and 2017 (phases B and C are done, and 2017's games: Recently done). The
import already tells a newer game apart (its build, /GL, 64-bit, DRM); what's left, one phase at a time. Visual C++ 2017's
compilers are installed (`msvc2015`, Recently done), build 2015's and newer's games (the nearest the packs have), and can
be chosen per file. A game built with a Visual C++ no pack has (2012, 2013, 2019, 2022, or another build of a packed
version) builds with your own copy of it when you have one: the `visualcpp` kit (`kits/`), set up in Setup from your Visual
Studio's VC folder, matched to the game's Rich header by build (2015 and newer through wine); without one it builds
with the nearest pack's compiler, which little of matches until decompdecomp has that version. A new version also joins
a pack (2015's Update 3 is to join `msvc2015`, beside 2017) or comes in one of its own (`msvc2019`...: a `[msvcYYYY]` entry
naming its SDK in `headers`), and goes into `RICH_BUILDS`, so its games build with their own compiler instead of the nearest.

- **What 2005-2010 still lacks.** The newer exception-handling tables (`__CxxFrameHandler3`) need the stub rules
  tested again (a game rebuilt with 2010 tools: 6,583 stubs found; a 2005 game built without C++ exceptions: none).
  2005's RTM isn't in the pack: its Rich header build is SP1's (50727), so SP1 builds both, and a game of 2005-2006
  may need RTM (decomp.me's `msvc8.0`). wibo 1.2.0 doesn't run these compilers' linkers (`lstrcmpiW`, added to wibo
  after it), which only the demo's build needs. On a Windows computer the pack is untested: there the compilers need
  their C runtime (msvcr80, msvcr90 through side-by-side manifests, msvcr100), which wibo has built in.
- **D, 2012-2013, then 2015, then 2019 and newer.** The same, per generation: SSE2 float code by default from 2012,
  and one toolset for 2015's updates (Update 3 brought the new SSA optimizer). Until then 2015's games build with
  2017's 14.16, 2019 and newer's too, 2012-2013's with 2010 SP1. A game linking the C runtime from DLLs builds with
  /MD from 2015 on; older games doing so (msvcrt.dll, msvcr71...) don't yet. /MD is the whole project's, from the
  program: a DLL of the game's built the other way (/MT where the program has /MD, or the reverse) builds as the
  program does, and its calls into the C runtime may not match; the import says which. Giving each program its
  own needs per-file flags that a file keeps through split_file.
- **E, whole-program optimisation.** A 32-bit PC game built with /GL no longer is refused: it starts in harness mode
  (forks/ltcg.py, as Xbox games do), and each unit builds through its driver and /LTCG by Visual C++'s own linker
  once the driver defines `HarnessEntry`, plain until then. The import asks the user whether the game used /GL
  (`import_options`), or reads it from the Rich header, which counts the /GL files but doesn't name them: a game with
  only some gets a driver skeleton for every unit too. What's left: 64-bit games have no harness (its calls and
  conventions are 32-bit x86's), so one built mostly with /GL is still refused, and in one with only some /GL files
  those files' functions can't match; the linker runs through wine, whose lack is still found at the first harness
  build rather than at import.
- **Visual C++ 2017 on Windows, and /Zi under wine.** On a Windows computer the 2017 pack is untested. Under wine,
  /Zi with /FS fails (C1902: no mspdbsrv), which no project's build uses.
- **F, 64-bit games, what's left** (64-bit games start: Recently done). Each Visual Studio version's own 64-bit
  compiler, with its pack (2017's builds every 64-bit game until then); your own Visual C++ copies (the `visualcpp` kit)
  are now read for both their 32-bit and 64-bit compilers, including an x64-only copy, with distinct ids and
  target-filtered choices (user-supplied Wine compilers get the build environment even without a downloaded pack).
  Visual C++ 2019 and newer write a 64-bit C++ function's exception data in another form (`__CxxFrameHandler4`'s,
  their default), which `funclets_x64` doesn't read yet: such a game's funclets stay functions of their own, which no
  C makes. Autopilot's exact drafts of tiny shapes (`drafts.exact`) read 32-bit code only: a 64-bit game gets Ghidra's
  drafts. PDBs and maps of 64-bit games are read as 32-bit ones are, untested on a real game's. A whole-program
  optimised game's cold parts of functions, which `.pdata` chains to a function elsewhere, stay functions of their
  own.

### PSP: encrypted programs, ZSO images, imported names
Most retail PSP programs (EBOOT.BIN) are encrypted, and decrypting them takes Sony's keys: decompdecomp doesn't
carry them, so the user imports a decrypted copy (PPSSPP can save one). A pinned, checksummed decrypter installed
from Setup, like a compiler, would let a UMD image import as it is, and its encrypted modules with it (left out
now). Also: a module's own $gp isn't the judge's (one per project: a module that keeps small data where the main
program doesn't gets its own flags, but its $gp-relative data is named from the main program's $gp), its imported
variables (.rodata.sceVstub) aren't named, ZSO images (LZ4) aren't read, SN's pspsnc is tested on the demo only (no
SN-built game was at hand: the readable one is CodeWarrior's, the others encrypted), and the 2.4.1 CodeWarrior some
games were built with isn’t archived (3.0.1 matches small functions; bigger ones unverified).

### PSP drafts: the Allegrex's own instructions
m2c has no Allegrex target: the EE's reads PSP code, and knows `seb`, `seh` and `madd` but not `min`, `max`, `ext` or
`ins`, which PSP GCC emits from plain C. Drafts have `M2C_ERROR(unknown instruction)` there, and those functions
rarely match from autopilot (the guide tells agents what each one is). Rewriting them for m2c before it reads the
code (`min` as `slt` and `movn`, outside delay slots) would give those drafts their arithmetic back.

### Windows distribution

The Windows release MSI bundles Python and the app, creates Start and desktop shortcuts, and updates
through the app. Next: sign the installer and check for WebView2 and WSL during setup.

### Better splits reach existing ROM projects

A ROM project (N64, PS2) is split once, when it's made: a better split (code splat misses, function ends, compiler
ranges) only reaches games added after it. DS projects get theirs at start (`NDS.ANALYSIS`,
`ForkEngine.reanalyse`): versioned, kept only when the rebuild is unchanged, and the project's activity says so.
ROM mode needs the same, with more to carry: a split version in each project, and on start a new split whose
functions take over the old ones' work (matches, attempts, notes, claims) by address, kept only when every matched
function still matches and the export still rebuilds the game byte for byte. Functions the new split cuts or joins
go back to the queue with their old attempts as notes. Each improvement to the split bumps the version.

### How much usage each agent has left

Named Claude accounts can be assigned to helpers, with separate recorded usage (#45). Remaining allowance is
still planned. A window that shows, for each agent you use, what's left of its limits: the 5-hour and weekly limits of Claude Code
and Codex, and a monthly limit or the credit left on an API key where the provider says it. Helpers already wait for a
usage limit to reset; this shows it before they hit it, so you can pick which agents to start.

### Big functions for every model

In a DS game at 58%, functions under 400 instructions were mostly matched, and 25 of the 29 over 400 were open:
40% of the code left, 10 of them never compiled. Agents of free models released them as "too big to transcribe in
one go", and they're right about the medium: a big function's Ghidra draft is 10-25 KB of C, more than one
compile_and_diff a model with a small output limit can send, and its assembly takes most of a small context.

The big ones that matched show the way. A 2,793-instruction switch matched in 2 compiles as 125 lines of C, and a
1,272-instruction one by a free model, in 2 compiles too: their cases are long runs of the same calls with other
numbers, and the agent wrote one-letter macros for them (`#define A(x) func_0206d4f8(x, 1)`). Two of the untried big
functions are in that file, macros defined, and their briefs don't show the match: a matched look-alike's C is shown
only under 3,000 characters.

1. **Briefs for big functions** (no new tool). Over 400 instructions, the brief says how such functions matched
   (macros for the runs of calls that repeat, the file's own macros listed), and shows a matched look-alike's C
   whatever its length, with its macros.
2. **One case at a time.** A `compile_part(function, part, code)` tool: the function's current C stays in its file,
   one part (a switch case, from the target's jump table: ARM's `add pc, pc, r0, lsl #2` and the branches after it;
   or a block between labels) is replaced, the unit is built and judged as always, and the answer is that part's
   rows of the diff. A first compile sends the skeleton (prologue, the switch, empty cases, epilogue). Each call
   carries 100-200 instructions' worth, which any model handles. The judge doesn't change: the function matches
   when objdiff says 100% for all of it.
3. **Several agents on one function, at once.** With parts, a big function can be held in parts: each agent claims
   a part, works on it with compile_part, and its change stays when the function's score gets no worse and no
   other part's rows get worse (the compiler allocates registers over the whole function, so a case can move
   another's; such a change is refused, saying which part moved). Agents see each other's parts land, through the
   file, and notes per part. Briefs give each agent its part's assembly only.

Measure each step on that DS game's 25: how many get tried and how far, against the week before. Step 2 is what
matters most for free models: step 3 adds speed, and contention on one file, so it waits until 2 shows parts can be
worked on alone.

### Library decomps built locally

Twins across your games already match library code you matched once. The next step: match library decomps and
libgcc/newlib, built on your computer with the project's compiler (libultra on N64, the PS2 SDK libraries), and try
them as twins. Library sources are fetched only when you ask, never bundled: SDK code is the console maker's
copyright.

### Names from another build you own

Many games have a second build with symbols: a demo, a prototype, or a port to another platform. C++ symbols say the
class and the parameter types, so carrying them over gives agents real signatures. Pair functions by the text and
constants they use, spread the pairs through the call graph, and let the user approve the names in bulk (as boundary
reports are approved now). Names only: matching is unaffected. It also names the classes `get_class` finds.

### C++ classes and struct layouts for PowerPC and ARM

The class recovery reads MIPS and x86 (Windows PC: RTTI's names, the classes of code built without it, and their
fields: done), and struct layouts read MIPS and x86 loads and stores. Left: GameCube and Wii (CodeWarrior: the vtable
pointer often isn't at offset 0) with a PowerPC reader, and DS with an ARM one, in fork mode: a class reader and the
processor's `Arch.field_accesses` (`arch/ppc.py`, `arch/arm.py`), which `classes.from_facts` and `structs.py` use as
x86's do (`arch/x86_fields.py`). GBA gains the ARM reader too. Until then their agents aren't offered `get_class` or
`guess_struct`.

### A modding-ready check for the export

The export rebuilds the game byte for byte; mods need code that can move. Build a second copy with padding inserted
and report every address that is still hard-coded ("93% movable, 41 addresses left"). The matching build stays as
it is. A Windows PC project's rebuild puts each function back at the game's address in the user's copy
(tools/rebuild.py): moving code there needs its data delinked too, and a linker that lays the program out.

### A failed build step counts against its unit in make-built forks too

In a fork built with ninja, a unit whose build fails at a step before its object (objects linked into one, a
generated source) counts as not building: `ninja -t query` says what each failed step goes into. A make-built fork
has no such query, so only the failed target itself is counted, and an edit that breaks such a step there can still
be kept as breaking nothing. Make's own dry run (`make -n -W <file>`) or its database (`make -p`) could say the same.

### A list of open rooms (to investigate)

Asked for by a user: a page where you see the rooms running now and join one. Hosts would still host their own
rooms, as now (the host's decompdecomp is the room, through its tunnel or address); a small directory server would
only list the public rooms whose hosts chose to list them: the game's name and hash, the platform, % matched, members,
and the room's address, dropped when the host stops answering. Joining is unchanged: the guest's own copy of the game
must have the host's SHA-1, and only the work travels.

Before building it, find out:

- **Is it allowed?** What a public directory of rooms means legally for the project, in the places it's used: what
  it may show (titles are trademarks: name only, no box art or screenshots), whether listing a room makes the
  directory responsible for what the room does, and what notice-and-takedown it needs. Check that nothing a listed
  room sends is the game's code or data, for git projects too (forkroom.py: what a joining guest gets of the host's
  tree).
- **Who runs it, and for what cost.** The site is static (GitHub Pages), so the list needs a host of its own; a
  small worker with a heartbeat per room may be enough.
- **Abuse and privacy.** Listing is opt-in per room and off by default; a room on a plain address shows the host's
  IP, so only tunnelled rooms could be listed; room names need limits, and a host or the directory can delist one.

The answer goes here: build it, build part of it, or not, and why.

### `decomp serve`: a TUI that acts, and browsers you can unpair

The TUI only reads. Next, in rough order: a function's source, assembly and diff; actions on functions; steering the
agents; setup and import ([docs/TUI.md](docs/TUI.md#roadmap) has the list). A paired browser stays paired until the
app stops: a list of the paired browsers, with a way to end one, would suit a server several people log in to.

## Later

- **Unpairing one browser under `decomp serve`.** A paired browser's session lasts until the app stops; there's
  no way yet to end one session (a lost laptop) and keep the others.
- **Padding by processor (x86).** Retiring a pure-padding split head (editing.py `_cut`) asks the processor
  (`arch/`) for its own filler: MIPS zero, ARM/Thumb and PPC nops are now recognised and those padding heads
  retired. x86's reader exists (`arch/x86.py` — `0xCC`/`0x90` and the standard multi-byte nops) but isn't wired into
  a split path yet: `_cut` is ROM-only and PC/Xbox are project mode, so x86 padding heads aren't retired.
- **Better look-alikes.** A second measure (edit distance over opcodes) next to today's, and shared runs of
  instructions, which find inlined helpers and macros. Needs PowerPC and x86 opcode readers.
- **Decoders for data formats.** Tools that decode N64 display lists, PS2 GS/VIF packets and GameCube GX command
  lists for agents.
- **The permuter's C, tidied.** A matching variant from decomp-permuter can be hard to read; a polishing helper
  could tidy it, still matching.
- **Polish in the drafts.** Methods of known classes are drafted as `Class::method` in the brief; the polishing pass
  doesn't use them yet.
- **A Flatpak** on the GNOME runtime.
- **macOS signed/notarized** distribution and a menu bar tray icon.
- **macOS CPU and file-size caps** for compiler processes (Linux uses prlimit; macOS has the memory watchdog,
  `limits.CompilerMemoryWatchdog`).
- **Intel Macs no longer supported from August 2027.** GitHub keeps its last Intel Mac runner, `macos-15-intel`,
  until then ([actions/runner-images#13045](https://github.com/actions/runner-images/issues/13045)), and Homebrew
  stopped building Intel bottles in September 2026. Then the Intel job leaves `check.yml`'s matrix and the README and
  guide drop Intel Macs; until then CI runs the Intel tests without the N64 demo's linker, so those skip.
- **Windows memory caps** for compilers and project builds: the Job Object each one already runs in (`limits.attach_job`,
  which stops the whole tree at the time limit) can also cap its memory, as Linux's scopes and macOS's watchdog do.

### Compact patches and recipe previews

`function_brief`, `compile_patch` and `try_recipes` use the shared project engine
([tool guide](docs/COMPILE_PATCHES.md)). Synthetic PS4 checks exercise patches,
reversible exact previews, ordinary-judge publication and matched neighbors: that is
the one column run so far. GC/Wii, PC, Xbox and DS are offered the same tools through
the same engine, and `tests/test_compile_tools_integration.py` runs them on
`demo-gc`, `demo-pc`, `demo-xbox` and `demo-ds`, but it skips without those consoles'
pinned compilers (MWCC, Visual C++, the XDK, CodeWarrior for DS) and has not run yet.
Run it once on a machine that has them and tick the columns that pass (Wii goes with
GameCube: it shares its project engine). Public decomps use their existing
source-tree build. ROM-mode
transactions need an adapter for saved candidates and the original linked-byte
judge, so these tools are not offered there yet. Architecture-specific presets,
absent definitions and durable background recipe jobs are follow-up work.
