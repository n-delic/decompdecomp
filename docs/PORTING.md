# Porting a finished decomp (plan)

Status: phase 0, the readiness report, is built for ROM and project-mode games on every console (N64 with its kit); phase 1's judge and tools are
built (N64); phase 3's first step, compiling the game's C for a PC, is built (N64), and so is phase 4's task with its
two-way judge (N64); phase 2's asset map is written as Torch's config, one BLOB per resource, and extracted and checked by the
pinned Torch (N64, macOS and Linux); the rest is planned. ROADMAP.md, "Ports: a native build of a finished game", tracks it.

A matched, polished decomp rebuilds the game for its console. People finish a decomp to read, mod and port the
game, and today decompdecomp stops at the export. This plan adds the next step: a **port**, the same C built for
Windows, Linux and macOS, with the console's hardware replaced by a library and the game's data extracted from the
user's own copy. N64 comes first, on [libultraship](https://github.com/Kenix3/libultraship) (libultra's API, a
renderer that runs the game's display lists, input, saves, a resource archive) and
[Torch](https://github.com/HarbourMasters/Torch) (extracts a ROM's assets into that archive from a YAML map). Both
are MIT-licensed and are what the community's N64 ports are built on.

## The rule that makes it safe

Port work never weakens the judge. A change made for the port is kept only when **the console build still matches
byte for byte and the port still compiles**, the way polishing keeps a rename only when the function still matches.
What can't be written so the original compiler makes the same bytes goes behind `#ifdef PORT`, and the matching
build never sees it. The port is a second build of the same tree, never a fork of it.

Game data is never published. The port's repository holds code and a Torch map (offsets and types, no bytes); each
user's ROM becomes their own archive on their machine, as with the existing PC ports.

## Where a finished game stands

The first game to try it on is an N64 rally game: 2,121 functions, 2,093 in C, 28 assembly, the byte-identical
cartridge rebuilt by the export. What a port still needs from it:

| | Today | What the port needs |
| :-- | :-- | :-- |
| Code | 28 functions in assembly | Most are libultra (`osInvalDCache`, `osDisableInt`...), which libultraship replaces. The game's own (about a dozen) need C behind `#ifdef PORT`; it doesn't have to match. |
| Graphics | Nintendo's F3DEX 2.05 (fifo) and S2DEX microcode, no custom ucode | libultraship's renderer interprets F3DEX display lists. Its S2DEX coverage is to be checked first (open question 1). |
| Audio | libultra's synthesizer (42 `al*` functions) | The game's audio code compiles natively; the RSP audio task needs a CPU mixer that runs the ABI commands (`aADPCMdec`, `aResample`, `aEnvMixer`...). |
| Data | 1,585 `D_xxxxxxxx` symbols referenced from C, data as labelled assembly; 11 MB of the ROM in 12 unsplit `.bin` blobs | Every piece of data as C or as an extracted asset, reached by name, not by address. The biggest job. |
| Names | 962 matched functions still `func_...` | Helps people working on the port; not required. |

A game that uses custom microcode needs its renderer support written first; the readiness report says so.

## Phases

Each phase is useful on its own, and each is a prerequisite for the next.

### 0. Port readiness report

Built. The **Porting** tab of any project (opened, it reads; it never runs on its own) shows it as a checklist: each
step with how far along it is (in C, library code, data as C, addresses, compiled and linked for a PC, assets, Play)
and the button that does it, and the
`port_readiness` tool for agents and `GET /api/port-readiness` (src/decompnet/port/readiness.py). It reads the
project and changes nothing, with no compiler run: under a second on a 2,121-function N64 game. It counts:
- functions with and without C; library code the kit replaces and library code compiled as it is. Library code is
  only what the app has proven (app/sdk_identity.py); a function merely named like libultra is listed as unproven
  and counts as the game's own;
- the graphics microcode the ROM signs (`RSP Gfx ucode ...`) and whether the kit renders it; the audio library;
- data the C reaches by a symbol that exists only as an address; addresses written in C as numbers;
- the ROM's bytes outside its code, and which ROM Explorer's saved scan recognised (it reads the scan, never starts
  one).

Still to add: pointers stored in 32-bit integers, and the moved-build count of the modding-ready check. Consoles
without a kit get the counts that don't need one.

Project-mode reports read the unit's current C/C++ files, including source includes and C++ methods. Old objdiff
files without source paths can use a unique source file named exactly after the unit; inferred paths are labelled.
Matched objects without a readable body stay separate from C: an object may match through assembly. The report
never runs setup, builds, extracts assets or changes source, matches or project settings.

A project-mode report is not a runnable port. The app still needs adapters for the project's headers, compiler
flags, translation units, assets and runtime build before Compile for PC, Play and Export can run there. The
checklist names these gaps, leaves unknown data coverage unchecked and offers only supported actions. This also
applies to public N64 decomps: their source-tree builds differ from decompdecomp's ROM saves. Their source is not
silently converted to the ROM-save layout. Missing source, missing setup and unknown consoles still get reports.

### 1. Data migration, judged

Data symbols become units next to functions. An agent writes a symbol's data as C (an array, a struct with the
layouts `guess_struct` and the shared header already know, a table of pointers to named symbols); it's kept only when
it holds the game's bytes. Pointers into code and data become symbol references, which is what lets the port, and
mods, move them.

Built:
- **The data judge** (`rom/data_match.py`): one definition, placed at its symbol's address by the function judge's
  linker, its pointers resolved and the strings it points at placed where the game's pointers point. It must cover
  the whole datum: up to the next place the game names or its code refers to (each function's stored relocations,
  read from the ROM), short of it by no more than the next datum's alignment in zero bytes. Data the game keeps
  initialised needs an initialiser, zeros too, or the compiler moves it to `.bss`.
- **Where the data is** (`app/data_units.py`): splits record code segments' text; the data the compiler put after it
  runs to where `.bss` starts, which the console reads from the program (`Console.bss_start`; N64: the boot stub
  that clears it). The function judge doesn't read this region yet, so own data in matched functions there is
  still unchecked.
- **Units** keyed by address in the project's database (`data_units`); a matched unit is replaced only by C that
  matches. Tools `get_data_unit` and `compile_data`; `GET/POST /api/data-unit`; the readiness report counts data in C.

On a finished 2,121-function N64 game: its 0xCCC0 bytes of data found after its last code segment; drafts of the 129
zero-filled data and 19 tables of function pointers matched, 38 `.bss` symbols too.

- **A task for agents** (`app/data_agents.py`): **Start agents → Write data as C**, offered on ROM projects once
  polishing is. The queue is every place in the initialised data the game's code refers to, in address order,
  fewest tries first, but places inside a unit already in C (a struct's fields). `claim_data` leases one unit (it
  comes back on its own after 30 minutes without a compile), `compile_data` judges it and a match frees it,
  `release_data` gives it back with a note the next try reads. Data agents see only the data tools and read-only
  helpers, compile only the unit they hold, and their compiles count as their session's work.

Driven through the agents' own tool calls on a copy of a finished N64 game: 80 claims, 79 matched with mechanical
drafts, none handed out twice. Mechanical drafts (raw `u32` words, pointers cast to `u32`) match the bytes but are
what a 64-bit port must undo; the prompt asks agents for the types the code uses, which the judge can't check.

- **Machine drafts** (`app/data_drafts.py`): Porting → **Write data as C from the code**, a background job
  with no agents and no tokens. Each datum's type comes from the game's code: every load and store of it (the
  facts guess_struct uses, `Arch.field_accesses`) says each field's width, sign or float, and which fields are
  pointers; a word holding a known symbol's address is a pointer to it. A draft is written only when the code
  explains every byte (a field it uses, a pointer to a known symbol, or zero padding before an aligned field); a
  datum read two ways, or with bytes nothing explains, goes to the data agents, whose brief now lists the fields
  the code uses. Drafts are judged like agents' C.

- **Saved and exported** (`app/data_saves.py`, `rom/export.py` `_data_in_c`): matched data goes in the progress
  folder as `data.json` (the index) and `data/<name>.c`, written when a unit matches and by every save, owned by
  progress commits and allowed by rebuildable repositories' `.gitignore`; a restore judges each one again. The
  export turns the raw segment holding the initialised data into a segment placed at its address, builds each
  matched datum from its C (recompiled, judged again, and only when its object holds the datum alone: strings of
  its own would land after it), and fills the other bytes from the user's copy, so the whole-image check proves
  the data's C too.

Still to do: an LLM agent run on a real game; data the split wrote as assembly (not a raw segment) built from C;
data whose C brings strings of its own placed in the export; typed drafts; flagging pointers stored as integers (phase 0's open count); `.bss`; programs whose data
isn't after their last code segment (overlays) and consoles other than the N64 (a `bss_start` reader each).

### 2. Asset map, written as a Torch config

ROM Explorer already traces PI DMA loaders into source groups, decodes texture banks and finds sounds, and asset
agents propose regions with validation (docs/ROM_EXPLORER.md). This phase classifies each region into one of
Torch's asset types (texture, palette, vertices, display list, sound bank, sequence, sample table, blob), names it
after the symbol that loads it, and writes the game's Torch YAML, keyed by the ROM's SHA-1. A region is "mapped"
when Torch extracts it and the extracted asset round-trips to the same bytes. The map is publishable: no game
bytes are in it.

Built first (`port/asset_map.py`, the N64 kit's `torch_files`): Porting → **Write asset map** puts every
byte outside the code segments in one resource, grouped from ROM Explorer's scan: an archive the game unpacks
itself, audio, or other data. Each is a Torch `BLOB` for now, and the map is checked to cover the ROM exactly once
with the code, the N64's 0x1000 boot bytes and the trailing fill. Typing comes next: a game that stores its data
packed (a finished N64 game keeps it all in one ZIP its own code inflates, which Torch can't) keeps the archive
whole and unpacks it at run time as it did on the console, so its textures never become Torch textures; loose
textures, palettes, vertices and display lists will. **Extract with Torch** then runs
the pinned Torch (built from its source and its libraries, each pinned by commit and checksum, with a pinned CMake)
on the map and the user's ROM, and checks every resource it made against the ROM bytes it names: that is
"mapped". A finished N64 game's 11 resources all came out as the ROM's bytes. The archive (`.o2r`) is the game's
own data, so it stays in the project's `build/port`, out of git.

### 3. Port export

A sibling of today's Export: a CMake project that builds the game natively. It holds:
- the game's C (the export's tree, SDK functions left out where the kit provides them);
- the kit, pinned by commit and checksum in `toolchains.toml` like every other tool: libultraship and Torch;
- generated glue: the main loop in place of the game's threads and message queues (scheduler, VI retrace), input
  through libultraship's controllers, EEPROM and Controller Pak saves as files, `osPiStartDma` from ROM turned into
  resource loads from the archive, the audio mixer;
- a first-run step that runs Torch on the user's ROM to make the archive.

Built first: **Compile for PC** (Porting; `port/pc_compile.py`), which compiles every function the port
keeps, on its own, with the project's shared header, by a current clang for 64-bit x86 Linux (the pinned Zig, whose
clang brings its own headers: the same result on every computer). Nothing is linked or run. Each function's errors
and pointer-size warnings are kept in the project's database, sorted into what a port fixes (MIPS `asm`, calls
with no declaration, integers passed as pointers, the C's own size checks, the shared header, pointers cast to
32-bit integers), and the readiness report counts them. A finished N64 game's first run: 101 of 2,005 functions
fail, 397 more cast pointers to 32-bit integers; the 32-bit build failed the same 101, so the pointer casts are
what 64-bit adds. The game's C declares libultra itself (its shared header), so libultraship's headers aren't
needed yet; they come with the export's glue.

Then what a link would refuse: Compile for PC keeps each object's defined and needed symbols, and Porting
lists what's needed and defined nowhere, by what fixes it, and what's defined twice (`port/pc_link.py`). On a
finished N64 game: 1,424 data symbols still only addresses in assembly, 43 calls to functions by an automatic name
they lost when polishing renamed them, 14 functions in assembly, 10 libultra functions the kit provides, and 4
helpers defined twice. Linking against the real libultraship comes after those.

Of the data symbols, nearly all are memory the game zeroes at boot, with no bytes in the ROM. Compile for PC
defines them (`port/zeroed.py`, files in the project's `port/src`) with the types the game's C declares, sized
by the PC compiler; what's left of the data group is data with bytes in the ROM (phase 1's data units), ROM
offsets the asset map covers, and libultra's low-memory globals the kit provides. Calls by a function's old name are put right by
**Fix calls by old names** (`port/renamed_calls.py`): the new name in the callers, each judged on the console and
the PC. Library functions are sorted by the kit: libultraship defines part of libultra
(46 names at the commit Torch pins), the host's C library the rest of libc, the game's own C compiles libultra's
math, and what remains of libultra (threads, RSP tasks, the cartridge and Controller Pak internals) is glue the port
supplies; the link check lists that glue as its own group.

The game's threads stay threads (`consoles/n64/port_glue/threads.c`): libultraship's queues never wait, so the glue
replaces them with queues that do and runs each game thread on a host thread, one at a time by priority, as the N64
does. That spares rewriting the game's threads into a main loop by hand. What it can't do yet is preempt a thread
that never waits; a game that spins on a flag another thread sets would stop, and the glue counts the times a woken
higher-priority thread had to wait. Which runtime a port uses (libultraship with this glue, or N64ModernRuntime with
RT64) is to be the user's choice per game (ROADMAP.md, "A choice of runtime for a port").

The Porting picker separates **N64 compatibility (32-bit game memory)** from **Direct 64-bit C port**. The former
uses WebAssembly in the browser and wasm2c for desktop builds. It can play and export with decompdecomp's runtime
today. **N64ModernRuntime** also offers experimental desktop Play with RT64 on macOS when the adapter is installed.
The direct C mode shows each runtime's outstanding 64-bit port prerequisites.

On a Mac with full Xcode and its Metal Toolchain (installed in Xcode's Components settings: decompdecomp never
installs them), the app builds the adapter itself in the background about a minute after it starts
(`app/rt64_autobuild.py`, the row "Building the RT64 adapter" in Background work, with Stop). It builds once, and
again only when the pinned sources or the adapter's code change; a failed build is remembered for that change and
not retried at every start. `DECOMP_RT64_AUTOBUILD=0` turns it off. The same build by hand:
`uv run python tools/build_rt64_adapter.py`, then refresh Porting. It builds pinned public source revisions
(`consoles/n64/rt64_build.py`) and saves the adapter under the decompdecomp toolchains directory. A local macOS bundle can carry those files
when built with `DECOMP_RT64_BUNDLE_DIR`. In Porting, select **N64 compatibility**, then **N64ModernRuntime**,
and click **Play**. The adapter uses N64ModernRuntime's VI state and RT64's Metal renderer. The compatibility host
continues to run game threads, input, audio and saves. It sends RT64 a word-swapped RDRAM snapshot and retains the
software RDP's writes to the game's memory. Decompilation, N64Recomp and MIPS interpretation share the same
execution path as the built-in runtime. Desktop Play is verified on a partially decompiled demo on Apple Silicon.
The adapter forwards the game's VI feature settings, including gamma. Interlaced modes use both fields from
libultra's VI mode table and alternate them at retrace, including when the game keeps the same buffer. It uses the
full scanout from game memory when RT64 has cached only part of the framebuffer selected by the VI. This restored the
missing lower portion of the picture in a matched SDL3 and Metal replay of a retail race.
Broader retail renderer accuracy, RT64 exports, and other desktop platforms remain open.

The host reports an Expansion Pak console (osMemSize 8 MB) to every game: it maps 8 MB of RAM anyway, and a game that
needs the pak shows "N64 Expansion Pak not installed" and goes no further on 4 MB (a 32 MB platform game stayed on that
screen; with 8 MB it plays its intro). A project that was built for 4 MB sets `rom.memory_size` to 4 (or the host's
`PORT_MEMSIZE=4`) and keeps the console it expects.

What RT64 draws can be saved without a screenshot (the game's window can't be captured from outside, and the host's own
`PORT_FRAMES` dumps come from the software renderer, which shows black for games RT64 draws fine and the reverse):
`PORT_RT64_FRAMES=<folder>` (`PORT_RT64_FRAME_EVERY=n`) makes the adapter copy each frame RT64 presented, read back
from its swap chain, into `frame_NNNNN.png` (8-bit RGB, window-sized). It costs nothing when unset. The adapter's draw
hook blits the drawable (its layer is made readable) into a shared buffer that the next frame's hook writes out.
This is the evidence that a game renders under RT64 to a menu: a run of a project through Play with the variable set.

RT64 identifies a graphics microcode by hashing its text and data against a database, and interprets only the ones it
knows. A game's own Fast3D build, or one it switches to for some tasks (a racing game's F3DEX2 with changes, two
retail platformers' second microcode), is unknown to it: RT64 gets no GBI, or one with no commands, and its display-list
loop reads on past the list until the host faults or hangs. A fault inside RT64 is taken by the game's wasm trap
handler, so it looked like a game thread stopping on "out-of-bounds access", with a black picture. The adapter now
leaves such a task to the host's own RDP and RT64 presents the result from game memory ("RT64 does not know the
microcode at ..." is printed once for each); a game whose every task is of that kind (a racing game's title screen)
renders through that path alone. RT64 also indexes its RDRAM with 24-bit masked addresses, so it is given a 16 MB view
(the host's stacks live just above the console's 8 MB) backed by a larger zero-filled reservation: a stray index reads
zeros.

ROM offsets the game uses as numbers (where an archive starts in the cartridge) and the values the N64's boot leaves
in low memory for libultra are defined by Compile for PC too (`port/fixed_symbols.py`): offsets as symbols at those
addresses, boot values with what the boot would leave, the TV system from the game code's country.

### 4. Port fixes, an agent task judged twice

Like **Polish matched code**, a task agents take from **Start agents**, offered once a game is at 100% and its
data is migrated. The brief lists what blocks the port build in that function, from the compiler's errors and
static checks:
- pointers held in `u32`/`s32` and struct fields sized for 32-bit pointers;
- `Gfx` commands built by hand as two words (a `Gfx` is larger on a 64-bit host);
- byte order where game code parses raw ROM data itself, rather than through an extracted asset, and where it writes
  a value at one size and reads the same bytes at another (see "Byte-order findings" below);
