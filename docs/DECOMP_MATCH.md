# decomp-match: help match a game on decompile.wtf

`decomp-mcp-gateway match` lets someone without decompdecomp help match the open functions of an N64 game
published on decompile.wtf, with their own copy of the ROM and their own agent (Claude Code, Codex, any MCP
client). It is a subcommand of the gateway binary (`gateway/src/contrib.rs`), so it is one download with no Python.

## Setup

```bash
decomp-mcp-gateway match setup GAME_ID     # GAME_ID: the ROM's SHA-1, as the site's "Help match" box shows it
decomp-mcp-gateway match start             # starts Claude Code (or Codex) here, told to match functions
```

- **The ROM.** Without `--rom PATH`, setup looks for it: in `~/Downloads`, `~/Documents`, `~/Desktop`, `~/ROMs`,
  `~/roms`, `~/Games` and the emulators' folders (`~/Library/Application Support/{OpenEmu,Ares,mupen64plus,simple64}`,
  `~/.local/share/{mupen64plus,ares,RMG,simple64}`, `~/.config/{mupen64plus,RMG}`), four folders deep, files of 4 to
  128 MiB ending .z64, .n64, .v64, .rom or .bin, and the same inside .zip files (read in memory; a ROM found in a zip
  is kept as `~/.decomp-match/roms/<id>.z64`). Each is put in .z64 byte order and hashed with SHA-1: that names the
  game on the site, as the app names it. Without a game id, the first ROM the site has work for is used.
- **Sign-in** uses GitHub's device flow, like the app's Publish: setup opens https://github.com/login/device in the
  browser and puts the code on the clipboard (pbcopy, wl-copy or xclip), and prints both. No GitHub scope is asked
  for and GitHub's token isn't kept; the site's own session is saved in `~/.decomp-match/config.json` (mode 0600).
  `--token T` uses a session you already have; `--no-sign-in` skips it (you can look and score, not claim or
  submit). `match signout` ends the session.
- **Compilers** download in the background (`match fetch-compilers`, logged to `~/.decomp-match/fetch.log`, one
  installer at a time through `fetch.lock`); a compile that needs one that isn't there yet waits for it or installs
  it, and says the first compile took longer. They come from `src/decompnet/toolchains.toml` (built into the
  binary), each part checked against its pinned SHA-256 before it is unpacked, under
  `$DECOMP_MATCH_HOME/toolchains/<id>` (default `~/.decomp-match`). Proprietary compilers (IDO) are installed only
  after `--accept-license`, which the config remembers. On Apple Silicon, a compiler whose arm64 parts are built
  from source (KMC GCC) uses its Intel Mac release through Rosetta.
- **The agents.** Setup copies itself to `~/.local/bin/decomp-mcp-gateway` (a path that stays) and registers
  `decomp-mcp-gateway match serve` with every agent installed: Claude Code (`claude mcp add --scope user`, replacing
  an older entry), Codex (`[mcp_servers.decomp-match]` in `~/.codex/config.toml`), Cursor (`~/.cursor/mcp.json`) and
  opencode (`~/.config/opencode/opencode.json`), each only when its folder exists and only once. `--no-register`
  skips this and prints the line to add it yourself.
- `match start [--agent claude|codex]` (or `setup --start`) starts the agent in the current folder with the prompt
  to claim, match and submit functions. `--site URL` points at another copy of the site (default
  https://decompile.wtf).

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
