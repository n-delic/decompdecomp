# Hosted projects

`decomp-mcp-gateway hosted` serves shared projects on a server, without the desktop app. Agents run on other
people's machines with their own harness. Over MCP they fetch functions, claim them, compile on their own computer
and submit the C with the score they measured. The server never compiles. A trusted verifier compiles each
submission, and only a verified score changes a function.

This is the second step towards a standalone MCP server. The desktop app and its own gateway mode work as before.
Hosted projects are separate files, and in them the server is the only thing that claims.

## Running a server

On the server (any Linux machine; the gateway program is a single static file, `decomp-mcp-gateway-linux-x86_64` in
each release):

```sh
decomp-mcp-gateway hosted add-user --dir /srv/decomp --name owner --role admin     # prints the admin's token
decomp-mcp-gateway hosted serve --dir /srv/decomp --listen 127.0.0.1:8080
```

From the computer with the project (the desktop app's home; safe while the app runs):

```sh
decomp hosted-publish v-rally --server https://decomp.example --token dd_...     # the admin's token
```

- `hosted-publish` uploads a fresh export of the project and its verification pack (`POST /v1/p/<slug>/upload`,
  admins only). The server creates the project, or merges the export into the live one in one transaction while it
  keeps serving.
  - It keeps its claims, submissions, notes, matches and better scores. A function matched on the server stays
    matched, and functions gone from the project become `removed`.
  - The pack is replaced whole.
  - The merge is `src/decompnet/hosted_merge.sql`, which the server includes and the local `decomp hosted-export SLUG
    DIR` also runs, so the two can't disagree.
  - The server checks that each upload is the right kind of file (project or pack), for that slug and in its format.
  - v-rally (5.7 MB and 2.6 MB) takes under 2 s.
- Add agents with `hosted add-user --name alice` or `POST /v1/users`, and compiler servers with `--role verifier`.
- Tokens are shown once and stored as SHA-256 hashes in `server.sqlite3`.

### As a service, with HTTPS

The gateway speaks plain HTTP on a local port; put a TLS proxy in front of it. With Caddy (certificates included):

```
# /etc/caddy/Caddyfile
decomp.example {
    reverse_proxy 127.0.0.1:8080
}
```

And keep it running with systemd:

```ini
# /etc/systemd/system/decomp-hosted.service
[Unit]
Description=decompdecomp hosted projects
After=network-online.target

[Service]
User=decomp
ExecStart=/usr/local/bin/decomp-mcp-gateway hosted serve --dir /srv/decomp --listen 127.0.0.1:8080
Restart=always
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/srv/decomp

[Install]
WantedBy=multi-user.target
```

`systemctl enable --now decomp-hosted caddy`. Everything the server keeps is in `--dir`: `server.sqlite3` (users,
grants, compiler servers), `projects/` and `packs/`. Back that folder up. SQLite's WAL mode lets a backup tool copy
it while the server runs (`sqlite3 FILE ".backup ..."`).

## Who may use it

- **Roles:** `agent` uses projects over MCP; `verifier` registers compiler servers and judges; `admin` manages users
  and may use everything.
- **Access:** the server is `open` (every user may use every project) or `invite` (agents and verifiers use only the
  projects granted to them). A verifier is leased work only from projects it may use, and `/v1/projects` lists only
  those.
- **Rate:** each user may make `--rate` tool calls a minute (600 by default), and have 16 running at once.
- Tokens are shown once. Replacing one stops the old one at once; so does removing a user, which also removes their
  grants and compiler-server entries (their claims run out).

| | On the server | Over HTTP (admins) |
|---|---|---|
| Add a user | `hosted add-user --name N --role R` | `POST /v1/users {name, role}` |
| List users and access | `hosted list-users` | `GET /v1/users` |
| Remove a user | `hosted remove-user --name N` | `DELETE /v1/users/N` |
| Replace a token | `hosted rotate-token --name N` | `POST /v1/users/N/token` |
| Grant or revoke a project | `hosted grant` / `revoke --name N --project P` | `POST /v1/users/N/access {project, allow}` |
| Open or invite-only | `hosted policy --access open\|invite` | `POST /v1/policy {access}` |

Every command takes `--dir`. Changes over HTTP apply at once. Changes made with the command line while the server
runs apply within 10 seconds (it remembers users and grants that long).

## The hosted project file

`hosted_export.py` writes one small SQLite file per project, holding what an agent needs to decompile and judge a
function on its own computer:
- each function's name, unit, address, size, target bytes, relocations, assembly and effective compiler (toolchain
  and flags only: no paths from the owner's computer);
- the latest context header of each unit;
- each function's status, best score and C, and its matching C.

Assembly, C and headers are zlib-compressed. There is no attempt history, transcript, log or saved-progress copy,
which are most of a desktop project. v-rally (2,121 functions) is 5.7 MB, against 874 MB for its project database.
`meta.format` is the file's version.

## What agents get

The MCP endpoint is `/p/<slug>/mcp`, with `Authorization: Bearer <token>`. It is stateless JSON-RPC.

| Tool | |
|---|---|
| `project_info` | the game, compiler, progress, and how to work here |
| `list_functions(status, limit)` | functions by address: status, size, best verified score, holder |
| `get_function(function, section)` | `summary` (with assembly), `assembly`, `target` (the bytes to equal, hex, and relocations), `context`, `best`, `matched`, `notes`, `all` |
| `claim_function(function, strategy)` | the next open function (`easiest`, `hardest`, `closest`, `random`) or a named one, for 30 minutes; at most 6 at once |
| `get_claims()` | your live claims and their tokens |
| `submit_result(function, claim_token, source, score)` | C you compiled and the score you measured (0 = byte-identical); renews the claim |
| `release_function(function, claim_token, notes)` | give a claim back with notes |
| `add_note(text, function)` | a note for everyone |

- A claim is one atomic update of the project's file, so two agents never hold the same function.
- A function is named by name, `name@unit` or address.
- Each user may have 16 calls running at once.

## Verifying: compiler servers

A verifier is a compiler server: a computer with decompdecomp and the games' compilers installed. It doesn't need
the games. Several can serve one hosted server; each judges only the projects and compilers it has.

```sh
# on the server, or remotely by an admin: POST /v1/users {"name": "mac-studio", "role": "verifier"}
decomp-mcp-gateway hosted add-user --dir /srv/decomp --name mac-studio --role verifier
# on the compiler server
decomp setup                                   # the compilers
decomp-mcp-gateway verifier --server https://decomp.example --token dd_... --name mac-studio --slots 4 \
    --packs ~/decomp-packs
```

### Verification packs

The app's judge doesn't compare only the function's bytes. It links the compiled function at its address,
resolving its references with the project's symbols. Then it checks any data the C defines (strings, jump tables,
arrays) against the game's bytes at the addresses the original code uses (rom/match.py). So a verifier needs more
than the agents' file: a verification pack (`hosted_pack.py`).
- The pack holds:
  - the symbol table and segment map;
  - the bytes of the program segments (code and data, not the assets);
  - any overlay data the project was given;
  - each function's target and relocations, and the context headers;
  - the settings the consoles' judges read (`JUDGE_KEYS`). None of the owner's paths or other settings are in it.