- segmented addresses and `osVirtualToPhysical`;
- undefined behaviour the MIPS build gets away with (uninitialised locals, out-of-bounds reads, signed overflow);
- K&R-era C that a current compiler refuses (implicit declarations, implicit `int`).

The judge runs both builds; a fix that can't keep the console build matching is accepted only inside
`#ifdef PORT`.

Built (`app/port_agents.py`, `port/port_fix.py`): **Start agents → Fix C for the PC** works through what Compile for
PC listed, the functions that don't compile first. `check_for_pc` shows the PC's verdict of a try alone;
`fix_for_pc` keeps a fix only when the function judge still finds the game's bytes and the PC build (PORT defined)
is no worse than before on errors and pointer-size warnings and better on one: a big function is fixed a group of
lines at a time, and the agent keeps it until nothing is left. A fix the header alone made (a prototype added with
`edit_context`) is kept by submitting the function's C unchanged. The first LLM run showed what agents need told:
when a pointer type changes the old compiler's operand order or registers, the PC's lines go behind `#ifdef PORT`
with the original under `#else` instead of more tries; display-list words that hold addresses are `uintptr_t` on
the PC (a `Gfx` of its own in the header, behind PORT); gcc's `__builtin_next_arg` varargs become `<stdarg.h>`,
callee first (`app/guide/port.md`). The PC side judges the one function with the header as
it is; a prototype an agent adds to the header for it is judged with it, and the next full check shows what it does
to the rest. Not caught by compiling yet: `Gfx` commands built by hand as two words, which compile for a PC and
are wrong there. Building the port 32-bit first (Linux, Windows) defers most pointer fixes; macOS needs 64-bit.

#### Byte-order findings

The console is big-endian and a PC little-endian, so code that writes a value at one size and reads the bytes at
another (one byte of a 4-byte int, two 2-byte fields read as one 4-byte value) reads a different value on a PC. The
browser build sidesteps this with big-endian slots (`port/wasm/beslots.py`); a native build needs the spots found.
An instrumented build calls a recorder (`consoles/n64/port_glue/byte_order.{h,c}`) next to the game's stores and loads:
for every byte written it keeps what the console's memory would hold and the size and line that wrote it, and a load
whose bytes disagree with what the PC reads is a finding. A same-size copy-through is not one, ROM data converted to
host order counts as written at its converted size (`bo_store_n`), memory the host wrote is dropped with `bo_forget`,
and bytes nothing wrote match anything. The report (`build/byte-order/report.tsv`) has one row per reading line: how
often, the first frame, the writing lines. `port/byte_order.py` reads it: the Porting tab's "Reads agree with the
console's byte order" step shows the count as a button that opens the findings, and `byte_order.brief` is the text a
port-fix agent gets for one (fix at the read, `#ifdef PORT` with the original under `#else`).

