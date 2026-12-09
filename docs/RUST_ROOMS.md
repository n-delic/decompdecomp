# Rooms in Rust: inventory, decisions and staging

Rooms (`src/decompnet/app/collab.py`, `room_matches.py`, `engine/rooms.py`, `routes/rooms.py`, `room_reconcile.py`, `forkroom.py`,
`room_browser.py`, `deep_room.py`, `room_membership.py`) let friends who each own the same game decompile it together. About 3,800
lines of Python. This document says what a Rust version has to reproduce, what was done first and why the rest was not.

## What a room is on the wire

The host's app serves a separate small HTTP app (`host_app`) through a tunnel; a guest's `Link` talks to it. Nothing from the game
travels: no ROM bytes, no assembly. The host re-compiles every exact candidate it accepts against its own copy.

- **Addressing:** `?room=<slug>` or header `x-room`; a host with one room answers the bare address. A closed room answers 400
  "this room is closed".
- **Auth:** `Authorization: Bearer dn_<token>` (`"dn_" + secrets.token_urlsafe(24)`, stored hashed with `hash_token`); `hello` and `join`
  are unauthenticated and need a valid invite code (`Room.invite_ok`). A member who was not let in (`approve` on) or was removed gets
  the `WAITING` / `NOT_MEMBER` answers.
- **Names:** `^[A-Za-z0-9_-]{1,24}$`; a taken name gets a number. The same game is checked by SHA-1 on both sides at join.
- **Limits:** request bodies at most 2 MiB (`MAX_BODY`), read as a stream and refused when over.
- **Errors:** a refusal is HTTP 400 `{"error": text}` (the guest raises `Refused`); HTTP 408, 429 and 5xx are transient (the guest keeps
  the work and retries); an unreachable host is "the room's host isn't reachable right now". `Cache-Control: no-store` on every answer.
- **Timeouts (guest):** 60 s (15 s connect) by default; 5 s (3 s connect) for `claim`, `release`, `best` and `leave`; 600 s for a git bundle.

Routes (all `/collab/...`): `hello` (GET), `join` (POST), `state` (GET: cursors `e` events, `a` attempts, `v` context version, `fresh`),
`whoami` (GET), `reconcile`, `claim`, `attempt`, `best`, `release`, `context`, `rename`, `split`, `note`, `leave`, `edit` and `split_file`
(git projects only), `bundle` (GET, git projects), plus the browser routes of `room_browser.py`. `state` carries work product only:
events, matched sources, best sources, symbols, function layout, context headers, notes, claims, members, the compiler settings.