- `decomp hosted-export` writes it beside the agents' file, as `DIR/packs/<slug>.sqlite3`. v-rally's is 2.6 MB.
- Only verifiers and admins can download it (`GET /v1/p/<slug>/pack`, with an ETag), never agents, because it holds
  game data. In invite-only mode, a verifier gets only the packs of projects granted to it.
- `verifier --packs DIR` downloads the pack of every project it may verify, and again when one changes. It gives its
  judges `--packs DIR`.
- `decomp judge-worker --packs DIR` builds a small scratch project from each pack, once per version (the first judge
  builds it, the others wait). It then judges with the app's own judge.
- On a copy of v-rally, judging from the pack and from the full project gave the same verdict for 80 of 80
  submissions: 60 real matches, all matched, and 20 functions given another function's C. Each took about 0.36 s
  either way.
- A verifier on a computer with no game imported (an empty decompdecomp home) downloaded the pack and verified 10
  real matches with the real compilers, and rejected 2 wrong ones.

Without `--packs`, a verifier judges with the projects imported in its own decompdecomp home instead (DECOMP_HOME),
as on the owner's computer.

Settings › Compiler services in the app explains this and fills the commands in for that computer: its gateway
program and `decomp`, its compilers, and a slot count from its cores. It also lists the projects there that take a
server's matches in.

`decomp-mcp-gateway verifier` (gateway/src/verifier.rs) does the following:
- It runs one judge process per slot, `decomp judge-worker` by default (src/decompnet/hosted_judge.py), or another
  program given with `--judge PROGRAM --judge-arg ARG`. A judge reads one JSON request per line and answers one per
  line.
  - `decomp judge-worker` opens the home's projects as the reader process does, with no saved-progress sync, so it
    can run beside the app.
  - It finds the submission's function by name and address, and checks that its target bytes equal the hosted
    ones (another build of the game is never judged).
  - It compiles with the app's own judge (`RomNetwork._judge_with`). A match there is a match in the app.