**Check byte order** (Porting tab, `port/byte_order_build.py`) makes and runs the instrumented build. It is the
browser-free wasm build (`port/wasm/build.py`, `byte_order=True`) in a folder of its own, `port/wasm/build-byte-order`,
so it never undoes Play's objects. After the game's C is gathered, `port/byte_order_rewrite.py` rewrites each file
from the compiler's own syntax tree (`zig cc -Xclang -ast-dump=json`, the pinned Zig's clang, with the flags the port
compiles the file with): every load and store of a global, a field or a pointer's target becomes a GNU statement
expression that takes the address once, does the access and calls `bo_load`/`bo_store` with the file name and line
(`#line 1` keeps the lines the game's own). The host (`host.c`, `PORT_BYTE_ORDER`) answers those imports with the
recorder, whose memory is the game's big-endian one (the recorder's comparison is the same in either order), forgets
what the host wrote itself (`bo_forget`: DMA, memcpy, memmove, bzero, bcopy, osCopyBytes), counts retraces as frames,
and writes the report every 600 retraces and at the end. The program plays the scripted controller in virtual time
(the Scan for rendering faults settings) and the report lands in `build/byte-order/report.tsv`. A rewritten file that
doesn't compile keeps its original C, and each rewrite is cached by the file's digest.
What it doesn't see: accesses to a function's own locals and parameters that nothing takes the address of (a register or
stack slot; one whose address is taken, `&local` handed to a callee or cast to `u8 *`, is memory and is recorded like a
global, parameters included), a local's initializer (`u32 x = v;`), bit-fields, accesses in a macro's expansion, one-byte
reads (no order), library code built from ultralib's C, functions that run as recompiled C or in the interpreter, and bytes
the host wrote (they count as unknown). `bo_store_n`, the call for ROM data a native build converts to host order, has no
call site: neither this build nor the browser build converts anything (the DMA copies the ROM's bytes as they are into the
console's memory, and the host reads them back with `be32`), so there is nothing to record until a native export that
byte-swaps ROM data exists; the recorder's function is there for it. The rewrite is checked by compiling it for WebAssembly
with the pinned Zig (`-c`, not `-fsyntax-only`, which Zig's driver refuses), and the instrumented host (`host.c` with
`PORT_BYTE_ORDER`) builds and links with it. It finds what a *native* little-endian build would read wrongly, by running the big-endian build and comparing.
Port-fix agents get the findings: Start agents with the Port task lists, after the functions the PC compiler refuses
or warns of, every function with a finding no agent has fixed since the last report; its brief adds the findings
(`byte_order.function_brief`), and a changed C that is no worse for the PC compiler and still matches the console is kept
for it (`port_fix.fix`). Only a new Check byte order run shows whether the read now agrees, so the function stays out of
the queue until the next report is written.
Built: the recorder, the report reader, the tab, the instrumented build and its run, and the agent task.
Not verified on a real game (the run needs the user's ROM and a long build).

### A WebAssembly build: running the game before the port is native

Built for the N64 (`port/wasm/`, `python -m decompnet.port.wasm SAVE`). It's a way to run a finished game on a PC
before phases 1 to 4 are done. The game's C is compiled to WebAssembly (wasm32, so pointers stay 32-bit) and
translated back to C by wasm2c, and the host program runs it. The game's memory is a 4 GB WebAssembly memory read
and written big-endian, with every symbol at its console address:
- `beir.py` pins each name to its address and writes initialised data big-endian;
- `bemem.py` byte-swaps wasm2c's loads and stores;
- the host copies the ROM's image to where the boot puts it.

So data stays as the ROM has it (no phase 1), pointers need no fixes (no phase 4's 64-bit work), and a call through
a pointer finds its function by console address.

The host boots any game as the console does, from the ROM: the boot chip's copy of the 1 MB after the header to the
entry address the header names, then what the game's entry routine at 0x1000 does, read rather than run (its BSS,
zeroed, from its first `sw $zero` and the loop's count or end; its first C function, from its jump, called by
address; host.c `read_boot`). The header's region sets osTvType and the retrace: PAL 50 a second, NTSC and MPAL 60.
The boot chip is known by its boot code's CRC-32 (`boot_chips`): the 6103 and 6106 start the game below the
header's entry address, and the host leaves what each chip's code leaves, which games check against piracy: the part
of the boot code copied into RAM to run from (RAM 0x200 on), the RSP's memories filled (and 6103 or 6105 in the
first word of its instruction memory) and osCicId. The cartridge also reads directly at 0xB0000000. A racing game
missing any of these turned its screen upside down, mirrored its tracks or paused in its world.
A game that pages its code in as it runs (a shooter linking its program at a virtual base and loading 4 KB pages from the
cartridge when they fault) works on the host through a model of the TLB (the 32 entries the game writes, its Wired
register, tlbwr replacing only the slots above it) and of the exception libultra's kernel would deliver: a fetch from a
page an entry covers with the valid bit clear is TLB Invalid, and when the game registered a pager for OS_EVENT_FAULT
the host fills the faulting OSThread, points `__osFaultedThread` at it (an address found in the game's own handler),
posts the fault event and parks the thread until the pager clears the thread's fault flag (`port_tlb_fault`); the
pager's `__osGetTLBHi` and `osUnmapTLB` read and clear entries of that table. The interpreter keeps the virtual address
of code it reached through a window (its program counter is the frame in RAM, which is where the rest of the port finds
functions), so the next page of the code is the next virtual page's frame, and a call made from it returns to a virtual
`$ra`. `PORT_TLB_TRACE=1` prints every entry the game writes.
The hand-written library code most games keep in assembly (`bzero`, `bcopy`, `bcmp`, the TLB, status-register and
interrupt helpers, `osGetCount`) is the host's by its library name: the build renames a call by a function's
automatic name to the name library detection found (`play.library_names`). What only one game needs, such as
functions it names by its own addresses, goes in `consoles/n64/port_wasm/games/<the ROM's SHA-1, 12 digits>.c`,
compiled for that game alone (V-Rally's, where the host was written). A function a game runs with no C stops it
there, named: matched C, or C only the port has (`port/wasm/src/`), lets it go on.
When matching C relies on the console compiler's stack layout or on a value left in a register, an address in the
ROM's `.original` file in that same directory selects N64Recomp or the MIPS interpreter. A port-specific source override can supply portable C.

What the matched C gets away with on the console, the build adapts to:
- arguments left in registers become explicit (`adapt.py`'s thunks, with MIPS register words for the rest);
- one signature per function (`sigs.py`);
- calls by a function's older name go to the function (`renames`).

What it can't adapt goes in the game's save repository, `port/wasm/`:
- `exclude.txt`: matched files the host replaces;
- `src/`: C only the port has;
- `overrides/`: the port's version of a matched file, until its fix is in the matched C behind `#ifdef PORT`.

Library code the port compiles as C (libultra's math and synthesizer: `PortKit.sdk_group` "native") needn't be the
game's own matched C. With libultra source (decompals/ultralib, a proprietary pack the user accepts in Compilers &
tools) installed and the project's library setting on, a function library detection finds as ultralib's own build is
set aside as SDK code, and the build compiles ultralib's C for it (`port/ultralib.py`, `build.py`'s `library_c`):
one function a unit, cut from ultralib's file with its directives and static helpers, built with ultralib's headers
and the defines of the build the game's copy matched. The units go to `port/wasm/build/ultralib/`, which git ignores:
ultralib's C is SGI's and Nintendo's and never part of a save. The game's own matched C for a function wins. The link
check lists these as their own group (`ultralib`).

libultra's sample scheduler (sched.c) is neither replaced nor compiled from ultralib: the port runs the game's own
copy. A scheduler function that library detection names and nobody has matched is set aside as SDK code all the same
(`Console.sdk_sample_code`), and runs as its recompiled C like any function with no C.

The game's C is the console's: `PORT` is defined only for a file that needs it in WebAssembly (one using
`<stdarg.h>`, `__builtin_next_arg` or inline assembly), because the native port's `#ifdef PORT` fixes are for a
64-bit PC and some drop what the console needs (a display list's address written as 0, "no meaning on PC").
The other MIPS builtins (the coprocessor 0 registers, the FPU's control register) are answered by the host.

The host is the console's (`PortKit.wasm`; N64: `consoles/n64/port_wasm/host.c`). It implements libultra:
- the game's threads, one at a time by priority, preempted at calls when a woken thread outranks the one running;
- message queues, cartridge DMA, the VI retrace, the controllers (`PORT_INPUT="300:START,306:-,540:A"`: the
  first controller's buttons and stick from a given frame on) and the serial bus the game may drive itself (the
  first controller, no Controller Pak, and a 4 Kbit save EEPROM kept in a file: `PORT_SAVE=path`, else `game.eep`
  in the folder the game runs from, written as the game saves);
- the sound (`audio.c`, `audio_musyx.c`): the port runs libultra ABI 1 and n_audio command lists, and
  MusyX v1 subframe descriptors, in software. The audio interface plays each submitted buffer in the live
  view, can save it with `PORT_AUDIO=file.wav`, and signals the game when a DMA buffer completes. The
  libultra resampler still uses linear interpolation, and n_audio's A_POLEF remains unimplemented.
- the app's **Play in browser** (Porting): builds the game from the project's last save, starts it with
  `PORT_LIVE` on a free port and opens it in a window of its own (the app window's program; the browser where no
  window can open); closing the window, Stop the game or quitting the app ends it.
  Its bar counts the build's steps and each step's files, and Stop cancels the build. A rebuild redoes only what
  changed: each file the build makes keeps a key of what it was made from (its C and the headers that C includes;
  for placing, its IR and its own rows of the signature and address tables; for the host, the wasm2c part), so a
  Save that changed one function recompiles that function and the one wasm2c part holding it.
  Its saves stay in the build folder (`game.eep`);
- **Export** in Porting (`port/wasm/export.py`): select one or more targets, then click **Export selected**.
  Selections are saved per project. One job builds the selected targets in order and shows each successful
  export's folder and instructions. The game is exported
  into the save repository's `port/wasm/export/` (git ignores it: it's built from the game). App, browser and iOS
  exports ask for the player's own ROM. The local Miyoo and Steam Deck exports can include your ROM.
  Each export also adds a GitHub Actions workflow to the project's repository (`port/wasm/workflows.py`) that makes
  the same export again on every published release, never on pull requests or pushes: the browser build
  (`export-web.yml`) is deployed to the repository's GitHub Pages (Settings > Pages > Source: GitHub Actions, once),
  the others (`export-app-<system>.yml` on that system's runner, `export-window-macos.yml`, `export-miyoo.yml`, `export-steamdeck.yml`, `export-ios.yml`)
  are attached to the release. A runner has the save alone, so the export writes what its build took from the
  project into `port/wasm/export.json` (the library code the host provides, library code's own names, the functions
  built from ultralib's C, the game's title and version) and the workflow runs
  `python -m decompnet.port.wasm export SAVE --kind KIND --out FOLDER` with the decompdecomp it was exported with
  (its commit, or its release tag); `--ultralib` installs libultra's source there when the save builds library code
  from it. Both files are committed (those paths alone) and never pushed. What a runner can't make it leaves out:
  the handhelds' packs have no ROM (the player puts theirs in it), and the apps have no C recompiled from the ROM:
  a function with no C yet runs from the player's ROM, interpreted ("Functions with no C yet", below).
  - *Standalone app (opens in your browser)*: the native program with a launcher. On macOS a universal app (`Game.app`,
    macOS 11 and up, for Apple Silicon and Intel Macs alike, whichever kind exported it) that asks for the ROM once, keeps its saves in its own Application Support folder and opens the game
    in the browser; quitting it stops the game. Its program is a small compiled universal launcher that runs
    `Resources/play.sh`, and the bundle has an ad-hoc signature, so a zipped or AirDropped copy stays whole; without an
    Apple Developer ID another Mac still asks once (Control-click > Open, or Privacy & Security > Open Anyway), which
    `How to open on a Mac.txt` beside the app tells the player. On Linux and Windows the program with `play.sh` / `play.bat`
    (they take the ROM's path and remember it).
  - *Standalone app (opens in its own Mac window via SDL3)*: the game in an SDL3 window instead of the browser. The app is the
    game itself (`Contents/MacOS/game`), with no script and no AppleScript: opened with no ROM named, it reads
    `Contents/Resources/port.env` (`PORT_WINDOW`, `PORT_TITLE`, `PORT_APP`), keeps its saves, the ROM's path and its
    log in `~/Library/Application Support/<PORT_APP>`, and asks for the ROM in SDL3's own file dialog, again until the
    file is an N64 ROM. SDL3 is built once from its pinned source (toolchains.toml `sdl3`) for Apple Silicon and Intel
    Macs and travels in `Contents/Frameworks` with its licence. Its name and icon are the app's in the Dock; Cmd-Q
    quits. A racing game, opened as Finder opens it, plays in its window as the app itself.
  - *For iPhone / iPad (Xcode project)*: the browser port bundled in an offline iOS app
    (`port/wasm/ios.py`). Open `Game.xcodeproj` on a Mac with Xcode, select the Game target's Signing & Capabilities,
    choose your Apple account's team and a unique Bundle Identifier, then select your connected device and Run.
    Enable Developer Mode on the device when asked. The export includes a README with these steps; it does not
    sign an IPA or submit anything to Apple. iOS/iPadOS 16.4 or later; iPhone and iPad orientations supported.
    The app's WKWebView loads only its bundled port through a loopback HTTP server (no computer or internet
    connection needed after installation). The player chooses their ROM from Files; its remembered ROM and
    saves stay on the device. Touch input has an analog stick, D-pad, A/B/Z, Start, shoulders and C buttons;
    connected gamepads use the browser port's existing support. Tap Sound on for audio. Compatibility and speed
    depend on the current port and device; unfinished code or unsupported hardware remains unfinished.
    The wrapper compiles against the iPhone SDK; a physical-device playthrough remains unverified. The GitHub
    workflow attaches the unsigned project as a tar archive, ready to open and sign in Xcode.
  - *For a web browser*: the browser build (`port/wasm/web.py`), a folder with `index.html` for any static web
    server (browsers load WebAssembly only over http). It runs the game's WebAssembly itself, so what wasm2c's C
    was made to do is done to each function's IR instead (`webir.py`): every load and store through big-endian
    helpers (`web/be.c`, uncached addresses through the host), each variadic call's extra arguments byte-swapped
    so the varargs buffer is big-endian too, and calls through pointers by console address through each
    function's universal entry (no wasm type check, as the N64 had none). The kit's host (`host.c`, `render.c`,
    `audio.c`, with `PORT_WEB`) is compiled to WebAssembly beside it, sharing its 4 GB memory (its own data from
    0xB0000000). The host's threads are coroutines switched with JavaScript Promise Integration (`web/co.c`,
    `web/runtime.js`: Chrome and Edge 137 and later, Safari 27); a thread spinning on memory gives the page a turn
    when the next retrace is due (`port_web_deadline`), as the native host's main thread runs beside it. A browser without JavaScript
    Promise Integration plays `app-asyncify.wasm` instead: the host and the game merged into one module (Binaryen's
    `wasm-merge`; the host exports the memory it imports, under its own import name, so the game's import finds it)
    and rewritten with Asyncify (`wasm-opt`, with `port_web.suspend` as the one import that pauses), so a waiting
    thread unwinds its stack into a buffer of its own and is rewound through `co_main` (`?asyncify` in the page's
    address chooses it anywhere). Binaryen is pinned in toolchains.toml. Every data segment is above 2 GB,
    which Safari places as if negative and refuses, so the page places them itself (`placeDataOurselves`: each
    becomes passive and is copied in after instantiation). The page (the kit's `web/`) shows the
    frames, plays the sound, reads the keyboard and gamepads, and keeps the ROM and the saves in the browser. The
    racing game's frames are byte for byte the native build's (its opening, menus and a race). *For a web browser,
    faster where it can (SIMD)* is the same export carrying the host built with WebAssembly SIMD as well
    (`host-web-simd.wasm`, `app-asyncify-simd.wasm`): the renderer runs about a tenth faster, frame for frame the
    same, and the page plays those where the browser validates SIMD (Chrome 91, Firefox 89, Safari 16.4 and later),
    the plain ones elsewhere (`?nosimd` chooses them anywhere);
  - *For Miyoo Mini (SD card)*: the native build for the Miyoo Mini family (Mini, Mini Plus, v4, Flip; 32-bit ARM
    Linux), `port/wasm/miyoo.py`. The game's C is the native build's own wasm2c output; only the host is compiled
    again, by the pinned Zig for `arm-linux-gnueabihf` (glibc 2.28, Cortex-A7), linked at 0x40000000. Two kit files
    take the place of what a 32-bit computer can't do: `miyoo/mem32.c` replaces wasm2c's allocator, mapping only
    what the game touches, at its own address (low memory with page 0, the shadow stacks, the MIPS stacks of
    recompiled C and of the interpreter, the console's RAM and its registers; I/O beyond those lands after the registers by its low bits, host.c's `IO_FAR`), so a console
    address is still the host's address; `miyoo/miyoo.c` replaces `live.c` with the device's own SDL 1.2, opened
    at run time (the panel turned 180 degrees, the buttons as keys, sound through the audioserver: what the Miyoo64
    ports, mr-finster/miyoo64, found on devices). The pack is `App/<Game>/` (program, `launch.sh`, `config.json`:
    the stock OS and Onion) and `Tools/miyoomini/<Game>.pak/` (MinUI), with the project's own ROM copied in as
    `App/<Game>/rom.z64`, so the folder goes on the card as it is (a ROM put there by hand works in any byte order:
    the host turns .v64 and .n64 into .z64 as it reads them). What to copy where shows as numbered steps under the
    export's log, not in it. Under qemu-arm a racing game
    boots to its language menu with the PC build's frames; on a device it is untried;
  - *For Steam Deck (non-Steam game)*: the native build for the Steam Deck (SteamOS, 64-bit x86 Linux),
    `port/wasm/steamdeck.py`. The game's C is the native build's own wasm2c output; the PC's own host (`live.c`,
    wasm2c's 64-bit memory, `window/sdl.c`) is compiled again by the pinned Zig for `x86_64-linux-gnu` (glibc 2.28,
    the Deck's Zen 2), from whichever computer exports, with the recompiled C as the app export has it. The game
    plays in its window of its own (`PORT_WINDOW`), full screen from the start (`PORT_FULLSCREEN`), the Deck's
    controls a gamepad through Steam Input. SDL3 isn't in the pack: `launch.sh` takes `lib/libSDL3.so.0` beside it,
    the system's, else the Steam client's own copy (`~/.steam/root/ubuntu12_64/`). The pack is `<Game>/` (program,
    `launch.sh`, the project's ROM as `rom.z64`) and a README; the player adds `launch.sh` to Steam as a non-Steam
    game in Desktop Mode and plays it in Game Mode. A racing game links whole for it from a Mac; on a Deck it is
    untried;
  - *For Retroid Pocket (ROCKNIX port)*: the Steam Deck's host and window compiled for 64-bit ARM Linux
    (`aarch64-linux-gnu`, glibc 2.28, baseline ARMv8-A so every 64-bit model runs it), `port/wasm/retroid.py`, full
    screen, the device's buttons a gamepad. The pack is `ports/<Game>.sh` beside `ports/<Game>/` (program, the
    project's ROM as `rom.z64`) and a README: copied to `roms/ports/` on a ROCKNIX card, it appears under Ports.
    SDL3 comes from the system or `ports/<Game>/lib/libSDL3.so.0`. Stock Android needs an APK (ROADMAP.md, "The
    Retroid Pocket on Android"); on a device it is untried;
  - *For Retroid Pocket / Android (APK)*: an installable APK for 64-bit ARM Android 8.0+, `port/wasm/android.py`,
    made without the Android SDK or NDK. The game is the native build compiled by the pinned Zig as a static musl
    program, with `android/android.c` in place of `live.c`: it sends its frames and sound over a socket and reads the
    buttons from another. It is packed as `lib/arm64-v8a/libgame.so` (the app's library folder is the one place
    Android lets an app start a program from) with the ROM as `librom.so`. `android/glue.c` is the NativeActivity
    (`libglue.so`), built freestanding and linked against stub libraries naming the Android calls it makes; it starts
    the game, draws its frames into the window at 4:3, plays its sound through AAudio and maps the gamepad. The
    binary `AndroidManifest.xml` and the APK Signature Scheme v2 signature are written in Python, with an RSA key and
    certificate made once in `<data folder>/.decomp/android-signing-key.json`, so a new export installs over the old
    one with its saves. The APK holds the ROM, so no release workflow makes it. On a device it is untried;
  - *Touch controls* (Porting tab, "Touch controls", `js/touch.js`; `port/wasm/touch.py`): shared across every
    touchscreen export (`touch.EXPORT_KINDS`: Android, iPhone / iPad, web, and future touchscreen targets). Buttons,
    sticks and d-pads placed anywhere on a preview screen (16:9, 19.5:9, 20:9 or 4:3), each mapped to one or more N64
    buttons (a d-pad to the d-pad or the stick), with a built-in look (circle, rounded, pedal, stick, d-pad; colour
    and label) or the user's own picture, and an opacity untouched and pressed. Kept per project in its database;
    native exports pack the layout as `DDT1` (`lib/arm64-v8a/libtouch.so` for Android's `glue.c`), while web, iOS and
    future WebView exports ship `touch.json` (`touch.for_web`, read by `web/touch.js`), and GitHub release workflows
    carry a saved layout via `port/wasm/export.json`. They can hide while a controller is used.
- `PORT_LIVE=8642`: the game played in a browser (`live.c`). The host serves `http://127.0.0.1:8642/`, this
  machine only, which shows each frame and sends the keyboard or a gamepad to the first controller (arrows steer, X is A,
  Z is B, Enter is Start; a gamepad in the browser's standard layout), and can go full screen. A key held wins over `PORT_INPUT`, so a script can bring the game to a race and leave it to
  the player. With `PORT_LIVE` the game runs until it's stopped. On Windows it uses Winsock (built, not yet run there);
- `PORT_WINDOW=1`: the game in a window of its own instead (`window/sdl.c`), through SDL3 opened at run time
  (`PORT_SDL` names the library; otherwise an app's `Contents/Frameworks`, then the system's). The game's threads only
  leave the newest frame and push the sound into an SDL3 audio stream (more than a quarter of a second queued is
  dropped, so the sound never lags); the host's main thread draws and reads the keyboard and gamepads every retrace, as
  macOS lets only the main thread touch a window. Keys as the browser's, F or F11 for full screen, a gamepad in SDL's
  gamepad layout; closing the window quits. With no ROM named, the window asks for one (`port_live_rom`). Where SDL3
  can't open it falls back to `PORT_LIVE`'s browser view, or stops (exit 5) rather than run unseen. Windows has no SDL3
  here yet;
- the VI's blanking (`osViBlack`; `port_vi_black` in render.c): libultra starts the VI blanked and a game un-blanks it
  once its first frame is drawn and blanks it around a change of mode, so the leftovers of a buffer it hasn't drawn
  into yet never reach the screen. The port ignored it and showed them for a few frames at each change of screen (a
  flat green frame at the start, noise and sheared text between a 320 x 240 screen and a 640 x 480 one);
  `PORT_SWAP_LOG=file` (or `-`) lists each frame the VI was handed with the graphics task it came after;
- the RSP and RDP in software (`render.c`): each graphics task's display list is drawn into the game's own frame
  buffer, by the microcode the task loads (Fast3D, F3DEX, F3DEX2 and S2DEX by the signature in its data; Rare's
  F3DDKR, which has none, by its data's CRC), and `PORT_FRAMES=folder` saves the frames shown as PNG.
  2D screens draw correctly; the 3D path draws a racing game's races, textured.
  `tools/n64_frame_scan.py` searches the saved frames for what looks wrong without an emulator: static, one flat
  colour, runs of black, a picture streaked sideways (a texture read with the wrong stride or width) and a frame
  with only its top drawn. A finding names its graphics task for `tools/n64_frame_compare.py --frames`.
  The Porting tab's *Scan for rendering faults* (`port/render_scan.py`) does it in one click: it runs the port headless
  (`PORT_VTIME=1`, the controller script in the Scan settings, every nth frame), scans the frames, and lists what it
  flagged, with pictures, in the side drawer; the frames are deleted afterwards.

#### Bitfield layout check

The console's compiler and clang lay bitfields out differently (a big-endian MIPS compiler gives a unit's first field its
top bits, wasm32 its bottom ones), so `build.big_endian_bitfields` re-declares them. A run it gets wrong changes the size
of a struct, and an array of those has the wrong stride: one record's fields overwrite the next one's, far from the code
that did it (an intro cutscene faulted on a pointer of -1, a title screen was drawn as a strip of two-pixel rows).
`port/wasm/bitfield_layout.py` compiles every source and header the rewrite changed twice for wasm32, as it was and as
it is, and the build's log says `layout check: NAME is 32 bytes after the bitfield rewrite, 28 before (in FILE)` for any
record whose size differs. A warning, not an error: a game that builds goes on building. The rewrite handles bitfields
on lines of their own, several on one line (`u32 a:8; u32 b:8;`), comma-separated (`unsigned b0 : 1, b1 : 1;`), in an
inline `struct { ... } bits;`, as `unsigned x : 4;`, after a smaller member that shares their word, and bits that a
member after them shares (kept in the smallest unit that holds them, the struct as aligned as its declared type).
Every project in the dev home passes the check (tests/test_bitfield_layout.py has the cases that failed it).
With the layouts right, files that used to fail to compile (a game's own `audio_ctx_assert_0x5368[offsetof == 0x5368 ? 1 : -1]`
layout asserts) compile, and a few then meet an LLVM backend error (`Function addresses with offsets not supported`) while
placing their symbols. A function whose C compiles but cannot be placed runs as the original's code in a second attempt,
as one clang rejects does (`build._PlaceFallback`).

A struct written on one line with members declared together (`u16 x, y; u32 hi : 24; u32 mode : 6; u32 lo : 2;`) was once
left in clang's order, which the size check can't see: a game's menu rows kept their old layer and the port drew no briefing
text (found with Play beside the console: the text boxes' flag word differed from the console's). Each declarator now goes
on its own line before the reorder.

#### Functions with no C yet

A function the game's C calls (or reaches through a pointer, or starts a thread at) that has no C yet runs from the
player's own ROM as the game plays: the host's interpreter of the console's CPU (`consoles/n64/port_wasm/mips.c`:
MIPS III with its FPU as libultra's games use it) runs that function's own instructions, from the console's memory,
where the boot and the game's own loads put them. No build holds any of the game's code, so a build made from the
save alone (a GitHub runner's, `port/wasm/workflows.py`) plays as a local one does, and the browser
build, which recompiled C hasn't reached, runs these functions too (the Miyoo Mini's, exported from the app, has the
recompiled C as the app has).

- The build's `interp.c` (`port/wasm/interp.py`) is the C between them: each such import of the game's C puts its
  arguments where MIPS o32 passes them and runs the interpreter; `port_mips_calls` holds every function that has C,
  the game's (through its exported function) and the host's (libultra's it replaces, by name), so interpreted code
  jumping to one runs that C with o32's arguments and goes on at `$ra`. Interpreted code calling interpreted code is
  only a jump. A function pointer to one goes through host.c's `port_func_as` (native) or `web/be.c`'s `port_icall`
  (`port_mips_icall`) with the call's types, so its float arguments go where o32 puts them (`$f12` and `$f14` while
  they lead, a word after anything else; `port_mips_typed_call`) and a float result comes back from `$f0`: natively
  the call's C type comes as text (bemem.py's CALL_INDIRECT) and picks an entry of that type (interp.c's
  `port_mips_pointer_types`, one per type the game calls through pointers as); in the browser the call's count
  carries them (webir.py's `_type_code`, two bits an argument).
- What WebAssembly passes differently: a variadic function's extra arguments (a pointer to a buffer of them, from
  the words o32 gives them, big-endian in both builds: `port_mips_varargs` and `port_mips_spread`; only a
  function's own definition, or a declaration with fixed parameters before its `...`, makes it variadic: an
  unprototyped `s32 taskOpen();` is `(...)` in the IR too), and a structure passed by value (a pointer to its words
  where o32 put them, `port_mips_slot`, the arguments after it in the words after all of it: its size from the IR's
  type definitions; the game's C passing one to a function the interpreter runs: its words copied in, sized from its
  callers' declarations, `port_mips_copy_in`). A racing game's allocator takes its block size as an extra argument: passed the next register
  word as the buffer, it read its size from address 8 and never returned. The functions the interpreter runs get
  MIPS's own shape in the build's one signature per function, so callers that declare one differently still link
  (as recompiled C's do).
- A call through a pointer is a safe point (another thread may take over), as for the game's C; a direct call never
  is: one was, and a thread the C had just started ran before the function starting it was done.
- Not interpreted, as before: what the build leaves out on purpose (exclude.txt, the library code the host provides)
  and the library code the port kit says the host replaces (libultra's hardware code: the Controller Pak's serial
  transfers, interrupts). Those stay the logging stubs they were.
- Each host thread interprets on a MIPS stack of its own in the console's address space (from 0x14800000, mapped on
  the Miyoo Mini too), below whatever frames it already has. A thread spinning in interpreted code gives the others
  their turn every 65,536 instructions.
- `PORT_INTERP=0` turns it off; `PORT_INTERP_TRACE=1` says each function it starts, `2` each call into C; the
  browser build takes either in its address (`?PORT_INTERP_TRACE=1`).

Tried on a racing game with the C of 300 of its game functions taken out of a copy of its save (88 of them run, a
quarter of a million calls in a minute): the native build plays the same scripted minute as the full build (its
boot, menus and attract races; which race the attract shows is random), and the browser build boots, goes through
the menus and races. Each bug found on the way (a variadic allocator, an unprototyped function taken for a variadic
one, a structure by value before other arguments, safe points at direct calls) was found by taking out half of the
functions until one alone broke the game. `tests/test_n64_port_interp.py` runs small MIPS programs and checks the
generated bridges.

#### The browser build's renderers

The browser build's page offers two renderers (its **Renderer** choice, kept in the browser; `?renderer=webgl` or
`?renderer=software` chooses for one visit), and the player can switch while the game plays:

- **Software** (the default): `render.c` as above, every pixel as the console draws it, the frame read from RDRAM
  and filtered as the VI shows it.
- **WebGL**: the display lists are read, transformed, lit and clipped by `render.c` as for software, then each
  primitive goes to the page with the RDP's state (`render_gpu.h`) and `web/gl.js` draws it with WebGL 2, at 1x to
  4x the console's resolution (**Resolution**). Textures are decoded from TMEM in C (as the software sampler reads
  them), each sent once by the hash of what made it; the shader per setting does the combiner, the blender (its
  frame-buffer reads as GL blending), alpha compare, the samplers' wrap, mirror, clamp and filters (the RDP's
  three-texel bilinear), levels of detail and the fog the RSP gives; depth is a depth buffer per z image, cleared
  when the game fills it. Each frame buffer the game draws to is a texture of its own, shown when the VI is given
  its address.
- **Smooth motion** (WebGL's in-between frames, on by default): the game's motion drawn on every refresh of the
  screen, not only on the frames the game draws (25 a second for a PAL game, 30 or 20 for most NTSC ones), at the
  game's own speed, one game frame behind. Each triangle's vertices go in clip space twice (`render_gpu.h`,
  `gpu_match`): as this frame has them and as the previous frame had the same vertex, found again by what the game
  loaded for it (its model-space position and texture coordinates) and how many such came before it in the frame,
  so a model is found again wherever the game put its vertices and matrices that frame. One moved further than a
  camera cut's worth (half the screen) starts where it is. The page records each game frame's draws (`gl.js`,
  `Frame`) and draws it again on every refresh, its vertices `t` of the way from the previous frame's places to its
  own, each time from a copy of its frame buffers as they were before it, so what it blends isn't blended twice.
  Rectangles, 2D and lines aren't moved. In a racing game's races about three in four of the vertices drawn carried a
  previous place, and what didn't was mostly roadside clutter coming into view (half of the vertices it loads are
  found again; `?verbose=1` says how many every 250 frames); a vertex not found is drawn where its frame has it.

What the WebGL renderer doesn't do yet, which software does (ROADMAP.md, "The browser build's WebGL renderer"):
- frame-buffer effects: the GPU's frames aren't in RDRAM, so a game that reads its frame buffer back (a frame as a
  texture, a pause screen's copy, a motion blur) reads what the CPU last wrote there. A frame the CPU writes itself
  (a logo, a movie) is still shown: the GPU's frame is shown only while the frame buffer's RDRAM is as it was when
  the GPU last drew it, otherwise RDRAM's, as software shows it;
- the RDP's coverage anti-aliasing and dither, and the VI's filters other than gamma (anti-aliasing, dedither,
  divot); 8-bit and 32-bit frame buffers are drawn as colour like the 16-bit ones;
- a blender whose first cycle reads the frame buffer (rare) takes the pixel itself in its place.
- in-between frames: a game that makes a model's vertices anew each frame (animated on the CPU, or in camera space)
  shows that model at its game frames while the rest moves smoothly; a camera cut within half the screen sweeps
  for one game frame.

A racing game's boot, menus (2D backgrounds, sprites, a 3D car), attract races and a race were checked against
software in Chrome, switching between the two on the same frames, and with smooth motion: drawn at a frame's start,
middle and end its frames differ, and the same moment drawn twice is the same to the pixel. `tests/test_n64_port_render_gpu.py` runs display
lists through the GPU path and checks what the page is sent; `tests/web_gl_shaders.mjs` the shaders' combiner and
blender.

On macOS the host is built by the system's clang, because Zig 0.14.1 can't link against macOS 27's system library.

Found on the first game, all things the judge can't see:
- a `switch` whose `case` labels disagreed with its jump table, and still matched;
- C that reached locals through the console's stack layout;
- functions the split had left as data.

### Port options (optional features of an export)

Features a port can offer on top of what the console did are chosen once per project, in the Porting tab's **Port
options** card (a collapsed card beside Export; each choice saves the moment it is made), and every export carries
them. The rows are one list in `port/wasm/options.py` (`SPEC`: key, label, choices, default, a sentence, where it
reaches), so the card, the saved record, the files an export writes and the players' menus are one set of names:
- the browser build and the iPhone/iPad project get `options.json` (`options.for_web`), read by `web/play.js` before
  the first frame;
- the window builds (the Mac window app, the Steam Deck's and Retroid's folders) get `options.ini` (`for_window`), in
  the settings menu's own `KEY=VALUE` format; `settings.h`'s `ps_options` reads it first (`PORT_OPTIONS`, set by the
  launchers and by `port_live_app` for the Mac app), so it is what each row starts as and a player's own `settings.ini`
  still wins;
- the release workflow's `export.json` keeps them (`options`), so a GitHub runner makes the same export.
Every option is off until chosen (the Controls rows start as the port's own layout, four players and the Rumble Pak on, which
changes nothing until a second gamepad or a game's rumble call), and a player changes it in the game's settings menu. None of them changes what the
game computes: Check pictures, Check state and the lockstep runs drive the host through `PORT_` variables and never
read the export's files (`tests/test_port_options.py` checks that the host and those tools name none of them).
Not reached yet: the native app that plays in the browser through `live.c` (`app`), the Miyoo Mini and the Android APK
carry no options (ROADMAP.md says so for each option).

#### 60 fps

Shows the game at the screen's refresh rate by drawing between the frames the game makes. The game's logic and its
retrace stay at the console's rate; a picture is always one game frame behind, so nothing is guessed about what the
game will do next. What differs is how the in-between picture is made:
- **WebGL renderer (browser build)**: each vertex of a triangle is sent twice, as this frame and the previous one have
  it (`render_gpu.h`, "In-between frames"), and the page draws the frame again between the two on every refresh. This
  is the interpolation of positions; it was in the browser build before as "Smooth motion", on by default.
- **Software renderer (browser build, with an export's options)** and **the SDL window**: the last two frames are
  blended by how far the next is due (`web/pacing.js`, `window/present.h`: one rule, tested in both). Fast motion can
  ghost a little. The window shows the picture again from the host's wait for the next retrace (`port_live_tick`,
  `window/sdl.c`), at 60 pictures a second (`PORT_PRESENT_HZ` for another rate), without moving the retrace.
Plain Play from the Porting tab keeps the browser build's earlier defaults (WebGL's Smooth motion on, the software
renderer unblended); an export with `options.json` is off until the project asks for it.
Not done: interpolating vertices in the window build (it has only the software renderer), and in the RT64 window.

#### Graphics options

Chosen in the same card (Video), carried as `options.json` / `options.ini` like 60 fps, and rows of the settings menu:
- **Internal resolution** (`scale`: 1X to 4X, default 2X): how many times the console's resolution the browser build's
  WebGL renderer draws at. Browser build and iPhone/iPad only (the software renderer draws as the console does, and the
  SDL window has no GPU renderer yet).
- **Aspect ratio** (`aspect`): `4:3` (the console's; bars at the sides of a wider screen), `16:9` (the picture stretched
  to that shape, bars only where the screen is not 16:9) or `FILL` (stretched over the whole window). The game draws 4:3,
  so a wide choice stretches the picture: showing more of the world needs the game's own help (a widescreen patch), which
  an option cannot do. The window sets SDL's logical presentation (`window/view.h`; the menu stays 4:3 inside it); the
  browser lays the canvas out with CSS (`#play[data-aspect]`).
- **Texture filtering** (`texfilter`): `GAME` as the game asks the RDP to filter, `SHARP` nearest texel everywhere,
  `SMOOTH` the RDP's bilinear filter on every textured draw (`GpuRenderer.filtered`, which makes another shader program
  per setting; copy and fill modes never filter). WebGL renderer only: the software renderer and the window always draw as
  the console does.
- **Vertical sync** (`vsync`): the window's present waits for the display (`SDL_SetRenderVSync`; SDL3 presents without it
  unless asked). A browser always syncs.
- **Start in full screen** (`fullscreen`): the window opens full screen (the Deck's and Retroid's launchers already do). A
  browser goes full screen only on a player's click, so the page keeps its button.
The scaling row (`smooth`: sharp or smooth pixels when the picture is scaled to the window) is the older, separate choice
of how the finished picture is stretched.

#### Splash screen

A card of the project's own, shown when the port starts, in the card's "Start" rows. **Original** (the default) shows only
the game's own boot logos. **Before the game's logos** holds the game until the card has gone (any key, button, click or tap
skips it; the window answers its events meanwhile). **Over the game's logos** starts the game at once and lays the card
over its first seconds: the game runs underneath, so its logo sounds still play and what the card hides is its picture only.
Knowing when a game's own logos end needs the game's own help (a dev boot recipe could do it), so the length is fixed:
2, 3, 5 or 8 seconds.

What the card shows is the user's: a **plain text card** (the words written, else the game's title) drawn by
`port/wasm/splash.py` in the settings menu's own 5x7 font in three colours, or **an image** the user chooses (the card
converts any picture to a PNG of at most 640 x 480; it is shown whole on black, never cropped or stretched; it is kept in
the project's settings, so the release workflow's `export.json` carries it too: do not choose art you may not publish when
the save repository is public). No third-party logo is ever added or shipped. The picture is made once for each export, 4:3:
`splash.png` in the browser build and iPhone/iPad project (`web/splash.js`, the plan from `options.json`), and `splash.bin`
(header, then 640 x 480 RGBA: `window/splash.h`) in the Mac window app, the Steam Deck folder and the Retroid port
(`PORT_SPLASH`, set by their launchers and, for the Mac app, `port_live_app`). Not in the browser-view app, Miyoo or Android.

#### Controllers and rumble

One controller per console port, remappable buttons and the Rumble Pak, for the browser build, the iPhone/iPad project and
the window builds. The rows are in the card's and the menu's **Controls** section (`players`, `rumble`, `pad_a` to
`pad_start`).
- **Ports.** Before, every gamepad was the first controller and the game saw one player. Now the first gamepad plugged in
  is port 1, the next port 2 and so on up to the **Controllers** choice (1 to 4, default 4); a port stays with its gamepad
  when another is unplugged, and a gamepad that arrives takes the first free port. The first controller also answers to
  the keyboard and the touch controls. The game's `osContInit`, `osContGetQuery` and `osContGetReadData` report a
  controller only where one is plugged in (the others answer "no response", as with nothing in the port); a game that
  scans again after a gamepad is plugged in sees it. The window (`window/sdl.c`, `pad_added`/`pad_removed`, through
  `port_live_pad` in `live.c`) and the page (`web/pads.js`, `portAssigner`, through the `pad_*` imports of
  `web/live.c` and `runtime.js`) follow the same rule, and a host with no hook (the browser-view app, Miyoo, Android, the
  Check tools and lockstep runs) keeps the weak defaults in `host.c`: one controller, no pak.
- **Remapping.** Each console button (A, B, Z, L, R, Start) has a row naming the gamepad button that presses it, from the
  standard layout SDL's gamepads and the browser's Gamepad API share (SOUTH, EAST, WEST, NORTH, the shoulders, the triggers,
  Start, the stick presses), or DEFAULT: the port's own layout (A on the bottom button, B on the other three face buttons, Z
  on either trigger, L and R the shoulders). The d-pad, the left stick and the right stick (the C buttons) are fixed. One
  rule, tested in both languages: `window/pads.h` `pd_map` and `web/pads.js` `mapButtons`. A gamepad SDL does not know
  needs a line in a SDL_GameControllerDB-style `gamecontrollerdb.txt` in the settings file's folder (or the file named by
  `PORT_GAMEPADDB`), loaded with `SDL_AddGamepadMappingsFromFile` at start; the browser maps pads itself ("standard"
  layout), so there it is the browser's database that matters.
- **Rumble Pak.** A pak is plugged into a controller whose gamepad can vibrate (SDL's `SDL_RumbleGamepad`, the browser's
  `vibrationActuator`) while **Rumble Pak** is ON. It is reported the way a console reports one: the `status` byte of
  `osContInit`/`osContGetQuery` has the pak bit, `osPfsIsPlug` lists the port, `osMotorInit` fills the game's own `OSPfs`
  (status, queue and channel, libultra's layout) and succeeds, and `osMotorAccess` then turns that port's motor on or off,
  which the window renews and the page keeps going until the game says off (a browser stops an effect after its duration).
  `osPfsInit` on a Rumble Pak answers PFS_ERR_DEVICE (11), as a console's does; with no pak, or the choice OFF, the game
  hears PFS_ERR_NOPACK (1) as before. The motor's strength is fixed (about 60 percent on both motors): the console's
  motor is on or off.
Rumble only exists where the game checks for a pak (a game that never calls `osMotorInit` never rumbles); the Controller
Pak (saves to a memory card) is still not emulated: the same detection says "no Controller Pak" everywhere.
Not done: a rebinding screen that listens for the next press (the rows are a menu choice), per-player mappings (the
mapping is shared by every port), keyboard remapping, the touch controls' vibration, SDL's joystick (non-gamepad) devices
without a mapping line, the browser-view app, Miyoo and Android. Built and tested with stubs and node; not yet run with a
real gamepad against a real game.

### The settings menu (window ports)

The game in its own window (`PORT_WINDOW=1`, `window/sdl.c`) has a standard settings menu: Tab or F1 (a gamepad's Back
button) opens it over the game, the arrows (d-pad) and Enter (A) work it, Escape (B) closes it, and the game gets no input
while it is open. Its rows are declared once in `window/settings.h`, header-only C with no dependencies: sections of
CHOICE and ACTION rows, the shape recomp-ui's runtime overlay takes (`RecompRuntimeUiItem`: sectioned rows with read,
apply and persist steps), so that overlay can show the same rows. Choices are kept as `KEY=VALUE` lines in
`PORT_SETTINGS` (`settings.ini` in the app's own folder, beside the saves); a value that isn't one of a row's choices is
ignored. Today: full screen, scaling (sharp or smooth), aspect, 60 fps and vsync (port options, above), the controllers' rows (players, Rumble Pak, the six remappable buttons), the FPS in the title, and volume. With this many rows the panel takes the largest text size that still fits the picture, and where even the smallest does not fit it lists the rows around the current one;
the browser build adds resolution and texture filter (WebGL only: `tests/test_n64_port_web_settings.py` lists the rows only one has).

recomp-ui (MIT, Dear ImGui, github.com/RetroPortingToolKit/recomp-ui) is the community's launcher and in-game overlay for
static recompilation ports. It is not linked in yet: it needs a C++17 toolchain and an ImGui renderer, which the window
host (SDL3 opened at run time, no headers) doesn't have, so the first menu paints itself with a built-in font into
SDL's renderer. Planned: a backend that hands `port_settings` to recomp-ui's overlay, and a launcher page in place of
the ROM chooser. In the RT64 Metal window (macOS) RT64 owns the picture, so the menu goes through the adapter: the host hands it a painter
(`overlay` in `rt64/adapter.h`, ABI 4, before `open`, which also makes the window's layer copyable), RT64's draw hook calls
it once per presented frame with the drawable's size, and only the panel's rectangle is blitted, opaque, over the frame
(so it is in `PORT_RT64_FRAMES`'s saved frames too). An adapter built before the call is refused with the usual
"different version" message: rebuild it with `tools/build_rt64_adapter.py`. It was built and run on a real
game: the panel draws over RT64's frame and a changed choice is kept (the Tab key itself was not tried there). The browser build has the same menu (`web/settings.js`: Tab or F1, a gamepad's Back, or the page's Settings button; the
rows are the window build's, in the same order, and `tests/test_n64_port_web_settings.py` fails if they drift apart). Its
choices are kept in the browser (not Full screen, which a browser only grants on a click), the menu sits in the element
that goes full screen so it shows there too, and Scaling applies only once a player has changed it (each renderer keeps
its own look until then). The Miyoo build still has none: it needs the menu drawn into its SDL 1.2 surface.
ROADMAP.md's table says so.

recomp-ui's menu model is used when its library is there. `tools/build_recomp_ui.py` builds it from the pinned commit
`16e2c867e474648e523e2cd21eca813ebe58c795` (three plain C files, the system C compiler, no ImGui or GPU) into the
toolchains folder (or `DECOMPNET_RECOMP_UI`); with `PORT_RECOMP_UI=<library>` the window host (`window/recomp_ui.h`) turns
settings.h's rows into recomp-ui's items and takes navigation, pages (Video, Audio, Game), the shared key names and Quit's
second press from it, while the panel stays settings.h's own, drawing recomp-ui's rows, so the same picture shows over SDL's
renderer and over RT64. Without the library, or if it can't open, the built-in menu runs and says so in the log. Not yet:
recomp-ui's own ImGui look (its `render_imgui` needs a GL or RT64 ImGui frame) and bundling the library in an exported app.

### A dev boot: the port starts straight into gameplay

Reaching gameplay from the title takes a controller script and tens of seconds of menus, and a lockstep comparison
or a picture check wants the same state every run. A community N64 port solved it by making the boot loop's
menu-overlay entry jump to the function that builds the gameplay state, after writing the settings the menus would
have written. Which entry, and which settings, is per-game knowledge, so finding it is an agent task (**Find the dev
boot**, task `boot`, `app/dev_boot_agents.py`; its guide topic is `dev-boot`) and the result is data kept in the
project:

- `port/dev-boot.json` (the project's folder, addresses and values only, no game bytes, no edit of the game's C or of
  the build setup, which `forks/project.py`'s `EDITABLE` rules keep from agents anyway: dev boot agents get no edit
  tools). The recipe has an optional `redirect` (`from` and `to` addresses), `writes` (`address`, `size`, `value`,
  `at`: the retrace it is written), an optional `inputs` script and `reach`: the retrace to look at and the
  RAM words (`checks`) that show the state. `port/dev_boot.py` parses, judges and stores it.
- The port host reads it as a script: `PORT_DEV_BOOT=FILE` (`port_wasm/host.c`, `dev_boot_*`; `W vi address size
  value` and `R from to` lines). A redirect applies to calls through a function pointer and to thread entries
  (`port_func`); a direct call in the game's own C isn't reached, so there the recipe writes the settings and lets
  the game's flow reach the state.
- **Judged.** A recipe is accepted only on run evidence (`dev_boot.judge`): the headless port started with it has
  every check at its value in the game's RAM at `reach.vi` and still `HOLD` (120) retraces later, and the port
  started without it does not have them all (so the recipe, not an idle loop, got there). A refusal names the word that was
  wrong, and the agent tries again; a recipe the app tests again later (**Test it again**) that no longer reaches
  its state is dropped. The agent finds its evidence in the real game with `watch_in_emulator`.
- **Where it is used.** The Porting tab's **Dev boot** card shows the recipe, starts the agent (the header's
  launcher, "Find the dev boot"), tests it again as a background job, and plays with it (`/api/play` with
  `dev_boot`: `play.play(..., dev_boot=True)` sets `PORT_DEV_BOOT`). `dev_boot.environment()` gives any other run
  (`frame_compare.run_port(..., extra_env=...)`) the same start. Playing beside the console takes it too (**Play beside the console** in the Dev boot card, or `/api/play` with `dev_boot` and
  `compare`): the emulator is given the same start (`dev_boot.emulator_start`): the recipe's writes at the same retrace numbers
  (`EMU_WRITES`, `frontend.c apply_writes`) and its redirect as a held code patch (`EMU_PATCH`: `j to; nop` at the entry, so
  the pure interpreter runs). The patch also catches direct calls to the entry, which the port's pointer redirect does not;
  a game that calls it directly leaves the menus in the emulator and not in the port. The two sides' retrace counts can
  differ by the lockstep offset, which moves the settings by as much.
  Check pictures, Check state and Check sound take it too (**Start from the dev boot** in their Settings; the choice is kept
  per project for Check pictures): `dev_boot.for_checks` writes the script beside the run and returns the emulator's patch
  and writes with the port's `PORT_DEV_BOOT`, and `frame_compare.run_both(dev_boot=...)` starts both sides with them (the
  redirect is merged with the lockstep patch). The port's save is still primed from a run without it.

Not yet run on a real game: the host's script reader is compiled and run against a RAM image by
`tests/test_dev_boot.py`, and the judge against a stand-in port, but no agent has found a recipe for a real game
and no recipe has been through a rebuilt port in this change. A homemade ROM in a scratch copy of mupenRE did not reach its
first retrace within 100 s (the emulator never ended), so `EMU_WRITES` and the redirect have not been seen working in a built emulator.
### The inspector (debug tools in the browser build)

A community port found that a live table of the game's key objects and a viewer of its graphics commands, inside the port
itself, made fixing its bugs far quicker than guessing from the picture. Every browser export therefore carries both
(`web/inspector.js`, `port/wasm/inspector.py`), closed until **F3 or the backquote** opens a panel over the game (the game gets no
input while it is open, Escape or Close shuts it):
- **Watch**: a live table read from the game's RAM (big-endian, at the game's own addresses, ten times a second). The project
  keeps the list (`/api/port-inspector`, one saved setting per project): each entry is a symbol's name or an address, a type
  (`u8 s8 u16 s16 u32 s32 f32 ptr`), a `count` and `stride` for an array, and, for a struct, its `fields` (offset, type). A
  `guess_struct` layout (structs.py) turns into fields with `inspector.fields_from_layout`. A name or address typed into the
  panel's box adds one (kept in the browser; the project's symbols complete it), and **Copy list** gives the list as JSON for
  the project's settings. The Porting tab's **Inspector watch list** card edits the same list (every change is saved at
  once): add a symbol (the box completes the project's names) or an address, a type, an array's items and stride, and take a
  struct's fields from the code with **Read the fields** (a global, or a function's `arg0`..`arg3`/`return` with `+0x14` to
  follow a pointer: `engine.struct_fields` over `guess_struct`'s layout, `/api/port-inspector-layout`); remove entries and sort
  the table by any column. Export writes it, with the project's symbols, as `inspector.json`; the release workflow's manifest
  (`export.json`, `inspector`) carries it too.
- **Display list**: the newest graphics task's commands decoded by name (F3DEX2 and the GBI 1 microcodes, picked from the task's
  microcode data as render.c does; S2DEX and F3DDKR commands show as raw opcodes), the display lists they call indented under
  the call, segment registers followed, and the counts a frame is read by (commands, triangles, vertices, calls, texture
  loads, rectangles). **Freeze** keeps what is shown. The host exports the task's address (`port_web_last_task`,
  `port_web_task_count` in host.c); the page reads the list from RAM when it draws the panel, so a game that reuses its list
  buffer within the frame shows what is there now, not what the renderer drew.