There is no explicit protocol version: host and guest may run different releases, so every change has been additive (a key a guest
does not know is ignored, a missing optional key has a default; see `claim`'s `why`, `claim_token`, `max_insns`, `selection`).

## Who needs what

The guest side (`Link`) is consulted by `RomNetwork` for every collaborative action and applies the host's work into the local
project database (`sync`, `apply`, `_apply_fork`, saved-progress queues, offline queues). It is coupled to `RomNetwork` and the
project database through dozens of methods.

The host side calls straight into the app's `Network` layer: `claim_row` (strategy, size caps, selections), attempt verification
(`room_matches.verify`: compile on the host's ROM, evidence packet checks), `apply_reported_best` with its `before_record` guard,
`release_receipts.transport_release`, `knowledge.share` (two models' agreement), `add_note`, `edit_context`, `rename_symbol`,
`split_function`, `forks.attempt/edit_file/split_file`, the `claims` and `events` and `agents` tables, membership approval.

## Decision: what was done and what was not

**Stage 1, done: the Rust deep-permute child searches ROM-mode room projects with the native Rust judge**, on by default
(`DECOMP_RUST_ROOMS=off` keeps rooms on the Python search; `DECOMP_RUST_ROOM_JUDGE=off` keeps rooms on the app's judge).
It has not yet been run through a real tunnel against a host on another release.

The child never talks to the host. Options were (a) a Rust `Link` client inside the child or (b) route every verdict that matters
to a room through code that already holds the link. (b) was chosen:
- **Misses** (`score >= best` or compile failures) are judged natively in Rust (`deep_judge.rs`, with `prelude.i`, `direct_steps`,
  `cc1 | as`, `context_trim`, in-process `sn64`, and 8× batch compilation; local advisory records and miss cache stay local via
  `--records-scope` / `--trial-scope`), and pre-search profile checks / draft screening (`native_profile_judge`, `native_draft_judge`)
  likewise take only misses natively.
- **Improvements (`0 < score < best`) and exact matches (`score == 0`)** NEVER commit natively in rooms: `rust_permuter.py` omits
  `--improvement-agent` whenever `slug in net.links`, and `gateway/src/deep_permute.rs` only enables native improvement commits when
  `--improvement-agent` is supplied. Every improving or exact candidate (and any declined candidate) therefore routes through
  `HostJudge` (inside `deep-lanes`, reusing `RomNetwork` with its link) or `deep_judge_worker --room` (standalone `deep-permute`
  fallback, opening the project's link without sync threads via `attach_room`), so `Search._score` takes the exact room branch it
  takes in the app: `deep_room.submit` for an exact candidate (the host verifies it on its own ROM) and `deep_room.best` for an
  improvement (queued in the project's database, sent now, retried by the app's own link when the host is away).
The same Python code decides what the host hears, so the two engines cannot diverge, and the wire protocol is untouched. The
supervisor posts the turn's note (`/collab/note`) exactly as the Python search does, and does not send a match a second time.
A project whose link is incomplete is an error, never a silent local-only search. Git-source rooms (`forkroom`, project mode) stay
declined from the native judge and remain in Python.

**Not done: a Rust `Link` library.** The only caller that needed one was the deep-permute child, and (b) removes that need. A
standalone Rust guest would have to apply the host's state into the local project database, which means reimplementing the parts of
`RomNetwork` that `Link.apply` calls. It becomes worthwhile when the guest side of the app moves to Rust, not before.

**Not done: the Rust host (`host_app`).** Every handler delegates to the `Network` layer listed above. A Rust host would either
call back into Python for each route (no gain, a second protocol surface to secure) or first need Rust versions of claims, attempt
verification, best-score application, release receipts, knowledge sharing, notes and the events/membership tables. That is the port of
the `Network` layer itself, a project of its own (the gateway's `hosted.rs` is a different, much smaller feature: it has its own
tables and never compiles). Landing a host that diverges from the Python semantics would let a room's matches mean different things
on different hosts, which the design forbids. Reconcile, matches, forkroom, membership and the browser pieces depend on the same layer
and were not started.

## Security properties kept (and where they are tested)

- Native improvements are never committed directly from Rust on room projects (`--improvement-agent` is omitted for linked
  projects and `deep_permute.rs` requires it), so every improvement (`0 < score < best`) and exact match (`score == 0`) routes
  through `HostJudge` / `deep_judge_worker --room` to `deep_room.best` and `deep_room.submit`
  (`tests/test_rust_rooms.py::test_room_native_judge_omits_improvement_agent_and_routes_improvements_and_matches_to_host`).
- A match is only ever counted when the host verified it on its own ROM: the worker sends the exact candidate through
  `room_matches.send`, never a score (`tests/test_rust_rooms.py::test_the_worker_link_reaches_the_host_with_a_match`).
- The child cannot make a match count: with a link the supervisor does not re-submit it, it waits for the host's confirmation
  (`test_a_match_is_left_to_the_host_not_sent_twice`).
- Tokens, invite codes, body limits and member identity stay in the Python host, which is unchanged.
- No ROM bytes or assembly cross the wire: the evidence packet carries digests (`room_matches.packet`), unchanged.
- Not verified here: behaviour through a real tunnel, a host and guest on different releases, and an away host mid-search
  (the queueing path is covered by `tests/test_deep_room_offline.py` for the Python search; the worker uses the same functions).

## Coverage

ROM-mode rooms (N64, PS1, PS2) can be searched by the Rust child with the switch on. Git-source rooms (GameCube/Wii, DS, PC and
forks of public decomps) keep the Python search. ROADMAP.md has the open items.