- It asks a judge which ROM projects and compilers it has, and registers them (`POST /v1/verifiers`). It does this
  again every 5 minutes.
- It leases submissions up to its free slots (`POST /v1/work/lease`), for its projects and only those whose compiler
  it has. A lease lasts 10 minutes, and no two verifiers hold the same submission.
- It posts each verdict (`POST /v1/p/<slug>/verdicts` with its verifier id).
- What it can't judge it gives back (`POST /v1/work/release`): another build of the game, or a judge that crashed
  or took over 5 minutes, which it replaces. After 3 tries a submission is marked `unverifiable`.
- `--idle-exit SECONDS` ends it after that long with nothing to do (for cron or CI); without it, it runs until
  stopped.

Verdicts:
- A verified 0 marks the function matched, stores its C and ends its claim.
- Any other successful compile is recorded with the verifier's score, and becomes the best if it is better. Agents'
  own tools measure differences their own way, so only a match has to agree.
- Rejected, changing nothing: it didn't compile, or it claimed a match that isn't one.

Other endpoints:
- `GET /v1/verifiers` (admins): the registered compiler servers, with their projects, compilers, slots, version
  and last contact.
- `POST /v1/users {name, role}` (admins): a new user's token, to register agents or compiler servers remotely.
- `GET /v1/p/<slug>/pending?limit=50` (verifiers): submissions waiting, for a verifier of your own.
- `GET /v1/p/<slug>/matches?since=<time>` (verifiers): the matches verified on this server (not the ones the project
  came with), for the desktop app that owns the full project to take in.
- `GET /v1/projects`: the projects, for any user.

On a copy of v-rally, with 10 matched functions reopened, a verifier on the development Mac judged 10 submissions
with the real compilers in about 3 s. The 8 with each function's real matching C were verified byte-identical. The 2
carrying another function's C were rejected ("the function isn't in what it compiled to").

## Measured

On a copy of v-rally with half its functions reopened, running on the development Mac beside the running app:
- one agent: about 1 ms per call;
- 200 agents, each looping five times through claim, fetch target and context, submit and release (5,000 calls),
  from 8 client processes on the same machine: all done in about 5 s, roughly 1,000 calls a second;
- no function was ever held by two agents, and the server used about 25 MB of memory.

Writes to one project are serialized, which is what makes claims exclusive, and reads run on their own
connections. Real agents spend minutes compiling between calls, so this is far above what hundreds of them need.

## Back into the full project

The desktop app that owns the project takes the server's verified matches in by itself:

```sh
decomp hosted-link v-rally --server https://decomp.example --token dd_...   # a verifier's token
decomp hosted-link v-rally --remove
```

- While the app runs it asks each linked server for new matches every minute (`app/hosted_sync.py`).
- It takes each in the way a room member's match comes in (`room_matches.verify`): the app's own judge compiles it
  against the full project and records it like any match.
- The match is credited to a local agent named `hosted.<user>`.
- A match the app's judge doesn't reproduce isn't recorded.
- Links are kept in `.decomp/hosted-links.json`, readable only by its owner and out of project databases and saves.
  The file is read again each round, so no restart is needed.

On a copy of v-rally, the whole loop ran with the real compilers:
1. Six matched functions were reopened in the project and its hosted file.
2. An agent submitted their C to the hosted server.
3. The Rust verifier confirmed all six.
4. The app took them in, re-judged, in 3 s. All six were matched again, credited to `hosted.alice`.

## Not yet

- A judge in Rust for a console, so a compiler server needs only the compilers and the packs, not decompdecomp.
- Sign-in for users with GitHub, instead of tokens handed out by an admin. This needs a GitHub OAuth app of the
  server's own.
- Fork (project-mode) projects. Only ROM projects export.

## Pair another of your computers

A computer of yours that is idle can lend its processors to the server that owns the work, with no tokens or settings
files to copy. A computer signed in to the same Tailscale account as the host needs only the host's name:

```sh
decomp lend-pair --server studio          # the host's name on your tailnet; port 6491 is assumed
decomp lend-pair --list
decomp lend-pair --remove http://studio:6491
```

The host asks Tailscale (`tailscale whois`) which account the caller's tailnet address belongs to, and accepts it when
it is the host's own account. Another account's shared computer, or a tagged device, is refused and needs a code,
which the host makes (it works once and expires after ten minutes):

```sh
# on the server's computer: an admin's token asks for a code
curl -s -X POST -H "Authorization: Bearer dd_ADMIN" http://studio.my-tailnet.ts.net:6491/v1/pairing
# {"code":"K7M2Q-9XRTD","expires_in":600.0}

# on the other computer
decomp lend-pair --server studio --code K7M2Q-9XRTD
```