A release leaves the tools out: `release` in the export call (`/api/play-export`, `export.export(..., release=True)`) copies no
`inspector.js` or `inspector.json`, and `play.js` loads the file only if it is there. iOS and Android packages never carry it
(no keyboard). Not done: a Porting tab editor for the list (the API takes it), the same overlay in the window and handheld
builds, and a command-by-command view of what the renderer did with each command (`render.c`, `render_gpu.h`) rather than
the list's own commands.

### 5. Play, and check that it runs

A **Play port** button builds and starts it. A headless check runs N frames: it starts, doesn't crash, and the
screen isn't one colour. To compare its frames with the original's, `tools/n64_frame_compare.py` runs both with one
input script (timed in retraces on both sides: `PORT_INPUT_CLOCK=vi`), writes each one's RAM at chosen retraces (the
port's `PORT_RAM_DUMPS=vi:file,...`, the emulator's dumps), and draws the graphics tasks it finds there with the
port's renderer, side by side with their difference:

```bash
uv run python tools/n64_frame_compare.py baserom.z64 --port port/wasm/build/game --vis 1750 --input @menus.txt --out report
```

Both frames come from the same renderer, so a difference is the game running differently, not the drawing.

**Side by side, live.** To play both at once, `python -m decompnet.port.wasm.side_by_side ROM --program port/wasm/build/game`
(or `--port-url` for a port Play already started) opens one page: the port on the left, the console on the right, and
one keyboard or gamepad for both. The console is mupenRE run in real time (`consoles/n64/emulator/live.py`, `EMU_LIVE`):
the video plugin writes the console's RAM into a shared file (`live.h`: a seqlock, the task, RAM) as the game hands over each
graphics task, the input plugin reads the pad from the same file, and the viewer draws each frame with the port's renderer
(carrying what earlier frames drew, as Check pictures does). Each half shows its own frame count: the two aren't kept in step
(the port never drops a frame or waits for a load), so they drift. With `--lockstep` (the default when `--program` starts the port;
a port given by `--port-url` needs `PORT_LOCKSTEP=1 PORT_VTIME=1`) the viewer is the clock instead: the port (live.c's
`port_live_gate`, before each retrace) and the emulator (the shared file's gate, frontend.c) park at every retrace, the
viewer reads both RAMs there (`GET /ram?vi=N` on the port, the file's second RAM block on the console), lists the regions that
differ and the ones that are new at this retrace, latches the page's pad (a tap stays down four retraces) and lets both go on
one. The port still gets ahead in the game itself (it loads in no time and never drops a frame, the console takes
retraces for both), so the page has **Port speed**: below 100% the port goes on for only that share of the console's
retraces, and **held** parks it while the console catches up through a load. The two retrace numbers then differ and are
both shown, and the RAM compared is each side's as it stands. Neither side has save states (the
port's N64 threads are the host's threads, so its RAM alone isn't where it is), so **Bookmark** keeps the run instead:
what each side was given at every retrace (the pad, whether the port went on) and the saves the run started from.
**Go to bookmark** starts both again on copies of those saves and replays it unpaced (about 3,400 retraces, a game's
briefing screen, in 15 s), pauses there and says whether each side's RAM is as it was (checksums of every 256-byte
block). On an unchanged build both were; after a rebuild the port's differ and the run can go another way. The saves
written after going to a bookmark are the copies', not your own. Play keeps bookmarks and the console's saves in
`side-by-side/` beside the project's ROM; the command line keeps them with `--keep DIR`. The viewer's console now
saves there instead of in the emulator's folder in your home, so its first run starts without a save. The page has Pause, Step and the list; `--rate 50` for a PAL game, `--range START-END` (repeatable) to compare only the
game's own data (the port's exception vectors and its stacks always differ),
`--emulator-offset` if the two count retraces one apart. Measured on an N64 game's menu: both on the same screen, a Start press
moved both on together, about 52 retraces a second.

