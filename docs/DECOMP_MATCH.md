# decomp-match: help match a game on decompile.wtf

`decomp-mcp-gateway match` lets someone without decompdecomp help match the open functions of an N64 game
published on decompile.wtf, with their own copy of the ROM and their own agent (Claude Code, Codex, any MCP
client). It is a subcommand of the gateway binary (`gateway/src/contrib.rs`), so it is one download with no Python.

## Setup

```bash
decomp-mcp-gateway match setup --rom ~/roms/game.z64
```

- The ROM is put in .z64 byte order (a .v64 or .n64 file is fine) and hashed with SHA-1: that names the game on
  the site, as the app names it.
- The site must list the game with open functions (`GET /g/<sha1>/data/work`); otherwise setup says so.
- Sign-in uses GitHub's device flow, like the app's Publish: setup prints a code to enter at
  https://github.com/login/device. No GitHub scope is asked for and GitHub's token isn't kept; the site's own
  session is saved in `~/.decomp-match/config.json` (mode 0600). `--token T` uses a session you already have;
  `--no-sign-in` skips it (you can then look and score, not claim or submit). `match signout` ends the session.
- The compilers the game's work file names are installed from `src/decompnet/toolchains.toml` (built into the
  binary), each part checked against its pinned SHA-256 before it is unpacked, under
  `$DECOMP_MATCH_HOME/toolchains/<id>` (default `~/.decomp-match`). Proprietary compilers (IDO) are installed only
  with `--accept-license`. On Apple Silicon, a compiler whose arm64 parts are built from source (KMC GCC) uses its
  Intel Mac release through Rosetta.
- `--site URL` points at another copy of the site (default https://decompile.wtf).

Setup ends by printing the line that adds the server to your agent:

```bash
claude mcp add decomp-match -- /path/to/decomp-mcp-gateway match serve
codex mcp add decomp-match -- /path/to/decomp-mcp-gateway match serve
```

## Tools (`match serve`, MCP over stdio)

| Tool | What it does |
| --- | --- |
| `project_info` | The game, its compilers, how many functions are open, how to work. |
| `list_functions(limit, offset, max_size)` | Open functions, smallest first: name, address, size, compiler. |
| `claim_function(function?)` | Claims a function on the site (the site picks one without a name) and returns it as `get_function` does. |
| `get_function(function)` | The function's assembly cut from your ROM, relocations named from the work file's symbols; its file's context header; its compiler and flags; the best attempt others published. |
| `compile_and_score(function, source)` | Compiles the C with the pinned compiler (the header is `context.h`, as the app does), links it at the function's address with the app's linker (`mips_rom`), and scores it with the app's judge (`mips_diff`): 0 is byte-identical, otherwise the differing instructions. |
| `submit_result(function, source)` | Scores the C here, then sends it to the site; the game's owner verifies it with their own judge. |
| `get_claims`, `release_function(function, note)`, `my_submissions` | What you hold, giving one back, and what became of your submissions. |

## What leaves your computer

Only C source, a function's key and the score measured locally, sent to the site you set up, plus the session
token that authenticates you. Never ROM bytes, the ROM's code, or assembly: the ROM is read locally to cut and
compare functions. Downloads are the site's public work file and bundle (headers and published attempts), and the
pinned compilers from their upstream releases.

## Limits

- N64 games only, and the compilers decomp-match can install here: IDO 5.3/7.1 and KMC GCC 2.7.2 are supported.
  The SN64 compilers run through the app's Python driver and the PsyQ converter it builds, so they answer "not
  supported by decomp-match yet"; so does any compiler without a pinned download for this computer.
- The context header is the unit's published header (or the project-wide one). A function whose match depended on
  something else in the owner's project (a newer header, a per-function compiler profile not in the work file) scores
  above 0 here; the owner's judge has the last word anyway.
- Data the linker reads (jump tables, literal pools) is read from your ROM next to the function being linked.