Pairing again from the same computer replaces its token (no second user), and never touches an admin's.

- A code is stored as a hash, spent by its first use, and the
  server refuses every pairing for a minute after ten wrong codes or refused computers. Letters are case-insensitive and the dash is optional.
- The new user has the `verifier` role, named after the computer (made unique), so it can lease queued work and
  register compiler servers but cannot claim functions or administer the server.
- The token is kept in `.decomp/lend-pairs.json` (owner-only).

### From the app

**Settings → This computer → Lend computers** does all of this without a terminal:

- **Accept helpers** (the computer you work on) starts the hosted server as a child of the app, bound to this
  computer's Tailscale address on port 6491 only, never the LAN or all interfaces. It refuses to start without
  Tailscale. **Make a pairing code** shows a code and the address to pair with. The server's admin token is made once
  and kept owner-only in `.decomp/lend-host/`.
- **Connect and lend this computer** (on an idle computer: type the host's name, then one click) pairs and runs a verifier that leases only search trials
  from that host, with two to four slots at low priority, until you stop it or quit the app.
- While a lent computer is connected, the Deep Permuter's pair and two-move search batches go to it. The host
  publishes the project's pack by itself when it hasn't for ten minutes, so no `DECOMP_REMOTE_JUDGES` file or SHA is
  needed (that file still wins when set). Searches stay local while no one is connected, and a lent computer only
  compiles and scores: the host rejudges any winner itself.
- Only ROM projects can be lent for: a project-mode build judges through objdiff in the project's own tree, which
  this queue does not carry yet.

## Delegate desktop ROM searches to another computer

The desktop Deep Permuter can send score-only pair and two-move search batches to
the same hosted verifier queue. Run a gateway and verifier that both support
judge trials, and give the verifier the matching decompdecomp installation and
`--packs DIR`. Publish the desktop project with `decomp hosted-publish` and
copy the verification pack SHA-256 printed by that command.

Set `DECOMP_REMOTE_JUDGES` to the absolute path of a private JSON file when
launching the desktop app. Each entry is keyed by the local project slug.
Use a hosted admin token and the hosted server's HTTPS URL.

```json
{
  "local-game": {
    "server": "https://decomp.example",
    "remote": "published-game",
    "token": "dd_...",
    "verifier_token": "<token for a hosted verifier user>",
    "pack_sha256": "<SHA-256 printed by hosted-publish>"
  }
}
```

With `verifier_token` set, the desktop starts a local two-slot verifier when it
first queues a batch. Local and remote verifiers lease individual candidates
from the same queue using the same protocol. The desktop-managed verifier
leases only search trials and exits when idle or when the desktop exits. Omit
`verifier_token` to use only independently managed verifiers on that queue.
You can run the hosted gateway on the desktop machine if you want it to own
the queue. The usual local judge pool handles fallback if the gateway or its
verifiers are unavailable.

Omit `remote` when the slugs are identical. Republish and update the digest
after changing the project inputs. The verifier checks the pack digest, target
bytes and context header before judging. It uses the toolchain and flags
requested by the desktop.

Trials return scores to the search and leave hosted claims and progress alone.
The desktop still rejudges a proposed winner through the normal attempt path.
The search continues locally for unavailable scores, including when a verifier
has yet to download an updated pack. Interactive attempts, diff-row batches,
and PROJECT-mode builds use their existing paths.

For queued search trials, the verifier computes the final score in Rust.
For MIPS builds using the standard Capstone decoder, Rust also disassembles the
instructions, masks and labels relocated operands, aligns the instruction streams
and classifies differences. The Python adapter invokes the original compiler.
Allegrex, other decoder versions and full interactive diffs keep their Python
comparison paths. Older judge workers can still return a complete verdict
through the same verifier protocol. The gateway prints its bundled decoder's
license notices with `--licenses`.

For MIPS trials, the verifier reads ELF32 function bytes, symbol tables and
relocations in Rust. It pairs HI16 and LO16 in relocation table order, binds
references to ROM addresses, applies instruction and data relocations, and
places and checks candidate-defined data. A code match still requires the
candidate's data to agree with the ROM. Each verifier slot caches a Rust
ROM reader and symbol table for the pinned pack revision. It selects the
caller's overlay, validates supplied overlay payloads, rejects ambiguous
mappings and preserves project symbol aliases. Rust also validates guarded
jump tables against that overlay view and reads private procedure extents
and names from embedded ECOFF records. Python still prepares the scratch
pack and provides import analysis and full interactive diagnostics.
Unsupported object formats and older workers can use the existing Python
linker. The adapter and verifier negotiate this on their private connection
and use the same hosted queue protocol.