In the app it is the Porting tab's **Play beside the console** button, next to Play (N64 games; `play.play(compare=True)`):
it builds and starts the port as Play does, in lockstep, starts the emulator and opens the page in the game's window. The
differing addresses carry the project's names (`gScore+0x4`: its symbols and functions, `play.project_symbols`; on the command
line `--symbols FILE`), and both sides get the same console memory (the emulator the Expansion Pak when the port has its 8 MB, so
`osMemSize` is no longer a difference). Stop ends both. **Save screenshot** writes both pictures, their frame counts, the retrace and the difference list as one PNG in
Downloads, for showing a difference (the port not drawing some text, say).
The page's **Sound** menu plays the port's sound or the console's
(an audio plugin, `emulator/audio.c`, copies each buffer the game gives the audio interface into a ring in the shared file; the
viewer serves it in the format the port's own live view uses). The console's frames are drawn one converted picture at a time
(`Renderer.draw_picture`, planes instead of pixels): about 23 a second where it was 16, the rest being the software renderer
itself. Not yet checked: that both sides number retraces alike on more than one game (`--emulator-offset` corrects it)
(ROADMAP.md).
### Comparing state (Check state)

A picture that differs says a frame is wrong, not why. **Check state** (Porting tab, next to Check pictures; N64 games with
the reversing emulator) names the first frame, object and field where the port's game state goes another way than the
console's, the way a community port was debugged: log the game's key structs each frame and diff the two logs. It runs the
ROM in mupenRE and the port through the same controller script as Check pictures (`frame_compare.run_both`: the port starts
from the console's save and replays its pacing), takes both sides' RAM at forty graphics tasks spread over the run and reads
the regions you name from each (`port/state_log.py`). A region is a line `name symbol-or-address size [count]` (`player
gPlayer 0x80 4`: four structs in a row); size `-` takes the recovered layout's. A global the code reads as a struct is read
field by field with the project's own layout (`guess_struct`, `structs.py`: sign, float or pointer per field, named by
offset), anything else as words. Values are compared as raw bits. Pointer fields are skipped unless asked for, because
where the port allocates is not where the console does. The Porting tab shows the first difference as a sentence ("Frame
601: enemy[1].+0x4 (0x8010000C) is 4 on the console and 9 in the port") and the count as a button opening the side drawer
with every field that differs (sortable) and where each region first goes wrong. The logs (`console.json`, `port.json`) stay
in the project's `build/state/`; `tools/n64_state_diff.py CONSOLE PORT` diffs two of them from the command line.
Not yet: logging every frame (a dump is taken at the chosen frames, not at each one), a port that lays out RAM at other
addresses than the console (the regions are read at the same address on both sides), and other consoles (ROADMAP.md).

### Comparing sound (Check sound)

**Check sound** (Porting tab, next to Check state; N64 games with the reversing emulator) compares what the port plays with
what the console plays. It runs the same controller script through the same runner as Check pictures and Check state
(`frame_compare.run_both`, with its `sound` option: the port starts from the console's save and replays its pacing), and
each side logs every buffer the game hands its audio interface, with the retrace it was queued at: mupenRE's audio plugin
(`emulator/audio.c`, `EMU_AUDIO_LOG`, attached to a headless run) and the port host (`port_wasm/audio.c`, `PORT_AUDIO_LOG`).
A log is records of three little-endian words (retrace, sample rate, byte count) and that many bytes of 16-bit stereo.

`port/sound_compare.py` lays each log on a timeline (a buffer sounds at its retrace, or after the one before it if that is
still playing, so audio the game starved leaves silence), moves the port's to start where the console's first sounds when they
are within two seconds of each other (a start more than 0.1 s apart is still reported, as `late` or `early`; the setting
"Line the two up where the sound starts" turns the shift off), and compares quarter-second windows over the shorter run.
Nothing compares samples: mixing differs by a rounding and timing by a retrace, so it measures each window: loudness (RMS in
dBFS, 3 dB apart is a difference), silence against sound (`missing`: the console plays and the port is silent; `extra`: the
other way), spectrum (the energy in ten log-spaced bands from 60 Hz to 3.6 kHz, Welch-averaged; the cosine of the two must be
0.85, so two noises with other samples still agree), clipping (one side clips in 1% of its samples and the other in a tenth of
that) and the sample rate (reported once, for the run). The Porting tab shows the first difference as a sentence ("At 12.50 s:
the console plays sound where the port is silent (the console plays at -22 dBFS, the port is silent)."), the count as a button
opening the side drawer with every window that differs (sortable) and, for the first thirty, **Listen**: the console's clip
and the port's of the same moment, a second either side, as two audio players. Both sides' whole run as WAV files, the clips
and `results.json` stay in the project's `build/sound/` (git ignores it; nothing of a game's sound is committed).
The port's sample rate comes from a fixed video clock (the NTSC rate for every game), so a PAL game, or one whose console
rate differs from it, shows `rate` and a small pitch difference: that is a real difference, not noise in the check.
Not yet: other consoles, which sound the game started (its player's own state rather than the audio found by its silence), the
browser build's sound and a spectrogram (ROADMAP.md). Unit tests use synthetic PCM (`tests/test_sound_compare.py`); the
emulator plugin and the port's log compile, but a run on a real game was not part of the change that added them.

`tools/n64_vi_compare.py ROM --port BUILD --input @script` checks the VI's blanking against the console's: the
emulator's video plugin logs the VI's registers (`EMU_VI_LOG`; osViBlack blanks by writing 0 to the horizontal video
register, the status stays), the port's `PORT_SWAP_LOG` says when it blanked, and the two lists of blanks must agree in
number and length. On a racing game they did: six blanks of 25, 25, 21, 25, 25 and 21 graphics tasks on both sides
(where each began differed for three of them: a menu advanced hundreds of tasks apart between runs). On the console the
screen is black at those moments; before the port honoured osViBlack it showed the buffer's leftovers instead.
Widened, with the port primed (`--prime-save`) and the console's pacing replayed: a racing game's race at 23 windows from graphics
task 3,000 to 14,000 in steps of 500, 22 matched the emulator to the pixel (0.00 percent of pixels differing) and one (task
10,500) differed by 48 percent exactly (25 percent with no match within 3 pixels), the backdrop's scroll about 25 pixels
off at that one moment and exact again at 10,000 and 11,000. Each window is one graphics task's picture (the sky and mountain
backdrop's), one route, one track.
The one window of 23 that didn't match (task 10,500, 48 percent differing, then exact again at 11,000) is not a drawing or physics
difference. Read from the dumps, the object whose position and look-at floats had been tracked is the chase camera (the console's
writes to it come from `update_camera` and `updateChaseCamera`): through task 10,430 both sides have it at the same place, and
by 10,460 both have moved it, 1,474 units apart. `updateChaseCamera` picks the camera's next track node with a random skip
(`rand_seed(osGetTime())`, then `rand_next15() % 6`), so the camera cut goes where the clock's value at that moment sends it,
and the console's cycle count and the port's virtual time are not the same number. Shifting every input event by two tasks
left the episode unchanged. A game that seeds its random numbers from the clock will differ from the emulator wherever
it draws on them, however exact the rest is; matching it means giving the port the clock value the console read at that call.
What the emulator's blank save is, found: the game keeps a copy of its whole EEPROM in RAM (a racing game's at 0x800C70D0, 512
bytes), and the console's copy (read from its RAM dump at task 600) has the same table as the port's but its first eight bytes
differ (a time-seeded stamp, `4078d9de` on the console, `e62d8986` in the port) and so does one counter byte (`0x0C` against `0x00`).
A fresh port started with exactly the console's 512 bytes as its `game.eep` reproduced the console's car position to the unit at
tasks 3,400 and 6,000, where one started from no save, an all-zero or all-0xFF save, a 16 Kbit chip or no chip at all (every
EEPROM call and the PIF's EEPROM channel answering as an absent device) did not. `--console-save` on
`tools/n64_frame_compare.py` does it: a run of the script gives the port a save to look for, the game's copy is found in the
console's RAM at `--save-at` (default frame 600) by the save's body past its header, and the console's bytes become the port's
`game.eep` (from a fresh `--work`, three windows at tasks 3,000, 6,000 and 8,000 matched to the pixel, 0.00 percent differing).
The sweep with `--console-save` from a fresh `--work` (a racing game's race at 23 windows, graphics tasks 3,000 to 14,000 in steps of
500): 19 matched the emulator to the pixel (3,000 to 10,000 and 11,000 to 12,500, 0.00 percent differing), four did not: 10,500 (48
percent, the clock-seeded random camera cut described above) and 13,000, 13,500 and 14,000 (17, 26 and 28 percent), where the chase
camera, at the same place on both sides at 12,500, was 8 and 43 units apart at 13,000 and 3 and 476 at 14,000, a drift from after the
cut and not a second jump. (With the save of a run of the script, `--prime-save`, the same sweep had matched at 22 of 23: the 13,000 and
later windows then agreed; which windows agree after a clock-seeded random draw is not something the port controls.)
Clock-seeded randomness can be replayed. `tools/n64_record_seeds.py ROM ADDRESS --input @script --vis N --out seeds.txt` records the
argument the emulator's game gave its seeding function (the break on its address: `rand_seed(osGetTime())` in a racing game, 2,391
calls through its first 7,142 retraces, mostly a spawn timer's, 87 the chase camera's); the port, with `PORT_SEED_REPLAY=seeds.txt`,
gives those to a port-only override of that function (`port/wasm/src/rand_seed.c`, which stores what `port_seed_replay(seed)`
returns, the host's: the next recorded number while there are any, the seed passed in after them). The call order was the same on both
sides (the port's call 1,565, at task 10,450, was the console's first chase-camera seed). Race windows 3,000 to 14,000 in steps of 500,
from the console's own save: 22 of 23 matched the emulator to the pixel (13,000, 13,500 and 14,000, 17 to 28 percent off without the
replay, now 0.00), the one that doesn't being task 10,500: the chase camera was at (-162,621, -2,263, -172,450) in the port with
and without the replay and at (-164,095, -2,322, -172,490) on the console, so that cut is not decided by the seed alone (the
track-node list ahead of the player, or the player's own position, are what is left to look at).
Why task 10,500 still differs with the seeds replayed: the camera cut's node is the one nearest to the player at the moment of the call
(then advanced by `rand_next15() % 6`, which agrees: the generator's state was one call apart at the dump, no more), and the player is
moving then (about 750 units over tasks 10,430 to 10,460, the same on both sides at every dump). The console's first
chase-camera call is at retrace 5,320, in the frame that starts at graphics task 10,445; the port's call with the same index (its
1,565th seed, the console's first chase-camera one) was at task 10,450, a frame later. So the port's call falls a frame later against
the player's movement, and the nearest node differs: a one-frame phase offset inside a respawn sequence, which aligning the two runs
by graphics task (the replay's grain) cannot see. It is not the seed, the player's position at the dumps, or the draw.
`--prime-save` on `tools/n64_frame_compare.py` runs the port once through the input script first, so the compared run starts
from the save (`game.eep`, in `--work`) that run wrote. It matters: on a racing game a port started from no save, from an all-zero
or all-0xFF one, or from the save of a short boot had its car launch slower than the emulator's (and stay 2,000 and more
units behind it until both stopped at the same wall), which looked like a difference in the game's physics. Started from the
save of a full run of the script the port's car was at the console's position to the unit at every task sampled (3,400 and
6,000 among them, three runs in a row), and the race matched the emulator to the pixel at seven of eight windows (tasks 5,000,
6,000, 6,100, 6,500, 7,000, 8,000 and 14,000: 0.00 percent differing; 10,000: 0.02 percent within 3 pixels). Why the emulator's
blank save acts like that one, and the port's blank one doesn't, is not known; until it is, compare moving scenes from a primed
save, and read a car-position difference from an unprimed run with that in mind.
`--tolerance PIXELS` on `tools/n64_frame_compare.py` also reports the share of pixels with no equal pixel within that many
pixels of the other side's picture, which separates a scene drawn the same but a little apart from one drawn
differently. On a racing game: the paused starting grid and the first frames of the race, 29 to 30 percent of pixels
differing exactly, had 0.06 to 0.19 percent with no match within 1 to 3 pixels (the same picture, a pixel or so apart);
a later moving scene stayed at 31 percent within 3 pixels and 11 percent within 16: the camera and the cars were
somewhere else on the track, game state that had drifted, not a drawing difference.
`tools/n64_task_diff.py CONSOLE_DUMP PORT_DUMP` says where two pictures of one task differ: the task's display list
is traced on each side and compared with its pointers masked, so what's left is values the game computed. A racing
game paused on its starting grid (the pad released, one START: the scene stands still on both sides, whatever the timing)
ran 168 commands on each side and only one differed, the horizon's fill rectangle by one pixel. The emulator's `--break`
on the function that wrote it (`drawPanelFill`) showed the console's own horizon settling from 146 to 140 over about 200
retraces at the race start, then holding while paused: the port was paused nine retraces later in that settling, so
the difference was when START landed, not a drawing or logic fault. A moving scene can't be matched by task or retrace
number, but a scene held still by a pause or a menu can, and a difference there is found to the command.
The functions a game's `.original` file names run from the original instructions: N64Recomp translates them where the
build has it (Play), and the interpreter runs them everywhere else. Until the interpreter's own list of what it leaves
alone stopped including them, a build with no recompiler (the command-line build, and the browser export, which has
none) stubbed them to nothing while saying the interpreter ran them: a racing game's wheel rotation and its menu's quad
allocator did nothing in a browser export (`applyPackedRotation: not implemented, skipped` in the page's console).
`PORT_VTIME=1` makes the native host's time virtual: the retrace fires when every game thread is waiting (or only the
lowest-priority thread, the console's idle spin, is left) and the clock the game reads (osGetTime, the count register,
the audio interface's drain) advances a retrace at a time, a microsecond per read within one. A run is the same
whatever the machine's load (two runs of one retrace-timed input script had the same RAM at retrace 600 and 1,500, the
same graphics tasks, swaps and DMAs) and takes less than the real time (2,000 retraces in 29 seconds). It showed what
the console and the port have apart: counted in retraces, a racing game's video-mode blanks last 42, 27, 12 and 76 on the
console and about 10 in the port, though they are the same 25, 25 and 21 graphics tasks on both: the console spends two
to seven retraces on a frame where the port, with no CPU time to spend, spends one, so a scene is the same by game frame
and not by retrace. `EMU_VI_LOG` lines now carry the retrace (`vi V`) as well as the task.
Two things made runs differ with the same input, and both are now fixed. The console's idle thread calls libultra's
`guRandom` whenever the CPU idles, so its state advances by timing, which no port repeats; the host (and the thread
glue, `port_glue/threads.c`, once a port registers the game's `guRandom` with `port_idle_random_function`) draws exactly one number per retrace in its place, paid by a game thread at its next
safe point, whatever the machine's load. `PORT_IDLE_RANDOM=0` turns it off, for comparing with an emulator whose idle
call is patched to a no-op (the generator then moves only when the game calls it); `PORT_SEED_LOG` reports the draws.
The game's function is found by the project's name `guRandom`, else by library detection (a full-size signature match, or a
person's confirmation for the port; never a familiar name: `port/idle_random.py`, given to the builds as `idle_random`),
and the function table's `port_idle_random_address` holds it. The browser build draws the same way (host.c, through the
page's table; web.py writes the address beside its host), and the native export's `port/src` carries
`port_idle_random.c`, a constructor that registers the function with the thread glue. And the game's C is compiled with `-ftrivial-auto-var-init=zero`, so a local read before it is set
starts at zero in every run instead of holding what the stack had.
Lockstep with the emulator: `tools/n64_frame_compare.py --lockstep [GURANDOM]` (and `side_by_side --program ... --idle-random [GURANDOM]`)
makes the reference emulator draw only where the game asks too. A short unpatched run of the emulator is dumped (retrace 300)
and every `jal guRandom` in it is tested for being the idle thread's (`emulator.find_idle_random_calls`: the call sits in a
loop that never exits, with no other call and no return in its body; the game's own uses of the generator end or do other
things, so they stay). Each is held as a nop in RDRAM (`EMU_PATCH`, `emulator.run(patches=...)`, re-written each retrace in
case an overlay is loaded over it; a run with patches uses the pure interpreter, so a patch is never run from a stale
cache), and the port runs with `PORT_IDLE_RANDOM=0`. The address is the port's `port_idle_random_address` (funcs.c beside
the program) unless given. Both sides then spend the generator only on the game's own calls, so frame n of one is frame n
of the other whatever the retrace counts. Not yet run on a real game or against a built emulator here.
`PORT_VTIME_TRACE=file` replays the console's own pacing: the emulator's `EMU_TASK_LOG=file` writes the retrace the console was at when
it started each graphics task, and the port, as each of those tasks starts, moves its virtual clock to that retrace and fires the
retraces it is short of when the game next goes idle (they queue for it as they did while the console was busy). On a racing
game the port's retrace count matched the console's within two or three retraces from the race start on (task 3,190: 2,095 against
2,098, where the constant cost per task tried before was 1,298 and 86), which no model of the game's adaptive frame rate was
needed for. The paused race grid still read 139 against the console's 140 in the horizon's fill rectangle (shift-tolerant
mismatch 0.06 to 0.14 percent within 1 to 3 pixels), so the horizon's step isn't a function of the retrace count alone.
Moving race frames with the console's pacing replayed (`PORT_VTIME_TRACE`, the same input timed in graphics tasks on both
sides, `n64_frame_compare.py --tolerance 3`), a racing game's race at ten windows from task 6,000 to 14,000: the first
(tasks 6,000 to 6,010) matched the emulator to the pixel (0.00 percent differing); the other windows differed exactly by 17 to
38 percent but had 0.00 to 6.25 percent of pixels with no match within 3 pixels in eight of the nine (the same picture a pixel or
three apart), and 8.8 to 12.6 percent at tasks 10,000 and 14,000, where the backdrop had scrolled about ten pixels: the car's
heading had drifted a little from the console's, as an uncontrolled car's does after collisions. Before the replay the
same windows were 29 to 44 percent differing exactly and 11 to 31 percent unmatched within 3 pixels. So a moving scene is drawn
as the console draws it; what differs is where the car and camera are.
What was left of the moving-race difference was the pause, not the drawing. The route's START presses (a pause every 160
graphics tasks) land a few frames apart on the two sides, because the game pauses a frame or two after the pad is read and the
replay's retraces still differ by two or three, and the car stops at a scroll offset that differs by ten pixels (the backdrop's
texture rectangle at x 154 on the console and 143 in the port, display lists otherwise identical). With the same route but no
START after the race has begun (A only), a racing game's race at seven windows from task 6,000 to 14,000 matched the
emulator to the pixel at three (8,000, 12,000 and 14,000: 0.00 percent differing), to 0.02 percent within 3 pixels at a fourth
(10,000, a pixel or two of scroll), and differed by 4.3 to 8.1 percent within 3 pixels at the three earliest (6,000 to 6,500, the
race's first seconds, still near the last pause presses). A moving scene is drawn exactly as the console draws it.
Where the moving-race difference comes from, for a racing game with the console's pacing replayed and the same input (A only after
the race starts): not the drawing and not the timing (the port's retrace count at tasks 2,727 to 6,500 was within two of the
console's), but how far the car has travelled. Reading the car object's position out of the dumps (the object is found in the
port's dump by its position floats), the two cars stand at the same place on the grid through task 3,400 (z within 24 units), then
the console's accelerates harder: tasks 3,400 to 3,600 it covers 687 units to the port's 116, to 4,000 4,234 against 2,530, and it
stays about 2,000 to 2,570 units (twenty-five to thirty frames of travel) ahead until both cars reach the same wall and stop,
within a few units of each other, by task 7,000. That ahead-by-a-constant is why the picture is exact on straight road and
exact again once both are stopped, and 28 pixels off (the backdrop's scroll, from the car's yaw) where the road bends and the
console gets there first. Some of the car object's orientation-like floats already differ at task 3,400 (a value of
-0.21 on the console, +0.16 in the port). The stick and buttons are fed the same way on both sides (zero stick, the same events).
Why the console launches harder is not known (a clock the physics reads, or float arithmetic in the engine and the tyres, are
the candidates).
What `PORT_VTIME` did and didn't settle for a racing game, with the same retrace-timed input on both sides: the port's
video-mode blanks fell at the console's graphics tasks within one frame (485, 521, 632 against 485, 521, 637; the race
start at 2,727 and 2,773 exactly), where the wall-clock port had been hundreds of tasks apart, so the two run the same
screens in the same order. The retraces between those events still differ (task 2,773 to 3,194 took 216 retraces on the
console and 169 in the port), because the console adapts its frame rate to how long its frames take (2.57 retraces a
frame there, the port 2). Charging each graphics task a fixed virtual time (tried, 3 to 6 ms) doesn't reproduce that: below
about 3.8 ms nothing changes, above 4 ms the game drops to one retrace a frame, so a cost per task was not kept.
Pausing the port at as many retraces after the race start as the console had brought a paused race grid from 29 percent
of pixels differing exactly to 3.3 percent with no match within 3 pixels, 167 of its 168 display-list commands equal
(the one that differs is the horizon's fill rectangle, whose value follows the car's pitch as it settles and moves from
133 to 138 to 117 as the pause moves by 30 retraces); an exact match there needs the car's physics to reach the same
state at the same retrace, which the port's pacing doesn't yet give.
`tools/n64_frame_scan.py FOLDER` needs no emulator: it looks through the frames a port saved (`PORT_FRAMES=FOLDER
PORT_FRAME_EVERY=1`, `PORT_SWAP_LOG=file` to name each frame's graphics task) for static, flat-colour frames and runs of
black, the ways a buffer shown before the game drew it looks. Moving scenes can't be compared pixel for pixel by task
number: the runs drift (the console drops frames, the port doesn't), so a race differs by a few pixels of scroll even
at the same task; menus, the title and scripted still scenes match to the pixel.
Each frame dump has a `NAME.task` beside it, the 64-byte task the RSP was given (the emulator's from DMEM, the port's from
its RAM): a game keeps its own copy of the task wherever it likes, so scanning RAM for one finds nothing in some games,
and something that only looks like a task in others. The tool draws that task, and pairs the two sides' pictures when each
drew one at a different frame-buffer address. `--frames` takes runs (`4000-4011`), as only some of a game's tasks (about
one in five in a racing game) draw the picture. A menu and a first 3D scene of a racing game matched to the pixel.
`--frames` compares the game's own frames instead of retraces: the nth graphics task it hands over, the RAM written
as it is handed over (the emulator's video plugin, `EMU_FRAME_DUMP`; the port's `PORT_FRAME_DUMPS`) and the input
timed the same way (`EMU_INPUT_CLOCK` / `PORT_INPUT_CLOCK=frames`). Neither clock makes the runs one: the console
drops frames and spends retraces loading, the port doesn't, so a game timed by retraces is elsewhere at the same
frame, and further on at the same retrace. `--port-vis` pairs each of the console's retraces with the port's at the
same moment, `--port-input` gives the port its own script; what moves with time (scrolling clouds, a pulsing
highlight) still differs, and menus where the game waits compare best.

When the port behaves differently from the console, the N64 reversing emulator (mupenRE, under Compilers & tools →
Tools; `consoles/n64/emulator`) runs the user's own ROM headless with the same input script, timed in vertical
interrupts (a game drawing 30 frames a second takes two VIs a frame). Its RDRAM dumps have the port's layout, so
`emulator.differences` compares the two word by word. Its breakpoints show which code writes an address, or what a
function is called with:

```bash
python -m decompnet.consoles.n64.emulator baserom.z64 --vis 2600 --input @race.txt --watch 802A45C8 --from 2400
```

A headless run starts without a save and keeps none (EEPROM, SRAM, FlashRAM, Controller Pak), so it is the same run every
time; so are the console's sides of `tools/n64_frame_compare.py` and Check pictures. To run from a save, give its folder:
`--saves FOLDER` (`emulator.run(saves=...)`). The run reads and writes the files there, so hand it a copy to run the same
way again. The emulator's own save folder in your home is not used: before this, headless runs read and wrote it, so a
measurement in these notes that read "the emulator's save" may have had an earlier run's.

That is how a racing game's backwards start was found. Each car's matrix came from an Euler-angle helper; the
console passed it a yaw of 0x800, and the port passed 0. The yaw was the `$v0` a void function left for its
caller, and the port had overwritten it (`port/wasm/adapt.py`).

The same game could line up correctly and still spin during a race or the title-screen demo. Library detection
renamed two conversion routines that its arctangent called, then the build lost their ROM addresses and stubbed
both calls to zero. The build carries those addresses through the rename so both CPU fallbacks can run the routines.

The recorded RDP commands also explained the black stippling behind the race HUD. The graphics microcode
starts each task with alpha dither disabled. When the HUD changed only the alpha compare setting, the software
renderer carried dither over from the preceding task and drew some fully transparent pixels. The renderer now
starts each F3DEX2 and S2DEX2 task with the microcode's defaults for partial updates. This also fixes the image
RT64 presents when the VI needs pixels from the software framebuffer.

The build also lists what to look at before playing. Matched C is judged by one compiler, and on MIPS a call works
whether or not its C agrees with the function it calls. So matched C can take a result from a function it declares
void, call a variadic function through a fixed prototype, or pass a `u8` where the callee takes an `s32`. Each one is
right on the console and can behave differently in any other build. The WebAssembly build bridges each one as MIPS
behaved (`port/wasm/adapt.py`) and records it (`port/wasm/calls.py`: `build/calls.json`). Port readiness then lists
them by kind, worst first, under **Calls agree with what they call**. On a racing game, 794 calls in 505 functions;
the 19 worst take a result from a void function, and the backwards start was one of them. Putting their declarations
right while the function still matches makes the C say what the console does.

## Which functions run in each scene (Function trace)

Porting a game, or choosing what to match next, starts with the code that shows: what runs at boot, in the title
screen, in a menu, in the first minute of play. **Function trace** (Porting tab; N64 games with the reversing
emulator) runs the user's ROM in mupenRE with an execution break on every function of the project
(`app/function_trace.py`, `consoles/n64/emulator`). Each break reports once and switches itself off, so thousands of
them cost little (15,000 breaks over 700 VIs of a retail game: 8 seconds), and at the VI where a scene starts they
all switch on again, so a function is reported at its first call in each scene.

- Scenes are named by the user, `boot:0,title:300,menu:900` (VIs, 60 a second), with the same controller script as the
  other emulator checks to reach them; without names the boot, the title or intro and a scene at each press at least
  five seconds on.
- The trace is kept per project (`function_trace`, `function_trace_runs` in the project's database): the first VI of each
  function in each scene. A new run replaces it; Stop keeps nothing, since half a run would say the rest never ran.
- The function list gets a **Runs at** column (the first scene a function runs in, all of them on hover) and a scene
  filter (any scene, one scene, never reached). The card in Porting counts each scene's functions, how many are still
  to do and how many ran there first; each count opens the list in the side drawer.
- Agents: a function's brief says which scenes it runs in, and `get_function_trace` lists the scenes, or a scene's
  functions earliest first (open ones by default), to pick what to match or port next.
- A function the run never reaches is not dead: only this input did not get there. Functions that share an address
  (overlays) share a trace. Over 15,000 functions the first by address are watched (the core holds 16,384
  breakpoints).

## Where it lives in the code

- `src/decompnet/port/`: what every console shares (readiness report, data claims, the port-fix task and its
  double judge, the export driver, Play).
- A connector part, `Console.port_kit`, one line in `consoles/__init__.py`: the library, its asset extractor, the
  SDK functions it replaces and the glue templates. N64's is in `consoles/n64/port/`.
- PS1 has a candidate kit: PsyCross reimplements the PlayStation SDK over OpenGL and SDL and carried a community
  PC port of a PS1 driving game. Every other console gets a "—" in the ROADMAP table and an item, until a kit exists.
- Tests: the N64 demo game (`projects/demo-n64`) gets a port build in CI-skippable tests, like `tests/test_consoles.py`.

## Open questions

1. **S2DEX.** Does libultraship's renderer cover the S2DEX commands the game uses? Try one extracted 2D display list
   before anything else.
2. **Audio mixer.** Which CPU mixer for libultra's audio ABI, under which licence? sm64-port's runs the same commands;
   check its licence before bundling, or write one.
3. **First version's scope.** Readiness report and Port export, with fixes done by hand, before the agent task?
4. **Hand-port first.** Port one game's boot, title screen and one track by hand before building the general feature,
   and order the phases by what breaks.


## Port compiler compatibility and recompiler failures

Recovered USO and UV analysis banks use bank-relative offsets, and uncompressed USO text can have provisional
analysis addresses before the loader relocates it. Recompile and the compatibility build leave their functions and
saved C out until their runtime load addresses and relocations can be associated with them. The interpreter remains
available for code the game loads into memory.

The WebAssembly compiler can reject a redundant scalar `extern int g;` when the shared header already declares
`g` as `volatile int` (including a typedef of it). The generated build may retry without that redundant line only
when clang reports the same canonical scalar type with additional shared `const`/`volatile` qualifiers. It keeps
the stronger shared declaration. Pointer/array type changes, narrower types, conditionals and source-only
qualifiers are not removed. Saved and judged C stays unchanged. When saved game C still fails to compile and its
function has a usable fixed console address, the compatibility build can leave that file out and run the original
function through N64Recomp or the interpreter. It reports those files in the build log. A port override, library
source, or a file whose other required helpers cannot be resolved still stops with its compiler errors.

A native N64Recomp crash is reported with its signal. Before setting a body aside, the app checks that disabling
all bodies avoids the crash, narrows the affected subset and confirms the individual body reproduces a native
crash. Normal refusal messages remain recorded too. The final output is a fresh translation of every body not
refused. Crashing bodies remain explicit runtime stubs, not recovered C or matches. Resource kills and global or
unresolved interaction crashes still fail with a reason. Normal refusals are processed for the whole game in one run. Cancellation and per-body/whole-game probe limits apply.
Generated static-body failures that the CLI cannot name in its patches are isolated to a patchable input body,
with that relationship retained in the refusal reason.

A compiler error inside a generated, patchable input body also leaves an explicit refusal and reruns translation;
header errors and errors outside a body do not implicate an arbitrary function.

The IR placement step respects function declarations even when a call target has a data-style imported name.
Repeated helper definitions kept as saved compilation context receive identities private to their own input
module. Each caller retains its own helper body; a real owner file retains the public function. Address-taken
uses keep the original console address, and private context is not promoted as a public runtime implementation.
This avoids duplicate symbols without selecting an arbitrary helper variant or relaxing the linker.


## Check pictures (Porting tab)

The comparison described above is a button: Check pictures (app/picture_check.py, engine port/frame_compare.py, the same
code as tools/n64_frame_compare.py). It builds the port, runs the ROM in the reversing emulator through a controller
script timed in the game's own frames, takes the console's RAM at about a dozen moments (each a graphics task and the one
after it) and does the same in the port, which starts from the console's own save and replays the console's pacing
(`EMU_TASK_LOG` and `PORT_VTIME_TRACE`). Both are drawn by the port's renderer; the Porting tab counts the pictures that
are identical, the same within the allowed shift (a scene caught a frame apart), and those that differ, and its drawer shows
each differing picture as console, port and difference. What it can't do: the emulator draws nothing, so blank frames and
the browser build still have no pixel reference; a game that needs its own seeds replayed (a port-only override, `PORT_SEED_REPLAY`)
still shows those pictures as differences until it has one.

Its Settings (frames to run, controller script, shift allowed and "Draw random numbers only where the game asks") are kept
per project (`/api/picture-check/options`, `picture_check.options`), so they are what the last session left when the tab is
opened again. The last box is lockstep: `compare_run(lockstep=True)` stops the console's idle thread and the port's from drawing
random numbers on their own (see "Lockstep with the emulator" below), so a scene that differs only by chance matches; the run's
saved settings record it.

### Renderer fixes borrowed from a LibUltraShip project

The MIT-licensed turnbuckle-dive (soulsdweeb212) patches LibUltraShip's Fast3D for an N64 game with
`hello --check`, a test picture of each fix: gSPForceMatrix's matrix (0003), every field gSPModifyVertex changes (0004),
the palette type from gDPSetTextureLUT (0005), a palette lookup for 4 and 8-bit texels of every format (0006), a bound
texture cache (0007), shade alpha as a combiner input (0008), a cached texture decoded again when its bytes change
(0009), and masked textures wrapped as the RDP does (0012). We don't build LibUltraShip: the `libultraship` runtime is
only listed in `port.py` (pinned at a3f1e102 for the function list), and the exports render with `port_wasm/render.c`
or RT64. So nothing pins those patches, and they don't apply to a3f1e102 anyway (0003, 0006, 0009 and 0012 need a
newer interpreter; 0001, 0002, 0004, 0005, 0007 and 0008 apply). If we ever build LibUltraShip, take them from that
repository (MIT) at the commit it patches.

Our renderer is a software RDP with TMEM, so most of those bugs can't exist in it: it reads palettes for any 4 and 8-bit
tile while TLUT is on, reads the palette type from other mode H, has shade alpha as a combiner input, takes all four
G_MODIFYVTX fields, wraps by mask in the RDP's order, and has no texture cache. One was missing: F3DEX2's
gSPForceMatrix (G_MOVEMEM index 14), which now replaces the combined matrix until the next G_MTX (GBI 1's form was
already handled). The renderer tests (`tests/test_n64_port_render_gbi.py`) cover it, shade alpha and G_MODIFYVTX's
colour and screen place.

Our own `hello --check`: `consoles/n64/render_selftest.py` (`tests/n64_render_selftest.py` is the same module) builds one homemade display list (no game data) that draws a grid
of 40x40 cells through `render.c`: gSPForceMatrix, G_MODIFYVTX's colour and screen place, CI4 and CI8 through RGBA16 and IA16
palettes, and IA4 and IA8 with the palette on and off, each with its expected colours beside it
(`tests/test_n64_port_render_selftest.py` runs it). `uv run python tools/n64_render_selftest.py --out picture.png` draws it,
writes the picture and names the cells that are wrong, for a change to the renderer that the unit tests don't reach.

The Porting tab has it as the **Renderer self-test** card (N64: the console's `PortKit.renderer_selftest`; `/api/render-selftest`): Run
self-test builds the renderer with the machine's C compiler in a background job with a progress bar, then shows the picture and
a sortable table with each cell's expected colours and Right or Wrong with the first wrong pixel; the heading says how many
cells are wrong, and the last result is shown again when the tab is reopened. `tests/test_n64_port_render_selftest.py` also runs
the test against a copy of `render.c` with G_MODIFYVTX's colour edit removed and requires exactly that cell to fail, so the
check is known to be able to fail. The browser/GPU renderers (WebGL, WebGPU) are not covered by it.

### What a per-task picture can't tell (a second route's car-selection screen)

Frame 1204 of a menu route differed by 63% between the console and the port, and the cause was not a rendering fault.
The two display lists were word for word the same except for addresses (the console's heap and the port's lay buffers and
textures out differently), and the textures they sample held the same bytes at their own addresses. What differed was the
rest of the colour buffer. A task draws only part of a picture (here the 3D car) over what the buffer held, and the
emulator draws nothing, so its RAM holds noise where earlier tasks drew the menu text, while the port's holds the text.
Drawing the tasks before it too, each side's earlier pictures put back into the next task's RAM (`frames(..., carry)`),
made the buffer drawn within the window match the emulator's to the pixel (0.00% differing). The other buffer, whose
earlier pictures were drawn before the window began, still shows the noise: a window's first half only rebuilds the
buffers (`compare_run` draws it and does not compare it), and Check pictures takes windows of 24 tasks. Single sampled tasks
can also draw nothing at all (a route's 19 samples every 300 frames did), hence windows rather than points.

Check pictures on a menu route, four windows of 24 tasks (600, 2392, 4184 and 5976): the first window's three pictures matched the
emulator to the pixel (0.00% differing), and the other three drew no picture at all by the comparison's rule, which skips a colour
image whose address is also the depth image's. Those tasks (a menu's later tasks, 250 triangles each, identical in size on both
sides) set both images to address 0 in the renderer's own account of the list (`SetColorImage` and `SetDepthImage` 0, 320x480), so
what the game draws there is not judged: a gap, not a match. Whether address 0 is the game's own render target or a segment the
harness doesn't have (the renderer starts each task with no state from the tasks before it) is not settled; until it is, "neither
side drew a picture" in Check pictures means "nothing was compared here", and a window with only those is no evidence.

**What the RDP keeps between tasks, and what the emulator never wrote.** The windows that "set both images to address 0" were
not the game's doing: the RDP keeps its colour image, depth image, scissor and modes from one task to the next (a menu
and a race set the colour image in an earlier task than the ones that draw into it), and a renderer started fresh for each task
has none of it. `frame_compare.Renderer` is one process drawing a window's tasks in turn (the harness without arguments reads
"dump task" lines), so those tasks draw into their buffers. Beside the colour images the depth buffer is carried too: without it
a race frame on the console was sky and hills only, the road and cars failing a depth test against the noise the emulator left
(12-17% of the picture differing instead of 77%). Pictures are paired by the order a task draws them, since the console and the
port lay their two buffers out at different addresses, and compared only where the console's tasks in the window drew (a
background drawn before the window is noise on its side): a picture's `covered_pct` says how much. What is still not judged
well: a pixel blended over earlier history (a translucent menu layer) depends on a background the emulator never made, so those
differ whatever the port does. On a race window the remaining difference is the opponent's car: the same frame on both sides
except that car, which is drawn a little apart, a divergence of the game's own state (its opponent's position), not of the renderer.

