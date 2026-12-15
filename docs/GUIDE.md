# The decompdecomp guide

This guide tells how decompdecomp operates. For the installation, read the [README](../README.md).

- [How it works](#how-it-works)
- [Public decomps](#public-decomps)
- [Features](#features)
- [Agents](#agents)
- [Decompile together](#decompile-together)
- [Platforms](#platforms)
- [The export](#the-export)
- [Installation details](#installation-details)
- [Your work](#your-work)
- [Problems](#problems)
- [Development](#development)
- [Built on](#built-on)

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../.github/assets/how-dark.png">
    <img alt="Your ROM, split into every function by splat. Your agent writes C, the original compiler builds it, it's linked at its real address and compared byte for byte. If it doesn't match yet, the diff goes back to the agent." src="../.github/assets/how-light.png">
  </picture>
</p>

1. **Open a game.** decompdecomp finds all the functions and data, and it identifies the compiler of the game.
2. **Start helper agents.** Each agent claims a different function. It gets the assembly, the data, the callers, a first
   draft from a machine and the notes from earlier attempts.
3. **Look at the matches.** decompdecomp compiles each attempt, *links* it at the real address of the function and
   compares it with the game. If it is not a match, the agent gets an instruction diff. If it is a match,
   decompdecomp keeps it and shares it with all agents.

Only an identical result (score 0) is a match. decompdecomp links each attempt at its real address. Thus it also
checks calls, globals, strings and jump tables.

<details>
<summary><b>An example match</b></summary>
<br>

The assembly from the ROM:

```asm
800007D0  slt     $v0, $a0, $a1
800007D4  bnez    $v0, .L800007EC
800007D8   addu   $v0, $a1, $zero
800007DC  addu    $v0, $a2, $zero
800007E0  slt     $v1, $v0, $a0
800007E4  beql    $v1, $zero, .L800007EC
800007E8   addu   $v0, $a0, $zero
.L800007EC:
800007EC  jr      $ra
800007F0   nop
```

The C from an agent. KMC GCC 2.7.2 at `-O2` compiles it to the same bytes:

```c
s32 clamp_s32(s32 v, s32 lo, s32 hi) {
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}
```

</details>

## Public decomps

Many games have a community decomp project. Each project has a build and some decompiled code. decompdecomp uses
these projects as they are:

1. **Fork a project.** Click **New project → Continue a community decomp**, and paste the address of a decomp
   repository. decompdecomp shows what the project says about AI, then clones it to your computer, on a local
   `decomp-wtf` branch.
2. **Add your copy of the game.** The app knows the usual project layouts (dtk-template, configure.py and ninja,
   splat and make). It puts your copy in the correct location and runs the setup of the project. For other layouts,
   follow the README of the project. For an N64 splat project that expects a `.z64` ROM, you can supply the same
   ROM in `.v64` or `.n64` byte order; decompdecomp saves a `.z64` copy for the project's build. When the project
   declares a SHA-1, decompdecomp checks it against the normalized ROM before copying.
3. **Start helper agents.** Each agent writes code in the real source file. The build of the project compiles it, and
   [objdiff](https://github.com/encounter/objdiff) compares it.
4. **Examine the commits.** Each match is a git commit on `decomp-wtf`. decompdecomp sends nothing upstream.

**Limits on agents.** Agents can change only C and C++ source files and headers. They cannot change targets,
assembly or build scripts. decompdecomp refuses inline assembly. If a change breaks a function that matched before,
decompdecomp reverses the change.

**Linked files (GameCube and Wii).** A file is *linked* when all its functions and data match. Then the project
builds the game from the C of that file, and a checksum examines the full game. A port needs linked files.
decompdecomp helps with these steps:

- It gives each function a source file. Many projects have code that is in no file.
- It shows the agent the data of a file that is almost complete, next to the original data.
- It links a complete file automatically. It keeps the change only if the checksum of the game stays correct.

## Features

| Feature | Description |
| :-- | :-- |
| **Live view** | A map of all the functions in the game. You see the tool calls and the scores of each agent in real time. |
| **Autopilot** | Matches without cost. Code that occurs more than one time gets the C of its matched twin. Then machine drafts go to the judge. (Mario Party 6: 762 functions in 12 minutes.) |
| **Permuter** | Rewrites near misses (at most 6% of the function differs) thousands of ways in the background, with decomp-permuter (install it in Compilers & tools). It uses spare cores at a low priority. The judge decides what matches. Without decomp-permuter, a few simple rewrites run instead. |
| **Batches** | Agents write many small functions in one turn. decompdecomp judges them in one call. |
| **Editor** | Each function has an editor. Write C, push Ctrl+Enter and look at the diff. |
| **Suggestions** | Agents can suggest a different compiler, for the full game or for address ranges. decompdecomp tests each suggestion first. You apply it with one click, or let proven suggestions apply automatically (a setting of each game). |
| **Flag search** | `search_flags` builds a function again with each flag of its compiler changed, one at a time (up to 12 builds on MIPS), and says which change gets closer; an agent can name the flags to try (`flags="-O3 -G0"`). On PC and Xbox games started from scratch it works per source file over every Visual C++ flag that changes code (the ones its version takes, the common ones first, for up to two minutes), and a file keeps flags its function matches with. |
| **Shared header** | Structs and prototypes go into one header. decompdecomp accepts a change only if all matches stay matches. |
| **Safe names** | Matches use addresses. A new name for a function or data cannot break a match. |
| **Look-alikes** | `find_similar` compares instruction sequences across the full game and finds copied and inlined code. |
| **Compiler map** | Big games mix compilers. The ROM map's Compiler view shows which compiler built each part of the game: from matches, from habits that rule a compiler out (`-G0` code never reads through `$gp`), and from the judge's survey, which builds agents' C with each compiler the project uses. A part the judge confirms becomes a suggestion. A suggested range applies only after a second, neighbouring function confirms it (a range check); a range that only one function supports, with the game's compiler on both sides, is a quirk. decompdecomp checks the ranges a project already has again by itself. Agents read it with `compiler_map`. MIPS for now. |
| **Struct layouts** | decompdecomp reads every load and store through a function's pointer arguments and globals, along the call graph. The brief lists the likely fields of each pointer argument, and `guess_struct` writes the struct as C. MIPS (N64, PlayStation, PlayStation 2) for now. |
| **Twins across your games** | Code that one of your games has matched is tried on the identical functions of your other games (libraries, the compiler's runtime). No agent time. |
| **Shared knowledge** | Agents propose what they learn about a game. A proposal counts when helpers of two different models back it. Then it reaches every agent, after you accept it (or at once, a setting of each game). Run helpers of several models for this. |
| **C++ classes** | decompdecomp finds a C++ game's classes in its machine code: the vtables its constructors store, the base class of each, and every field its functions touch (offset, type). Agents read them with `get_class`, and `get_function` names the fields of `this` a function uses. MIPS (N64, PlayStation, PlayStation 2) for now. |
| **Drafts** | m2c for MIPS, PowerPC and ARM. Ghidra (optional) for x86, AArch64 and other architectures. |
| **Guides** | Agents get guides for each architecture and compiler, and for C++ and objdiff. |
| **Disc formats** | ROMs, PlayStation, PlayStation 2 and PSP discs (ISO, BIN, CHD, CSO), GameCube and Wii discs (ISO, GCM, RVZ, WIA, WBFS, CISO, GCZ) and program files. |

## Agents

| Agent | Connection |
| :-- | :-- |
| **API key** (recommended) | The main helper. The app talks to the model's API itself, with your key: nothing else to install, and no other program's update can break it. Anthropic's API and each OpenAI-compatible API work: DeepSeek, OpenRouter, OpenAI, or a local model with llama.cpp, Ollama or LM Studio. |
| **Claude Code** | Operates without a window, through the local MCP server of the app. |
| **Codex CLI** | The same. It can approve only the tools of decompdecomp. |
| **Antigravity CLI** | The same, through the MCP configuration of the workspace (`agy`). |
| **opencode** | The same, with each provider that you set up: DeepSeek, Qwen, Kimi and more. |
| **Cursor Agent** | Runs headlessly with the app’s MCP tools in a private configuration. |
| **Kimi Code** | Uses the npm CLI with a private configuration and app MCP tools. |
| **ZCode CLI** | The same, with Z.ai's GLM models. It reads the prompt from a file it attaches. |
| **Oh My Pi** | The same, with each provider that you set up: Anthropic, OpenAI, z.ai, Mistral and more. |

The app starts each helper itself, from **Start agents** in the project's header. A helper that stops starts again
by itself. On a usage limit it waits until the limit resets. Five fast failures in a row pause it, and the app says
why. Run several helpers, of different models: they work on different functions at the same time. Choose **Multiple
models** in the launcher to pick several at once; the app remembers the choice. One start can begin at most 24
helpers in total.

Agents get only the tools of decompdecomp. They get no shell. They cannot access your files, except the source tree
of a fork. The app installs missing agents and tells you how to sign in.

You pay your provider. In our tests, one small function cost approximately 8 cents with Claude Code. Large functions
need many more attempts. Less expensive models often fail on register allocation in large functions.

The dollar figures in the app are estimates, not a bill. decompdecomp takes no payment. Each agent reports the tokens
its sessions used, and some say what they cost at the model's prices. The app shows that figure ("≈ $14 in tokens",
and per match) to compare models with. Agents that report no price aren't in it. With an API key, your provider bills
those tokens, at about that figure. With a subscription, the plan's limits apply, and the figure only says what the
tokens would cost. The budget in Setup stops a project's helpers when the figure reaches it; agents that report no
price never reach it.

**Local models.** Start the model with a minimum context of 16K tokens:

- llama.cpp: `-c 16384`
- Ollama: `OLLAMA_CONTEXT_LENGTH=16384`. If you do not set it, Ollama removes the start of each request.
- LM Studio: Context Length

Then select the preset in **Agents & models → API key**. If the model does not use llama.cpp, set the context size
there too. Small models can do small functions. Large functions need a strong model.

## Decompile together

A team of any size can work on one game. Each person uses their own computer, their own copy of the game and their
own agents. One computer is the **host** of the room. The host:

- gives out functions, so that two people do not do the same function;
- checks each match against its copy of the game;
- shares names, structs and notes with the team.

No data goes through a website of decompdecomp. The team hosts its room and controls who can join.

**Host a room.** Open the project and click **Decompile together** in its header. Choose who can join and how
teammates reach your computer, then click **Start sharing**. Send the link.

**Join a room.** Click **New project → Join a team's room**. Paste the link, type your name and pick your own copy
of the game.

| | |
| :-- | :-- |
| **Access** | A private room needs the invite link. A public room needs only the address. You can approve each new member. |
| **Address** | A free Cloudflare quick tunnel, or your own address: LAN, Tailscale or a server. A room on your own address keeps its link after a restart. |
| **Host controls** | See who is online, let people in, remove members, make a new invite link, stop sharing. |
| **Load on the host** | Members compile their own attempts. The host compiles only to verify matches. |
| **Projects** | ROM projects, GameCube, Wii and PC projects from scratch, and forks of public decomps. |

No ROM data or assembly goes between computers. Each person reads the code from their own copy. All copies must be
identical. The decompiled code of a commercial game belongs to its rights holder. Share it only with people who own
the game.

## Platforms

| Platform | Status | From scratch | Compilers | Rebuildable project | Public decomps |
| :-- | :-- | :-- | :-- | :-- | :-- |
| **Nintendo 64** | ★ **Recommended** | ✓ ROM | KMC GCC 2.7.2 · IDO 5.3 / 7.1 | ✓ export | ✓ |
| **PlayStation** | Beta | ✓ disc (BIN, ISO, CHD) or PS-X EXE | GCC 2.5.7 · 2.6.0 · 2.6.3 · 2.7.2 (and CDK) · 2.8.0 · 2.8.1 · EGCS 2.91.66 · 2.95.2 (PSY-Q), with maspsx | ✓ export | ✓ |
| **PlayStation 2** | Beta | ✓ disc or ELF | EE-GCC 2.9 · 2.95.2/2.95.3 (SN) · 2.96 · 3.2 · CodeWarrior 2.3.3 / 3.0.1 | ✓ export | ✓ |
| **PS3** | Beta | ✓ program (decrypted EBOOT.ELF; a SELF is refused) | ps3dev GCC (free) · your own SDK's ppu-lv2-gcc and SNC | — | |
| **PlayStation 4** | Beta | ✓ decrypted x86-64 Orbis ELF (Linux x86-64, including WSL 2) | Public Clang 5.0.2 (verify per game) | — | ✓ |
| **PSP** | Beta | ✓ UMD image (ISO, CSO, CHD) with its other modules, or ELF/PRX, unencrypted or decrypted | CodeWarrior for PSP 3.0.1 · PSP SDK GCC 3.3.3 · SN pspsnc | ✓ export | ✓ |
| **GameCube · Wii** | Beta | ✓ disc (ISO, RVZ, WBFS…) or DOL | CodeWarrior GC 1.0 – Wii 1.7 | ✓ dtk-template | ✓ |
| **Windows PC** | Beta | ✓ program (32-bit x86 or 64-bit x64 .exe) | Visual C++ 6.0 · 7.0 · 7.1 · 2005 · 2008 · 2010 · 2017 (wine; 64-bit games too, with its 64-bit compiler); any other, from your own copy (Setup), for 32-bit and 64-bit games | — | ✓ |
| **Nintendo DS** | Beta | ✓ ROM (.nds) | CodeWarrior for DS 1.2 – DSi 1.6 (24 versions), one per source file | ✓ ds-decomp | ✓ |
| **Game Boy Advance** | Beta | ✓ ROM (.gba) | agbcc | ✓ luvdis export | ✓ |
| **Xbox** | Beta | ✓ default.xbe, .xiso or Redump .iso (as a Windows program; Ghidra finds the functions) | Visual C++ 7.0 · 7.1 (the XDK's); your own XDK's for early games, and to set its library code aside | ✓ (`ninja rebuild` writes your default.xbe back) | |
| **3DS · Switch · Xbox 360** | Public decomps only | | | | ✓ |

[ROADMAP.md](../ROADMAP.md) has a table of which feature works on which platform.

The tests below were made before 1.0.3, which rewrote most of the app: every platform needs testing again. Try
it on a game you own and say how it went; that's how a platform goes from beta to recommended.

**Recommended: Nintendo 64.** It is tested with Super Mario 64, GoldenEye and Perfect Dark, from the import to a
game rebuilt byte for byte. This includes code that the game loads later and compressed code. The export puts each
function at its original address. This is correct for matches and ports. Mods that make code larger need a
different build, which is planned.

**Beta:**

- **PlayStation** passes every step on the homemade demo game, built the way PSY-Q games were (GCC, then maspsx
  for Sony's assembler ASPSX). No real game is tested from start to end yet.
- **PlayStation 2** is tested on real games (GTA San Andreas, Ridge Racer V), with several compilers per game. No
  real game is rebuilt whole yet.
- **GameCube and Wii** projects are dtk-template projects, as most community decomps are. Each build makes the game
  again and compares it byte for byte. The homemade demo game passes every step, but no real game is tested from
  start to end yet.
- **Windows PC** passes every step on the homemade demo game. It is tested on few real games. Its import says what a
  program is from its headers: the Visual C++ version and build that made it, whether it's 64-bit, how much of it was
  built with whole-program optimisation (/GL), and the DRM or packer it's wrapped in. Games built with Visual C++ 6.0 to
  2010 and 2017 can match, each with the build of its compiler the program names, or the closest the packs have (2017's
  15.9 for any 2017 update; 2005 to 2010, and 2017, come in packs of their own). A game built with a Visual C++
  decompdecomp doesn't have yet builds with your own copy of it, when you set one up in Setup, else with the nearest
  decompdecomp has, and the import says so: 2015's with 2017's (much of its code is the same), 2019 and newer with
  2017's (what their compilers generate differently can't match until they come), 2012 and 2013 with 2010's (little
  matches). 64-bit games start too, and build with Visual C++ 2017's 64-bit compiler, the only 64-bit one decompdecomp
  has (a game built with another says so, unless your own x64 copy has it: your own copies build 64-bit games too):
  their functions come from the program's
  own table (.pdata), not a guess. Programs for other processors (ARM), mostly-/GL ones and protected ones aren't
  started, and the import says why. Visual C++ 2017 (32- and 64-bit) runs through wine on Linux and macOS, which you
  install. decompdecomp never removes or gets around DRM. A game that keeps code in DLLs of its own comes with them when
  you give its path (the game's folder, or its .exe; a dropped file comes alone): each DLL is a program of the project,
  with its source files in `src/auto/<its name>/`, its exports' names and its own Visual C++. The C runtime, DirectX
  wrappers, middleware (Miles, Bink, FMOD...), copy protection, ASI plugins and DLLs built long after the game (mods)
  are left out, and the import's log says which and why. [VISUAL-CPP.md](VISUAL-CPP.md) lists the Visual C++ builds
  decompdecomp has, how it picks one, and where their code changes.

Please [report problems](https://github.com/n-delic/decompdecomp/issues). The status of a public decomp is the status of its own project.

**Tools for a start from scratch:**

| Platform | Tool |
| :-- | :-- |
| N64, PS1, PS2, PSP | splat and spimdisasm. They also find code that the game loads later, and overlays. |
| GameCube, Wii | decomp-toolkit, in a [dtk-template](https://github.com/encounter/dtk-template) project (`consoles/gc_wii/scratch.py`) |
| PlayStation 4 | Ghidra, or an explicit function map selected with the decrypted executable. Strict objdiff projects; encrypted SELF/PKG, PRX modules and full-game relinking remain planned. |
| Windows PC | [Ghidra](https://github.com/NationalSecurityAgency/ghidra). decompdecomp cuts each function out of the .exe and the game's own DLLs into a project for Visual C++ and objdiff (`consoles/pc/scratch.py`). |

**C and C++.** GameCube, Wii, PS2 and Windows PC games are often C++. On these platforms, agents can write
classes and methods, and decompdecomp changes the C++ names back to the names of the game. N64 games use
C. Public decomps use the language of their project.

**Proprietary compilers** (IDO, CodeWarrior, Visual C++) install only after you accept them. Heavy tools operate
with a memory limit. Visual C++ 2017 needs wine on Linux and macOS (installing it says how to get wine).

## The export

**Export**, in the project's header, writes a usual decomp tree: matched functions as C, other functions as assembly, a
linker script and `build.py`. The export proves that the tree builds your game byte for byte. Game code and data are
not in git. The build makes them again from your copy of the game. GameCube and Wii projects are dtk-template
projects. They build the game again on each build.

## Installation details

On Linux, the installer installs [uv](https://docs.astral.sh/uv/), the app, the compilers and the m2c draft
decompiler. On Windows, the release MSI bundles Python and the app. All compilers are pinned and have
checksums. To start the app, use your apps menu or type `decomp` in a terminal.

**The .deb, the .rpm and the AppImage.** Each [release](https://github.com/n-delic/decompdecomp/releases) also has a
`.deb` (`sudo apt install ./decompdecomp_*.deb`), an `.rpm` (`sudo dnf install ./decompdecomp-*.rpm`) and an AppImage
for x86_64 Linux. They contain their own Python and uv. The app's Setup gets the compilers. These copies do not
update themselves: the app tells you when a new version is available, and you download it from the releases.

**Windows.** The release setup bundle installs missing WebView2 and .NET Framework 4.8 runtimes, then opens the app
installer, which lets you choose an installation folder and whether to add a desktop shortcut. Linux-only period
compilers run through WSL 2; run `wsl --install` in an administrator PowerShell, restart if asked, and open Ubuntu
once before importing a game that needs one.

**macOS (Intel and Apple Silicon).** Install the current source with
`curl -fsSL https://decomp.ndelic.com/install.sh | bash -s -- --source branch:main` until a Mac-capable
release is tagged. The installer creates `~/Applications/decompdecomp.app`; the app uses a native Cocoa/WebKit
window and Finder file dialogs. On Apple Silicon, the pinned Intel KMC compiler and binutils need Rosetta 2: run
`softwareupdate --install-rosetta` and accept Apple's license if you agree. PS1/PS2 period compilers are Linux-only,
and there is no macOS menu bar tray icon yet. Running `decomp` reopens the window while helpers continue.

**Its window and the tray.** decompdecomp opens in a window of its own. Linux uses GTK and WebKitGTK from your
system, macOS uses Cocoa and WebKit, and Windows uses WebView2. Only that window can open the app: its address
does nothing in a browser. There is only one window: `decomp` or the apps menu shows the open one. When you close it
while helper agents work, the app asks: stop them and quit, or keep them working. They keep working without the
window; the tray icon where available (or `decomp`) brings it back. **Quit** ends the app and every helper agent it started.

**Updates.** When a new version is available, the app asks you one time. One click installs it and restarts the app.
Helper agents continue their work. To change this behavior, go to Settings.

**Compiles and your SSD.** The permuters and a long Deep permuter search compile every variant they try, millions in
a long search, and each compile writes the function's source, the project's headers and an object. On an SSD that
adds up: one Mac wrote 36.9 TB in a week. Where those files go:

- The folder chosen in **Settings → Compile folder** (a full path), or `DECOMP_COMPILE_DIR` in its place for one
  launch. Point it at a RAM disk you made, and what compiles write goes there instead of the SSD: the work folder,
  the compiler's own temporary files, and the script a WSL compile runs. It takes compiles alone: an import's big
  temporary files (a disc image, Ghidra's analysis) still go to the system's temp folder, so a small RAM disk is
  enough.
- Without one, the folder `TMPDIR` names (or `TEMP` or `TMP`).
- Without those, on Linux, `/dev/shm`, which is memory: nothing to set up.
- Otherwise the system's temp folder, which on macOS and Windows is on the SSD.
- On Windows, the Linux-only compilers that run in WSL (EE-GCC for PS2, the N64 and PS1 GCCs) work in WSL's
  `/dev/shm` when it has room, reached from Windows as `\\wsl.localhost\<distribution>\dev\shm`: nothing to set up,
  and nothing written to Windows' temp folder or WSL's virtual disk. A compile folder you choose comes first. The
  log says which, once per start.
- In a project built with its own build (PC, Xbox, PS4, GameCube, Wii, DS), each try rebuilds its unit's object,
  and ninja rewrites its log beside it. When the compile folder is memory (a RAM disk you chose, or `/dev/shm` on
  Linux), the folder those objects are built in (`build/<version>/src`) lives there, and the project keeps a link to
  it (a junction on Windows). The original objects split from the game stay on the disk. After a restart the build
  makes the missing objects again at its first run. They move only when they fit with the 256 MB compiles need left
  over: a project whose objects don't fit stays on the disk, and the log says so once. A build that fails because
  the folder filled or went away is built again on the disk (with **Require it**, compiles stop instead): it's never
  shown to a helper agent as its build error.
- The drafts m2c makes (for each function a helper claims, and each the autopilot tries) work there too.

A RAM disk is yours to make, and the app leaves it to you: make it 1 GB or more, plus room for your projects' built
objects. On macOS, `hdiutil attach -nomount ram://2097152` makes a 1 GB one and prints its device (`/dev/disk4`, say);
`diskutil erasevolume HFS+ DecompRAM /dev/disk4` mounts it at `/Volumes/DecompRAM` (HFS+ rather than APFS: APFS adds a
container the RAM disk has no use for); `diskutil eject /Volumes/DecompRAM` gives the memory back. Windows has none of
its own: [AIM Toolkit](https://sourceforge.net/projects/aim-toolkit/), the open-source successor to the long-used ImDisk
Toolkit, makes one (it installs a driver, so it needs administrator rights). The Linux-only compilers that run in WSL
copy their files from it, so WSL must see its drive too (`ls /mnt/r` in Ubuntu for R:): when it doesn't, those compiles
use the system's temp folder, and the log and Settings say why. A RAM disk is gone after a restart, which is fine for
these files: each is kept for one compile. A folder that was a RAM disk's own mount point when you saved it must still
be one to be used: on Linux the empty folder a tmpfs was mounted on stays after a restart, on the disk. Saving it again
in Settings uses it as it is.

**Check** in the Compile folder panel says where compiles work now and how much room is left. Compiles need 256 MB
free there: several run at once, one per core, each with a copy of the project's headers. When the folder is
missing, can't be written or has less room, compiles use the next folder on the list meanwhile (`TMPDIR`, `/dev/shm`
or the system's temp folder), and the log says which, once. Tick **Require it** to have them stop instead, until the
RAM disk is back: then nothing is written to the SSD without you knowing. The helper agents of a project whose
compile can't run are stopped, with the reason on their cards, rather than told about it: they can't fix a disk, and
every try would cost tokens. The permuters and the autopilot stop too, a Deep permuter search ends saying why, and
the home page shows it until it's fixed. With nothing chosen, **Require it** takes Linux's `/dev/shm` and stops
compiles anywhere else. A compile whose folder goes away while it runs is done again in `TMPDIR` or the system's
temp folder, or, with **Require it**, stops the same way. One that fills it is done again there too; with
**Require it**, once more in the same folder (other compiles' files may have filled it for a moment), and compiles
stop only when it fills twice in a row. Each fill is counted: Settings and the home page show how many compiles
filled the folder, and the log says so at the 1st, 10th and 100th, so a RAM disk that's too small is seen. Preparing
a compiler once, with its much bigger files, stays in the system's temp folder. A compiler run through Wine (the newer
Visual C++ versions) still writes its own temporary files in Wine's folder for them, on the disk.

**The database waits for the disk less.** decompdecomp writes every attempt, claim and improvement to its database
(`~/Decomp/.decomp/decomp.db`). It now lets the system write each change out when it's ready, rather than waiting
for the drive at every change (SQLite's `synchronous=NORMAL`), which was thousands of forced writes an hour. The
database can't be damaged by this, and quitting or a crash of the app loses nothing. The one trade: if the computer
itself loses power or crashes, the last few seconds of changes may not be there after the restart. We'd rather that
than wear out SSDs.

What still goes to the disk: what's worth keeping (matches, improvements, the attempts helper agents make, in the
database); a project's source file, which a try changes and puts back (only from its first changed 4 KB); and, for a
compiler run through Wine (the newer Visual C++ versions), its own temporary files in Wine's folder.

## On a server: decomp serve

decompdecomp needs no desktop. On a machine with no screen to open a window on — a server in a colo, say —
`decomp serve` runs the same app in a terminal: the server, the agents and the autopilot, with a text front end (the
TUI) in place of the window. The full GUI reaches your own browser through an SSH tunnel. Use the TUI, the browser,
or both at once.

`decomp serve` takes no options and stays in the foreground, so run it inside `screen` or `tmux` to keep it running
after you log out:

```
screen -S decomp
decomp serve
```

Detach with `Ctrl-A d` (`tmux`: `Ctrl-B d`) and log out; later, `screen -r decomp` (`tmux attach`) brings the TUI
back. When it updates itself, it comes back as `decomp serve` again.

**The TUI.** Three screens — `1` your projects, `2` the function map, `3` the agents at work and the app's log —
with `?` listing the keys. This first version only reads: everything that changes a project is done in the browser.
`q` (or `Ctrl-C`) stops decompdecomp and its agents (it asks first); to leave it running, detach from `screen` or
`tmux` instead. `kill` or `decomp stop` in another shell stops it cleanly too: helpers stopped and progress saved,
as Quit does. What the screens show is in [TUI.md](TUI.md).

**The browser.** On your own machine, open a tunnel to the server and browse to the address at the tunnel's end:

```
ssh -L 6464:127.0.0.1:6464 user@server
```

The second 6464 is the app's port on the server: it's 6464 unless something else there holds it, and the TUI's top
line shows the one it took. The first is the port on your machine, and any free one will do — if your own
decompdecomp already holds 6464, use `ssh -L 6465:127.0.0.1:6464 user@server` and browse to
`http://127.0.0.1:6465`.

The TUI opens on a one-time link for the browser: select it with the mouse and copy it as anywhere in your terminal
(`Escape` closes it; `b` shows a fresh one). Open it through the tunnel — on another port at your end, change the
port in the link to that one. It pairs that browser with the app, and everything works as in the window. Each link
works once, within 15 minutes; after a restart, pair again. Running `decomp serve` again in another shell, while the
first one runs, prints a fresh link too. Browsing to the app without pairing shows a page saying how to get a link.

The app still listens on `127.0.0.1` only: nothing is exposed on the network, and reaching it takes a login to the
server. A paired browser is accepted only under the names `127.0.0.1` and `localhost`, so a web page can't reach the
app by pointing a name of its own at your machine, and changes still need a header a page from another site can't
send. Sessions live in the app's memory: a browser stays paired until the app stops. A SOCKS proxy
(`ssh -D 1080 user@server`) works as well: point the browser at `127.0.0.1:1080`, have it send localhost through
the proxy, and browse to the app's own address.

Two things the browser can't do on a server: the **Browse…** buttons open a file chooser on the server's screen,
which a server doesn't have — type the path instead. And a game to import has to be on the server already (copy it
there with `scp`).

**Colours.** The map uses the window's colours where the terminal shows 256 colours or more, and one basic colour per
status where it doesn't (the Linux console, or `screen` without `term screen-256color` in `~/.screenrc`). Its colours
are the dark theme's; for a light terminal, `Ctrl-P` in the TUI picks a light theme.

A copy run from a git checkout is a development copy, with its own projects folder (`~/Decomp-dev`) and port
(6474): the TUI's top line and its empty projects screen say so.

Where there's no terminal at all (a service, or output to a pipe), `decomp serve` serves the browser only: it prints
the address and the pairing link, and waits. `Ctrl-C` (on Windows, `Ctrl-Break` too), `kill` or `decomp stop` stops
it cleanly.

## Your work

**Saving.** decompdecomp saves the work on each N64, PlayStation and PlayStation 2 project by itself as it changes, as plain
files in the project's `progress/` folder: matched C, best attempts, headers, names, notes, compiler ranges and
settings. It never saves the game. **Save now**, in the project's Settings, saves at once, also to another folder.
You can edit files in `progress/` or pull another contributor's changes into it; decompdecomp reads them on the next
project action and checks the saved functions again. `progress/` is the only part of a project to share or keep in git:
matched C in `src/`, best attempts in `best/`, the shared headers in `include/`, and `decompdecomp.json` (the game's
fingerprint, compiler, layout, names, notes and settings). The rest of the project's folder (the ROM, `asm/`, `assets/`, the
build files) is made from your copy of the game: keep it to yourself. To continue on another computer, copy the folder (or
push it to git) and click **New project → Open a saved project**. decompdecomp checks that your copy is the same game,
and judges every saved function again. GameCube, Wii and PC projects and public decomps keep their work in their own
git repository.

**Polish.** Matched C proves the code is right, but it starts raw: `func_80000A0C`, `D_8004AE30`, `arg0`, padded
structs and raw offsets. Once half of a ROM project matches, **Start agents** offers a second task: **Polish matched
code**. A polishing helper takes a matched function and renames it and what it uses across the project
(`rename_symbol`), describes structs, enums and constants in the shared header, names parameters and locals, and
writes one comment saying what the function does. A rewrite counts only when the function still matches byte for
byte; otherwise it's refused and the matching C stays. Starred functions go first, then the biggest (up to 400
instructions), where the logic is; stubs under 8 instructions are left alone, their names come with their callers.
The project shows two numbers: matched, and readable. Names are the agent's reading of the code, so check the ones
that matter to you.

**Notifications.** The bell beside the logo lists what happened in all your projects, each in its project's colour:
matches, helpers that stopped, what waits for you.

## Problems

If an import fails, the app shows the reason. **Copy for a bug report** copies the version, the error and the log for an [issue](https://github.com/n-delic/decompdecomp/issues).
**Report a problem**, at the bottom of the sidebar, opens a new issue in your browser with your version and system, and
copies a report with the log to paste into it. The full log is `~/Decomp/.decomp/logs/decomp.log`. Read
[CONTRIBUTING.md](../CONTRIBUTING.md) before you attach a log. Not sure it's a bug, or just stuck? Ask on [Discord](https://discord.gg/hhEm3zZagB).

## Development

Read [CONTRIBUTING.md](../CONTRIBUTING.md), [CONVENTIONS.md](CONVENTIONS.md) and [AGENTS.md](../AGENTS.md) before you make changes.

```bash
uv sync
uv run decomp              # the development copy: its own window, projects in ~/Decomp-dev (or $DECOMP_HOME)
uv run pytest              # the tests
```

| Path | Contents |
| :-- | :-- |
| `src/decompnet/rom/` | ROM mode: reading, splitting with splat, symbols, the matcher (`match.py`) and the export. |
| `src/decompnet/app/` | The app: `engine/` (ROM projects, a module per topic), `forkengine.py` (forks), `tools.py` (MCP tools), `agents.py` (starting and restarting helpers), `server.py` and `routes/` (the GUI's API, a module per part of the app), `collab.py` (rooms), `window.py` and `gtkwindow.py` (its own window), `tray.py` (the tray icon), `edition.py` (development copy or release), `static/` (GUI; its script is `static/js/`, a file per part), `guide/` (guides for agents). |
| `src/decompnet/agents/` | A module per agent (`claude.py`, `codex.py`, `antigravity.py`, `opencode.py`, `cursor.py`, `kimi.py`, `zcode.py`, `ohmy.py`, `api.py`): how a session starts, how to read what it prints, its models. |
| `src/decompnet/consoles/` | A folder per console (`n64/`, `ps1/`, `ps2/`, `gc_wii/`, `pc/`): its facts, its importer (`gc_wii/scratch.py` and `pc/scratch.py` start a project from scratch), its guides for agents. |
| `src/decompnet/forks/` | Fork mode: forks by repository address, project setup, objdiff, drafts and linked files. |
| `src/decompnet/network.py` | Claims, attempts, notes and the shared header. |
| `src/decompnet/classes.py` | C++ classes found in MIPS and x86 code: vtables, base classes, fields. |
| `src/decompnet/compilermap.py` | The compiler map: which compiler built each part of a MIPS game. |
| `src/decompnet/toolchains.py` | The pinned compilers and tools. |
| `packaging/linux/` | `build.sh` makes the `.deb`, the `.rpm` and the AppImage; `.github/workflows/release.yml` runs it for each `v*` tag. |
| `projects/demo-*/` | Homemade demo games for the tests. Each has its own `build.py`. |
| `site/` | The website, published to GitHub Pages at decomp.ndelic.com. `public/` holds the installers. |

The N64 demo game (`projects/demo-rom`) needs `ld.lld` and `llvm-objcopy` (Debian and Ubuntu: `apt install lld llvm`).

A checkout is "decompdecomp dev": a separate app with its own folder (`~/Decomp-dev`), port and window, so it never
touches the decompdecomp you have installed. For an experiment, give it a scratch folder:
`DECOMP_HOME=/some/scratch/folder uv run decomp`.
[ROADMAP.md](../ROADMAP.md) lists what's planned.

**Test a branch.** Run the installer from a checkout of the branch. The app then follows that branch on GitHub, and
each new commit shows as an update. A checkout of `main` updates on releases only, like a normal install.

```
git clone -b <branch> https://github.com/n-delic/decompdecomp && cd decompdecomp
bash site/public/install.sh
```

Without a checkout, set `DECOMP_BRANCH=<branch>` and run the installer from
`https://raw.githubusercontent.com/n-delic/decompdecomp/<branch>/site/public/`. `decomp update` installs the newest
commit.

## Built on

[splat](https://github.com/ethteck/splat) and [spimdisasm](https://github.com/Decompollaborate/spimdisasm) split ROMs.
[decomp-toolkit](https://github.com/encounter/decomp-toolkit) splits GameCube and Wii games
[objdiff](https://github.com/encounter/objdiff) judges forks.
[m2c](https://github.com/matt-kempster/m2c) and [Ghidra](https://github.com/NationalSecurityAgency/ghidra) write drafts.
[decomp-permuter](https://github.com/simonlindholm/decomp-permuter) rewrites near misses.
The [decompals](https://github.com/decompals) and other period compilers build the code.
[wibo](https://github.com/decompals/wibo) runs Visual C++ 6.0 to 2010 on Linux/macOS
[wine](https://www.winehq.org/) runs Visual C++ 2017 (32- and 64-bit).
Thank you to the decomp community for these tools.
decompdecomp is not related to these projects.