**A lead for the race frame's one remaining difference (not yet traced to a function).** At task 615 of a menu-to-race route the
console and the port draw the same frame except the opponent's white and blue car, whose pixels are two to three times darker
on the port. The display lists are the same but for addresses and the triangles' shade words differ: the shade comes from the
vertex data the car's list loads (`G_VTX`, 32 vertices), whose positions are the same on both sides while the colour/normal
field of every one of the port's vertices is `46 52 45 45` (the ASCII "FREE", the allocator's fill for unused memory), where the
console's hold distinct bytes. So the port's code for that car never writes the field the lighting reads, or writes it
somewhere else: a difference of the game's own state, found only because the pictures could now be compared. Where to look next:
who writes that field on the console (`emulator.run(watches=...)` on a vertex's colour word in a run that reaches the task; the
address moves between runs, so take it from a dump of the same run), and whether that function runs in the port.

**Correction to the lead above.** Putting the console's value of that field into every one of the port's vertices for the
tasks of the frame (tasks 609 to 615, each vertex load paired with the console's by order) did not bring the car closer: the
picture differed 18.5% from the console's instead of 16.65%. So "the port never writes the lighting field" is not shown to be the
cause. What is known: the field holds leftover memory on both sides (text fragments on the console, the allocator's fill on the
port: nothing in the game writes it for that model), so the shading of that car depends on what the heap held before, which
differs between the two. Whether the car is lit by that field at all, and which tasks draw it, is not established.

**The menu's second task matches too (0.00%).** The 47-73% that a menu's second task showed was the comparison, not the port. The
console's buffers before a window hold noise where the game had drawn, so the console's side is now started from the port's
buffers as they were at the window's first task (a second pass of `compare_run`: both sides then draw the window over the same
background, and a difference is the window's own drawing). That alone left the lower half wrong: the first task of a pair draws 240 lines,
the second 480, and carrying the first task's shorter picture on replaced the seeded lower half with the console's noise. Carrying now
keeps the tail of what was there. On the menu route, windows at tasks 2392, 4184 and 5976 are 0.00% differing at every compared task
(both buffers, both tasks of each frame); the race window's later tasks are still 12-17% (the opponent car, above).

**The opponent car: where the difference starts (still not fixed).** Taking the console's whole vertex data into the port's for a task of the race window leaves 99.7% of the RDP commands equal, and the matrices are all equal (0 of 19 differ). What still differs are values the game builds into the display list: a render-mode word (`c8113078` on the console, `c8104b70` in the port), four triangles, and the environment colour that lights the car (`c3c3c3` on the console, `fefefe` in the port). A watch on the console's display-list word shows that colour written every frame by one function (func_80016B3C, called with 0xC300 as the intensity): it averages 12 bytes sampled from a byte array (a light map read at the car's position), scales them to 0..255 and clamps. The console's average gives 0xC3; the port's gives 0xFF, so the 12 bytes the port reads differ, from the array's contents or from the position they are taken at. The player's car, lit by the same code, matches. Next: read those 12 samples in both runs (their addresses are the function's `lbu` at 0x80017518) and see whether the indexes or the bytes differ.

**The opponent car: one branch, not three differences.** `func_80016B3C` sets a brightness and the mode flags for the object it draws:
the player's car (`obj == gGame->unk24`) takes the light-map average, any other car with the shade mode at 2 and the flag byte at
`stream_state + 0x7678` zero takes `if (func_8007BA1C(obj) == 0xFF) { flags &= ~2; bright = 0xC4; } else bright = 0xFF`.
Recorded at the function's entry, the opponent's calls have exactly that state (object 0x802A5000, `gGame->unk24` 0x80159640, shade
mode 2, flag 0), and the console's display list holds the 0xC4 result (env colour `c3c3c3`: 0xFF * 0xC4 >> 8) and the render-mode word
`flags &= ~2` gives (`c8113078`). The port's holds env `fefefe` (bright 0xFF) and `c8104b70`: so the two differences found earlier are one:
the port does not take the `== 0xFF` branch. `func_8007BA1C` itself returns 0xFF in the port for those calls (run through PORT_CALL, at its entry
and at the call site's state, six calls each, matching the console), so what differs is the port's `func_80016B3C` reaching or testing it. The port's
source for that function is the project's decompiled C (`src/code_80012114/func_80016B3C.c`), whose branch conditions read the same as the
original's; the next step is a trace inside the port's run of that function (which condition fails), or the port's function run
through behaviour comparison against the recompiled one with the opponent's recorded state.

**The opponent car, and the one-frame offset: the port's game state leads the console's by about a logic frame at the same graphics task.** The values
the sight-cone test reads (the track's saved line points at 0x800A1860..0x800A1874, set each logic frame) change in the console's RAM at graphics
tasks 603, 608, 613, 618 and in the port's at 604, 609, 614, 619, and each value the console holds from task 603 to 607 the port already holds at task 600
to 603: the port's logic is four tasks (of a five-task frame) ahead of the console's at the same task number. The tasks that draw before the
logic update (a frame's first task: the background) match to the pixel, and the ones that draw after it (the cars, with the sight-cone test
at a threshold) are a frame apart: the opponent's brightness branch reads a result of 0xFF on the console's state and 0x3C on the port's
(`objInsideSightCone` run through PORT_CALL on each side's own RAM; the opponent's object address is not the same in the two
runs, so run it on the console's recorded call for that object). This is the same kind of difference as a camera cut one frame off, and the
likely place to look is the timing of the RSP/RDP completion events and when the game's logic thread starts its next frame (host.c: `rcp_raise`, delivered from the
tick when every game thread waits in virtual time, within 400 microseconds otherwise), against what the emulator does.

**The completion delay is not the cause (tested).** With `PORT_RCP_RETRACES=1` (a task's SP and DP interrupts held one retrace after it starts, host.c) the sight-cone line points still change at
the port's tasks 604, 609, 614, 619 and the console's 603, 608, 613, 618, and the race window's later tasks differ as before (12-18%). So when the RSP/RDP interrupts arrive does
not move the game's logic against the graphics tasks; the lead of about a logic frame is somewhere else: how many logic updates the game has run when
it hands over its nth task (the console's first retraces, its loading, the scheduler's frame skips), which the trace of the retrace at each task start should replay
but evidently does not for the logic thread's own timing. The next experiments: log the port's and the emulator's retrace count at each logic update (a break on the function that updates the line points) and compare them task by task.

**Holding retraces at the console's count did not move the logic either (tested).** `PORT_VTIME_HOLD` (host.c, on with `PORT_VTIME_TRACE`: no retrace past the one a task started at until
the game has started that task) left the race window exactly as it was (614-616 and 619-621 at 12-17%) and the line points still change at the port's tasks 604, 609, 614, 619 and the
console's 603, 608, 613, 618. The console updates them every 3 retraces (watch on the line points: retraces 482, 485, 488...) and starts tasks 603-607 at retrace 542, so the port's
logic is not simply running on more retraces. Still untested: the retrace count at each logic update in the port (a log in the host when the game writes the line points), and
whether the game's logic is paced by something else the console has, such as its audio interface or a timer the port's virtual time does not replay.

**Raising the console's retraces before a task starts, from the thread that starts it, stalls the game (tried, reverted).** The change (host.c, `retrace()` called in `osSpTaskStartGo` until
the retrace the console was at) left the game's line points unchanged after task 600 and every compared picture 95-100% different: the game does not run when its retraces are fired from inside the
call that starts a task. A way to give the threads the retraces before the task would have to let them run first (a yield, or the retraces raised by the host's loop with the game held in
`osSpTaskStartGo` until they have been handled), which is not what was tried.

**Waiting for the game's threads to idle between the catch-up retraces stalls the game too (tried, reverted).** The port's message log shows a frame's catch-up retraces
fired back to back (three sends on the game's VI queue, then the receivers), where the console's threads ran between them. Calling `wait_retrace()` before each catch-up
retrace (host.c, `PORT_VTIME_BURST`) left the game's line points unchanged after task 600 and every compared picture 95-100% different, as raising the retraces from
inside `osSpTaskStartGo` had: both change how many virtual clock periods pass per retrace (`wait_retrace` advances `vnext_us` and the virtual clock each call), so the
game's timers see a different time. A version that gives the threads time between retraces without advancing the clock again is untried. The message log
also shows the port's queues sit at other addresses than the console's for the dynamically allocated ones (only the static queues at 0x800B4xxx match), so the two logs
compare by the static queues and the order of operations on them.

**Four host timing changes for the logic lead, none of which helped, are removed.** The delay of the RSP/RDP interrupts (`PORT_RCP_RETRACES`), the hold of retraces at the console's count
(`PORT_VTIME_HOLD`) and pacing the catch-up retraces with a brief wait for the game's threads to idle without moving the clock (`PORT_VTIME_BURST`) each left the race window as it was (the
line points still change at the port's tasks 604, 609, 614, 619 and the console's 603, 608, 613, 618; the opponent's frames 12-18% different), and two earlier tries (raising the retraces from inside
`osSpTaskStartGo`, `wait_retrace` before each catch-up retrace) stalled the game. host.c is back to the code before them. The logic lead is not a matter of when the host raises
retraces or the RSP/RDP interrupts; what remains untried is the order of the game's own threads (the message logs: the port's `PORT_MSGLOG`, the emulator's breaks on osSendMesg/osRecvMesg at 0x8008D4A0 and 0x8008D090, compared by
the static queues at 0x800B4xxx) and whether the console's game does work the port's skips between retraces.

**What the message logs show (retraces 536-551 of a menu-to-race route; `PORT_MSGLOG` with the retrace count against the emulator's breaks on osSendMesg/osRecvMesg/osJamMesg).** Compared on the static
queues (0x800B4xxx; the dynamically allocated ones sit at other addresses in the two runs, and the interrupt-sent messages, the host's `t-1` sends, are not calls the emulator's breaks see):
the console's game does work at every retrace (about 43 operations at the retraces a task starts, 11-17 at the ones between), the port's does it at the task retraces only (53-57 operations there,
0-3 between). The VI queue (0x800B42E4) shows why: the console's consumer receives each retrace's message at that retrace; the port's holds two messages together (`send ... valid 1/12`)
and receives them back to back at the second, so two of every three retraces' work happens a retrace late, at the next task start. Those pairs are the catch-up retraces fired when a task starts. Pacing the catch-up
retraces with a wait for the threads to idle (tried, removed) did not change when the line points change, but the message log was not looked at then: whether the pairs disappeared is not known. Checking that
(the same pacing, then `PORT_MSGLOG`, looking for `valid 1/12` on the VI queue) is the cheap next step, and the result would say whether the lag is the batching or something else.

**Fixed: the VI messages are no longer batched; the logic lead is unchanged.** With the catch-up retraces paced by a strict idle (no game thread running, 20 ms at most: `vtime_idle(..., 1)` in host.c, `PORT_VTIME_BURST=1` for the old
back-to-back firing) the port's VI queue never holds two messages (0 of 101 sends from retrace 500 to 600) and the game does work at every retrace (6-18 operations a retrace on the static queues against the console's 11-17), as the
console's does. The race window is exactly as before: the line points change at the port's tasks 604, 609, 614, 619 and the console's 603, 608, 613, 618, and the opponent's frames are 12-18% different. So the late handling of two of three
retraces was real but is not what puts the port's logic a frame ahead. Kept because it makes the port's pacing match the console's. What remains untried: compare the two message logs operation by operation inside one frame (the
order of the sends and receives on the static queues, which this only counted), since the same counts can come in another order.

**What the numbers say about the logic lead (tasks 600-623 of a menu-to-race route).** The task numbering is not offset: matching each task's display-list size (the `.task` sidecars) of the console against the port's gives the same
sequence at shift 0 (2816, 272, 88, 680, 5312 bytes, a five-task frame) and no other shift. The one task whose list differs is the fifth of each frame, the one that draws the cars: 5312 bytes on the console, 5328 in the port (two more
commands, the render-mode pair the opponent's `flags &= ~2` branch changes), and the pictures that differ are that task and the next two (the cars carried on). In that task the port's line points are the next frame's values and
the console's are the current frame's: the console's logic update for frame k+1 runs after the cars' list of frame k is built (it first shows in its RAM at the frame's fourth task, 603, 608...), the port's before it (604, 609...). So
what differs is the order of two things inside a frame, the logic update and the building of the cars' display list, not the retrace count or the task numbering. The game's seeding function is also called once a frame
on both sides and the port's count is one call ahead at the same task (`PORT_SEED_LOG`, against the emulator's breaks on `rand_seed`), the same one-frame lead. Replaying the console's seeds in order keeps the
draws aligned (each call gets the console's next seed), but a draw that depends on when in the frame it is made would still differ.

**The console's order inside a frame (breaks on the two functions, `emulator.run(breaks=[0x8007B2A4, 0x80016B3C])`, retraces 536-551, one frame every 3 retraces).** Each frame calls, in this order:
`checkNearPoint(player)` (the function that writes the line points at 0x800A1860, called with the player's object), `draw_object_dl(opponent)`, `checkNearPoint(player)` twice, `draw_object_dl(player)`. So the line points the sight-cone
test reads while the opponent's list is built are the ones the first `checkNearPoint` of that frame has just written. The port's order has not been traced: an lldb run with breakpoints on the generated functions
(`w2c_game_checkNearPoint0x2E1`, `w2c_game_draw_object_dl0x2E1`, a callback writing the retrace count) set both but logged no hits from a live run (the process launched from lldb's batch mode did not report exiting), which is the thing to
fix first. With that, the order and the retrace of each call in the port set against the console's lines above would say which call is early.

**Delivering the RSP/RDP interrupts at the next OS message call (tried, reverted).** The order trace (console: a frame's five graphics tasks, an audio task, then the line-point update;
port: the update between the fourth and fifth task) suggested the interrupts, held to the host's tick, let the logic thread run in the gap the console's scheduler handler would have filled.
Raising them at the next `osSendMesg`/`osRecvMesg` of any thread (host.c `rcp_at_next_call`) changed the game's pacing altogether instead: with the console's trace, task 600 came at retrace 169 (the console's: 539),
about three graphics tasks a retrace, and the line points never changed in the log's span. So the game's own sequence (what it waits for between tasks) depends on the interrupts' timing more than this change allows for;
the console's ordering is still unexplained, and the port's `PORT_ORDER_LOG` (`ORDER task n vi v`, `ORDER change old -> new`) against the emulator's watch on the word plus a break on `osSpTaskStartGo` (0x8008DF0C) is the way to test the next idea.

**Who runs when: the console's threads, and the second try that changed the pacing (reverted).** The emulator's running thread (`__osRunningThread`, 0x800A2520, read from the RDRAM recorded at each break) at each `osSpTaskStartGo` and each line-point update:
the scheduler starts the graphics tasks from threads at priority 113 and 115, the game's main thread (priority 5) runs `checkNearPoint`. So the five tasks of a frame start back to back (each interrupt runs the scheduler again before the main thread gets the CPU) and the logic runs after them. The
port holds the interrupts until its host tick and counts the lone main thread as idle, so the logic ran between the fourth and fifth task. Two ways of raising the interrupts earlier (at the next OS message call of any thread; when a thread is about to wait)
both changed the game's pacing altogether: with the console's trace, graphics task 610 came at retrace 170 where the console's is 545, and the line points never changed in the log's span. The
interrupts' timing is tied to something in the host's virtual time (the tick that decides every thread is idle, and the retrace catch-up) that these changes break. Next: find what in `wait_retrace`/`vtime_idle` the earlier delivery
upsets (log `vtime_forced`, the 3 s wall-time fallbacks: a game whose threads never idle waits 3 s a retrace), then deliver at the block with that fixed.

**Delivering a task's interrupts when its starter next waits (the third try, reverted).** Only the thread that started the task, when it next has to wait, got the RSP and RDP interrupts, the narrowest form of "the scheduler runs again before the logic" the
host allows. The pacing broke the same way: with the console's trace, graphics task 608 at retrace 170 (the console's: 545), no change of the line points in the log. Three ways of delivering the interrupts earlier have now each
changed what the game waits for between tasks, not only when the logic runs. The log with the original delivery (`ORDER task 618 vi 536`, the line points changing between tasks 618 and 619) is the baseline.
Further work on the order inside a frame needs a different lever than the interrupt timing: the game's own message flow (which reply the main thread waits for between tasks) from the port's `PORT_MSGLOG`.

**Two more routes through `compare_run` (seeds replayed; windows at tasks 600, 3400, 6190, 8980 of a 9,000-frame run).** A menu-navigation route (`A` pressed every 150 frames): all 41 pictures compared at 0.00% differing, both buffers,
every task of every window. A route that presses START as well (the race route): the demo race at tasks 600-623 as on the other race route (0.0% at the first task of a frame, 4-6% and 0.5-0.7% with no match within 3 px at the others), but the windows from task 3400 are 43-89% different: at the race start the console's player car
is a cream Citroën where the port's is red, with other opponents (3406, 3408), and at 8991 the two have the same red car on a road seen from slightly different camera positions. So where START is pressed at a given frame the two games make
other choices (a livery, the opponents) or are a step apart in a run, consistent with a menu that is a frame ahead in the port (the logic lead above) taking an input at another moment. The other race route (`in_route_nostart2`, no START) matched to within 2% at the same
windows, which isolates START and the menu's timing as what differs.

**Where the START route first differs.** Windows of 24 tasks along the route (seeds replayed): the menus at tasks 1200-2720 are 0.00% differing at every task except 1.0% at two tasks of the 1800 window; the race windows at 2813-2923 are 0.8-1.7%, the
opponent-car kind of difference; the windows at 3113-3223 are 60-77% different (30% at the first task of a frame, 0.04% with no match within 3 px: the same picture shifted). So the break is between tasks 2923 and 3113, which holds the route's `A`
press at frame 3030 (held 50 frames: the accelerator), not the menu presses, which all match. At 3406 the console's player car is seen larger and whiter (closer, or a different moment of the start-line view) than the port's. The first task of each frame
of those windows matching to within a few thousandths of a percent with a shift left says the two are drawing the same scene a step apart in time, the logic lead's effect on a scene that moves, rather than other models or textures.

**The START route differs from the other race route only by what it does at the race: it pauses it.** The two scripts (`in_route`, `in_route_nostart2`) are the same through frame 2870, and from there `in_route` presses START
(2870, 3190, 3510, each held 50 frames) where `in_route_nostart2` presses A (the accelerator). The first matches the console to within about 2% at the race windows; the second 43-89% different from the first window after the first START (tasks 3113 on).
Before it (the menus to 2720, the race grid at 2813-2923) both match, and the menu route's 41 pictures match exactly, so what differs is the pause: what a START held for 50 frames does during the race, a button held across many frames, whose
first-press and repeat handling is counted in frames or retraces. Seeds are not it: shifting the replayed seeds into line with the port's calls fixed the opponents of the other race route (0.00% at its race start) and left this route as it was.
Next: look at the pictures at 2870-2930 and 3190-3260 (the pause screen on each side) and what the game reads of the button (`PORT_INPUT` frames: a hold of 50 frames is one press for the game's edge detection, or fifty).

**The START route is exact when its buttons are tapped (3 frames) instead of held (50).** The same route (`in_route`) with each press cut to a 3-frame tap, seeds aligned, windows at tasks 3100, 3400 and 6190 (24 pictures, the race grid, the start and mid-race):
every picture 0.00% differing, both buffers. The held route was 43-89% different at the same windows. So the race, its cars, camera and opponents are the console's to the pixel; what differs is the game's
handling of a START held for 50 of the game's frames (10 of its 5-task frames), and A held the same way (the other race route, 2%). A long press that the game measures with a clock (osGetTime, a retrace counter) would take
the port's virtual time, which is not the console's cycle count, and a pause that begins and ends at another moment leaves the scene at another point, as seen. Where to look: what the game does with a button
held (a pause toggled, a repeat), via the emulator's watch on the controller data (the `OSContPad` buffer) and the port's `PORT_ORDER_LOG` on the same address.

**The tap route, exact from the race start to frame 9,000.** The START route with every press cut to a 3-frame tap (seeds aligned, the port re-run when it stalls): windows at tasks 3100, 3400, 6190 (24 pictures) and 4200, 5000, 7000, 8000, 8980 (50 pictures,
the last windows ending at task 9,003): every one of the 74 pictures 0.00% differing, both buffers, every task of every window, across the race grid, the start and the stages after. The runs that compared nothing were the port
stalling on a loaded computer (a load average of 12-40 while other jobs ran: the port's virtual time waits for its threads to idle in wall-clock time), not seeds or inputs; the same inputs on a quiet one reached task 1,885 in 24 virtual seconds where a loaded one reached 9 to 495.
So with taps the port matches the console to the pixel over thousands of frames of play; what does not (the held 50-frame presses, the demo race's opponent car at tasks 614-621) is the open part.

**What the held and tapped routes say together (a hypothesis, not yet tested).** Taps: 0.00% over 74 pictures to frame 9,000. The race route that holds `A` (the accelerator) for 50 frames at a time: within 1-2% at the same windows, shifted pictures (not other scenes).
The route that holds START for 50 frames (a pause held that long): 43-89%. The more a button is held, and the more the game does with it over time, the further the scenes drift: a car accelerating for 50 frames goes a little
further or less far in the port, and a pause that opens and shuts at slightly other moments leaves the scene elsewhere. That is the signature of a step the game takes from the clock (the time between two frames, read with osGetTime or a
counter) rather than a fixed step: on the console the time between frames is the cycle count the CPU spent, the port's virtual clock moves by whole retraces, and a tap is too short to show it. To test: the game's clock reads on each side (the emulator's break on
`osGetTime`, the port's `osGetTime` result at the same frames) and whether the frame-to-frame difference is the same.

**How much the game reads the clock (console, retraces 520-600; `emulator.run(breaks=[0x8008BADC], record=...)` at osGetTime's return, the 64-bit time from the recorded $v0/$v1).** The game reads `osGetTime` 27 times in each heavy retrace
(the one a task frame starts at) and 6 in each light one, from a handful of callers (0x80014224, 0x800142C4, 0x80014324, 0x8001416C, 0x80013F6C, 0x80013ED0), the timing code around 0x80013ED0-0x80014324. The counter runs at about 1.57 million ticks a retrace,
and the gaps between consecutive reads range from 130 ticks to 1.8 million (a whole retrace), median about 3,000: it is measuring the cycles its own code takes. The port answers each read from its virtual clock (a retrace's worth
advanced by whole steps and small sub-steps), so any decision the game takes from these measurements (a detail level, a frame skip, a time step) can come out otherwise there. This makes the clock-step hypothesis for held buttons
(taps exact, holds drifting) a specific one to test: log the port's `osGetTime` at the same call sites and compare the reads that reach a decision with the console's.

**The retrace period is not what makes held buttons drift (tested).** The emulator's PAL retrace is 992,835 ticks of the 46.875 MHz counter (21,180 us; three retraces, one frame of the game, are 2,978,5xx ticks, constant to a few ticks, which is 625 lines of 3,177
half-ticks), where the port's PAL retrace is 20,000 us: the time a game measures between frames is 6% longer on the console. With `PORT_RETRACE_US=21180` (the port runs 473 retraces in 10 virtual seconds instead of 500) the 50-frame-hold
START route's race windows (tasks 3100, 3400, 6190) came out the same to the hundredth of a percent (59-60% at 3113, 80.9% at 3413, 80.4% at 6203). So the game's step does not come from `osGetTime` through the retrace period, and the clock-step hypothesis
for held buttons is refuted; the 6% period difference is still real and `PORT_RETRACE_US` is kept as a knob (a game that did read the time for a step would feel it). Remaining leads for the held button: the controller read itself (what the game does with
a button held across frames, via the emulator's watch on the `OSContPad` data and the port's `PORT_ORDER_LOG` on the same address) and the pause (what START held does).

**Shifting the port's controller script by a game frame: the first pause lines up, the later ones do not (tested).** The 50-frame-hold START route's first race window (tasks 3113-3123): the port's script delayed by 5 tasks or by 4: 0.00% at every task (59-69% with the script as given or advanced by 5).
So at the first START the game registers the press a game frame earlier in the port than in the emulator at the same task number. The windows after the later START presses (3413-3423, 6203-6213, 8993-9003) stay 70-85% different with the same
delay, so a constant delay of the script does not make the route match: the later presses and releases do not line up the same way (a hold that a game reads on frames can need another delay at each edge), or what the first press did leaves the
scenes elsewhere. The demo race's opponent car (tasks 614-621, before any START) is 12-18% different with the delayed script as without it: it is not an input effect. So the held-button drift is a controller-timing difference with a frame in it at each edge, a
test artifact of scheduling presses by graphics-task count against a port whose logic runs a frame ahead, rather than a rendering fault; making the harness give the port each edge at the frame the game reads it (found by the emulator's watch on the controller data and the port's `PORT_ORDER_LOG` on the same address) is the way to compare such a route.

**No delay of the controller edges lines up the hold route's later windows (tested).** With the port's script delayed by 5 tasks before frame 3100, delaying the edges after it by 0, 4, 10 or 15 leaves tasks 3413-3423 at 75-81% (77.4, 77.6, 77.4, 77.7 at 3413).
Delaying START and `A` edges separately (START +5 with A +0, +10, -5; START +0 with A +5) gives 77-89% at 3413 in every case. So a controller-timing offset, constant or per button or per edge, does not explain those windows; the first pause window (3113, 0.00% with
a 4- or 5-task delay) is the only one it fixes. What separates the later windows is state built up in between that this does not reach (how long the game stayed paused, the toggles of a START held 50 frames, a car that accelerated for another number of frames). The way
in is the emulator's watch on the pause flag and the car's position at each frame of 2870-3400 against the port's `PORT_ORDER_LOG` on the same addresses, not further delays of the script.

**The held START route is exact once each button gets its own delay (solved: a test artifact of controller latency).** Sampling the game's pause byte (`*gRaceCtx + 0x384`, with `gRaceCtx` at 0x800A0384) every task on both sides, with the console's save, pacing and seeds, shows when each edge takes effect:
START at 2870 and 3190 sets the pause 5 tasks later on the console (2875, 3195) and 6 on the port (2876, 3196); `A` at 3030 and 3350 clears it 10 tasks later on the console (3040, 3360) and 6 on the port (3036, 3356). So the port wants START one task earlier and `A` four later,
which no single delay of the script (tested: 0, 4, 5, 10, 15 for all or one of them) can give. With `compare_run(..., port_shifts={"START": -1, "A": 4}, after=2800)` every task of the windows at 3113, 3413 and 6203 is 0.00% differing, both buffers, where the same route's
unshifted windows were 43-89%. The earlier "later windows stay 75-89%" results delayed every edge alike, so they could line up only one of the two kinds. To find the shifts for another game or route: write the word that records the effect of the edge (here the pause byte) to
`console_frames_N.bin`/`port_frames_N.bin` dumps at consecutive tasks around each edge (`compare_run` keeps them in its work folder; `tests` need none) and read the task at which it flips on each side; the difference is that button's shift. Why the console takes `A` 10 tasks and the port 6 (a pause menu that counts retraces, an input queue read at another moment) is not yet explained.

**The console's edge latency changes during the route, so constant per-button shifts hold only for the early windows (measured; retrace timing tried and refuted).** The pause byte on the held START route, unshifted: START at 2870/3190 takes effect 5 tasks later on the console; START at 8950 and `A` at 9110/10390 take 10 (A at 3030/3350 also took 10); the port takes 6 every time.
With START -1 and A +4 (`port_shifts`) the windows at 3113, 3413 and 6203 are 0.00%, tasks 9006-9009 and 10,500-10,505 are 30-91% differing. Giving the port each edge at the retrace the console was at for that task (`PORT_INPUT_CLOCK=vi` with the console's task-log retraces) is worse, 86-91% already at 3116 and 3416, so the game's wait is not a retrace count the port shares;
the port's retrace numbering is not the console's boot-relative one. The demo race's tasks 606-625 are 0.00% where a picture is drawn (the opponent-car 12-17% of earlier runs was before seeds were aligned). Open: why the console's latency grows from 5 to 10 tasks (it may be the game's own wait on a counter that the port
reaches sooner), or a per-edge search of the shifts by picture, which is automatable but costs a port run to each edge.

**Where the edge latency comes from: the pad shows up 4 tasks later on the console, the pause follows the next logic update (measured; a uniform +4 is refuted).** The game's pad table (`*0x800A1B70 + 0x54`, read by `func_80084BF0`) holds START (0x1000) 1 task after the press on the port (2871, 8951) and 5 on the console (2875, 8955). The pause byte is then set by the next run of the pause check (`func_80049294`):
the port always 5 tasks after the pad, the console 0 after at 2875 and 5 after at 8955. So the console's pad lag is a constant 5 and its logic update has another phase than the port's, the same one-frame logic lead seen at the demo race. Shifting every edge +4 (port pad = console pad) is worse than the per-button shifts: 64-85% differing already at 3116, 3416 and 6206,
where START -1 and `A` +4 are 0.00% through 6203, so the port's logic phase has to be matched too. Open: a per-edge search of the shifts by picture (one port run to each edge), or the port's logic update at the console's phase.

**Finding when the game first sees each edge, on both sides (`EMU_PAD_LOG`, `PORT_PAD_LOG`).** Each writes `PAD <task> <buttons>` at the first controller read that shows a change of the pad. The console's, on the held START route: START at 2870 shows at 2874, A at 3030 at 3034, START at 8950 at 8954 (earlier presses at 630, 790, 950 show at 632, 792, 952: the lag grows from 2 to 4 tasks over the route); the port's shows each edge on the task it is given.
The difference per edge is the shift the port's script needs, to be applied with `compare_run(port_shifts=...)` or per edge. Taking it from the logs needs one run of each side; the port stalls under CPU load (a load average of 16-20 kept it at task 520), so run it on a quiet computer.
