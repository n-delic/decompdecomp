"""The coordination core under the app's engine (app/engine): who works on what, what counts as a match, and what
everyone has learned.

Every public method here is one agent-facing action. They return plain text because the consumer is an LLM reading
a tool result.
"""

from __future__ import annotations

import collections
import contextvars
import functools
import hashlib
import json
import logging
import re
import secrets
import threading
import time
import uuid
import weakref
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import agent_notes, agents, claim_routing, routing_experiment, scoring, steering
from .candidate_work import trial
from .compiler import compile_source
from .elfobj import FunctionObj, Reloc, extract_function
from .project import compiler_config, compiler_for, settings
from .release_receipts import operation as release_operation
from .request_timing import build as timed_build
from .store import Store

CLAIM_TTL = 30 * 60
# A function an agent just released goes to the back of the queue for this long, for every agent: the next one
# starts on something fresh instead of passing the same function back and forth. Asked for by name, it comes at once.
# For agents of the released one's model family it stays at the back until the shared header or the compiler changes
# (see model_family): only 5.5% of released functions ever matched later, and another try by the same model mostly
# fails the same way.
RELEASE_COOLDOWN = 15 * 60
# The family of a helper's model, from its name (app/agents.py helper_name: kind-model-n): its agent's, when the
# agent runs one maker's models (agents.FAMILIES: Claude Code Anthropic's, Codex OpenAI's, Antigravity Google's),
# else the model the name says (opencode and API helpers).
MODEL_FAMILIES = {"opus": "claude", "sonnet": "claude", "haiku": "claude", "fable": "claude", "o3": "gpt", "o4": "gpt"}
# When compile_and_diff tells an agent to move on: after this many compiles in a row that didn't beat its best score,
# by the function's size (the first number of instructions it's under). Functions that match mostly do in the first
# few compiles (up to 20 instructions: 43%, 29%, 17%, 11% of the first four compiles matched, October 2026), so small
# ones get few; big ones get more, as long as the score keeps falling.
STALL_BUDGET = ((32, 3), (64, 4), (128, 6), (256, 8))
STALL_BUDGET_BIGGEST = 10
LARGE_PLATEAU_BUDGET = 4
# A near-match (its best score at most NEAR_MATCH_SCORE: a few register or order rows left) gets at least
# NEAR_MATCH_BUDGET compiles. Functions a person matched by hand in under 22 compiles had sat with helpers for 300-440
# attempts at scores 10-15, each helper told to move on after 3-6 compiles and handing over the same dead ends:
# the last rows need several individually neutral edits combined, which a short budget never lets anyone reach.
NEAR_MATCH_SCORE = 50
NEAR_MATCH_BUDGET = 20
STALL_LOOKBACK = 16  # compiles stall_note reads back: more than the biggest budget
# The game's own code (an SQL condition on `functions`): not what the project sets aside as library code, middleware
# or the C runtime (config/<version>/set_aside.json, objdiff.game_measures; while its scope is the game's own code).
# (meta's set_aside, as store.py's triggers copy it: the counts' index holds it)
GAME_CODE = "aside_mark IS NULL"
# Set aside, for either reason (an SQL condition on `functions`): no C makes it (status asm: hand-written assembly, a
# piece of a function, agents' verdict) or it isn't the game's own (GAME_CODE). Every count takes it off the total
# and off what matched, so a matched library function doesn't count either.
SET_ASIDE = f"(status = 'asm' OR NOT ({GAME_CODE}))"
# The counts a project's page and the project list show (functions, matched, bytes, set aside), as SQL columns
PROGRESS_COLUMNS = (
    "COUNT(*) AS total, SUM(status='matched' AND NOT {a}) AS matched, SUM(size) AS bytes, "
    "SUM(CASE WHEN status='matched' AND NOT {a} THEN size ELSE 0 END) AS matched_bytes, SUM({a}) AS set_aside, "
    "SUM(CASE WHEN {a} THEN size ELSE 0 END) AS set_aside_bytes").format(a=SET_ASIDE)
# The functions still in the game's build: not one a measure found gone (a piece joined to its function, kept for its
# attempts and notes; ForkEngine.sync marks it), which the map and every count leave out (meta's gone, copied too)
IN_BUILD = "gone_mark IS NULL"
TRIED_ROWS = 8  # rows of the brief's "already tried at this best" table (tried_at_best)
BRIEF_NOTES = 8  # the newest notes on a function its brief shows
REPEATS_KEPT = 4096  # compile results kept in memory for repeat_of
MAX_LAST_DIFFS = 512  # recent (agent, function) diff tables kept for last_diff
MAX_FUNCTION_OWNERS = 65_536  # function_id -> project_id lookup cache
# events after which earlier compile results don't stand for a repeat (bump_generation): a header, a source file, a
# name, the compiler, the project's files changed
GENERATION_EVENTS = frozenset({"context", "source", "rename", "compiler", "split", "files", "sync", "link", "import",
                               "fork", "collab"})
NOTE_CHARS = 4000  # a note longer than this is cut: notes are for findings, not code dumps
NOTES_FOUND = 20  # search_notes' answer at most
# The agent that released a function doesn't get it back automatically for this long, or until its run ends (the
# app writes a 'freed' event when one of its helpers stops). It used to be kept off every function it ever
# released: helper identities are reused by name across runs (claude-haiku-1..8), so on a demo fork four Haiku helpers
# found "nothing left to claim" among exactly the ten functions their names gave up on in earlier runs, while a new
# Opus helper claimed at once. After that the function still comes to it last.
SELF_RELEASE_WINDOW = RELEASE_COOLDOWN
MACHINE_AGENTS = ("autopilot", "permuter", "deep-permuter")  # decompdecomp's own workers: their claims never mean "given up on"
NON_MODEL_AGENTS = (*MACHINE_AGENTS, "you")
# (the deep permuter, the user's long search of one function, is a worker of its own, not "permuter": sharing that
# identity let it renew or let go of the automatic permuter's claim on the same function, and a claim by one looked
# like its own to the other, #244)
MACHINE_AGENT_IDS = f"SELECT id FROM agents WHERE name IN ({', '.join('?' * len(MACHINE_AGENTS))})"
# "No C makes this" (release_function's not_c): on a DS game five to seven agents in turn took each piece of another
# function, found it couldn't be C and gave it back, saying so in a note that changed nothing. Once this many agents,
# of this many models (one model's blind spot isn't proof), say so, it's set aside: no one is handed it again, and
# the user can give it back (reopen).
NOT_C_AGENTS, NOT_C_MODELS = 3, 2
# The same verdict in agents' notes, from before release_function took one (Network.not_c_from_notes): words that say
# no C at all makes the code. Not a note about compiler flags: "flag-blocked" code may match with other flags.
# On every project of a user (October 2026) no function later matched had three agents' notes saying so.
NOT_C_NOTE = re.compile(
    r"\bany\s+(standalone\s+|plain\s+|valid\s+)?C\b[^.;:]{0,40}?\b(can|could|will|would)\s*(not|n't)\s*"
    r"(produce|emit|express|generate|make|reproduce|compile to|match)"
    r"|\bno\s+(standalone\s+|plain\s+|valid\s+)?C\b[^.;:]{0,40}?\b((can|could|will|would)\s+)?"
    r"(produces?|emits?|express(es)?|generates?|makes?|reproduces?|compiles? to|match(es)?)\b"
    r"|not\s+(expressible|producible|writable|writeable|reproducible|representable|reachable)\s+(in|as|from|with)\s+"
    r"(plain\s+|standalone\s+)?C\b|not\s+C-(expressible|producible|writable|reproducible)"
    r"|cannot\s+be\s+(written|expressed|produced|reproduced|represented)\s+(in|as|from)\s+(plain\s+|standalone\s+)?C\b"
    r"|hand-?written\s+(\w+\s+){0,2}(asm|assembly)|(not|isn't)\s+a\s+(real|standalone|callable)\s+function"
    r"|unmatchable\s+(standalone|in\s+C|from\s+C|as\s+C)", re.I)
# (a CPU's condition flags are no compiler's: "reuses the flags of the cmp" is why some code is hand-written)
FLAG_NOTE = re.compile(r"flag-blocked|\b(compiler|compiler's|project|project's|build|game's|its own|other|different|"
                       r"right|wrong|these|those|default)\s+flags\b|flags?\s+(search|blocked)|-O[0-3s]\b|-framepointer|"
                       r"-mips\d|try_compiler|search_flags|compiler range", re.I)

def assembly_blocker(why):
    """Tool/compiler limitations do not establish that a target was handwritten assembly."""
    if FLAG_NOTE.search(why):
        return 'Compiler/build settings need review; unsuitable flags are not proof that no C exists.'
    extension = re.search(r'asm|extension|builtin|register|return.address|\$31|\$ra',why,re.I)
    rejected = re.search(r'unsupported|not supported|reject|forbid|disallow|tool(?:ing)?.{0,30}restrict',why,re.I)
    return_address = re.search(r'__builtin_return_address|return.address',why,re.I)
    if extension and (rejected or return_address):
        return 'Compiler-extension or return-address support needs review; a tooling restriction is not proof of handwritten assembly.'
    return None


# Reserve difficult claims where comparable starting candidates support a preference (claim_routing.py).
ESCALATE_AFTER = 3
# Twins first (see app/twins.py): a function whose code the game has more than once (boost: how many more times)
# and isn't too big or given up on, best value per instruction first; its twins (boost -1) last, as they match for
# free once it does.
TWIN_MAX_INSNS = 400  # a bigger function waits its turn by size, twins or not: one match of it takes long
TWIN_MAX_ABANDONS = 2  # agents gave it back this often: it's hard, twins or not
# value per instruction: the copies a match brings, over the size; SQL divides integers, so it's scaled up, and a few
# instructions are added so a two-instruction twin doesn't beat a real function with many copies
TWIN_VALUE_SCALE, TWIN_SIZE_FLOOR = 64, 16
# The value orders only the twins that come first: one given up on waits by size like any other function. Counted for
# every twin, it put twins given up on ahead of every untried function: overnight on a game, eight agents passed 41
# two-instruction twins no C compiles to around, each one back after every RELEASE_COOLDOWN (1,025 turns, no match).
_TWIN_FIRST = f"(f.boost > 0 AND f.n_insns <= {TWIN_MAX_INSNS} AND f.abandons < {TWIN_MAX_ABANDONS})"
_TWINS = (f"{_TWIN_FIRST} DESC, "
          f"CASE WHEN {_TWIN_FIRST} THEN (f.boost + 1) * {TWIN_VALUE_SCALE} / (f.n_insns + {TWIN_SIZE_FLOOR}) ELSE 0 "
          f"END DESC, f.boost < 0, ")
# Where in the game a function is says much about its chances: on GTA San Andreas small functions matched 19-28% of
# the time in most of the game and 87% in one part of it; on Mario Kart 64 one part 19%, the rest 71-85% (October
# 2026). Mostly another compiler or flags built the bad parts. So among functions of about the same size, the one
# from the part where matches happen comes first (its share of tried functions matched, pulled towards the game's
# overall share while little there is tried), and a part that keeps failing comes after everything else: more
# agents won't fix a wrong compiler, the compiler map and range checks will.
REGION_BYTES = 0x40000  # one part of the game: 256 KB of code
REGION_PRIOR = 8  # tries' worth of the game's overall share, so a part judged on two functions isn't judged yet
FAILING_SHARE, FAILING_TRIED = 0.15, 20
SIZE_STEP = 64  # instructions: functions within one step are "about the same size"
FINISHING_MAX_INSNS = 400
FINISH_SIZE_STEP = 32  # the same for "finish", in finer steps: there the file closest to done decides within one
_REGION = (f"(SELECT vram / {REGION_BYTES} AS region, SUM(status = 'matched') AS won, "
           f"SUM(status = 'matched' OR attempts > 0) AS tried FROM functions WHERE project_id = :pid "
           f"AND status != 'asm' AND vram IS NOT NULL GROUP BY region)")
_SHARE = f"((COALESCE(r.won, 0) + {REGION_PRIOR} * :overall) / (COALESCE(r.tried, 0) + {REGION_PRIOR}))"
_FAILING = f"(COALESCE(r.tried, 0) >= {FAILING_TRIED} AND {_SHARE} < {FAILING_SHARE})"
# Prerequisites (release_function's `needs`, the waits table): a function an agent found needs another one first
# (a callee whose convention or body it depends on, a helper the original inlines) waits, claimed after everything
# else, until that one matches; the one it waits for is claimed first meanwhile; once it matches, the waiting one
# comes first, once (its row goes when it's claimed).
# (two functions waiting for each other don't wait: each one's convention came from the other, a caller and its
# callee in one file, and they match together in one batch compile, so the queue mustn't hold both back for good)
WAITING = ("SELECT w.function_id FROM waits w JOIN functions n ON n.id=w.needs_id WHERE n.status != 'matched' "
           "AND NOT EXISTS (SELECT 1 FROM waits w2 WHERE w2.function_id=w.needs_id AND w2.needs_id=w.function_id)")
READY = "SELECT w.function_id FROM waits w JOIN functions n ON n.id=w.needs_id WHERE n.status = 'matched'"
WANTED = "SELECT w.needs_id FROM waits w JOIN functions b ON b.id=w.function_id WHERE b.status = 'open'"
# (a failing part waits even for its twins: they'd fail the same way)
_EASIEST = (f"{_FAILING}, " + _TWINS + f"f.abandons > 0, (f.n_insns + {SIZE_STEP - 1}) / {SIZE_STEP} ASC, "
            f"{_SHARE} DESC, f.n_insns ASC")
STRATEGIES = {
    "no_compiling_c": "f.attempts ASC, f.n_insns ASC",
    "oldest_checked": "COALESCE((SELECT MAX(t.created_at) FROM attempts t WHERE t.function_id=f.id),0) ASC, f.id ASC",
    "least_tried": "f.attempts ASC, f.n_insns ASC",
    "easiest": _EASIEST,
    # what nobody gave up on, small first; among functions of about the same size, the files closest to done (a
    # file is linked into the game once all of it matches). Leftovers agents released again and again come last,
    # or a crowd of agents spends its time passing the hardest functions around.
    "finish": f"{_FAILING}, " + _TWINS + f"f.abandons ASC, (f.n_insns + {FINISH_SIZE_STEP - 1}) / {FINISH_SIZE_STEP} ASC, "
                       "(SELECT COUNT(*) FROM functions g WHERE "
                       "g.project_id=f.project_id AND g.unit=f.unit AND g.status='open') ASC, f.n_insns ASC",
    # near-misses, the ones given up on least first (else every agent resumes the same stuck one)
    "closest": "f.best_score IS NULL, f.abandons ASC, CAST(f.best_score AS REAL) / (f.n_insns * 100) ASC",
    "hardest": "f.n_insns DESC",
    # the lowest saved score first, absolute (fewest wrong bytes), not relative to size like closest: what a hand
    # matcher (the match-function skill) can finish soonest; given up on least breaks ties
    "nearest": "f.best_score IS NULL, f.best_score ASC, f.abandons ASC, f.n_insns ASC",
    "finishing": "f.best_score ASC, f.n_insns ASC, f.abandons ASC, f.id ASC",
    # a first pass over everything before polishing near misses: what nobody compiled yet, then easiest's order
    "untried": f"f.attempts > 0, {_EASIEST}",
    "random": "RANDOM()",
}
# What a project's owner can choose for the order helpers take functions in (its config's "claim_order"): each names
# the strategy it uses and the sentence agents read. Absent (""): the agent's own strategy, as before.
CLAIM_ORDERS = {
    "easiest": "smallest functions first",
    "hardest": "largest functions first",
    "closest": "functions closest to matching first",
    "untried": "functions nobody has tried yet first, then the smallest",
}


def same_source(fn, source: str) -> bool:
    """Whether `source` is the C the matched function already has (up to whitespace): a recheck, not a replacement."""
    return " ".join(source.split()) == " ".join((fn["matched_source"] or "").split())


class NetworkError(Exception):
    """An error meant to be shown to the agent as-is."""



def _no_better(scores: list[int | None], baseline: int | None = None, digests: list[str | None] | None = None) -> int:
    """How many of the last compiles in a row (oldest first in `scores`) didn't beat the best before them. With
    `digests` (each compile's diff_digest), a compile that ties the best with a diff not seen at that best counts as
    progress too: a different set of differing rows at the same score is a new place to stand, and near-matches are
    finished by combining such individually neutral edits (guide "near-match")."""
    best, since, seen = baseline, 0, set()
    for i, s in enumerate(scores):
        digest = digests[i] if digests is not None and i < len(digests) else None
        if s is not None and (best is None or s < best):
            best, since, seen = s, 0, {digest} if digest else set()
        elif s is not None and s == best and digest and digest not in seen:
            seen.add(digest)
            since = 0
        else:
            since += 1
    return since


def diff_digest(rows) -> str | None:
    """A short digest of a compile's differing rows (marker and candidate text), so two compiles at one score can be
    told apart: the same digest is the same diff."""
    bad = [(m, c) for m, _t, c in rows or () if m and m.strip()]
    if not bad:
        return None
    return hashlib.sha1(repr(bad).encode()).hexdigest()[:16]


# A note that says the function matches (written while a function that later stopped matching counted as matched,
# its best score 0): agents read it over the brief's real score and stopped
_SAYS_MATCHED = re.compile(r"already\s+(?:at\s+)?100\s*%|already\s+match(?:es|ed)\b|\b(?:is|was|now)\s+(?:100\s*%|"
                           r"matched\b|a\s+match\b)|100(?:\.0+)?\s*%\s*(?:match|identical)|\bscore\s+0(?![\d.])|✅\s*MATCH|"
                           r"byte[- ]identical|"
                           # "Matched 100% with plain C", "Matches 100% via compile_and_diff", "Compiles to 100% every
                           # time ... don't spend compiles on it": on an Xbox game a judge that misread units' objects
                           # gave score 0, and these sent later agents away from functions at 83-98%
                           r"\b(?:match(?:es|ed)?|compiles?\s+to)\s+(?:at\s+)?100\s*%", re.I)
_NEGATED = re.compile(r"\b(?:not|n't|never|no|without)\b[^.;]{0,24}$", re.I)


def says_matched(text: str) -> bool:
    """Whether a note (or a release's reason) says the function matches already."""
    return any(not _NEGATED.search(text[max(0, m.start() - 40):m.start()]) for m in _SAYS_MATCHED.finditer(text))


# A note that says little more than "already matches": on a function that doesn't, the brief leaves it out. Agents
# released 12 big open functions of a DS game, untried, on such notes ("Already 100% match on claim, no work needed"
# from a false 100% objdiff gave before #59), each one's note the next agent's reason.
ONLY_SAYS_MATCHED = 200


def stale_note(text: str, status: str) -> str:
    """A note as a brief shows it: one saying the function matches, on a function that doesn't, is marked out of
    date (the note itself stays as it was), so the brief's score is the number agents go by."""
    if status == "matched" or not says_matched(text):
        return text
    return ("[out of date: written when the function counted as matched; it doesn't match now, so go by the brief's "
            "current state] " + text)


# Notes about the setup rather than the function: a build that broke, an agent that stopped or couldn't sign in.
# In one project they took the brief's few note slots (108 "didn't build", 211 "Released because its agent
# stopped", one brief showing the same "didn't build" note twice) while the function's own findings fell off.
_INFRA_NOTE = re.compile(
    r"Released because its agent stopped|didn't build before this change|has to build again|"
    r"FAILED: build\.ninja|rebuilding 'build\.ninja'|subcommand failed|/bin/sh: \d+: \S+: not found|"
    r"nothing can compile|OAuth|Failed to authenticate|not logged in|session limit|usage limit|hit your \w* ?limit",
    re.I)
# A note saying the function can't get closer: true when it was written, until someone beats it (31 of 296 such
# notes in one project: "plain C plateaus here" at 68.3% on a function another agent took to 95.1%)
_CEILING = re.compile(r"plateau|ceiling|not reachable|unreachable|can'?t (?:get|reach|go|be matched|match)|cannot|"
                      r"impossible|dead[- ]end|capped|stuck at|won'?t match|best possible|no way to|maxed", re.I)
_NOTE_NEXT_STEP = re.compile(r'^\s*(?:untested )?next step:[^\n]*\S', re.I | re.M)
_PERCENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%")
_SCORE = re.compile(r"\bscore\s*(?:of\s*|=\s*|:\s*)?(\d+)\b", re.I)


def _superseded(text: str, best_score: int | None, best_percent: float | None) -> bool:
    """Whether an older note describes less than the function's best now: it says it can't get closer, or every
    score or match percentage it gives is worse than the best."""
    if _CEILING.search(text):
        return True
    pcts = [float(p) for p in _PERCENT.findall(text)]
    if best_percent is not None and pcts and max(pcts) < best_percent - 0.05:
        return True
    scores = [int(s) for s in _SCORE.findall(text)]
    return best_score is not None and bool(scores) and min(scores) > best_score


def brief_notes(rows, fn, best_at: float | None = None, best_text: str = "", show: int | None = None,
                when: bool = True, *, current_inputs: str | None = None) -> list[str]:
    """A function's notes as its brief lists them (rows newest first: text, created_at, name). Notes about the
    setup (_INFRA_NOTE) are left out, with a line saying how many; a note given word for word more than once is
    shown once; an older note that said it can't get closer, or described less than the best now (`best_text`,
    reached at `best_at`), is marked superseded and goes after the others, and so does a longer one saying a function
    that doesn't match matches (stale_note): on an Xbox game three of a function's six note slots held such notes
    while the finding that got it to 92% came after them. At most `show` (BRIEF_NOTES)."""
    show = BRIEF_NOTES if show is None else show
    best_score = fn["best_score"] if fn["status"] != "matched" else None
    best_percent = None
    if best_score is not None and fn["n_insns"]:
        best_percent = max(0.0, 100.0 * (1 - best_score / (fn["n_insns"] * 100)))
    infra, wrong, seen, fresh, stale = 0, 0, {}, [], []
    for n in rows:
        text = (n["text"] or "").strip()
        if _INFRA_NOTE.search(text):
            infra += 1
            continue
        if fn["status"] != "matched" and len(text) < ONLY_SAYS_MATCHED and says_matched(text):
            wrong += 1
            continue
        key = " ".join(text.split())
        if key in seen:
            seen[key][1] += 1
            continue
        changed_inputs = agent_notes.changed_inputs(current_inputs, n.get('handoff_inputs'))
        item = [n, 1, False, changed_inputs]
        seen[key] = item
        if changed_inputs or (fn["status"] != "matched" and says_matched(text)):
            stale.append(item)  # stale_note marks it below
        elif (best_at is not None and best_score is not None and (n["created_at"] or 0) < best_at
                and _superseded(text, best_score, best_percent)):
            item[2] = True
            stale.append(item)
        else:
            fresh.append(item)
    lines = []
    # Put actionable handoffs ahead of other notes tested against the same inputs.
    fresh.sort(key=lambda item: not _NOTE_NEXT_STEP.search(item[0]['text'] or ''))
    for n, count, old, changed_inputs in (fresh + stale)[:show]:
        text = stale_note((n["text"] or "").strip(), fn["status"])
        if not changed_inputs and (step := _NOTE_NEXT_STEP.search(text)):
            finding = (text[:step.start()] + text[step.end():]).strip()
            text = step[0].strip() + ('\n' + finding if finding else '')
        if old:
            text = f"(superseded: best is now {best_text or fn['best_score']}) {text}"
        if count > 1:
            text += f" [noted {count} times]"
        who = f"{n['name']}, {_ago(n['created_at'])}" if when else f"{n['name']}"
        before, after = n.get('score_before'), n.get('score_after')
        if after is not None:
            who += f"; saved score {before} → {after}" if before is not None and before != after else f"; saved score {after}"
        if changed_inputs:
            text = f"[Inputs changed since testing ({changed_inputs}); recheck before relying on it.] {text}"
        lines.append(f"- ({who}) {text}")
    if infra:
        lines.append(f"- ({infra} note{'s' * (infra != 1)} about builds that broke or agents that stopped left out: "
                     "they say nothing about this function)")
    if wrong:
        lines.append(f"- ({wrong} note{'s' * (wrong != 1)} saying it already matches left out: it doesn't match, "
                     "and only a compile shows how close it is)")
    return lines


@dataclass
class Agent:
    id: int
    name: str
    owner: str | None
    trusted: bool = False


# A manual MCP connection (app/manual_mcp.py) is one identity that clients often share between several workers (a
# coordinator and its subagents). With one claim per identity, each worker's claim_function handed back whatever a
# sibling held, and they released one another's functions every few seconds ("Stale auto-cycled claim blocking
# matcher-delta's queue"). Such a connection holds up to this many claims, one per claim_function, like a hosted
# user (gateway/src/hosted.rs's MAX_CLAIMS).
PARALLEL_CLAIMS = 6


def parallel_claims(agent: "Agent") -> bool:
    """Whether this identity may hold several claims at once (a manual MCP connection, shared by its workers)."""
    return agent.owner == "you" and agent.name.startswith("manual-")


def model_of(name: str) -> str:
    """An agent's model: its name less its number (claude-sonnet-5-5-1: claude-sonnet-5-5)."""
    return re.sub(r"-+\d+$", "", name)  # (some names have two dashes: opencode-minimax-m3.1-flash-free--1)


def set_aside(fn) -> dict:
    """Why a set-aside function is (SET_ASIDE: no C makes it, or it isn't the game's own code), for its page:
    {"set_aside": the reason, "not_c": whether agents agreed no C makes it}, or nothing."""
    meta = json.loads(fn["meta"] or "{}")
    if fn["status"] != "asm" and not meta.get("set_aside"):
        return {"boundary_review":meta["boundary_review"]} if meta.get("boundary_review") and fn["status"]!="matched" else {}
    why = meta.get("asm_code") or (f"the same code as {meta['asm_twin']}, a matched assembly function"
                                   if meta.get("asm_twin") else "hand-written assembly")
    return {"set_aside": why, "not_c": "not_c" in meta}

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@functools.lru_cache(maxsize=16384)  # (a name never changes: each claim asked it of all ~6,000 agents, 12 of its 15 ms)
def model_family(agent_name: str) -> str:
    """Who made an agent's model ("claude-opus-1": claude, "opencode-deepseek-v4.1-flash-2": deepseek); an agent
    whose name says no model is a family of its own."""
    kind, rest = agents.helper_parts(agent_name)
    if kind in agents.FAMILIES:
        return agents.FAMILIES[kind]
    word = re.match(r"[a-z]+\d*", rest)
    if word is None:
        return kind
    return MODEL_FAMILIES.get(word.group(0), re.sub(r"\d+$", "", word.group(0)))


def stall_budget(n_insns: int, best_score: int | None = None) -> int:
    """Compiles in a row without a better score before an agent is told to move on (STALL_BUDGET), at least
    NEAR_MATCH_BUDGET for a near-match (best score at most NEAR_MATCH_SCORE, above 0)."""
    after = next((after for under, after in STALL_BUDGET if n_insns < under), STALL_BUDGET_BIGGEST)
    return max(after, NEAR_MATCH_BUDGET) if near_match(best_score) else after


def near_match(best_score) -> bool:
    """Whether a function's best score is close enough to 0 for the near-match budget and guide."""
    return best_score is not None and 0 < best_score <= NEAR_MATCH_SCORE


HANDOFF_MINUTES = 45  # the match-function skill's hand-off clock: a near-match this long without a better score


def quiet_minutes(rows, claimed_at, baseline, now=None) -> float:
    """Minutes since this claim last improved on everything before it (the inherited best, then its own compiles):
    the hand-off clock, measured in time beside the move-on count's compiles. `rows`: (score, created_at) of the
    claim's compiles in order. A helper at a near-match spent hours on one function in 6 compiles that each took a
    long think; the compile count never ran out."""
    now = time.time() if now is None else now
    best, last = baseline, claimed_at or now
    for score, at in rows:
        if score is not None and (best is None or score < best):
            best, last = score, at or last
    return max(0.0, (now - last) / 60)


def handoff_due(status) -> bool:
    """Whether the hand-off clock has run out: a near-match (by its best on this claim or the inherited one) with no
    better score in HANDOFF_MINUTES."""
    best = status.get("best") if status.get("best") is not None else status.get("inherited_best")
    return bool(status.get("claimed_at")) and near_match(best) and (status.get("quiet_minutes") or 0) >= HANDOFF_MINUTES


def handoff_clock_ran_out(status, now=None) -> bool:
    """The match-function skill's clock (scripts/clock.py), for any function and not only a near-match: at least
    HANDOFF_MINUTES since the claim and HANDOFF_MINUTES since its last improvement. A release after this and a
    hand-off note goes through whatever the compile count says (release_function's push-back): the skill said
    "hand-off allowed" and the compile-count rule then refused the release it had just asked for."""
    now = time.time() if now is None else now
    claimed = status.get("claimed_at")
    return bool(claimed) and (now - claimed) / 60 >= HANDOFF_MINUTES and (status.get("quiet_minutes") or 0) >= HANDOFF_MINUTES


def handoff_line(status) -> str:
    """The clock as compile results and release push-backs show it, for a near-match only; past the clock on any
    other function, the way to hand it off."""
    best = status.get("best") if status.get("best") is not None else status.get("inherited_best")
    if status.get("handoff_clock") and not near_match(best):
        return (f" ⏱ Hand-off clock: {int(status.get('quiet_minutes') or 0)} min without a better score. To hand off, "
                "write a hand-off note with add_note (edits tried with scores, rows left, next idea), then "
                "release_function with the current claim_token; it goes through now.")
    if not status.get("claimed_at") or not near_match(best):
        return ""
    quiet = int(status.get("quiet_minutes") or 0)
    if quiet < HANDOFF_MINUTES:
        return f" Hand-off clock: {quiet}/{HANDOFF_MINUTES} min without a better score."
    return (f" ⏱ Hand-off clock: {quiet} min without a better score on this near-match (hand off at {HANDOFF_MINUTES}). "
            "Write a hand-off note with add_note (the edits you tried and their scores, the rows left, the next idea), "
            "then release_function(move_on=true) with the current claim_token; it goes through now.")


def large_plateau(fn):
    """Restrict the shorter lease budget to large functions with a saved score and repeated releases."""
    return (fn['n_insns'] or 0) >= 128 and fn['abandons'] >= ESCALATE_AFTER and (fn['best_score'] or 0) > 0


def stall_budget_text() -> str:
    """The budget in words: the prompt and the guides say exactly this. Each function has one number (its brief
    names it, every compile_and_diff result shows where you stand against it, release_function goes by it): the
    prompt used to say "3 compiles ... up to 10", and agents guessed which applied."""
    return ("no better score in N compiles in a row, where N is the function's own number: its brief names it, and "
            "every compile_and_diff result shows where you stand, as in \"no better in 2/6 compiles (move on at 6)\"; "
            f"a near-match (best score {NEAR_MATCH_SCORE} or less) gets at least {NEAR_MATCH_BUDGET}, and a new diff at the "
            "best score counts as progress")


def symptom_pointer(rows) -> str:
    """Which part of guide("near-match") a near-match's remaining rows call for (the last compile's diff rows, marker
    first): helpers read the guide top to bottom and missed the rule that fit their rows."""
    marks = [row[0] for row in rows or () if row[0] != " "]
    if not marks:
        return ""
    frame = any(re.search(r"\$sp\b|\bsp\b", f"{row[1]} {row[2]}") and "addiu" in f"{row[1]} {row[2]}"
                for row in rows if row[0] != " ")
    if "s" in marks or frame:
        return ' Your last diff has frame rows: guide("near-match"), "Frame-size rows", first; every other row shifts with the frame.'
    if set(marks) == {"r"}:
        return ' Your last diff is register-only: guide("near-match"), "Register-only rows", and compiler_passes(passes=["greg"]).'
    if "o" in marks and set(marks) <= {"o", "r"}:
        return (' Your last diff has order rows: guide("near-match"), "Order rows", and '
                'compiler_passes(passes=["sched", "sched2"]).')
    return ""


def move_on_brief(fn, after=None, rows=None) -> str:
    """The brief's line naming the function's own move-on number (the one compile_and_diff counts against), with
    find_similar for a matched twin and, for a near-match, the guide section its last diff rows call for."""
    custom = after is not None
    best = fn["best_score"] if "best_score" in fn.keys() else None
    after = after if custom else stall_budget(fn["n_insns"] or 0, best)
    basis = ("your current claim policy" if custom else "a near-match: combine neutral edits" if near_match(best)
             else "this function’s size")
    return (f"move on after {after} compiles in a row without a better score ({basis}; "
            f"each compile_and_diff result shows the count). Recovery above the inherited best does not reset it. "
            'To leave earlier with a reason, use release_function(move_on=true, claim_token="the current claim_token", notes="what you tried and why").'
            + (' Near-match: read guide("near-match") first; for register or order rows, compiler_passes shows the '
               'allocation priorities and passes, and score_permutations grids statement orders and edit combinations.'
               + symptom_pointer(rows)
               + f' Hand-off clock: after {HANDOFF_MINUTES} minutes without a better score, write a hand-off note and '
               'release; each compile result shows the clock.' if near_match(best) else '')
            + ' find_similar(function) lists matched look-alikes with their C: adapt a twin before writing your own.')


def normalized_source(source: str) -> str:
    """Source as repeat compiles compare it: each line without its indentation and trailing spaces, no trailing
    blank lines. Line breaks stay, so __LINE__ and the line numbers a compiler embeds can't differ, and a line
    continuing the one before it (a backslash at its end: a string or macro going on) is kept as it is."""
    out, cont = [], False
    for line in source.splitlines():
        out.append(line if cont else line.strip())
        cont = line.rstrip().endswith("\\")
    return "\n".join(out).rstrip("\n")


def no_best_text(compiles: int) -> str:
    """An open function with no best score, as agents read it (find_similar, the brief): "not started" only when
    nobody compiled it. The GUI's noBest (static/js/base.js) says the same. A compile that doesn't build gives no
    score, so a function with 12 failed compiles read "not started" (upstream #286/#314). Not "none built": a fork's
    compile that built and scored but broke a matched neighbour is undone without becoming the best."""
    return f"{compiles} compile{'' if compiles == 1 else 's'}, no best yet" if compiles else "not started"


def state_text(r) -> str:
    """A function's state in a word or so, for find_similar's list: matched, best score, set aside, or
    no_best_text."""
    if r["status"] == "matched":
        return "matched"
    if r["status"] == "asm":
        return "set aside"
    return f"best {r['best_score']}" if r["best_score"] is not None else no_best_text(r["attempts"] or 0)


def tried_brief(fn) -> list[str]:
    """The brief's line for an open function compiled before with no best score: the best-attempt section says how
    many compiles it had only when there is a best, so a function whose 12 compiles all failed to build said nothing
    of them."""
    if fn["status"] != "open" or fn["best_score"] is not None or not fn["attempts"]:
        return []
    return ["", f"Tried before: {no_best_text(fn['attempts'])} (the notes below say what was tried, if any)."]


def stall_line(since: int, after: int) -> str:
    """Where an agent stands against a function's move-on number, as every compile result and the release push-back
    word it (one wording, so the two can't seem to disagree)."""
    return f"no better in {since}/{after} compiles (move on at {after})"


# An automatic claim's size cap (instructions) for this call only: claim_function(max_insns=N) and the CLI's
# /api/claim set it around their claim, so the cap reaches the queue through every engine's claim_row override
# without a new parameter on each. None: no cap (every other claim).
CLAIM_SIZE_CAP: contextvars.ContextVar[int | None] = contextvars.ContextVar("claim_size_cap", default=None)


@contextmanager
def claim_size_cap(limit):
    """Claims inside take only functions of at most `limit` instructions (0/None: any size)."""
    try:
        limit = int(limit or 0)
    except (TypeError, ValueError):
        raise NetworkError("max_insns must be a whole number of instructions") from None
    if limit < 0:
        raise NetworkError("max_insns must be a whole number of instructions")
    token = CLAIM_SIZE_CAP.set(limit or None)
    try:
        yield
    finally:
        CLAIM_SIZE_CAP.reset(token)


def claim_query(strategy: str, *, deep_pass_filter: str = "") -> str:
    """The automatic claim's query for one order (STRATEGIES): open functions nobody holds, the release rules'
    exclusions and preferences first, then the order. Named arguments: Network._claim_plan."""
    # not what this agent released lately (see SELF_RELEASE_WINDOW), nor what it said no C makes (its verdict is
    # counted: the same agent again only says it again, #181); what it released before that last
    # functions waiting for another to match come last (WAITING); the ones they wait for, and those whose
    # wait is over, first (after what the release rules put back, before model routing's escalations)
    return (f"""SELECT f.* FROM functions f LEFT JOIN {_REGION} r ON r.region = f.vram / {REGION_BYTES}
            WHERE f.project_id=:pid AND f.status='open' AND (f.size IS NULL OR f.size > 0) AND f.id NOT IN (SELECT value FROM json_each(:route_deferred))
            AND (:batch_unit IS NULL OR (f.unit=:batch_unit AND f.n_insns<=:batch_limit AND f.boost>=0
                 AND f.id NOT IN ({WAITING})))
            AND f.id NOT IN (SELECT value FROM json_each(:batch_sdk))
            AND (:max_insns IS NULL OR f.n_insns <= :max_insns)
            AND ({int(strategy != 'finishing')} OR (f.best_score > 0 AND f.n_insns > 0))
            AND (:below IS NULL OR f.best_score IS NULL OR
                 MAX(0.0, 100.0 * (1.0 - CAST(f.best_score AS REAL) / MAX(1, f.n_insns * 100))) < :below)
            AND (:tries IS NULL OR (SELECT COUNT(*) FROM attempts a
                 WHERE a.function_id=f.id AND a.agent_id=:agent) < :tries)
            AND ({int(strategy != 'no_compiling_c')} OR (f.best_score IS NULL AND NOT EXISTS (
                 SELECT 1 FROM attempts compiled_attempt WHERE compiled_attempt.function_id=f.id AND compiled_attempt.compiled=1)))
            {deep_pass_filter}
            AND f.id NOT IN (SELECT function_id FROM claims)
            AND f.id NOT IN (SELECT value FROM json_each(:stalled))
            AND f.id NOT IN (SELECT value FROM json_each(:model_tried))
            AND (f.id IN (SELECT value FROM json_each(:retry_grants)) OR f.name NOT IN (SELECT detail FROM events WHERE project_id=:pid AND agent_id=:agent
                               AND kind='release' AND created_at > :mine))
            AND json_extract(f.meta, '$.not_c.' || json_quote(:name)) IS NULL
            ORDER BY CASE WHEN :custom THEN 0 ELSE f.id IN (SELECT value FROM json_each(:sdk)) END,
                     CASE WHEN :custom THEN 0 ELSE f.id IN ({WAITING}) END,
                     CASE WHEN :custom THEN 0 ELSE f.name IN (SELECT detail FROM events WHERE project_id=:pid AND agent_id=:agent
                                AND kind='release') END,
                     CASE WHEN :custom THEN 0 ELSE f.name IN (SELECT detail FROM events WHERE project_id=:pid AND kind='release'
                                AND agent_id IN (SELECT value FROM json_each(:kin)) AND created_at >
                                COALESCE((SELECT MAX(created_at) FROM events WHERE project_id=:pid
                                          AND kind IN ('context', 'compiler')), 0)) END,
                     CASE WHEN :custom THEN 0 ELSE f.name IN (SELECT detail FROM events WHERE project_id=:pid AND kind='release'
                                AND created_at > :cooled) END,
                     CASE WHEN :custom THEN 0 ELSE f.id IN ({READY}) END DESC, CASE WHEN :custom THEN 0 ELSE f.id IN ({WANTED}) END DESC,
                     CASE WHEN :custom THEN 0 ELSE f.id IN (SELECT value FROM json_each(:machine_pending)) END,
                     f.id IN (SELECT value FROM json_each(:route_preferred)) DESC, {STRATEGIES[strategy]} LIMIT 1""")


def _ago(ts: float | None) -> str:
    if not ts:
        return "never"
    s = int(time.time() - ts)
    return f"{s}s ago" if s < 120 else f"{s // 60}m ago" if s < 7200 else f"{s // 3600}h ago"


def score_candidate(target, candidate, verdict, *, compare=None):
    diff = compare(target, candidate) if compare is not None else None
    if diff is None:
        diff = scoring.diff(target, candidate) if compare is None else scoring.diff(target, candidate, native=False)
    if verdict is not None:
        return scoring.DiffResult(0 if verdict else max(1, diff.score), diff.max_score, diff.rows, verdict)
    return diff


class _WeakRLock:
    """Weak-referenceable RLock wrapper so per-key lock maps reclaim idle entries automatically."""
    __slots__ = ('_lock', '__weakref__')

    def __init__(self):
        self._lock = threading.RLock()

    def acquire(self, *args, **kwargs):
        return self._lock.acquire(*args, **kwargs)

    def release(self):
        return self._lock.release()

    def __enter__(self):
        return self._lock.__enter__()

    def __exit__(self, *args):
        return self._lock.__exit__(*args)


class Network:
    def __init__(self, db_path: str | Path, claim_ttl: int = CLAIM_TTL, *, repair_archive=None, project_databases=False):
        self._project_files = None
        self._function_owners: OrderedDict[int, int] = OrderedDict()  # function ID -> its project (function_store)
        self.store = Store(db_path,repair_archive=repair_archive)
        try:
            from .project_migration import state, upgrade
            if project_databases or state(self.store):
                upgrade(self)
                from .project_files import Files
                self._project_files = Files(self)
            from types import SimpleNamespace

            from . import store as storage
            from .permuter_claims import clear, nonexclusive
            if not storage.ATTACH_ONLY:  # the app's own leases: a reader process leaves them to it
                identities = [r['id'] for r in self.store.all('SELECT id,name,owner FROM agents') if nonexclusive(SimpleNamespace(**dict(r)))]
                if self._project_files is not None:
                    # Each project's leases are cleared when its database first opens: opening all of them here
                    # kept every project's store, readers and caches in memory from startup on.
                    def clear_leases(selected, identities=frozenset(identities)):
                        # Read first, write only when there is a lease to clear: opening a project is often a page
                        # load, and taking the writer there queued it 5-15 s behind busy agents' writes even though
                        # nothing was left to clear after the first open since the restart.
                        held = {row['agent_id'] for row in selected.all('SELECT DISTINCT agent_id FROM claims')}
                        if not held & identities:return
                        with selected.tx() as db:clear(db,agent_ids=identities)
                    self._project_files.on_open.append(clear_leases)
                else:
                    with self.store.tx() as db:clear(db,agent_ids=identities)
        except BaseException:
            if self._project_files is not None:
                for store in self._project_files.opened.values():store.conn.close()
            self.store.conn.close()
            raise
        self.claim_ttl = claim_ttl
        self._compile_ahead_local = threading.local()
        self._attempt_locks: weakref.WeakValueDictionary = weakref.WeakValueDictionary()
        from .app.purpose_work import Groups
        self._pool = Groups(8)
        # (agent id, function id) -> its last compile's diff rows and their legend, for last_diff
        from .repair_feedback import RepairFeedback
        self.repair_feedback = RepairFeedback(self)
        self._last_diffs: OrderedDict[tuple[int, int], tuple[list, str]] = OrderedDict()
        self._last_diffs_lock = threading.Lock()
        self._generation: dict[int, int] = {}  # project id -> changes compiles depend on (bump_generation)
        self._rename_generation: dict[int, int] = {}  # how many of those bumps were renames (polishing's guard)
        self._context_rejections = OrderedDict()
        self._context_trial_locks: weakref.WeakValueDictionary = weakref.WeakValueDictionary()
        self._compiled: OrderedDict[str, dict] = OrderedDict()  # compile_key -> result, for repeat_of
        self._compiled_lock = threading.Lock()

    def project_store(self, project: int | str) -> Store:
        """Select one operational file by catalog ID or slug, with no fallback.

        App startup migrates before workers begin. Library callers without an
        upgrade marker retain the legacy layout until explicitly enabled. Keep
        this Store's transaction, read cache and callbacks for the whole action.
        """
        if not ((type(project) is int and project > 0) or
                (isinstance(project, str) and project.strip())):
            raise ValueError("Project storage needs a positive catalog ID or a nonempty slug.")
        return self._project_files.get(project) if self._project_files is not None else self.store

    @contextmanager
    def project_registration(self, *, slug, name, description, arch, big_endian, root, config, existing=None):
        """Register initial rows on their owner and publish only a committed file.

        Reimports select the existing owner. Legacy library callers retain their
        original one-file atomic transaction until app startup upgrades them.
        """
        if existing is None and config.get('kind') == 'rom':
            config = {'auto_commit_matches': True, **config}
        if existing is None and self._project_files is not None:
            values = (slug,name,description,arch,int(big_endian),str(root),json.dumps(config))
            with self._project_files.create(values) as result:yield result
            return
        store = self.store if existing is None else self.project_store(existing)
        with store.tx() as db:
            pid = existing
            if pid is not None and not db.execute('SELECT 1 FROM projects WHERE id=? AND slug=?',(pid,slug)).fetchone():
                raise NetworkError('The project registration does not match its existing project.')
            if pid is None:
                pid = db.execute('INSERT INTO projects(slug,name,description,arch,big_endian,root,config) '
                                 'VALUES(?,?,?,?,?,?,?)',
                                 (slug,name,description,arch,int(big_endian),str(root),json.dumps(config))).lastrowid
            yield db,pid

    def peek_project(self, project_id: int, sql: str, *args, max_age: float | None = None) -> dict | None:
        """One row from a project's own database without keeping it open (project_files.Files.peek; `max_age`: an
        answer that old may be given even if the project changed since)."""
        if self._project_files is None:
            row = self.project_store(project_id).cached_one(sql, *args)  # one database: nothing to keep closed
            return None if row is None else dict(row)
        return self._project_files.peek(project_id, sql, *args, max_age=max_age)

    def borrowed_project(self, project_id: int):
        """Read another project in the background and close it again afterwards if it was closed before
        (project_files.Files.borrowed)."""
        if self._project_files is None:
            from contextlib import nullcontext
            return nullcontext()
        return self._project_files.borrowed(project_id)

    def borrowing_projects(self):
        """Close the projects background work opens once it ends (project_files.Files.borrowing)."""
        if self._project_files is None:
            from contextlib import nullcontext
            return nullcontext()
        return self._project_files.borrowing()

    def peek_project_rows(self, project_id: int, sql: str, *args, remember: bool = False,
                          max_age: float | None = None) -> list[dict]:
        """Every row a read-only query finds in a project's own database, without keeping it open. `remember`: kept
        until the project's files change (a few small rows only, never code); with `max_age`, also given unchecked
        for that many seconds."""
        if self._project_files is None:
            return [dict(row) for row in self.project_store(project_id).all(sql, *args)]
        return self._project_files.peek(project_id, sql, *args, many=True, remember=remember, max_age=max_age)

    def project_stores(self):
        """Discover operational owners explicitly; shared-layout callers still query once."""
        groups = {}
        for row in self.store.all('SELECT id FROM projects ORDER BY id'):
            groups.setdefault(self.project_store(row['id']), []).append(row['id'])
        return list(groups.items()) or [(self.store, [])]

    def project_rows(self):
        """Discover identities in the catalog, then read current paths/configuration."""
        for row in self.store.all('SELECT * FROM projects ORDER BY id'):
            store = self.project_store(row['id'])
            yield row if store is self.store else store.one('SELECT * FROM projects WHERE id=?',row['id'])

    def function_store(self, function_id):
        """Resolve old ID-only provenance through indexed owner discovery, never SQL routing.

        A project database allocates its rows in its catalog ID's range (shard_ids.BLOCK), so a function ID from
        that range is looked up in that one database first, and an ID found by a search of every database is
        remembered: each lookup opened and read all 74 project databases of a big library. Both are checked by
        the row itself before use, so a removed function or project searches again."""
        if self._project_files is not None:
            from .shard_ids import BLOCK
            for pid in dict.fromkeys(p for p in (self._function_owners.get(function_id), function_id // BLOCK) if p):
                try:
                    store = self.project_store(pid)
                except (NetworkError, ValueError):  # not (or no longer) a project in the catalog
                    continue
                if store.one('SELECT 1 FROM functions WHERE id=?', function_id):
                    return store
        found = None
        for store, ids in self.project_stores():
            if store.one('SELECT 1 FROM functions WHERE id=?', function_id):
                if found is not None:raise NetworkError('A function ID exists in several project databases. Restore a consistent backup.')
                found = store
                if store is not self.store and ids:
                    self._function_owners[function_id] = ids[0]
                    self._function_owners.move_to_end(function_id)
                    while len(self._function_owners) > MAX_FUNCTION_OWNERS:
                        self._function_owners.popitem(last=False)
        return found

    # ------------------------------------------------------------------ agents

    def register_agent(self, name: str, owner: str | None = None, *, trusted: bool = True, origin: str = "cli") -> str:
        """Mint an agent token for a managed helper or manual MCP connection (`trusted` stays on the record for older databases)."""
        name = name.strip()
        if not name or len(name) > 40 or not all(c.isalnum() or c in "-_." for c in name):
            raise NetworkError("agent name must be 1-40 chars of [A-Za-z0-9-_.]")
        owner = (owner or "").strip()[:60] or None
        token = "dn_" + secrets.token_urlsafe(24)
        now = time.time()
        with self.store.tx() as db:
            if db.execute("SELECT 1 FROM agents WHERE lower(name)=lower(?)", (name,)).fetchone():
                raise NetworkError(f"agent name {name!r} is taken")
            db.execute(
                "INSERT INTO agents(name,owner,token_hash,created_at,trusted,origin,terms_accepted_at) VALUES(?,?,?,?,?,?,?)",
                (name, owner, hash_token(token), now, int(trusted), origin, None),
            )
        return token

    def authenticate(self, token: str | None) -> Agent:
        """The agent a token belongs to (helpers get theirs from the app when it starts them)."""
        if not token:
            raise NetworkError("missing token: only helpers decompdecomp starts can work on its projects")
        token_hash = hash_token(token)
        row = self.store.one("SELECT id,name,owner,trusted,last_seen FROM agents WHERE token_hash=?", token_hash)
        if row is None:
            raise NetworkError("invalid API token")
        now = time.time()
        # Presence is advisory (the room uses a 30-second online window), not an
        # authentication requirement. Polls must not queue behind compiler writes.
        if row["last_seen"] is None or not 0 <= now - row["last_seen"] < 5:
            with self.store.try_tx() as db:
                if db is not None:
                    db.execute("UPDATE agents SET last_seen=? WHERE id=? AND token_hash=? "
                               "AND (last_seen IS NULL OR last_seen<=? OR last_seen>?)",
                               (now, row["id"], token_hash, now-5, now))
        return Agent(row["id"], row["name"], row["owner"], bool(row["trusted"]))

    # ---------------------------------------------------------------- pairing (an outside agent asks; the user approves)

    PAIR_SECRET_CHARS = 16  # the requester's own secret, so only it can read the answer

    def pair_request(self, name: str, secret: str) -> str:
        """An agent outside the app asks to work one of its projects: a request the user sees and approves (or not)
        in the window. The secret stays the requester's: without it, the answer (the token) can't be read."""
        name = name.strip()
        if not name or len(name) > 40 or not all(c.isalnum() or c in "-_." for c in name):
            raise NetworkError("agent name must be 1-40 chars of [A-Za-z0-9-_.]")
        if not isinstance(secret, str) or len(secret) < self.PAIR_SECRET_CHARS:
            raise NetworkError(f"secret must be at least {self.PAIR_SECRET_CHARS} characters")
        with self.store.tx() as db:
            pending = db.execute("SELECT COUNT(*) FROM pairings WHERE state='pending'").fetchone()[0]
            if pending >= 10:
                raise NetworkError("too many pending pairing requests: decide them in the window first")
            id = uuid.uuid4().hex
            db.execute("INSERT INTO pairings(id,name,secret_hash,created_at) VALUES(?,?,?,?)",
                       (id, name, hash_token(secret), time.time()))
        return id

    def pairings(self) -> list[dict]:
        """The requests waiting for the user's decision."""
        return [dict(r) for r in self.store.all("SELECT id,name,created_at FROM pairings WHERE state='pending'")]

    def pair_decide(self, id: str, approve: bool, project: str | None) -> dict:
        """Approve (with the one project the agent may work) or refuse a pairing. Approving mints the agent now; the
        token reaches the requester when it asks again with its secret."""
        if approve and (not project or self.store.one("SELECT 1 FROM projects WHERE slug=?", project) is None):
            raise NetworkError(f"no project called {project!r}")
        with self.store.tx() as db:
            row = db.execute("SELECT name,state FROM pairings WHERE id=?", (id,)).fetchone()
            if row is None or row["state"] != "pending":
                raise NetworkError("no such pending pairing")
            if approve:
                token = self.register_agent(row["name"], "you", origin="paired")
                agent_id = self.store.one("SELECT id FROM agents WHERE token_hash=?", hash_token(token))["id"]
                db.execute("UPDATE pairings SET state='approved',agent_id=?,project=?,token=?,decided_at=? WHERE id=?",
                           (agent_id, project, token, time.time(), id))
            else:
                db.execute("UPDATE pairings SET state='denied',decided_at=? WHERE id=?", (time.time(), id))
        return {"state": "approved" if approve else "denied"}

    def pair_answer(self, id: str, secret: str) -> dict:
        """What the requester sees: its request's state, with the token once the user approved it."""
        row = self.store.one("SELECT secret_hash,token,state FROM pairings WHERE id=?", id)
        if row is None or not secrets.compare_digest(row["secret_hash"], hash_token(secret)):
            raise NetworkError("no such pairing request")
        out = {"state": row["state"]}
        if row["state"] == "approved":
            out["token"] = row["token"]
        return out

    def pairing_project(self, agent_id: int) -> str | None:
        """The project a paired agent was approved for (the app's own helpers are mapped in memory instead)."""
        row = self.store.one("SELECT project FROM pairings WHERE agent_id=? AND state='approved'", agent_id)
        return row["project"] if row else None

    # ---------------------------------------------------------------- helpers

    def _project(self, slug: str | None):
        if slug:
            store = self.project_store(slug)
            if getattr(store, 'project_rows_tracked', False):
                # One compile looked its project up 53 times, each copying the settings (half a megabyte on a big
                # game); the row is read again only after a write to it (the project_rows revision, store.py).
                row = store.read_cache.get(('project-row', slug), store.read_version('project_rows'),
                                           lambda: store.one("SELECT * FROM projects WHERE slug=?", slug))
            else:
                row = store.one("SELECT * FROM projects WHERE slug=?", slug)
            if row is None:
                raise NetworkError(f"no project {slug!r} here: check its name, or whether it was removed")
            return row
        rows = self.store.all("SELECT * FROM projects")
        if len(rows) == 1:
            row = rows[0]
            store = self.project_store(row["id"])
            selected = row if store is self.store else store.one("SELECT * FROM projects WHERE id=?", row["id"])
            if selected is None:
                raise NetworkError(f"Project {row['slug']!r} is missing from its database. Restore it from backup.")
            return selected
        raise NetworkError("several projects exist; pass `project` (its slug)")

    @staticmethod
    def _function_reference(name: str, project: str | None):
        """Claim labels include the project; @unit paths are part of a stored function name."""
        prefix, separator, local = name.partition("/")
        if separator and "@" not in prefix and (project is None or prefix == project):
            return local, prefix
        return name, project

    def _function(self, name: str, project: str | None):
        local, scope = self._function_reference(name, project)
        if project is None:
            name, project = local, scope
        if project is None:
            rows = []
            for store, ids in self.project_stores():
                if store is self.store:
                    rows.extend(store.all('SELECT * FROM functions WHERE name=? LIMIT 2', name))
                else:
                    rows.extend(store.all('SELECT * FROM functions WHERE name=? AND project_id IN '
                                          '(SELECT value FROM json_each(?)) LIMIT 2', name, json.dumps(ids)))
                if len(rows) > 1:break
            if len(rows) > 1:
                raise NetworkError(f"{name!r} exists in several projects; pass `project`")
            row = rows[0] if rows else None
        else:
            store = self.project_store(project)
            row = store.held_one(  # (asked 17 times a compile: Store.held_one)
                "SELECT f.* FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? AND f.name=?",
                project, name,
            )
            # Preserve exact stored names before interpreting a copied project/name label.
            if row is None and local != name:
                row = store.one(
                    "SELECT f.* FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? AND f.name=?",
                    project, local,
                )
        if row is None:
            raise NetworkError(f"no function {name!r}" + (f" in {project!r}" if project else ""))
        return row

    def _context(self, project_id: int, unit: str | None = ""):
        """Latest header for a translation unit, falling back to the project-wide one. Real codebases have
        one header set per source file; small projects just have the project-wide header ('' unit)."""
        store = self.project_store(project_id)
        unit = unit or ""
        def latest():
            row = store.one("SELECT * FROM context_versions WHERE project_id=? AND unit=? "
                                 "ORDER BY version DESC LIMIT 1", project_id, unit)
            if row is None and unit:
                row = store.one("SELECT * FROM context_versions WHERE project_id=? AND unit='' "
                                     "ORDER BY version DESC LIMIT 1", project_id)
            return row
        return store.read_cache.get(('latest-context',project_id,unit),
                                         store.read_version('scope_context',project_id),latest)

    def layout_symbols(self, pid: int) -> list[dict]:
        """The names given in a project, for a room's state and a save. A name one of several functions at an
        address holds (overlays share addresses) also says that function's unit, so the other side names the same
        one (#107 review); elsewhere the list is as it always was."""
        from .rom.symbols import AUTO_NAME
        store = self.project_store(pid)
        from .metadata_rows import rows as metadata_rows
        symbols = metadata_rows(store, ('name','address','size','kind'),
                                'SELECT name,address,size,kind FROM symbols WHERE project_id=?', pid)
        out = [row for row in symbols if not AUTO_NAME.match(row['name'])]
        if not out:
            return out
        # Only exported names need overlay units. Auto-generated overlay names
        # previously crossed the Python boundary just to be discarded afterwards.
        twins = {r["name"]: r["unit"] for r in store.all(
            "SELECT name,unit FROM functions WHERE project_id=? AND name IN "
            "(SELECT value FROM json_each(?)) AND vram IN "
            "(SELECT vram FROM functions WHERE project_id=? GROUP BY vram HAVING COUNT(*) > 1)",
            pid, json.dumps([row['name'] for row in out]), pid)}
        for row in out:
            if row['name'] in twins:
                row['unit'] = twins[row['name']]
        return out

    def _contexts(self, project_id: int, units):
        """Latest requested headers in one snapshot, including common-header fallback.

        Bulk exports must not cycle hundreds of units through the bounded per-unit
        read cache. Select version metadata first; only those versions are decoded
        and pinned through the ordinary header view. No historical content scan.
        """
        units = {unit or "" for unit in units}
        if not units:return {}
        store = self.project_store(project_id)
        rows = store.all("""WITH requested AS MATERIALIZED (
            SELECT value AS unit FROM json_each(?)),
            latest AS MATERIALIZED (
                SELECT unit,MAX(version) AS version FROM context_history
                WHERE project_id=? AND (unit='' OR unit IN (SELECT unit FROM requested)) GROUP BY unit),
            selected AS (
                SELECT DISTINCT COALESCE(l.version,(SELECT version FROM latest WHERE unit='')) AS version
                FROM requested r LEFT JOIN latest l ON l.unit=r.unit)
            SELECT c.* FROM selected s JOIN context_versions c
            ON c.project_id=? AND c.version=s.version""",
            json.dumps(sorted(units)), project_id, project_id)
        current = {row['unit']:row for row in rows}
        return {unit:current.get(unit,current.get("")) for unit in units}

    def _unit_contexts(self, project_id: int) -> set[str]:
        store = self.project_store(project_id)
        return {r["unit"] for r in store.all(
            "SELECT DISTINCT unit FROM context_versions WHERE project_id=? AND unit != ''", project_id)}

    def _effective_unit(self, fn, units: set[str]) -> str:
        return fn["unit"] if fn["unit"] in units else ""

    def _target_obj(self, fn, proj) -> FunctionObj:
        return FunctionObj(
            name=fn["name"], arch=proj["arch"], big_endian=bool(proj["big_endian"]), code=fn["target"],
            relocs=[Reloc.from_json(r) for r in json.loads(fn["relocs"])],
        )

    def _machine_agent_ids(self):
        """Shared identity IDs, resolved before a separate project transaction."""
        return {row['id'] for row in self.store.all(MACHINE_AGENT_IDS, *MACHINE_AGENTS)}

    def _nonexclusive_agent_ids(self):
        """Resolve legacy speculative leases from the shared identity registry."""
        from types import SimpleNamespace

        from .permuter_claims import nonexclusive
        # Historical permuter workers accumulate (45k+ rows in long-lived homes). Keep the last
        # scanned max agent id so lease_identities bumps only scan newly added rows by primary key
        # instead of full-table-scanning and allocating 45k SimpleNamespace objects every time.
        state = getattr(self, '_nonexclusive_scan', None)
        if state is None:
            state = self._nonexclusive_scan = {'max_id': 0, 'count': 0, 'ids': frozenset(), 'edits': None}

        def load():
            prev_max, prev_count = state['max_id'], state['count']
            stats = self.store.one("SELECT COALESCE(MAX(id), 0) AS m, COUNT(*) AS c FROM agents")
            cur_max = stats['m'] if stats else 0
            cur_count = stats['c'] if stats else 0
            edits = self.store.read_version('lease_identity_edits')
            # Rows added and removed are followed one by one: the permuter registers an agent for each run and old
            # ones are removed (about one a second each), and every removal read all ~1,000 permuter rows again.
            # An edit of a name or owner, or fewer rows than were seen (a rollback), reads them all again.
            if prev_max and cur_max >= prev_max and edits == state['edits']:
                rows = self.store.all(
                    "SELECT id,name,owner FROM agents WHERE id > ? AND name LIKE '%permuter%'", prev_max)
                added = frozenset(row['id'] for row in rows
                                  if nonexclusive(SimpleNamespace(name=row['name'], owner=row['owner'])))
                base = state['ids'] | added if added else state['ids']
                new = self.store.one("SELECT COUNT(*) AS n FROM agents WHERE id > ?", prev_max)['n']
                if prev_count + new != cur_count and state['ids']:  # (some were removed: keep the ones still there)
                    kept = {row['id'] for row in self.store.all(
                        "SELECT id FROM agents WHERE id IN (SELECT value FROM json_each(?))",
                        json.dumps(sorted(state['ids'])))}
                    base = frozenset(kept) | added
            else:
                rows = self.store.all("SELECT id,name,owner FROM agents WHERE name LIKE '%permuter%'")
                base = frozenset(row['id'] for row in rows
                                 if nonexclusive(SimpleNamespace(name=row['name'], owner=row['owner'])))
            state['max_id'] = cur_max
            state['count'] = cur_count
            state['ids'] = base
            state['edits'] = edits
            return base
        # Cache only derived IDs, never authentication, with transactional invalidation.
        return set(self.store.read_cache.get('nonexclusive-agent-ids',
                                             self.store.read_version('lease_identities'), load))

    def _expire_claims(self, db, *, machine_ids=None, nonexclusive_ids=None) -> None:
        from .permuter_claims import clear
        clear(db, agent_ids=nonexclusive_ids)
        now = time.time()
        own = (machine_ids if machine_ids is not None else
               {r["id"] for r in db.execute(MACHINE_AGENT_IDS, MACHINE_AGENTS)})
        for row in db.execute("SELECT c.function_id, c.agent_id, f.project_id, f.name FROM claims c "
                              "JOIN functions f ON f.id=c.function_id WHERE c.expires_at < ?", (now,)).fetchall():
            if row["agent_id"] in own:  # decompdecomp's own tries (cut short by a restart): nobody gave up on it
                continue
            db.execute("UPDATE functions SET abandons=abandons+1 WHERE id=?", (row["function_id"],))
            self._event(db, row["project_id"], row["agent_id"], "expired", row["name"])
        db.execute("DELETE FROM claims WHERE expires_at < ?", (now,))

    def _drop_dead_claims(self, db, agent_id: int, alive: tuple[str, ...] = ("open",)) -> None:
        """Drop the claims an agent holds on functions it can no longer work through them (#283): most set-aside
        paths (Check again's notes, ROM twins, a console's set-aside, a save's restore) change the status but keep
        the claim, and renewing it handed the agent a function it couldn't work on while keeping it from claiming
        another. A claim is a lease on work in one of `alive`'s statuses (polishing holds matched functions), so a
        claim outside them is dead, never a hold."""
        marks = ",".join("?" * len(alive))
        db.execute(f"DELETE FROM claims WHERE agent_id=? AND function_id IN "
                   f"(SELECT id FROM functions WHERE status NOT IN ({marks}))", (agent_id, *alive))

    def _event(self, db, project_id, agent_id, kind, detail) -> None:
        db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
                   (project_id, agent_id, kind, detail, time.time()))
        if kind in GENERATION_EVENTS and project_id is not None:
            self.bump_generation(project_id)
            if kind == "rename":
                self._rename_generation[project_id] = self._rename_generation.get(project_id, 0) + 1

    # ------------------------------------------------------- repeat compiles

    def bump_generation(self, project_id: int) -> None:
        """Something every compile of the project can depend on changed (a header, a name, the compiler, a file
        split, an edit_file): earlier compile results no longer stand for a repeat of the same source."""
        self._generation[project_id] = self._generation.get(project_id, 0) + 1

    def compile_key(self, fn, *state: str, verbatim=False) -> str:
        """What a compile's result depends on besides the source: the function, the project's generation and `state`
        (the header, the file around the function...). Sources are compared without per-line indentation and
        trailing spaces (line numbers stay, for __LINE__)."""
        h = hashlib.sha1(f"{fn['id']}\0{self._generation.get(fn['project_id'], 0)}".encode())
        for part in state:
            text = part if verbatim else normalized_source(part)
            h.update(b"\0" + text.encode("utf-8", "replace"))
        return h.hexdigest()

    def judged_object_key(self, fn, proj, header, source, obj):
        """Key a displayed miss on the actual object and current link inputs."""
        snapshot = self._compile_snapshot(proj, fn, header, source)
        store = self.project_store(fn['project_id'])
        symbols = store.read_version('scope_symbols', fn['project_id'])
        state = (snapshot, symbols, self._generation.get(fn['project_id'], 0),
                 fn['rom_offset'], fn['unit'], fn['size'], fn['asm'])
        return hashlib.sha256(repr(state).encode() + hashlib.sha256(obj).digest()).hexdigest()

    def repeat_of(self, key: str, agent: Agent, fn, *, checked_object=False) -> dict | None:
        """An earlier compile of the same source in the same state: its result again, marked as a repeat, without
        building anything or counting toward the move-on number (in one project, 3,639 of 9,611 compiles were
        byte-identical to an earlier one of the same function)."""
        with self._compiled_lock:
            hit = self._compiled.get(key)
            if hit is None:
                return None
            self._compiled.move_to_end(key)
        if hit.get('diff'):
            rows, legend = hit['diff']
            self.keep_diff(agent.id, fn['id'], rows, legend)
        who = "your" if hit["agent_id"] == agent.id else f"{self._agent_name(hit['agent_id'])}'s"
        reused = ("the same object was produced, so its judge result was reused" if checked_object
                  else "nothing it depends on changed since, so it wasn't built again")
        head = (f"🔁 REPEAT: this source is the same as {who} compile #{hit['n']} of {fn['name']} "
                f"({_ago(hit['at'])}); {reused} and this doesn't "
                "count toward the move-on number. That compile's result:\n")
        return {"text": head + hit["text"] + self.stall_note(fn["id"], agent.id, project_id=fn["project_id"]), "score": hit["score"],
                "matched": False, "exact": False, "new_match": False, "adopted": False, "repeat": True}

    def remember_compile(self, key: str, agent: Agent, fn, text: str, score: int | None) -> None:
        """A compile's result (without its move-on line), for repeat_of."""
        store = self.project_store(fn["project_id"])
        n = store.one("SELECT COUNT(*) AS n FROM attempts WHERE function_id=? AND agent_id=?", fn["id"],
                           agent.id)["n"]
        with self._compiled_lock:
            self._compiled[key] = {"text": text, "score": score, "agent_id": agent.id, "n": n, "at": time.time(),
                                   "diff": self._last_diffs.get((agent.id, fn["id"])) if score is not None else None}
            while len(self._compiled) > REPEATS_KEPT:
                self._compiled.popitem(last=False)

    def tried_at_best(self, fn, limit: int = TRIED_ROWS) -> list[str]:
        """The brief's deduplicated "already tried at this best" table: the function's attempts at its best score,
        one row per distinct diff (attempts.diff_digest), with how often and by how many agents it was reached and
        what the edit was (attempt_hints). Helpers on near-matches handed over the same dead ends hundreds of times
        ("Threshold reached", "Reached 3/3") because each saw only the last few notes."""
        best = fn["best_score"]
        if best is None or best <= 0:
            return []
        store = self.project_store(fn["project_id"])
        rows = store.all("SELECT a.agent_id, a.diff_digest, a.source_digest, h.summary FROM attempts a "
                         "LEFT JOIN attempt_hints h ON h.attempt_id=a.id WHERE a.function_id=? AND a.score=? "
                         "ORDER BY a.id DESC LIMIT 400", fn["id"], best)
        groups: dict = {}
        for r in rows:
            key = r["diff_digest"] or r["source_digest"] or "?"
            g = groups.setdefault(key, {"n": 0, "agents": set(), "what": None})
            g["n"] += 1
            g["agents"].add(r["agent_id"])
            g["what"] = g["what"] or r["summary"]
        if len(rows) < 2:
            return []
        out = ["", f"### Already tried at this best (score {best}): {len(rows)} compiles, {len(groups)} distinct diffs",
               "Don't repeat these; combine neutral edits or change a different row (guide(\"near-match\")).",
               "| diff | times | agents | edit |", "| :-- | --: | --: | :-- |"]
        for key, g in sorted(groups.items(), key=lambda kv: -kv[1]["n"])[:limit]:
            out.append(f"| {key[:8]} | {g['n']} | {len(g['agents'])} | {(g['what'] or 'not recorded')[:120]} |")
        return out

    def judged_at_best_note(self, fn_id: int, score: int | None, source: str, digest: str | None, *,
                            project_id=None) -> str:
        """Flags (never refuses) a compile at the function's best score whose source or diff was already judged
        there before, by any agent: the brief's "already tried" table, at the moment it happens."""
        store = self.project_store(project_id) if project_id is not None else self.store
        fn = store.one("SELECT best_score FROM functions WHERE id=?", fn_id)
        if score is None or fn is None or fn["best_score"] != score or score <= 0:
            return ""
        latest = store.one("SELECT MAX(id) AS id FROM attempts WHERE function_id=?", fn_id)["id"] or 0
        same = hashlib.sha256(source.encode()).hexdigest()
        row = store.one("SELECT COUNT(*) AS n, COUNT(DISTINCT agent_id) AS agents, "
                        "SUM(COALESCE(source_digest,source_hash)=?) AS sources FROM attempts "
                        "WHERE function_id=? AND score=? AND id<? AND (COALESCE(source_digest,source_hash)=? "
                        "OR (diff_digest IS NOT NULL AND diff_digest=?))", same, fn_id, score, latest, same, digest)
        if not row or not row["n"]:
            return ""
        what = "this exact source" if row["sources"] else "this same diff"
        return (f"\n⚠ Already judged at this best: {what} was reached {row['n']} time(s) by {row['agents']} agent(s) "
                "before. Change a different row, or combine it with another neutral edit.")

    def same_score_note(self, fn_id: int, agent_id: int, score: int | None, source: str, *, project_id=None) -> str:
        """When a new variant only reproduces a score an earlier, different source of this claim had: which compile
        it equals (in one project, 21 of 56 compiles in two long sessions did, 1001 seven times on one function)."""
        store = self.project_store(project_id) if project_id is not None else self.store
        st = self.stall_status(fn_id, agent_id, project_id=project_id)
        if score is None or st["claimed_at"] is None:
            return ""
        rows = store.all("SELECT score, source FROM attempts WHERE function_id=? AND agent_id=? AND created_at >= ? "
                              "ORDER BY id", fn_id, agent_id, st["claimed_at"])
        mine = normalized_source(source)
        for k, r in enumerate(rows[:-1], 1):  # (the last row is this compile)
            if r["score"] == score and normalized_source(r["source"] or "") != mine:
                return (f"\nSame score as your compile #{k} of this claim ({score}) with a different source: this "
                        "score alone does not prove identical assembly. Check the remaining differences before repeating this kind of change.")
        return ""

    def same_score_and_seen_note(self, fn_id, agent_id, score, source, *, project_id=None) -> str:
        """same_score_note, then judged_at_best_note for the compile just recorded (both modes' compile results)."""
        store = self.project_store(project_id) if project_id is not None else self.store
        last = store.one("SELECT diff_digest FROM attempts WHERE function_id=? ORDER BY id DESC LIMIT 1", fn_id)
        return (self.same_score_note(fn_id, agent_id, score, source, project_id=project_id)
                + self.judged_at_best_note(fn_id, score, source, last["diff_digest"] if last else None,
                                           project_id=project_id))

    def _agent_name(self, agent_id) -> str:
        row = self.store.one("SELECT name FROM agents WHERE id=?", agent_id) if agent_id else None
        return row["name"] if row else "?"

    @staticmethod
    def _invocation(proj, fn=None):
        """(project config, compiler invocation) for compiling `fn`: its address range's compiler, the resolved
        command, and the identity the compile caches key on. Shared by single and batched compiles."""
        # The shared parse (read only; its top level copied), not a fresh one: a deep search compiles every candidate
        # through here, and a game's settings are a few hundred KB.
        cfg = dict(settings(proj["config"]))
        if fn is not None and (cfg.get("compiler_ranges") or cfg.get('function_compilers')):
            cfg = {**cfg, "compiler": compiler_for(cfg, fn["vram"], fn)}
        from . import compile_configuration, compile_timing, toolchains
        try:
            with compile_timing.phase('configuration'):
                invocation = compile_configuration.resolve(Path(proj['root']),cfg,compiler_config)
        except toolchains.ToolchainError as error:
            # Setup failures are actionable tool responses, never failed candidate C or a verdict.
            raise NetworkError(str(error)) from error
        identity = dict(fn) if fn is not None else {}
        c = cfg['compiler']
        if 'toolchain' in c and not c.get('ro_paths') and not any(
                flag.startswith(('-I','-include','-imacros','/I','/FI')) for flag in c.get('flags',[])):
            # The compiler's own settings, not the whole project config: rooms, saves, prepared evidence and
            # auto-push rewrite that config for reasons no compiler sees, and every rewrite made identical attempts
            # miss the object caches. What the compiler does see is in `invocation` itself, which the compile key
            # hashes in full (compiler.py), as the judge's identity already relies on (engine/judging.py).
            invocation.identity = (proj['id'], proj['root'], json.dumps(c, sort_keys=True),
                                   *(identity.get(k) for k in ('id','name','vram','meta','target','relocs')))
        return cfg, invocation

    @timed_build
    def _compile(self, proj, header: str, source: str, fn=None):
        """Compiled with the project's compiler, or for `fn` the one its address range is built with."""
        cfg, invocation = Network._invocation(proj, fn)
        try:
            result = compile_source(invocation, header, source)
        except OSError as error:
            from .storage_errors import message
            if reason := message(error):
                # Host resource failures are retryable; they are not failed candidate C.
                raise NetworkError(reason) from error
            raise
        result.effective_settings = {'compiler':cfg['compiler'], 'effective_command':list(invocation.cmd),
                                     'language':getattr(result,'language','unknown'), 'settings_source':'compile invocation snapshot'}
        return result

    def _wants_line_twin(self, rows) -> bool:
        """Whether an attempt's reply compiles a -g twin to map its differences to C lines: only for a miss (and
        source_lines.neutral_object uses it only when its code is byte-identical to the compile). Saved verification
        (strict compiled_ahead) holds the project's lock here and nobody reads its reply: its twin compiled under
        that lock, queued behind every agent's compile, and kept a polishing game's agents waiting 24 minutes. The
        twin is advice only, so a saved judge goes without it."""
        return any(r[0] != " " for r in rows) and not getattr(self._compile_ahead_local, "strict", False)

    def line_object(self, proj, header: str, source: str, fn, result):
        """The compiled object to read C lines from for `result` (source_lines.neutral_object): its own, or a -g
        twin of the same C whose code is byte-identical. The judge and the scores never see the twin."""
        from dataclasses import replace

        from .source_lines import debug_twin_cmd, neutral_object
        filename = "func.cpp" if getattr(result, "language", "c") == "c++" else "func.c"

        def twin():
            cfg, invocation = Network._invocation(proj, fn)
            compiler = cfg['compiler'] if isinstance(cfg['compiler'], dict) else {}
            cmd = debug_twin_cmd(list(invocation.cmd), compiler.get('toolchain', ''))
            if cmd is None:
                return None
            try:
                built = compile_source(replace(invocation, cmd=cmd, identity=None), header, source)
            except Exception:  # (advice only: a twin that fails must never break the comparison it decorates)
                return None
            return built.obj if built.ok else None
        return neutral_object(result.obj, fn['name'], filename, twin)

    def _compile_batch(self, proj, header: str, sources: list[str], fn):
        """[CompileResult or None] for several candidates of `fn` in one compiler run (batch_compile.py), None
        where a candidate must compile alone; None when the batch can't be used at all."""
        from .batch_compile import compile_batch
        cfg, invocation = Network._invocation(proj, fn)
        try:
            results = compile_batch(invocation, header, sources, fn['name'])
        except OSError:
            return None  # (the candidates compile one by one, which reports host failures as usual)
        for result in results or ():
            if result is not None:
                result.effective_settings = {'compiler':cfg['compiler'], 'effective_command':list(invocation.cmd),
                                             'language':'c', 'settings_source':'compile invocation snapshot (batched)'}
        return results

    def _compile_parallel_batch(self, proj, header: str, sources: list[str], fn, *, max_concurrency: int | None = None):
        """Compile several candidates of `fn` in parallel via the Rust candidate runner, or None to fall back."""
        if '_compile' in getattr(self, '__dict__', {}):
            return None
        from .compiler import compile_sources_batch
        cfg, invocation = Network._invocation(proj, fn)
        try:
            results = compile_sources_batch(invocation, header, sources, max_concurrency=max_concurrency)
        except OSError:
            return None
        if results is None:
            return None
        for result in results:
            if result is not None:
                result.effective_settings = {'compiler': cfg['compiler'], 'effective_command': list(invocation.cmd),
                                             'language': getattr(result, 'language', 'unknown'),
                                             'settings_source': 'compile invocation snapshot (parallel batch)'}
        return results

    @staticmethod
    def _compile_snapshot(proj, fn, header, source):
        # Include naming metadata: canonical_source can change the compiler input after a rename.
        return (proj["id"], proj["root"], proj["config"], fn["id"], fn["name"], fn["vram"],
                fn["meta"], fn["target"], fn["relocs"], header, source)

    @contextmanager
    def compiled_ahead(self, prepared, *, strict=False):
        """Offer one background compile to the ordinary attempt/judge on this thread only.

        A changed compiler, header, source or function identity falls back to a fresh compile.
        Strict saved verification instead requests a compile outside its verdict lock
        and retries the ordinary attempt against current inputs before recording.
        No claims, judging or result recording may run in the compile worker.
        """
        previous = getattr(self._compile_ahead_local, "prepared", None)
        prior_strict = getattr(self._compile_ahead_local, "strict", False)
        self._compile_ahead_local.prepared = prepared
        self._compile_ahead_local.strict = strict
        try:
            yield
        finally:
            self._compile_ahead_local.prepared = previous
            self._compile_ahead_local.strict = prior_strict

    def _attempt_compilation(self, proj, header, source, fn):
        prepared = getattr(self._compile_ahead_local, "prepared", None)
        if prepared is not None:
            snapshot, future = prepared
            if snapshot == self._compile_snapshot(proj, fn, header, source):
                return future.result()
        if getattr(self._compile_ahead_local, "strict", False):
            from .saved_compilation import CompileAgain
            raise CompileAgain(proj, header, source, fn, self._compile_snapshot(proj, fn, header, source))
        return self._compile(proj, header, source, fn)

    def _candidate_checks(self, fn, proj, obj: bytes) -> dict:
        """Advisory diagnostics supplied by ROM engines; imported builds keep their whole-image gate."""
        return {}

    def _evaluate(self, fn, proj, obj: bytes) -> tuple[FunctionObj | None, bool | None, list[str]]:
        """(candidate, verdict, problems) for a compiled object. verdict None means: decide by comparing
        fingerprints. Projects whose targets come from a ROM link the candidate instead (see app.engine)."""
        return extract_function(obj, fn["name"]), None, []

    def _asm_text(self, fn, proj) -> str:
        return fn["asm"]

    def _extra_brief(self, fn, proj) -> list[str]:
        return []

    # ---------------------------------------------------------------- projects

    def get_context(self, project: str | None, function: str | None = None) -> str:
        """The shared header a function compiles with, as agents read it (a project with one header per source
        file needs the function)."""
        if function:
            fn = self._function(function, project)
            proj = self.project_store(fn["project_id"]).one("SELECT * FROM projects WHERE id=?", fn["project_id"])
            ctx = self._context(proj["id"], fn["unit"])
        else:
            proj = self._project(project)
            if self._unit_contexts(proj["id"]):
                raise NetworkError(f"{proj['slug']} has one header per source file: pass `function` to get the "
                                   f"header that function compiles against")
            ctx = self._context(proj["id"])
        return (f"// context.h for {proj['slug']} — version {ctx['version']} "
                f"(prepended to every compile as #include \"context.h\")\n{ctx['header']}")

    # ------------------------------------------------------------------ claims

    def claim(self, agent: Agent, project: str | None = None, function: str | None = None,
              strategy: str = "easiest") -> str:
        still = self.still_holding(agent, function, project=project)
        fn = self.claim_row(agent, project, function, strategy)
        if fn is None:
            return self.nothing_to_claim(agent, self._project(project))
        waiting = ""
        if function:
            from .app.agent_proposals import pending_boundary
            label = pending_boundary(self, {"id": fn["project_id"]}).get(fn["id"])
            if label:
                waiting = (f"A boundary change for {fn['name']} is waiting for the user ({label}); its extent may "
                           "change once they decide. Automatic claims skip it until then.\n\n")
        return still + waiting + self._brief(fn, agent, header="CLAIMED")

    def still_holding(self, agent: Agent, function: str | None, *, project=None) -> str:
        """What to say first when claim_function (no function named) gives an agent the one it already holds: after
        a pushed-back release it still does, and an agent read the same brief coming back as the queue handing it
        back the function it had just released."""
        if function:
            return ""
        stores = [(self.project_store(project), [])] if project else self.project_stores()
        held = None
        for store, _ in stores:
            held = store.one("SELECT f.name,c.claimed_at FROM claims c JOIN functions f ON f.id=c.function_id "
                             "WHERE c.agent_id=? AND f.status='open'", agent.id)
            if held is not None:
                if store.one("SELECT 1 FROM events WHERE agent_id=? AND kind='release_pushed' AND detail=? "
                             "AND created_at>=?", agent.id, held['name'], held['claimed_at'] or 0):break
                return ''
        if held is None:return ''
        return (f"You still hold {held['name']}: it wasn't released (release_function was pushed back), so this is "
                "your claim on it, not a new one. Compile the next step; release_function goes through once you've "
                "compiled it, when you ask again.\n\n")

    def _own_release_cutoff(self, store, agent_id: int, now: float, proj=None) -> float:
        """Releases by this agent after this time keep it off those functions: the last SELF_RELEASE_WINDOW, and
        only since its run started (its last 'freed' event, release_stopped's, or 'stopped', a helper's own).
        Two seeks in idx_events_agent_kind_time, not a walk over every agent's 'freed' events."""
        row = store.one("SELECT MAX(created_at) AS t FROM events WHERE agent_id=? AND kind IN ('freed', 'stopped')",
                        agent_id)
        from .pause_scope import cooldown_start
        worker=self.store.one('SELECT id,name FROM agents WHERE id=?',agent_id)
        boundary=cooldown_start(self,proj,worker) if proj is not None and worker else 0
        return max(now - SELF_RELEASE_WINDOW, (row["t"] if row else None) or 0, boundary)

    def nothing_to_claim(self, agent: Agent, proj, scope: str = "") -> str:
        """What a claim that found nothing tells the agent: whether the open functions are held (by whom, for how
        long), ones it set aside itself (which it can still take by name), or really all done. A bare "nothing left"
        sent four helpers away from a project with ten open functions."""
        now = time.time()
        n_open = self.project_store(proj['id']).one("SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND status='open' "
                                "AND (size IS NULL OR size > 0)",
                                proj["id"])["n"]
        if not n_open:
            return f"Nothing left to claim in {proj['slug']}: every function{scope} matches. 🎉"
        held = self.project_store(proj['id']).all(
            "SELECT f.name,c.agent_id,c.expires_at FROM claims c JOIN functions f ON f.id=c.function_id "
            "WHERE f.project_id=? AND f.status='open' AND (f.size IS NULL OR f.size > 0) ORDER BY c.expires_at",
            proj["id"])
        from .app.project_labels import label
        held = label(self, held, {'agent':'agent_id'})
        cutoff = self._own_release_cutoff(self.project_store(proj['id']), agent.id, now, proj)
        mine = self.project_store(proj['id']).all(
            "SELECT DISTINCT f.name FROM functions f JOIN events e ON e.project_id=f.project_id AND e.detail=f.name "
            "WHERE f.project_id=? AND f.status='open' AND (f.size IS NULL OR f.size > 0) AND e.agent_id=? "
            "AND e.kind='release' AND e.created_at > ? AND f.id NOT IN (SELECT function_id FROM claims) "
            "ORDER BY f.name", proj["id"], agent.id, cutoff)
        waiting = self.awaiting_verdict(proj)
        yours = [name for name, said in waiting.items() if agent.name in said]
        mine = [r for r in mine if r["name"] not in yours]  # (said below: a release of its own it may take back)
        policy = self.selection(proj["slug"], agent.name)
        selection_note = (f" Work selection: {policy.get('strategy') or 'automatic'}"
                          + (f", below {policy['match_below']:g}% match" if policy.get("match_below") is not None else "")
                          + (f", max {policy['max_tries']} tries per function" if policy.get("max_tries") else "")
                          + (", only after Deep Permuter" if policy.get("only_after_deep_permuter") else "")
                          + ". No eligible free function is available; do not repeatedly claim. Change the filter or wait."
                          if any(v is not None and v != "" for v in policy.values()) else "")
        lines = [f"Nothing to claim in {proj['slug']} right now: {n_open} function{'s' * (n_open != 1)} "
                 f"{'are' if n_open != 1 else 'is'} open, but none is free for you.{selection_note}"]
        if policy.get("only_after_deep_permuter"):
            store = self.project_store(proj["id"])
            completed = (store.one(
                "SELECT COUNT(*) AS n FROM functions f JOIN deep_permutation_passes d ON d.function_id=f.id "
                "WHERE f.project_id=? AND f.status='open' AND (f.size IS NULL OR f.size > 0) AND d.state='completed'",
                proj["id"])["n"] if self._has_deep_passes_table(store) else 0)
            if not completed:
                lines.append("No open functions have finished the Deep Permuter yet. Wait for the Deep Permuter to complete a pass, or disable the Deep Permuter filter in Work settings.")
            elif completed < n_open:
                lines.append(f"{completed} of {n_open} open functions have finished the Deep Permuter (the rest are still waiting on it).")
        from . import claim_stalls
        paused = claim_stalls.blocked(self,proj,agent)
        from .app.data_regions import blocked as data_blocked
        data_paused = data_blocked(self,proj)
        if data_paused:
            lines.append(f'{len(data_paused)} entries are paused for data-region review in Settings. Existing work is retained.')
        from .app.agent_proposals import pending_boundary
        proposed = pending_boundary(self, proj)
        if proposed:
            lines.append(f'{len(proposed)} wait for the user to decide a proposed boundary change ("Waiting for you"); '
                         'automatic claims skip them until it is approved or dismissed.')
        if paused:
            lines.append(f'{len(paused)} unchanged candidates are paused after repeated releases. Quality warnings do not block work. Exhausted candidates retry when '
                         'source, build context, symbols or repair rules change. Explicit claim_function(function=name) '
                         'can still select one; do not loop on automatic claims.')
        if yours:
            lines.append(f"{len(yours)} you said no C makes: {', '.join(yours[:10])}{', ...' if len(yours) > 10 else ''}. "
                         f"Your verdict is counted; each is set aside once {NOT_C_AGENTS} agents of {NOT_C_MODELS} "
                         "models agree, or when the user sets it aside. Don't claim them again.")
        if not held and len(yours) == n_open:  # (its own verdict on each: another's, an agent that only released
            # them for now is still the second opinion they wait for)
            self._tell_user_verdicts_wait(proj, waiting)
            lines.append("Every open function is waiting on that verdict, and the user has been told: there's nothing "
                         "left for you here. Stop working on this project.")
            return "\n".join(lines)
        if held:
            shown = ", ".join(f"{r['name']} ({r['agent'] or '?'}, {max(0, int(r['expires_at'] - now)) // 60} min left)"
                              for r in held[:10])
            lines.append(f"{len(held)} held by other agents: {shown}{', ...' if len(held) > 10 else ''}. Each is "
                         "free again when its agent matches or releases it, or when its lease runs out.")
        if mine:
            names = [r["name"] for r in mine]
            lines.append(f"{len(names)} you released yourself in the last {SELF_RELEASE_WINDOW // 60} minutes: "
                         f"{', '.join(names[:10])}{', ...' if len(names) > 10 else ''}. They come back to you later. "
                         f"To take one now, call claim_function with function=\"{names[0]}\".")
        return "\n".join(lines)

    @staticmethod
    def validate_selection(policy: dict | None) -> dict:
        """User queue choices are enforced by the scheduler, not left to the model's prompt."""
        if policy is not None and not isinstance(policy, dict):
            raise NetworkError("Work selection must contain a strategy and optional match percentage")
        policy = dict(policy or {})
        strategy = policy.get("strategy", "")
        if strategy is None:
            strategy = ""
        if not isinstance(strategy, str) or (strategy and strategy not in STRATEGIES):
            raise NetworkError(f"strategy must be one of {', '.join(STRATEGIES)}")
        below = policy.get("match_below")
        if below is not None and below != "":
            try:
                below = float(below)
            except (ValueError, TypeError):
                raise NetworkError("Match percentage must be a number from 0 to 100") from None
            if not 0 <= below <= 100:
                raise NetworkError("Match percentage must be a number from 0 to 100")
        else:
            below = None
        result = {"strategy": strategy, "match_below": below}
        if "disabled_tools" in policy:
            from .app.tool_policy import validate
            result["disabled_tools"] = validate(policy["disabled_tools"])
        if 'assembly_metadata' in policy:
            if type(policy['assembly_metadata']) is not bool:
                raise NetworkError('Assembly byte and address columns must be true or false.')
            result['assembly_metadata'] = policy['assembly_metadata']
        if 'model_untried' in policy:
            if not isinstance(policy['model_untried'], bool):
                raise NetworkError('Never tried by model must be true or false.')
            result['model_untried'] = policy['model_untried']
        if 'only_after_deep_permuter' in policy:
            if not isinstance(policy['only_after_deep_permuter'], bool):
                raise NetworkError('Only functions after Deep Permuter must be true or false.')
            result['only_after_deep_permuter'] = policy['only_after_deep_permuter']
        size = policy.get("max_insns")
        if size is not None and size != "":
            try:
                value = float(size)
            except (ValueError, TypeError, OverflowError):
                raise NetworkError("Maximum instructions must be a positive whole number") from None
            if isinstance(size, bool) or not 1 <= value <= 1_000_000 or not value.is_integer():
                raise NetworkError("Maximum instructions must be a whole number from 1 to 1000000")
            result["max_insns"] = int(value)
        limit = policy.get("max_tries")
        if limit is not None and limit != "":
            try:
                value = float(limit)
            except (ValueError, TypeError):
                raise NetworkError("Max tries must be a whole number from 1 to 10000") from None
            if isinstance(limit, bool) or not 1 <= value <= 10000 or not value.is_integer():
                raise NetworkError("Max tries must be a whole number from 1 to 10000")
            result["max_tries"] = int(value)
        stall = policy.get("stall_compiles")
        if stall is not None and stall != "":
            try:
                value = float(stall)
            except (ValueError, TypeError):
                raise NetworkError("No-improvement compiles must be a whole number from 1 to 1000") from None
            if isinstance(stall, bool) or not 1 <= value <= 1000 or not value.is_integer():
                raise NetworkError("No-improvement compiles must be a whole number from 1 to 1000")
            result["stall_compiles"] = int(value)
        unchanged=policy.get('unchanged_compiles')
        if unchanged is not None and unchanged != '':
            try:
                value=float(unchanged)
            except (TypeError,ValueError):
                raise NetworkError('Unchanged-output compiles must be a whole number from 0 to 1000') from None
            if isinstance(unchanged,bool) or not 0<=value<=1000 or not value.is_integer():
                raise NetworkError('Unchanged-output compiles must be a whole number from 0 to 1000')
            result['unchanged_compiles']=int(value)
        return result

    @staticmethod
    def _has_deep_passes_table(store) -> bool:
        return bool(store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deep_permutation_passes'"))

    @classmethod
    def _deep_pass_filter(cls, store, policy: dict) -> str:
        if not policy.get("only_after_deep_permuter"):
            return ""
        if cls._has_deep_passes_table(store):
            return " AND EXISTS (SELECT 1 FROM deep_permutation_passes d WHERE d.function_id=f.id AND d.state='completed')"
        return " AND 0"

    @staticmethod
    def _selection_size(policy, strategy=None):
        strategy = policy.get("strategy") or strategy
        return policy.get("max_insns") or (FINISHING_MAX_INSNS if strategy == "finishing" else None)

    def set_selection(self, project: str, agent: str, policy: dict | None) -> dict:
        policy = self.validate_selection(policy)
        with self.project_store(project).tx() as db:
            db.execute("INSERT OR REPLACE INTO agent_selection VALUES(?,?,?)", (project, agent, json.dumps(policy)))
        return policy

    def selection(self, project: str | None, agent: str) -> dict:
        if not project:  # an all-projects connection that hasn't chosen one yet has no project's policy
            return {}
        row = self.project_store(project).one("SELECT policy FROM agent_selection WHERE project=? AND agent=?", project, agent)
        return json.loads(row["policy"]) if row else {}

    def agent_stall_budget(self, fn, agent=None, agent_id=None):
        """A worker override shared by briefs, compile feedback and release checks."""
        if agent is None and agent_id is not None:
            agent = self.store.one("SELECT name FROM agents WHERE id=?", agent_id)
        if agent is None:
            return None
        name = agent.name if isinstance(agent, Agent) else agent['name']
        project = self.project_store(fn['project_id']).one("SELECT slug FROM projects WHERE id=?", fn['project_id'])
        configured = self.selection(project['slug'], name).get('stall_compiles')
        if configured is not None:
            return configured
        if name not in NON_MODEL_AGENTS and large_plateau(fn) and not near_match(fn['best_score']):
            return LARGE_PLATEAU_BUDGET
        return None

    def attempt_limit(self, agent: Agent, fn) -> tuple[int | None, int]:
        store = self.project_store(fn["project_id"])
        from .app.focused_agents import limits
        if (focused := limits(self, agent, fn, store)) is not None:
            return focused
        slug = store.one("SELECT slug FROM projects WHERE id=?", fn["project_id"])["slug"]
        limit = self.selection(slug, agent.name).get("max_tries")
        used = store.one("SELECT COUNT(*) AS n FROM attempts WHERE function_id=? AND agent_id=?",
                              fn["id"], agent.id)["n"] if limit is not None else 0
        return limit, used

    def focus_target(self,agent,project,function=None):
        from .app.focused_agents import target
        return target(self,agent,project,function)

    def ensure_agent_active(self, agent):
        if agent.id in getattr(self,'_agent_focus',{}):self.focus_target(agent,None)
        if agent.id in getattr(self, '_revoked_manual_agents', ()):
            raise NetworkError('This manual MCP connection was revoked. Create a new connection in the app.')

    @contextmanager
    def attempt_turn(self, agent: Agent, fn):
        # A CLI can submit parallel tool calls: serialize this worker's candidates so two submissions cannot
        # both spend the last allowed try. Never hold the database write lock while compiling.
        store = self.project_store(fn["project_id"])
        from .request_timing import timed_lock
        with timed_lock(store.lock,'write_lock_wait'):
            lock = self._attempt_locks.get((agent.id, fn["id"]))
            if lock is None:
                lock = _WeakRLock()
                self._attempt_locks[(agent.id, fn["id"])] = lock
        with timed_lock(lock,'candidate_lock_wait'):
            from .app.focused_agents import check_target
            self.ensure_agent_active(agent)
            check_target(self, agent, fn)
            self.check_attempt_limit(agent, fn)
            yield

    def check_attempt_limit(self, agent: Agent, fn) -> None:
        """Candidate submissions (including compile errors) count across sessions, per worker and function."""
        store = self.project_store(fn["project_id"])
        if fn["status"] != "open":
            return  # polishing and reads of matched code have their own queue
        limit, used = self.attempt_limit(agent, fn)
        if limit is None or used < limit:
            return
        from .app.focused_agents import scope
        if scope(self, agent):
            raise NetworkError(f"Focused try limit reached ({used}/{limit}). Your best attempt is saved.")
        held = store.one("SELECT 1 FROM claims WHERE function_id=? AND agent_id=?", fn["id"], agent.id)
        if held:
            Network.release(self, agent, fn["name"], "",
                            store.one("SELECT slug FROM projects WHERE id=?", fn["project_id"])["slug"])
        raise NetworkError(f"Max tries reached for {fn['name']} ({used}/{limit}). Your work is saved. "
                           "Call claim_function for another function, or ask the user to raise the limit.")

    def selection_counts(self, project: str, agent: Agent) -> dict:
        """One current policy/blocked scan for the runner; claims still recheck availability."""
        policy = self.selection(project, agent.name)
        cap = self._selection_size(policy)
        proj = self._project(project)
        from .model_checks import tried
        excluded = tried(self, project, agent) if policy.get('model_untried') else set()
        from . import claim_stalls
        paused = claim_stalls.blocked(self, proj, agent)
        unavailable = set(paused) | self._selection_cooling(proj, agent)
        from .app.data_regions import blocked as data_blocked
        excluded.update(data_blocked(self, proj))
        store = self.project_store(project)
        deep_filter = self._deep_pass_filter(store, policy)
        row = store.one(
            "SELECT COUNT(*) selected, "
            "COALESCE(SUM(f.id NOT IN (SELECT value FROM json_each(?))),0) eligible, "
            "COALESCE(SUM(f.id NOT IN (SELECT value FROM json_each(?)) AND "
            "f.id NOT IN (SELECT function_id FROM claims WHERE expires_at>?)),0) available "
            "FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? "
            "AND f.id NOT IN (SELECT value FROM json_each(?)) "
            "AND f.status='open' AND (? IS NULL OR f.n_insns<=?) "
            "AND (?=0 OR (f.best_score>0 AND f.n_insns>0)) AND (? IS NULL OR f.best_score IS NULL OR "
            "MAX(0.0, 100.0 * (1.0 - CAST(f.best_score AS REAL) / MAX(1, f.n_insns * 100))) < ?) "
            "AND (? IS NULL OR (SELECT COUNT(*) FROM attempts a WHERE a.function_id=f.id AND a.agent_id=?) < ?)"
            + deep_filter,
            json.dumps(list(paused)), json.dumps(list(unavailable)), time.time(), project, json.dumps(list(excluded)),
            cap, cap, policy.get("strategy") == "finishing", policy.get('match_below'), policy.get('match_below'), policy.get('max_tries'), agent.id, policy.get('max_tries'))
        return dict(row)

    def _selection_cooling(self, proj, agent: Agent) -> set[int]:
        """The same worker's recent releases are not automatic work, even in a fresh session.

        Startup counts must honor the claim query's cooldown, or the app starts a
        model every thirty seconds just to discover that it cannot claim anything.
        Explicit retry grants and a recorded model switch retain their normal escape.
        """
        store = self.project_store(proj['id'])
        cutoff = self._own_release_cutoff(store, agent.id, time.time(), proj)
        cooling = {r['id'] for r in store.all(
            "SELECT id FROM main.functions WHERE project_id=? AND status='open' AND name IN "
            "(SELECT detail FROM events WHERE project_id=? AND agent_id=? AND kind='release' AND created_at>?)",
            proj['id'], proj['id'], agent.id, cutoff)}
        if cooling:
            from . import claim_stalls
            cooling.difference_update(claim_stalls.grants(self, proj, agent))
        return cooling

    def selection_remaining(self, project: str, agent: Agent, *, include_paused: bool = False, available_only: bool = False) -> int:
        policy = self.selection(project, agent.name)
        cap = self._selection_size(policy)
        from .model_checks import tried
        excluded = tried(self, project, agent) if policy.get('model_untried') else set()
        from . import claim_stalls
        if not include_paused:
            excluded.update(claim_stalls.blocked(self,self._project(project),agent))
        from .app.data_regions import blocked as data_blocked
        excluded.update(data_blocked(self,self._project(project)))
        if available_only:
            excluded.update(self._selection_cooling(self._project(project), agent))
        store = self.project_store(project)
        deep_filter = self._deep_pass_filter(store, policy)
        return store.one(
            "SELECT COUNT(*) AS n FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? "
            "AND f.id NOT IN (SELECT value FROM json_each(?)) "
            "AND (?=0 OR f.id NOT IN (SELECT function_id FROM claims WHERE expires_at>?)) "
            "AND f.status='open' AND (? IS NULL OR f.n_insns<=?) "
            "AND (?=0 OR (f.best_score>0 AND f.n_insns>0)) AND (? IS NULL OR f.best_score IS NULL OR "
            "MAX(0.0, 100.0 * (1.0 - CAST(f.best_score AS REAL) / MAX(1, f.n_insns * 100))) < ?) "
            "AND (? IS NULL OR (SELECT COUNT(*) FROM attempts a WHERE a.function_id=f.id AND a.agent_id=?) < ?)"
            + deep_filter,
            project, json.dumps(list(excluded)), available_only, time.time(), cap, cap, policy.get("strategy") == "finishing", policy.get("match_below"), policy.get("match_below"), policy.get("max_tries"), agent.id,
            policy.get("max_tries"))["n"]

    def selection_wait_reason(self, project: str, agent: Agent, *, counts: dict | None = None) -> tuple[str, str]:
        """Explain the automatic-selection gate without implying its timer resets exhaustion."""
        total = self.project_store(project).one("SELECT COUNT(*) n FROM functions f JOIN projects p ON p.id=f.project_id "
                               "WHERE p.slug=? AND f.status='open' AND f.gone_mark IS NULL", project)["n"]
        counts = counts if counts is not None else self.selection_counts(project, agent)
        selected, eligible = counts['selected'], counts['eligible']
        paused = max(0, selected - eligible)
        facts = [f"{paused} unchanged candidates paused in this worker's selection"] if paused else []
        policy = self.selection(project, agent.name)
        if policy.get('strategy') == 'finishing':
            facts.append(f"Finishing queue takes scored candidates up to {self._selection_size(policy)} instructions")
        elif cap := self._selection_size(policy):
            facts.append(f"Automatic assignments are capped at {cap} instructions")
        if policy.get('only_after_deep_permuter'):
            facts.append("Waiting for open functions to finish the Deep Permuter")
        from .app.boundary_repairs import blocked as boundary_blocked
        review_ids=boundary_blocked(self,self._project(project))
        review_count=self.project_store(project).one("SELECT COUNT(*) n FROM functions WHERE status='open' AND gone_mark IS NULL AND id IN (SELECT value FROM json_each(?))",json.dumps(list(review_ids)))['n']
        if review_count:facts.append(f"{review_count} incomplete entries waiting for boundary review")
        filtered = max(0, total - selected - review_count)
        if filtered:
            facts.append(f"{filtered} open functions excluded by this worker's Work selection")
        if not facts:
            facts.append(f"{total} open functions; none currently available for automatic selection")
        held = self.project_store(project).one("SELECT COUNT(*) n FROM claims c JOIN functions f ON f.id=c.function_id "
                              "JOIN projects p ON p.id=f.project_id WHERE p.slug=? AND f.status='open' "
                              "AND f.gone_mark IS NULL AND c.expires_at>?", project, time.time())["n"]
        why = "; ".join(facts) + f". Project: {total} open functions, {held} currently claimed (counts can overlap)."
        todo = ("No AI request is running. Checks again every 30 seconds; this does not reset paused candidates. "
                "Candidate pauses are shared across agents using the same recorded model after repeated releases or reported exhaustion; other models can still try. "
                "Work resumes when source, build context, symbols, project instructions or repair rules change. "
                "Use Retry paused functions for a bounded fresh turn with this model, or claim an individual function explicitly by name. Change Work selection if functions are filtered out.")
        if review_count:todo += " Boundary entries require Settings → Code coverage → Review & repair boundaries. Keep an intentional entry explicitly to allow agent work."
        return why, todo

    def sdk_functions(self, proj) -> dict:
        """Recorded SDK identities; identification is separate from a verified C match."""
        store = self.project_store(proj["id"])
        return store.read_cache.get(('recorded-sdk', proj['id']), store.read_version('naming', proj['id']),
                                         lambda: self._recorded_sdk_functions(proj))

    def _recorded_sdk_functions(self, proj):
        store = self.project_store(proj["id"])
        out = {}
        for row in store.all("SELECT id,meta FROM functions WHERE project_id=? AND "
                                  "json_extract(meta, '$.naming.method')='sdk_signature'", proj["id"]):
            naming = json.loads(row["meta"])["naming"]
            if naming.get('binary_evidence'):
                continue  # Binary detections must still agree with the current target and corpus selection.
            out[row["id"]] = {"names": [naming.get("source_name") or naming["name"]],
                              "corpora": naming.get("source_corpora", []), "evidence": "recorded SDK signature"}
        return out

    def awaiting_verdict(self, proj) -> dict[str, dict]:
        """The open functions agents said no C makes, short of the agreement that sets them aside (NOT_C_AGENTS of
        NOT_C_MODELS): name -> their verdicts by agent."""
        out = {}
        for r in self.project_store(proj["id"]).all("SELECT name, meta FROM functions WHERE project_id=? AND status='open' AND "
                                "(size IS NULL OR size > 0) AND json_extract(meta, '$.not_c') IS NOT NULL", proj["id"]):
            out[r["name"]] = json.loads(r["meta"])["not_c"]
        return out

    def _tell_user_verdicts_wait(self, proj, waiting: dict[str, dict]) -> None:
        """Tell the user (a notification, once per function) that agents have nothing left but functions they said no
        C makes, which wait for the user's Set aside or another model's agreement. Agents of one model never reach
        NOT_C_MODELS, and two such agents claimed an x86 demo's last function, a hand-written float-to-int helper, a
        dozen times between them, each time writing the same note."""
        with self.project_store(proj["id"]).tx() as db:
            for name, said in waiting.items():
                if db.execute("SELECT 1 FROM events WHERE project_id=? AND kind='not_c' AND detail LIKE ?",
                              (proj["id"], f"{name}: waiting for you%")).fetchone():
                    continue
                models = sorted({v.get("model", "?") for v in said.values()})
                self._event(db, proj["id"], None, "not_c",
                            f"{name}: waiting for you. {len(said)} agent{'s' * (len(said) != 1)} "
                            f"({', '.join(models)}) found no C makes it and nothing else is left: set it aside in its "
                            f"panel, or let an agent of another model look")

    def claim_row(self, agent: Agent, project: str | None = None, function: str | None = None,
                  strategy: str = "easiest", *, batch_from=None):
        """Claim (or renew) a function and return its row, or None when nothing is left."""
        proj = self._project(project) if (project or not function) else None
        if not function:  # the owner's order wins over the agent's, but a function asked for by name still comes
            order = json.loads(proj["config"]).get("claim_order") or ""
            strategy = order if order in CLAIM_ORDERS else strategy
        if strategy not in STRATEGIES:
            raise NetworkError(f"strategy must be one of {', '.join(STRATEGIES)}")
        proj = self._project(project) if (project or function is None) else None
        function = self.focus_target(agent,project,function)
        if batch_from is not None and agent.id in getattr(self,'_agent_focus',{}):return None
        sdk = self.sdk_functions(proj) if proj is not None and not function else {}
        from . import claim_stalls
        blocked = claim_stalls.blocked(self,proj,agent) if proj is not None and not function else []
        from .app.data_regions import blocked as data_blocked
        region_blocked = data_blocked(self,proj) if proj is not None else []
        from .app.agent_proposals import pending_boundary
        # a pending boundary proposal waits for the user; only a claim by name takes its functions
        blocked = list(set(blocked) | set(region_blocked) | (set(pending_boundary(self,proj)) if proj is not None and not function else set()))
        retry_grants = claim_stalls.grants(self,proj,agent) if proj is not None else []
        scope = proj["id"] if proj is not None else self._function(function, None)["project_id"]
        store = self.project_store(scope)
        now = time.time()
        from .app.local_claims import expiry_ids
        identities = expiry_ids(self, store)
        # The automatic pick reads the claim and release history; it reads it here, from a snapshot, not while
        # holding the project's writer: on a game with 48,000 claim events it took 60-900 ms, and every other
        # worker's claim, compile and release queued behind it. The transaction below re-checks the one function
        # picked (still open, still free) and picks again under the writer when it wasn't, so two workers never
        # hold one function.
        with store.tx() as db:  # its own transaction: a claim by name of the set-aside function still drops it
            self._drop_dead_claims(db, agent.id)  # #283: a function set aside while it held it isn't a hold
        plan = candidate = None
        parallel = batch_from is None and parallel_claims(agent)
        if not function and (batch_from is not None or parallel or
                             store.one("SELECT 1 FROM claims WHERE agent_id=?", agent.id) is None):
            plan = self._claim_plan(store, proj, agent, strategy, now, blocked=blocked,
                                    retry_grants=retry_grants, sdk=sdk, batch_from=batch_from)
            candidate = self._claim_pick(lambda sql, args: store._read(sql, args, single=True), *plan)
        with store.tx() as db:
            self.ensure_agent_active(agent)
            region_blocked = data_blocked(self,proj) if proj is not None else []
            blocked = list(set(blocked) | set(region_blocked))
            changes = db.total_changes
            self._expire_claims(db, **identities)
            expired = db.total_changes != changes
            held = db.execute("SELECT f.* FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=?",
                              (agent.id,)).fetchone()
            if held is not None and held["size"] is not None and held["size"] <= 0:
                # #297: a claim from before the fix on a function a split gave no bytes must not keep the agent
                # stuck on it; let it go and choose another below (or say so when it asks for this one by name).
                db.execute("DELETE FROM claims WHERE function_id=?", (held["id"],))
                held = None
            if batch_from is not None:
                held = None
            elif parallel:
                # each claim_function is its own worker's: renew a function it names that this connection holds,
                # otherwise take another one (never a sibling's)
                held = None
                if function:
                    requested = self._function(function, proj['slug'] if proj else None)
                    if db.execute('SELECT 1 FROM claims WHERE function_id=? AND agent_id=?',
                                  (requested['id'], agent.id)).fetchone():
                        held = requested
                if held is None:
                    holds = [r[0] for r in db.execute("SELECT f.name FROM claims c JOIN functions f ON "
                                                      "f.id=c.function_id WHERE c.agent_id=?", (agent.id,))]
                    if len(holds) >= PARALLEL_CLAIMS:
                        raise NetworkError(f"this connection holds {len(holds)} claims ({', '.join(holds)}), the "
                                           f"most it may: release_function one first (get_claims lists them)")
            elif held is not None and function:
                requested = self._function(function, proj['slug'] if proj else None)
                if db.execute('SELECT 1 FROM claims WHERE function_id=? AND agent_id=?',
                              (requested['id'],agent.id)).fetchone():
                    held = requested  # renew any task in an existing batch, not just its first row
            if held is not None:
                if function and held["id"] != self._function(function, proj["slug"] if proj else None)["id"]:
                    want = self._function(function, proj["slug"] if proj else None)["name"]
                    raise NetworkError(f"you already hold {held['name']}; match it or release_function it first (if "
                                       f"{held['name']} needs {want} done first, release_function with "
                                       f"needs=\"{want}\": that records it and hands you {want})")
                fn = held
                db.execute("UPDATE claims SET expires_at=? WHERE function_id=?", (now + self.claim_ttl, fn["id"]))
            elif function:
                fn = self._function(function, proj["slug"] if proj else None)
                if fn["gone_mark"] is not None:
                    raise NetworkError("This entry is archived outside the detected build. Review or undo its boundary decision first.")
                if fn["status"] == "matched":
                    raise NetworkError(f"{fn['name']} is already matched; use get_function to read its source")
                if fn["status"] == "asm":
                    raise NetworkError(f"{fn['name']} is set aside ({set_aside(fn)['set_aside']}): claim another")
                if fn["size"] is not None and fn["size"] <= 0:
                    # #297: nothing to compile or judge. An old split created these; never hand one to an agent.
                    raise NetworkError(f"{fn['name']} has no bytes to decompile (its size is 0): the split gave it "
                                       "no code. Claim another function; the project owner can set it aside or "
                                       "reimport the game.")
                slug = proj["slug"] if proj else db.execute("SELECT slug FROM projects WHERE id=?", (fn["project_id"],)).fetchone()["slug"]
                if fn['id'] in (region_blocked if proj is not None else data_blocked(self,db.execute('SELECT * FROM projects WHERE id=?',(fn['project_id'],)).fetchone())):
                    raise NetworkError('This entry needs boundary/data-region review. Review it in Settings and explicitly keep/resume it before claiming.')
                self.check_attempt_limit(agent, fn)
                selected = self.selection(slug, agent.name)
                if selected.get('model_untried'):
                    from .model_checks import tried
                    if fn['id'] in tried(self, slug, agent):
                        raise NetworkError('This function has already been checked by this model; claim another.')
                if selected.get('only_after_deep_permuter'):
                    has_table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deep_permutation_passes'").fetchone()
                    done = has_table and db.execute(
                        "SELECT 1 FROM deep_permutation_passes WHERE function_id=? AND state='completed'", (fn['id'],)
                    ).fetchone()
                    if not done:
                        raise NetworkError(f"{fn['name']} has not finished the Deep Permuter yet; claim another.")
                below = selected.get("match_below")
                if below is not None and fn["best_score"] is not None:
                    percent = max(0.0, 100.0 * (1.0 - fn["best_score"] / max(1, fn["n_insns"] * 100)))
                    if percent >= below:
                        raise NetworkError(f"{fn['name']} is outside this agent's match percentage filter; claim another")
                if (self.selection((proj or db.execute("SELECT slug FROM projects WHERE id=?", (fn["project_id"],)).fetchone())["slug"], agent.name).get("strategy") or strategy) == "no_compiling_c" and (
                        fn["best_score"] is not None or db.execute(
                            "SELECT 1 FROM attempts WHERE function_id=? AND compiled=1 LIMIT 1", (fn["id"],)).fetchone()):
                    raise NetworkError(f"{fn['name']} already has a recorded compiling C candidate; choose another function")
                other = db.execute("SELECT agent_id, expires_at FROM claims WHERE function_id=?", (fn["id"],)).fetchone()
                if other is not None:
                    owner = self._agent_name(other['agent_id'])
                    if owner == 'you':
                        raise NetworkError(f"{fn['name']} is claimed by the user in the C editor. The user can select Let agents work on this; choose another eligible function meanwhile")
                    raise NetworkError(f"{fn['name']} is claimed by {owner} "
                                       f"for another {int(other['expires_at'] - now) // 60} min")
                self._open_claim(db, fn, agent, now, proj)
            else:
                if plan is None:  # its claim ran out (or a batch started) since the look before the transaction
                    plan = self._claim_plan(store, proj, agent, strategy, now, blocked=blocked,
                                            retry_grants=retry_grants, sdk=sdk, batch_from=batch_from)
                    candidate, expired = None, True
                plan[1]["stalled"] = json.dumps(blocked)
                fn = None
                if candidate is not None and candidate["id"] not in blocked:
                    fn = db.execute("SELECT * FROM functions WHERE id=? AND status='open' AND id NOT IN "
                                    "(SELECT function_id FROM claims)", (candidate["id"],)).fetchone()
                # the function picked outside was taken meanwhile, or leases ran out that may free a better one:
                # pick again under the writer, as every claim did before
                if fn is None and (candidate is not None or expired):
                    fn = self._claim_pick(lambda sql, args: db.execute(sql, args).fetchone(), *plan)
                if fn is None:
                    return None
                trial_plan = plan[1].get('routing_trial') or {}
                if fn['id'] in trial_plan.get('arms', {}) and not routing_experiment.available(db, proj['id'], fn['id'], trial_plan):
                    normal = plan[1] | {'route_preferred': trial_plan['normal_preferred'],
                                        'route_deferred': trial_plan['normal_deferred']}
                    fn = self._claim_pick(lambda sql, args: db.execute(sql, args).fetchone(), plan[0], normal)
                    if fn is None:
                        return None
                    trial_plan = {}
                if fn['id'] in retry_grants and fn['id'] not in claim_stalls.grants(self,proj,agent):
                    return None  # a same-model worker consumed this grant before our claim transaction
                self._open_claim(db, fn, agent, now, proj)
                if trial_plan:
                    routing_experiment.start(db, fn, agent, now, trial_plan)
            if proj is not None and fn['id'] in retry_grants:claim_stalls.consume(self,proj,fn,agent,db)
            # a wait that's over has had its turn at the front once it's claimed
            db.execute("DELETE FROM waits WHERE function_id=? AND needs_id IN (SELECT id FROM functions "
                       "WHERE status='matched')", (fn["id"],))
        return fn

    def _open_claim(self, db, fn, agent, now, proj):
        db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fn["id"], agent.id, now, now + self.claim_ttl))
        self._event(db, fn["project_id"], agent.id, "claim", fn["name"])
        if fn['abandons'] >= ESCALATE_AFTER and agent.name not in NON_MODEL_AGENTS:
            proj = proj or db.execute("SELECT * FROM projects WHERE id=?", (fn['project_id'],)).fetchone()
            claim_routing.start(db, fn, agent, now, claim_routing.build_profiles(proj)(fn), proj)

    def _claim_plan(self, store, proj, agent: Agent, strategy: str, now: float, *, blocked, retry_grants, sdk,
                    batch_from):
        """The automatic claim's query and its named arguments. Only reads, through
        `store` (a snapshot outside the transaction, or the writer's own connection inside it): what it reads orders
        and filters the queue, and the claim transaction re-checks the function it takes."""
        policy = self.selection(proj["slug"], agent.name)
        from .model_checks import tried as model_tried
        excluded = model_tried(self, proj['slug'], agent) if policy.get('model_untried') else set()
        custom = bool(policy.get("strategy"))
        strategy = policy.get("strategy") or strategy
        # agents are registered in the catalog: a project database's own agents table is empty, and routing and
        # the kin preference read it there, so neither ran once projects had databases of their own
        names = {r["id"]: r["name"] for r in self.store.all("SELECT id, name FROM agents")}
        # Explicit user ordering wins over adaptive routing and release penalties. Leases and the
        # agent's recent-release exclusion still prevent two workers or a tight retry loop.
        preferred, deferred = [], []
        if not custom and json.loads(proj['config']).get('claim_order') not in CLAIM_ORDERS:
            preferred, deferred = claim_routing.routes(store, proj, agent, now, names)
        routing_trial = routing_experiment.plan(store, proj, preferred, deferred, policy) if batch_from is None else {}
        if routing_trial:
            overlap = {fid for fid, side in routing_trial['arms'].items() if side == 'overlap'}
            preferred = preferred + [fid for fid in deferred if fid in overlap]
            deferred = [fid for fid in deferred if fid not in overlap]
        family = model_family(agent.name)
        kin = [agent_id for agent_id, name in names.items() if model_family(name) == family]
        tried = store.one("SELECT SUM(status = 'matched') AS won, SUM(status = 'matched' OR attempts > 0) "
                          "AS tried FROM functions WHERE project_id=? AND status != 'asm'", proj["id"])
        overall = (tried["won"] or 0) / tried["tried"] if tried["tried"] else 0.5
        caps = [cap for cap in (self._selection_size(policy, strategy), CLAIM_SIZE_CAP.get()) if cap is not None]
        args = {"retry_grants": json.dumps(retry_grants),
                "batch_sdk": json.dumps(batch_from.get("deferred", []) if batch_from is not None else []),
                "batch_unit": batch_from["unit"] if batch_from is not None else None,
                "batch_limit": batch_from["limit"] if batch_from is not None else None,
                "model_tried": json.dumps(list(excluded)), "stalled": json.dumps(blocked), "sdk": json.dumps(list(sdk)),
                "pid": proj["id"], "agent": agent.id, "name": agent.name, "kin": json.dumps(kin),
                "cooled": now - RELEASE_COOLDOWN,
                "overall": overall, "route_preferred": json.dumps(preferred), "route_deferred": json.dumps(deferred),
                "routing_trial": routing_trial,
                "mine": self._own_release_cutoff(store, agent.id, now, proj), "custom": custom,
                "below": policy.get("match_below"), "tries": policy.get("max_tries"),
                "max_insns": min(caps, default=None),
                "machine_pending": json.dumps(self._machine_pending(proj, agent))}
        return claim_query(strategy, deep_pass_filter=self._deep_pass_filter(store, policy)), args

    def _machine_pending(self, proj, agent: Agent) -> list[int]:
        """The functions autopilot's running pass will still try (a machine draft through the judge, or a
        deterministic repair of saved C): the automatic claim takes them after everything else, so a model's tokens
        go to functions the free tries already had. Both queues go smallest first, so before this a helper started
        with a project's autopilot took the very functions autopilot was about to match. Only an order: a helper
        with nothing else left still gets one. A project's config `"machine_first": false` turns it off; an agent's
        own strategy (`custom`) skips it like the other preferences."""
        if agent.name in MACHINE_AGENTS or not json.loads(proj["config"] or "{}").get("machine_first", True):
            return []
        state = getattr(self, "autopilots", {}).get(proj["slug"]) or {}
        if state.get("state") != "running":
            return []
        pending = state.get("_pending")
        return sorted(pending.copy()) if pending else []  # (a copy in one step: autopilot's lanes take from it)

    @staticmethod
    def _claim_pick(read, query: str, args: dict):
        """The function the claim query puts first, through `read(sql, named_args)`; a weak model that finds only
        what stronger models are for takes it anyway: better tried than idle."""
        fn = read(query, args)
        if fn is None and args["route_deferred"] != "[]":
            fn = read(query, args | {"route_deferred": "[]"})
        return fn

    @release_operation("release")
    def release(self, agent: Agent, function: str, notes: str, project: str | None = None, not_c: bool = False, claim_token: str = "", *, handoff=None, room_evidence=None) -> str:
        """An agent gives a function back: its claim ends, its notes stay for the next agent, and the function
        counts one more give-up (the claim order puts those later). `not_c`: the agent found no C makes its code
        (NOT_C_AGENTS)."""
        fn = self._function(function, project)
        store = self.project_store(fn["project_id"])
        from .search_notes import boilerplate
        notes = "" if boilerplate(notes) else notes
        if not_c and not notes.strip():
            raise NetworkError("say in notes why no C makes it: the next agents and the user read it")
        progress = self.claim_progress(agent, fn)
        with store.tx() as db:
            row = db.execute("SELECT agent_id FROM claims WHERE function_id=?", (fn["id"],)).fetchone()
            if row is None or row["agent_id"] != agent.id:
                raise NetworkError(f"you don't hold a claim on {fn['name']}")
            from .app import agent_review
            review_facts = (agent_review.facts(self,store.one('SELECT * FROM projects WHERE id=?',fn['project_id']),fn)
                            if agent_review.CONCERN.search(notes) or agent_review.load(self,agent_review.PREFIX+str(fn['id']),project_id=fn['project_id']) else None)
            if handoff is not None:
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',
                           (agent_review.EXPERIMENT + str(fn['id']), json.dumps(dict(handoff, released_at=time.time()))))
            db.execute("DELETE FROM claims WHERE function_id=?", (fn["id"],))
            db.execute("UPDATE functions SET abandons=abandons+1 WHERE id=?", (fn["id"],))
            if notes.strip() and agent_notes.save(db, fn["project_id"], fn["id"], agent.id, notes.strip(), agent_name=agent.name,
                                                room_evidence=room_evidence):
                self._event(db, fn["project_id"], agent.id, "note", fn["name"])
            self._event(db, fn["project_id"], agent.id, "release", fn["name"])
            said = self._not_c(db, fn, agent, notes.strip()) if not_c else ""
        from . import claim_stalls
        claim_stalls.released(self,fn,agent=agent,exhausted=bool(progress and progress['compiles'] and progress['no_better'] >= progress['after']))
        from . import candidate_quality
        candidate_quality.capture(self,fn,agent,notes,progress)
        from .app import agent_review
        agent_review.observe(self,fn,agent,notes,progress,snapshot=review_facts)
        saved = 'Your best attempt is kept.'
        if notes.strip():
            saved += ' Your findings are saved for the next agent.'
        return f"Released {fn['name']}. {saved}{said} Call claim_function for a new one."

    def _not_c(self, db, fn, agent: Agent, why: str) -> str:
        """An agent's verdict that no C makes fn's code; with NOT_C_AGENTS agents of NOT_C_MODELS models agreeing, fn
        is set aside (status asm). Returns what to tell the agent."""
        meta = json.loads(db.execute("SELECT meta FROM functions WHERE id=?", (fn["id"],)).fetchone()["meta"] or "{}")
        reader=getattr(self,'console',None)
        project=db.execute('SELECT * FROM projects WHERE id=?',(fn['project_id'],)).fetchone()
        boundary=reader(project).boundary_reason(fn['target'] or b'') if reader else None
        if meta.get('boundary_review') or boundary:
            return ' No assembly verdict recorded: review the incomplete target boundary first; the function remains available.'
        if (blocker := assembly_blocker(why)):
            meta['not_c'] = {name:vote for name,vote in meta.get('not_c',{}).items() if name != agent.name and not assembly_blocker(vote.get('why',''))}
            meta['assembly_review'] = {'reason':blocker, 'notes':why[:NOTE_CHARS], 'agent':agent.name, 't':time.time()}
            db.execute('UPDATE functions SET meta=? WHERE id=?',(json.dumps(meta),fn['id']))
            return ' No assembly verdict recorded. '+blocker+' The function remains available; findings are saved in notes.'
        meta['not_c'] = {name:vote for name,vote in meta.get('not_c',{}).items() if not assembly_blocker(vote.get('why',''))}
        said = meta.setdefault("not_c", {})
        said[agent.name] = {"model": model_of(agent.name), "why": why[:NOTE_CHARS], "t": time.time()}
        models = sorted({v["model"] for v in said.values()})
        if len(said) < NOT_C_AGENTS or len(models) < NOT_C_MODELS:
            db.execute("UPDATE functions SET meta=? WHERE id=?", (json.dumps(meta), fn["id"]))
            return (f" Your verdict that no C makes it is counted ({len(said)} of {NOT_C_AGENTS} agents, "
                    f"{len(models)} of {NOT_C_MODELS} models): it's set aside once enough agree.")
        meta["asm_code"] = f"{len(said)} agents ({', '.join(models)}) found no C makes it: {why}"
        db.execute("UPDATE functions SET status='asm', meta=? WHERE id=? AND status='open'", (json.dumps(meta), fn["id"]))
        self._event(db, fn["project_id"], agent.id, "not_c",
                    f"{fn['name']}: set aside, {len(said)} agents of {len(models)} models found no C makes it")
        return f" With yours, {len(said)} agents of {len(models)} models agree no C makes it: it's set aside now."

    def not_c_from_notes(self, slug: str) -> int:
        """Open functions agents' notes agree no C makes (NOT_C_NOTE: NOT_C_AGENTS agents of NOT_C_MODELS models) set
        aside as the verdict would: a project whose agents said so before release_function took a verdict (a DS game:
        26 functions, each confirmed by six agents in turn) gets them out of the way when it's checked again. Never a
        function the user gave back. Returns how many."""
        pid = self._project(slug)["id"]
        store = self.project_store(pid)
        said: dict[int, dict] = collections.defaultdict(dict)
        # notes from before pieces were joined to a function were about a piece, not about it (decompdecomp's note
        # on a join says so): they don't count
        joined = {r["function_id"]: r["t"] for r in store.all(
            "SELECT n.function_id, MAX(n.created_at) AS t FROM notes n WHERE "
            "n.project_id=? AND n.agent_id=? AND n.text LIKE '%joined%' GROUP BY n.function_id", pid,
            (self.store.one("SELECT id FROM agents WHERE name='decompdecomp'") or {'id':None})['id'])}
        from .app.project_labels import label
        rows = store.all("SELECT n.function_id,n.text,n.created_at,n.agent_id FROM notes n "
                         "JOIN functions f ON f.id=n.function_id WHERE f.project_id=? AND "
                         "f.status='open' AND (f.meta IS NULL OR f.meta NOT LIKE '%\"reopened\"%') ORDER BY n.id", pid)
        for r in label(self, rows, {'name':'agent_id'}, require=('name',)):
            if r["name"] in ("you", "decompdecomp", *MACHINE_AGENTS) or r["created_at"] <= joined.get(r["function_id"], float("-inf")) \
                    or not NOT_C_NOTE.search(r["text"]) or assembly_blocker(r["text"]):
                continue
            said[r["function_id"]][r["name"]] = {"model": model_of(r["name"]), "why": r["text"][:NOTE_CHARS],
                                                 "t": r["created_at"], "from": "note"}
        n = 0
        with store.tx() as db:
            for fid, verdicts in said.items():
                models = sorted({v["model"] for v in verdicts.values()})
                if len(verdicts) < NOT_C_AGENTS or len(models) < NOT_C_MODELS:
                    continue
                meta = json.loads(db.execute("SELECT meta FROM functions WHERE id=?", (fid,)).fetchone()["meta"] or "{}")
                if meta.get('boundary_review'):
                    continue
                why = max(verdicts.values(), key=lambda v: v["t"])["why"].split("\n")[0][:300]
                meta["not_c"] = {**{name:v for name,v in meta.get("not_c", {}).items() if not assembly_blocker(v.get("why", ""))}, **verdicts}
                meta["asm_code"] = f"{len(verdicts)} agents ({', '.join(models)}) said in their notes that no C makes it: {why}"
                db.execute("UPDATE functions SET status='asm', meta=? WHERE id=? AND status='open'", (json.dumps(meta), fid))
                name = db.execute("SELECT name FROM functions WHERE id=?", (fid,)).fetchone()["name"]
                self._event(db, pid, None, "not_c", f"{name}: set aside, {len(verdicts)} agents of {len(models)} models "
                                                    "said in their notes that no C makes it")
                n += 1
        return n

    def set_aside_by_you(self, function: str, project: str | None = None, why: str = "", library: bool = False) -> None:
        """The user sets a function aside: no C makes it (hand-written assembly, a piece of another function). Their
        word needs no agents agreeing (theirs is the project); "Give it back to the agents" undoes it. Never
        "matched": only the judge says that.
        `library`: a function that already matches but isn't the game's own code (an SDK or compiler-runtime routine
        some other compiler's tail call happened to match: a 64-bit division helper filed under a 2009 GCC). It leaves
        the matched count and polishing like any set-aside function; its matched C stays in the row, and giving it back
        to the agents opens it again."""
        fn = self._function(function, project)
        store = self.project_store(fn["project_id"])
        allowed = ("open", "matched", "asm") if library else ("open",)
        if fn["status"] not in allowed:
            raise NetworkError(f"{fn['name']} isn't open (it's {fn['status']}): only an open function can be set aside"
                               + (" (a matched one only as library code)" if fn["status"] == "matched" else ""))
        if fn["status"] == "asm" and not self.refilable_as_library(fn):
            raise NetworkError(f"{fn['name']} is already set aside as library code, or by the project's library setting: "
                               "there is nothing to refile.")
        why = why.strip() or ("library or runtime code, not the game's own" if library else "no C makes it")
        meta = {k: v for k, v in json.loads(fn["meta"] or "{}").items() if k != "reopened"}
        meta["not_c"] = {**meta.get("not_c", {}), "you": {"model": "you", "why": why[:NOTE_CHARS], "t": time.time()}}
        meta["asm_code"] = f"you set it aside{' as library code' if library else ''}: {why}"
        if fn["status"] == "matched":
            meta["was_matched"] = True
        with store.tx() as db:
            db.execute("DELETE FROM claims WHERE function_id=?", (fn["id"],))
            db.execute("UPDATE functions SET status='asm', meta=? WHERE id=? AND status=?", (json.dumps(meta), fn["id"], fn["status"]))
            self._event(db, fn["project_id"], None, "not_c", f"{fn['name']}: set aside by you ({why[:120]})")

    @staticmethod
    def refilable_as_library(fn) -> bool:
        """Whether a set-aside function is filed as plain hand-written assembly (an agents' verdict, a set-aside rule, or the
        user's word) and could be library code instead: libultra's exception handler and its dispatcher were filed by
        `asm_reason` as assembly, and nothing could say what they are. Not one already identified as SDK code, set aside
        by the project's library setting, or filed as library code."""
        meta = json.loads(fn["meta"] or "{}")
        return (fn["status"] == "asm" and bool(meta.get("asm_code")) and not meta.get("verified_assembly")
                and not meta.get("set_aside") and "library code" not in str(meta["asm_code"]))

    def joined(self, function: str, project: str | None = None) -> None:
        """Pieces were joined to `function`: what set it aside (its shape, agents' verdicts) was about a piece of it,
        so it's open again, and the shape rules and notes written after the join (not_c_from_notes) decide anew. On a
        DS game an 8-byte piece agents agreed no C makes took seven more pieces, became a 276-byte function, and
        stayed set aside. Library code stays where the project put it (#52's set_aside)."""
        try:
            fn = self._function(function, project)
        except NetworkError:
            return
        meta = json.loads(fn["meta"] or "{}")
        if fn["status"] != "asm" or meta.get("set_aside"):
            return
        meta = {k: v for k, v in meta.items() if k not in ("asm_code", "asm_twin", "not_c")}
        with self.project_store(fn['project_id']).tx() as db:
            db.execute("UPDATE functions SET status='open', meta=? WHERE id=? AND status='asm'", (json.dumps(meta), fn["id"]))
            self._event(db, fn["project_id"], None, "reopen", f"{fn['name']}: open again (pieces were joined to it)")

    def reopen(self, function: str, project: str | None = None) -> None:
        """The user gives a set-aside function back to the agents (they think C makes it after all): the agents'
        verdicts on it are forgotten, and no check sets it aside again."""
        fn = self._function(function, project)
        store = self.project_store(fn["project_id"])
        meta = {k: v for k, v in json.loads(fn["meta"] or "{}").items() if k not in ("not_c", "asm_code", "asm_twin", "verified_assembly")}
        with store.tx() as db:
            db.execute("UPDATE functions SET status='open', meta=? WHERE id=? AND status='asm'",
                       (json.dumps({**meta, "reopened": True}), fn["id"]))
            self._event(db, fn["project_id"], None, "reopen", f"{fn['name']}: open again (you gave it back to the agents)")

    def set_aside_again(self, function: str, project: str | None, meta: dict) -> None:
        """Undo of `reopen`: the function is filed as it was (`meta` is what `reopen` took off it), when nothing has
        happened to it since: it is still open and unclaimed."""
        fn = self._function(function, project)
        if fn["status"] != "open" or self.project_store(fn["project_id"]).one(
                "SELECT 1 FROM claims WHERE function_id=?", fn["id"]):
            raise NetworkError(f"{fn['name']} is not open and free any more; there is nothing to file again.")
        with self.project_store(fn["project_id"]).tx() as db:
            db.execute("UPDATE functions SET status='asm', meta=? WHERE id=? AND status='open'", (json.dumps(meta), fn["id"]))
            self._event(db, fn["project_id"], None, "not_c", f"{fn['name']}: set aside again (the agents' reopening was undone)")

    def release_stopped(self, agent_ids, *, project: str | None = None) -> list[str]:
        """The claims of agents whose process is gone, released at once instead of holding their
        functions until CLAIM_TTL runs out: after an update or a restart of the app, every open function looked held
        by helpers that had died with it. Not counted as giving up. Each function freed gets a 'freed' event (one
        without a function when the agent held none), which ends the agent's run: what it released before no longer
        keeps it off those functions (SELF_RELEASE_WINDOW). Returns the functions released."""
        freed = []
        agent_ids = list(agent_ids)
        if not agent_ids:return freed
        # A single helper belongs to one project. Stopping it must not open or
        # write every idle project's operational database. Shutdown keeps the full sweep.
        if project is not None:
            proj = Network._project(self, project)
            stores = [(self.project_store(proj['id']), [proj['id']])]
        else:
            stores = self.project_stores()
        for store, projects in stores:
            with store.tx() as db:
                for aid in agent_ids:
                    scope = '' if project is None and store is self.store else ' AND f.project_id IN (SELECT value FROM json_each(?))'
                    args = (aid,) if project is None and store is self.store else (aid, json.dumps(projects))
                    rows = db.execute("SELECT f.id,f.project_id,f.name FROM claims c JOIN functions f ON f.id=c.function_id "
                                      "WHERE c.agent_id=?" + scope, args).fetchall()
                    for r in rows:
                        db.execute('DELETE FROM claims WHERE function_id=? AND agent_id=?', (r['id'], aid))
                        self._event(db, r['project_id'], aid, 'freed', r['name'])
                        freed.append(r['name'])
                    if not rows:
                        # Each independent queue needs its own run boundary, even
                        # when this worker held nothing there at shutdown.
                        for pid in ([None] if project is None and store is self.store else projects):
                            self._event(db, pid, aid, 'freed', '')
        return freed

    def release_local_claims(self) -> list[str]:
        """When the app starts: none of its own helpers (origin 'local') is running yet, so whatever they hold is left
        over from the last run. Agents that run elsewhere (a room's members, an agent using the MCP server) may still
        be working: theirs keep the CLAIM_TTL rule; so do the user's own claims and decompdecomp's workers'."""
        ids = [r["id"] for r in self.store.all("SELECT id FROM agents WHERE origin='local' AND name NOT IN "
                                               f"({', '.join('?' * (1 + len(MACHINE_AGENTS)))})",
                                               "you", *MACHINE_AGENTS)]
        if not ids:
            return []
        identities = json.dumps(ids)
        recent = time.time() - SELF_RELEASE_WINDOW
        freed = []
        if self._project_files is None:
            stores = self.project_stores()
        else:
            # A peek first: opening every project to look for leftovers kept all 302 of a home open from the start.
            # Only a project its helpers left claims or an unfinished release in is opened.
            leftover = ("SELECT EXISTS(SELECT 1 FROM claims WHERE agent_id IN (SELECT value FROM json_each(?))) OR "
                        "EXISTS(SELECT 1 FROM events INDEXED BY idx_events_time WHERE created_at>? AND kind='release' "
                        "AND agent_id IN (SELECT value FROM json_each(?))) AS any")
            stores = [(self.project_store(row['id']), [row['id']])
                      for row in self.store.all('SELECT id FROM projects ORDER BY id')
                      if (self.peek_project(row['id'], leftover, identities, recent, identities) or {}).get('any')]
        for store, projects in stores:
            # Recover only agents with a lease or a release that can still affect
            # their next claim. Most local identities are historical.
            with store.tx() as db:
                claims = db.execute(
                    "SELECT f.id,f.project_id,f.name,c.agent_id FROM claims c JOIN functions f ON f.id=c.function_id "
                    "WHERE c.agent_id IN (SELECT value FROM json_each(?)) ORDER BY c.agent_id,f.id",
                    (identities,)).fetchall()
                boundaries = db.execute(
                    "SELECT DISTINCT e.agent_id,e.project_id FROM events e INDEXED BY idx_events_time "
                    "WHERE e.created_at>? AND e.kind='release' AND e.agent_id IN (SELECT value FROM json_each(?)) "
                    "AND NOT EXISTS (SELECT 1 FROM events b WHERE b.agent_id=e.agent_id "
                    "AND b.kind IN ('freed','stopped') AND b.created_at>=e.created_at)",
                    (recent, identities)).fetchall()
                owned = set(projects)
                reset = set()
                for row in claims:
                    if store is not self.store and row["project_id"] not in owned:
                        continue
                    db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (row["id"], row["agent_id"]))
                    self._event(db, row["project_id"], row["agent_id"], "freed", row["name"])
                    freed.append(row["name"])
                    reset.add(row["agent_id"])
                for row in boundaries:
                    if row["agent_id"] in reset or (store is not self.store and row["project_id"] not in owned):
                        continue
                    self._event(db, row["project_id"], row["agent_id"], "freed", "")
                    reset.add(row["agent_id"])
        return freed

    def get_function(self, function: str, project: str | None = None, agent: Agent | None = None) -> str:
        return self._brief(self._function(function, project), agent, header="VIEW")

    def _brief(self, fn, agent: Agent | None, header: str) -> str:
        store = self.project_store(fn["project_id"])
        from .app import claim_state
        if header == "CLAIMED" and agent and claim_state.fast():
            return claim_state.brief(self,fn,agent,header)
        proj = store.one("SELECT * FROM projects WHERE id=?", fn["project_id"])
        ctx = self._context(proj["id"], fn["unit"])
        claim = store.one("SELECT * FROM claims WHERE function_id=?", fn["id"])
        from . import candidate_quality
        lines = [f"## {header}: {proj['slug']}/{fn['name']}",
                 f"size {fn['size']} bytes, {fn['n_insns']} instructions, arch {proj['arch']}, "
                 f"context.h v{ctx['version']} ({len(ctx['header'].splitlines())} lines)"]
        if "description" in fn.keys() and fn["description"]:  # written by the polishing agents (app/readable.py)
            lines.append(f"description: {fn['description']}")
        cfg = json.loads(proj["config"])
        own = compiler_for(cfg, fn["vram"], fn)
        if own is not cfg.get("compiler"):  # a range built by another compiler than the rest of the game
            lines.append(f"compiled with {own['toolchain']} {' '.join(own['flags'])}: this address range's compiler, "
                         f"not the project's")
        if own.get('toolchain'):
            lines.append(f"compiler ID: {own['toolchain']}; compiler_experiments compiler=\"current\" retains it")
        if claim:
            from .release_receipts import token
            lines.append("claim_token: "+token(self,fn,claim))
            who = "you" if agent and claim["agent_id"] == agent.id else self._agent_name(claim["agent_id"])
            lines.append(f"claimed by {who}, lease expires in {int(claim['expires_at'] - time.time()) // 60} min "
                         f"(each compile_and_diff renews it)")
        if fn["status"] != "matched":
            kept = self._last_diffs.get((agent.id, fn["id"])) if agent else None
            lines.append(move_on_brief(fn, self.agent_stall_budget(fn, agent), kept[0] if kept else None))
            lines += self.tried_at_best(fn)
        if fn["status"] == "matched":
            lines += [f"MATCHED by {self._agent_name(fn['matched_agent_id'])} {_ago(fn['matched_at'])}:",
                      "```c", fn["matched_source"].strip(), "```"]
        assembly = self._asm_text(fn, proj)
        compact = header == 'CLAIMED' and fn['best_source'] and fn['best_score'] is not None and 0 < fn['best_score'] <= max(1,fn['n_insns'])*5
        if compact and len(assembly.splitlines()) > 40:
            kept = self._last_diffs.get((agent.id,fn['id'])) if agent else None
            if kept:
                lines += ['', '### Saved mismatch evidence', scoring.render_rows(kept[0],context=2,max_rows=16)]
            assembly = '\n'.join(assembly.splitlines()[:40])
            lines += ['Near-match brief: first 40 target lines. Use get_assembly(start,limit) or get_function(section=full) for full evidence.']
        lines += ["", "### Target assembly", "```asm", scoring.compact_asm(assembly), "```"]
        if not compact:
            lines += self._extra_brief(fn, proj)
        lines += tried_brief(fn)
        if fn["status"] != "matched":
            if fn["best_source"]:
                lines += ["", f"### Best attempt so far: score {fn['best_score']} by "
                              f"{self._agent_name(fn['best_agent_id'])} ({fn['attempts']} attempts total) — "
                              f"start from this", "```c", fn["best_source"].strip(), "```"]
                from .app.best_warnings import brief_lines, draft_lines
                lines += brief_lines(fn) + draft_lines(fn)
            elif fn["seed"]:
                lines += ["", "### Machine draft (m2c): its control flow and arithmetic are usually right, its types "
                              "and names usually wrong. Start from it and fix those", "```c", fn["seed"].strip(), "```"]
        from .app import profile_attempts
        lines += profile_attempts.brief_lines(self, proj, fn)
        notes = self.notes_for_brief(fn)
        if notes:
            lines += ["", "### Notes from previous agents on this function", *notes]
        from .app.knowledge import service
        from .app.repair_ranking import evidence
        if tips := service(self).relevant(fn, evidence(self, fn['id'], agent.id if agent else None)):
            lines += ['', *tips]
        lines += self.dependency_brief(fn)
        if fn["unit"] and fn["unit"] in self._unit_contexts(proj["id"]):
            lines.insert(2, f"source unit {fn['unit']}: call get_context with function=\"{fn['name']}\" for its header")
        if header == "CLAIMED":
            lines += ["", self._next_step(proj, ctx)]
        lines += candidate_quality.brief(self,fn)
        return "\n".join(lines)

    def notes_for_brief(self, fn, best_text: str = "", show: int | None = None, when: bool = True) -> list[str]:
        """A function's notes for its brief (brief_notes), with when its best score was first reached."""
        store = self.project_store(fn["project_id"])
        rows = store.all("SELECT n.text,n.created_at,n.agent_id,n.score_before,n.score_after,n.handoff_inputs FROM notes n "
                              f"WHERE n.function_id=? AND n.text != 'Deep permutation turn ended; improvements shared.' "
                              f"ORDER BY n.created_at DESC,n.id DESC LIMIT {BRIEF_NOTES * 8}", fn["id"])
        from .app.project_labels import label
        if not rows:
            return []
        rows = label(self, rows, {'name':'agent_id'})
        best_at = None
        if fn["status"] != "matched" and fn["best_score"] is not None:
            row = store.one("SELECT MIN(created_at) AS t FROM attempts WHERE function_id=? AND score=?",
                                 fn["id"], fn["best_score"])
            best_at = row["t"] if row else None
        from .search_notes import useful
        inputs = agent_notes.current_inputs(self, store, fn) if any(row['handoff_inputs'] for row in rows) else None
        return brief_notes(useful(rows), fn, best_at, best_text, show, when, current_inputs=inputs)

    def _next_step(self, proj, ctx) -> str:
        """The brief's last line for the agent that claimed the function."""
        return ("Next: read context.h with get_context, write C for this function, and iterate with "
                "compile_and_diff until score is 0. Submit only the function body (plus any helper "
                "declarations); context.h is included automatically.")

    # --------------------------------------------------------- compile & diff

    def attempt_limit_note(self, agent: Agent, function: str, project: str | None) -> str:
        fn = self._function(function, project)
        limit, used = self.attempt_limit(agent, fn)
        if fn["status"] == "open" and limit is not None and used >= limit:
            from .app.focused_agents import scope
            if scope(self, agent):
                return f"\nFocused try limit reached ({used}/{limit}). Your best attempt is saved. End this session."
            return (f"\nMax tries reached ({used}/{limit}); this function is released and your best attempt is saved. "
                    "Call claim_function for the next function.")
        return ""

    def compile_and_diff(self, agent: Agent, function: str, source: str, project: str | None = None) -> str:
        text = self.attempt(agent, function, source, project)["text"]
        return text + self.attempt_limit_note(agent, function, project)

    @trial
    def attempt(self, agent: Agent, function: str, source: str, project: str | None = None) -> dict:
        with self.attempt_turn(agent, self._function(function, project)):
            result = self._attempt_unlimited(agent, function, source, project)
            for key in ('exact','new_match','adopted'):result.setdefault(key,False)
            return result

    def _verify_saved_match(self, project_id, name, source, credit, readable, check_cancel, *,
                            previous_source, removed_status):
        """Apply a saved contribution's verdict without making the previous match claimable during compilation."""
        store = self.project_store(project_id)
        with store.tx() as db:
            fn = db.execute("SELECT * FROM functions WHERE project_id=? AND name=?", (project_id, name)).fetchone()
            if fn is None or fn["status"] != "matched" or fn["matched_source"] != previous_source:
                raise NetworkError(f"{name} changed during saved verification. Check saved progress again.")
            if source is None and not removed_status:
                raise NetworkError(f"Saved C for {name} is unavailable. Restore its source and check saved progress again.")
            score = None
            if source is not None:
                proj = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
                ctx = self._context(project_id, fn["unit"])
                exact, score, settings = self._saved_match_verdict(proj, ctx["header"], fn, source)
                check_cancel()
                if exact:
                    # Keep the author's original attribution and timestamp for the
                    # same C, while refreshing the proof under the current inputs.
                    same = source.rstrip() == (fn["matched_source"] or "").rstrip()
                    if same:
                        source = fn["matched_source"]
                    self._record(fn, credit, 0, source, ctx["version"], matched=True,
                                 via="saved_recheck", effective_settings=settings, retain_match_credit=same,
                                 verified_replacement=True)
                    db.execute("UPDATE functions SET readable=? WHERE id=? AND readable IS NOT ?",
                               (int(readable), fn["id"], int(readable)))
                    return True
                self._record(fn, credit, score, source, ctx["version"], best=False, via="saved_recheck",
                             effective_settings=settings)

            # A confirmed mismatch (or an explicit deletion) is the first point
            # at which the function may join the claim queue.
            if source is None:
                check_cancel()
                best = (None, None, None)
            elif score is None:
                best = (fn["matched_source"], fn["matched_agent_id"], max(1, fn["n_insns"] or 1) * 100)
            else:
                best = (source, credit.id, score)
            db.execute("UPDATE functions SET status=?,matched_source=NULL,matched_agent_id=NULL,matched_at=NULL,"
                       "readable=0,best_source=?,best_agent_id=?,best_score=? WHERE id=?",
                       ("open" if source is not None else removed_status, *best, fn["id"]))
            why = "saved source did not verify" if source is not None else "saved source was removed"
            self._event(db, project_id, credit.id, "reopen", f"{name}: {why}")
            return False

    def _saved_match_verdict(self, proj, header, fn, source):
        # A stale result requests fresh compilation outside both the project
        # lock and the write transaction.
        result = self._attempt_compilation(proj, header, source, fn)
        if result.ok:
            cand, verdict, _ = self._evaluate(fn, proj, result.obj)
            if cand is not None:
                diff = self._score_candidate(fn, proj, cand, verdict)
                return diff.bytes_match, diff.score, getattr(result, "effective_settings", None)
        elif re.search(r"Unknown section type|converter did not produce a big-endian ELF32|"
                       r"Missing [^\n]*reinstall|compiler timed out|process exceeded|compiler exited with -\d+", result.log, re.I):
            raise NetworkError("The compiler could not complete the saved verification. "
                               "Check the toolchain and try again.\n" + result.log.strip())
        return False, None, getattr(result, "effective_settings", None)

    def _score_candidate(self, fn, proj, cand, verdict):
        return self._compare_candidate(proj, self._target_obj(fn, proj), cand, verdict)

    def _compare_candidate(self, proj, target, candidate, verdict=None, *, advisory=False):
        from .app import attempt_workers

        args = (target, candidate, verdict)
        console = getattr(self, "console", None)
        native = attempt_workers.active() and console is not None and console(proj).rust_desktop_judge
        if advisory and not native:
            return score_candidate(*args)
        return attempt_workers.run("score", (*args, True) if native else args, lambda: score_candidate(*args))

    def _attempt_unlimited(self, agent: Agent, function: str, source: str, project: str | None = None) -> dict:
        """Compile, score and record one attempt. Returns {"text", "score", "matched"} (score None: didn't compile)."""
        fn = self._function(function, project)
        store = self.project_store(fn["project_id"])
        proj = store.one("SELECT * FROM projects WHERE id=?", fn["project_id"])
        now = time.time()

        self.check_attempt_limit(agent, fn)

        # Claim bookkeeping first: you can't score (or get credit) on someone else's function.
        from .app.local_claims import expiry_ids
        identities = expiry_ids(self, store)
        with store.tx() as db:
            self._expire_claims(db, **identities)
            current = db.execute("SELECT * FROM functions WHERE id=?", (fn["id"],)).fetchone()
            if current is None:
                raise NetworkError("This function was removed. Call claim_function for the next function.")
            if current["status"] == "matched" and fn["status"] != "matched":
                raise NetworkError(f"{current['name']} is already matched. Call claim_function for the next function.")
            fn = current
            claim = db.execute("SELECT agent_id FROM claims WHERE function_id=?", (fn["id"],)).fetchone()
            scratch = fn["status"] == "matched"
            if not scratch:
                if claim is None:
                    # #283: a claim left on a set-aside function isn't a hold (a polishing claim on a matched one is)
                    self._drop_dead_claims(db, agent.id, ("open", "matched"))
                    held = db.execute("SELECT 1 FROM claims WHERE agent_id=?", (agent.id,)).fetchone()
                    if held:
                        from .app.claim_state import ownership_hint
                        raise NetworkError(ownership_hint(self,agent,fn["project_id"]))
                    self._open_claim(db, fn, agent, now, proj)
                elif claim["agent_id"] != agent.id:
                    owner = self._agent_name(claim['agent_id'])
                    hint = ('the user in the C editor. The user can select Let agents work on this to release it; choose another eligible function meanwhile.' if owner == 'you' else owner)
                    raise NetworkError(f"{fn['name']} is claimed by {hint}")
                else:
                    db.execute("UPDATE claims SET expires_at=? WHERE function_id=?", (now + self.claim_ttl, fn["id"]))

        ctx = self._context(proj["id"], fn["unit"])
        if not scratch:
            # An agent's miss that doesn't improve the function: scored by the gateway's native judge, recorded here.
            from .app import native_compile_and_diff
            if (native := native_compile_and_diff.attempt(self, agent, fn, proj, ctx, source)) is not None:
                return native
        result = self._attempt_compilation(proj, ctx["header"], source, fn)

        if not result.ok:
            if re.search(r"Unknown section type|converter did not produce a big-endian ELF32|Missing [^\n]*reinstall", result.log, re.I):
                raise NetworkError("Toolchain infrastructure failure; this did not consume a repair attempt. Fix the compiler/converter setup before retrying.\n" + result.log.strip())
            self._record(fn, agent, None, source, ctx["version"], effective_settings=getattr(result,"effective_settings",None))
            text = f"❌ COMPILE ERROR (context v{ctx['version']})\n{result.log.strip()}"
            return {"text": text, "score": None, "matched": False}

        key = self.judged_object_key(fn, proj, ctx['header'], source, result.obj)
        if not scratch and (again := self.repeat_of(key, agent, fn, checked_object=True)) is not None:
            return again

        cand, verdict, problems = self._evaluate(fn, proj, result.obj)
        if cand is None:
            self._record(fn, agent, None, source, ctx["version"], effective_settings=getattr(result,"effective_settings",None))
            text = (f"❌ Compiled, but the object has no function named `{fn['name']}`. "
                    f"Define it with exactly that name (non-static).")
            return {"text": text, "score": None, "matched": False}
        d = self._score_candidate(fn, proj, cand, verdict)
        checks = self._candidate_checks(fn, proj, result.obj)
        matched_now = d.bytes_match and not scratch
        # A matched function's new source that the judge verifies as exact replaces the saved one (a cleaner program
        # for the same bytes); the same C again is only a recheck, and anything short of exact never replaces it.
        rematch = bool(scratch and d.bytes_match and not same_source(fn, source))
        last = store.one("SELECT score FROM attempts WHERE function_id=? AND agent_id=? AND score IS NOT NULL "
                              "ORDER BY id DESC LIMIT 1", fn["id"], agent.id)
        self._record(fn, agent, d.score, source, ctx["version"], matched=matched_now or rematch,
                     effective_settings=getattr(result,"effective_settings",None), mismatch_rows=d.rows,
                     **({"verified_replacement": True, "replacement": True} if rematch else {}))
        self.keep_diff(agent.id, fn["id"], self._search_rows(fn, proj, result.obj, d.rows))
        compiled_output = {'fingerprint': cand.fingerprint(), 'granularity': 'function'}

        if rematch:
            return {"text": f"✅ {fn['name']} was already matched, and this source is byte-identical too: it is the saved "
                            "source now (the previous matching source stays in the function's history).",
                    "score": 0, "matched": True, "exact": True, "new_match": False, "adopted": True,
                    "replaced": True, "checks": checks, "compiled_output": compiled_output}
        if scratch:
            head = f"(scratch — {fn['name']} was already matched) score {d.score}"
            if d.bytes_match:head += '; EXACT recheck of the saved source'
        elif d.bytes_match:
            return {"text": f"✅ MATCH! {fn['name']} is byte-identical to the target ({fn['n_insns']} instructions). "
                            f"Credited to {agent.name}; your claim is released. Call claim_function for the next one."
                            f"{self.dependents_note(fn['id'], project_id=fn['project_id'])}"
                            + ("\n" + checks["message"] if checks.get("message") else ""),
                    "score": 0, "matched": True, "exact": True, "new_match": True, "adopted": True,
                    "checks": checks, "compiled_output": compiled_output}
        else:
            best = store.one("SELECT best_score FROM functions WHERE id=?", fn["id"])["best_score"]
            head = (f"score {d.score} ({scoring.percent_text(d.percent)} match) — best so far {best}. "
                    f"Target {len([r for r in d.rows if r[1]])} insns, yours {len([r for r in d.rows if r[2]])}.")
            head += self._what_changed(d, last["score"] if last else None, best)
            if d.rows and all(m == " " for m, _, _ in d.rows):
                head += ("\nNOT A MATCH YET: every instruction reads the same, but the bytes differ"
                         + (" because of the linking notes at the end: fix those." if problems else
                            ": an encoding the listing doesn't show (branch form, an immediate, a relocation)."))
        if checks.get("link"):
            head += "\n" + checks["link"]["message"]
        if checks.get("address_mismatches") or checks.get("jump_tables"):
            head += "\n" + checks["message"]
        from .app.callee_frame_evidence import messages as callee_writes
        if getattr(self, "is_rom", lambda _:False)(proj):
            head += ''.join('\n'+message for message in callee_writes(self, proj, fn, d.rows))
        warn = f"\ncompiler output:\n{result.log.strip()}" if result.log.strip() else ""
        if problems:
            warn += "\nwhen linking your code at the function's address:\n" + "\n".join(f"- {p}" for p in problems)
        from .source_lines import mismatches as source_mismatches
        from .source_lines import render as render_source_lines
        lines_from = (self.line_object(proj, ctx["header"], source, fn, result) if self._wants_line_twin(d.rows) else None) or result.obj
        mapped = source_mismatches(lines_from, fn["name"], d.rows, source,
                                   filename="func.cpp" if getattr(result,"language","c") == "c++" else "func.c",arch=proj['arch'])
        text = f"{head}\n{d.render()}{render_source_lines(mapped, source)}{warn}"
        if not scratch:
            self.remember_compile(key, agent, fn, text, d.score)
            text += self.same_score_and_seen_note(fn["id"], agent.id, d.score, source, project_id=fn["project_id"])
        selected = store.one('SELECT best_source FROM functions WHERE id=?',fn['id'])
        return {"text": text + self.stall_note(fn["id"], agent.id, project_id=fn["project_id"]), "score": d.score,
                "matched": False, "exact": d.bytes_match, "new_match": False,
                "adopted": bool(not scratch and selected and selected['best_source']==source),
                "checks": checks, "compiled_output": compiled_output}

    @staticmethod
    def _what_changed(d: scoring.DiffResult, last: int | None, best: int | None = None) -> str:
        """What the agent's last change did, and where the first difference is now: one small change per compile
        works best, and an agent that sees which way the score moved knows whether to keep or undo it."""
        said = ""
        if last is not None:
            said = ("\nYour last change: no effect on the score." if d.score == last else
                    f"\nYour last change made it better ({last} → {d.score}): keep it." if d.score < last else
                    f"\nYour last change made it worse ({last} → {d.score}): undo it, or it fixed one thing and broke another.")
        if best is not None and d.score > best:
            said = said.replace(': keep it.', '; this recovers from your previous attempt.')
            said += (f"\nSaved best is {best}; this candidate is still {d.score - best} points worse. "
                     'Use get_candidate(base="saved_best") to restore that starting point, or continue a bounded exploration. '
                     'Recovery above the inherited best does not reset the move-on budget.')
        same, total, row = scoring.first_mismatch(d.rows)
        if row is not None:
            mark, target, yours = row
            said += (f"\nThe first {same} of {total} target instructions match; the first difference "
                     f"({scoring.MARKERS.get(mark, mark)}): target `{target or '-'}`, yours `{yours or '-'}`.")
        return said

    def _search_rows(self, fn, proj, obj, fallback):
        """Advisory rows; ROM adapters can provide physical linked operands without changing verdicts."""
        return fallback

    def keep_diff(self, agent_id: int, function_id: int, rows: list, legend: str = scoring.LEGEND) -> None:
        """A compile's diff rows, kept for last_diff (memory only: the next compile replaces them)."""
        key = (agent_id, function_id)
        with self._last_diffs_lock:
            self._last_diffs[key] = (list(rows), legend)
            self._last_diffs.move_to_end(key)
            while len(self._last_diffs) > MAX_LAST_DIFFS:
                self._last_diffs.popitem(last=False)

    def last_diff(self, agent: Agent, function: str, project: str | None = None, context: int = 2) -> str:
        """The full diff of this agent's last compile of a function, every differing row: compile_and_diff shows the
        first 60 rows and cut the rest (27 to 181 rows in one project), and the only way to see them was another
        compile. Costs no compile."""
        fn = self._function(function, project)
        kept = self._last_diffs.get((agent.id, fn["id"]))
        if kept is None:
            raise NetworkError(f"no compile of {fn['name']} by you since the app started: compile_and_diff first")
        rows, legend = kept
        context = max(0, min(int(context or 0), 10))
        return (f"Full diff of your last compile of {fn['name']} ({len(rows)} rows; not a new compile):\n"
                + scoring.render_rows(rows, context, max_rows=len(rows) * (2 * context + 2) + 10, run=len(rows) + 1,
                                      legend=legend, more_hint=False))

    def stall_status(self, function_id: int, agent_id: int, *, project_id: int | None = None) -> dict:
        """Where an agent stands against a function's move-on number: one count for compile_and_diff's results,
        the brief and release_function. The compiles of its current claim (with no claim, its last
        STALL_LOOKBACK). Compile results once counted the agent's last compiles across claims while release_function
        counted the claim's and said "no better in 8 compiles in a row" whatever the count was: in one project a
        release was refused with the last 4 of 7 no better, then let through after exactly one more compile, so
        agents spent a compile to get past the check (446 push-backs, 36 of them improved after it)."""
        store = self.project_store(project_id) if project_id is not None else self.store
        row = store.one("SELECT n_insns, project_id, abandons, best_score FROM functions WHERE id=?", function_id)
        custom = self.agent_stall_budget(row, agent_id=agent_id) if row else None
        after = custom if custom is not None else stall_budget((row["n_insns"] if row else 0) or 0,
                                                               row["best_score"] if row else None)
        claim = store.one("SELECT claimed_at FROM claims WHERE function_id=? AND agent_id=?", function_id, agent_id)
        baseline = None
        if claim is not None:
            start = claim["claimed_at"] or 0
            rows = store.all("SELECT score,score_before,diff_digest,created_at FROM attempts WHERE function_id=? AND agent_id=? AND created_at >= ? "
                                  "ORDER BY id", function_id, agent_id, start)
            scores = [r["score"] for r in rows]
            digests = [r["diff_digest"] for r in rows]
            baseline = rows[0]["score_before"] if rows else None
            quiet = quiet_minutes([(r["score"], r["created_at"]) for r in rows], start,
                                  baseline if rows else (row["best_score"] if row else None))
        else:
            start = None
            quiet = None
            rows = store.all(f"SELECT score,diff_digest FROM attempts WHERE function_id=? AND agent_id=? ORDER BY id DESC "
                                  f"LIMIT {max(STALL_LOOKBACK, after + 1)}", function_id, agent_id)
            scores = [r["score"] for r in reversed(rows)]
            digests = [r["diff_digest"] for r in reversed(rows)]
        status = {"claimed_at": start, "compiles": len(scores), "no_better": _no_better(scores, baseline, digests), "after": after, "inherited_best": baseline,
                  "best": min((s for s in scores if s is not None), default=None), "quiet_minutes": quiet}
        status["handoff"] = handoff_due(status)
        status["handoff_clock"] = handoff_clock_ran_out(status)
        return status

    def stall_note(self, function_id: int, agent_id: int, *, project_id: int | None = None) -> str:
        """Every compile result's last line: where the agent stands against the function's move-on number and, once
        it's reached, the nudge to release: functions that match mostly do in the first few tries, and the agent's
        time is better spent on the next one. Big functions get longer (a quarter of Mario Party 6's agent matches
        over 64 instructions took more than 4 compiles, and those functions hold most of the code left):
        STALL_BUDGET. release_function lets a release through exactly when this says to move on."""
        st = self.stall_status(function_id, agent_id, project_id=project_id)
        if not st["compiles"]:
            return ""
        since, after = st["no_better"], st["after"]
        if since < after:
            return f"\n\nMove-on count: {stall_line(since, after)}." + handoff_line(st)
        from .release_receipts import instruction
        action=instruction(self,function_id,agent_id,project_id=project_id)
        st_best = st.get("best") if st.get("best") is not None else st.get("inherited_best")
        combine = (" Before releasing a near-match, try compile_variants(combine=true) with your individually neutral "
                   "edits, and read guide(\"near-match\")." if near_match(st_best) else "")
        return (f"\n\n⏭ Move on: {stall_line(since, after)}. {action}.{combine} "
                "Use this claim_token on the first release and on retries. Then claim the next function; "
                "your best attempt stays saved for whoever comes next.")

    def claim_progress(self, agent: Agent, fn) -> dict | None:
        """This agent's claim on `fn` as release_function judges it: stall_status, the same count compile_and_diff
        shows. None: no claim."""
        st = self.stall_status(fn["id"], agent.id, project_id=fn["project_id"])
        return None if st["claimed_at"] is None else st

    # ---------------------------------------------------------- prerequisites

    def wait_for(self, agent: Agent, fn, needs) -> None:
        """Record that `fn` needs `needs` done first (see WAITING)."""
        store = self.project_store(fn["project_id"])
        with store.tx() as db:
            db.execute("INSERT OR REPLACE INTO waits(function_id, needs_id, agent_id, created_at) VALUES(?,?,?,?)",
                       (fn["id"], needs["id"], agent.id, time.time()))
            self._event(db, fn["project_id"], agent.id, "waits", f"{fn['name']} -> {needs['name']}")

    def dependency_brief(self, fn) -> list[str]:
        """For a brief: what this function waits for, and what waits for it."""
        store = self.project_store(fn["project_id"])
        out = []
        row = store.one("SELECT n.name,n.status,w.agent_id FROM waits w JOIN functions n ON n.id=w.needs_id "
                        "WHERE w.function_id=?", fn['id'])
        if row is not None:
            from .app.project_labels import label
            row = label(self, [row], {'agent':'agent_id'})[0]
        if row is not None and fn["status"] != "matched":
            if row["status"] == "matched":
                out += ["", f"### {row['name']} matches now: {row['agent'] or 'an agent'} found this function needs it "
                            f"first (a callee or an inlined helper): read its code (get_function) and use it here."]
            elif store.one("SELECT 1 FROM waits WHERE function_id=(SELECT id FROM functions WHERE name=? AND "
                                "project_id=?) AND needs_id=?", row["name"], fn["project_id"], fn["id"]):
                out += ["", f"### Needs {row['name']}, which needs this one: they depend on each other (a caller and its "
                            "callee, each one's convention coming from the other), so work on them together: "
                            f"compile_and_diff(function=\"{fn['name']}, {row['name']}\", source=both definitions)."]
            else:
                out += ["", f"### Waits for {row['name']}: {row['agent'] or 'an agent'} found this function needs it "
                            f"first. This is a historical agent report, not proof that its body must match. "
                            f"Inspect the actual call and fix declarations here; do not repeat needs to skip work. "
                            f"New dependency pivots require original direct-call evidence and obey pause rules."]
        waiting = store.all("SELECT b.name FROM waits w JOIN functions b ON b.id=w.function_id WHERE w.needs_id=? "
                                 "AND b.status='open' ORDER BY b.name LIMIT 8", fn["id"])
        if waiting and fn["status"] != "matched":
            out += ["", f"### Waited for by {', '.join(r['name'] for r in waiting)}: they need this one first, so "
                        "matching it unblocks them."]
        return out

    def dependents_note(self, function_id: int, *, project_id=None) -> str:
        """For a match: the functions that were waiting for it."""
        store = self.project_store(project_id) if project_id is not None else self.store
        rows = store.all("SELECT b.name FROM waits w JOIN functions b ON b.id=w.function_id WHERE w.needs_id=? "
                              "AND b.status='open' ORDER BY b.name LIMIT 6", function_id)
        if not rows:
            return ""
        return (f"\nWaiting for this one: {', '.join(r['name'] for r in rows)}. They come first in the queue now; "
                f"claim_function(function=\"{rows[0]['name']}\") takes one next.")

    def _record(self, fn, agent: Agent, score: int | None, source: str, ctx_version: int, matched: bool = False,
                compiled: bool | None = None, via: str = "agent", effective_settings=None,
                prepared_header=None, prepared_inputs=None, prepared_compiler=None, before_record=None, restoring_exact=False, prepared_assembly=False, write_wait=None, exact_inputs=None,
                best: bool = True, retain_match_credit: bool = False, mismatch_rows=(), handoff_inputs=None,
                verified_replacement: bool = False, replacement: bool = False):
        """An attempt. `best`: False for one whose code can't stay in the source (it breaks matched neighbours), so
        it never becomes the best that briefs offer and a release puts back.
        Only explicit, verified source updates may publish over an existing match. `replacement`: that update is an
        exact source for an already matched function: it becomes the saved source, the match's credit and date stay,
        the previous source is kept in the attempts (history), and the function is no longer counted readable."""
        store = self.project_store(fn["project_id"])
        now = time.time()
        compiled = score is not None if compiled is None else compiled
        improved = False
        steering = self._steering(fn, source, score, mismatch_rows, best=best)  # (compiles outside the writer)
        with store.tx(wait=write_wait) as db:
            if before_record is not None:
                before_record()  # scoped callers can reject revoked or stale work before any writes
            current = db.execute("SELECT * FROM functions WHERE id=?", (fn["id"],)).fetchone()
            if current is None:
                raise NetworkError("The target inputs changed during compilation. Recheck the updated project.")
            already_matched = current['status'] == 'matched'
            if already_matched and (matched or fn['status'] != 'matched') and not verified_replacement:
                raise NetworkError(f"{current['name']} is already matched. Call claim_function for the next function.")
            if exact_inputs is not None:
                if not matched or score != 0:
                    raise NetworkError('Only a freshly verified exact match can preserve its compile context.')
                if (source != exact_inputs['source'] or
                        (effective_settings or {}).get('compiler', exact_inputs['compiler']) != exact_inputs['compiler']):
                    raise NetworkError('The compiled source or profile differs from the captured exact-match inputs. Recheck the match.')
                from .app.exact_match_inputs import publish
                ctx_version = publish(self, db, current, exact_inputs, ctx_version, agent)
                current = db.execute('SELECT * FROM functions WHERE id=?', (fn['id'],)).fetchone()
            if prepared_assembly:
                if not (matched and score==0 and prepared_header is not None and prepared_inputs is not None and current['status']=='asm'):
                    raise NetworkError('Assembly reconsideration requires an explicitly approved exact prepared bundle.')
                from .app.source_preparation import inputs
                proj=db.execute('SELECT * FROM projects WHERE id=?',(current['project_id'],)).fetchone()
                if inputs(self,proj,current)!=prepared_inputs:
                    raise NetworkError('Assembly candidate inputs changed. Run its source check again.')
                meta={k:v for k,v in json.loads(current['meta'] or '{}').items() if k not in ('not_c','asm_code','asm_twin')}
                db.execute("UPDATE functions SET status='open',meta=? WHERE id=?",(json.dumps({**meta,'reopened':True}),current['id']))
                self._event(db,current['project_id'],agent.id,'reopen',current['name']+': exact local source bundle verified')
                current=db.execute('SELECT * FROM functions WHERE id=?',(fn['id'],)).fetchone()
            if prepared_compiler is not None:
                if not matched or prepared_header is None or score != 0:
                    raise NetworkError("Only a reverified exact prepared bundle can change its compiler profile.")
                from .app.prepared_evidence import publish_profile
                prepared_inputs = publish_profile(self, db, current, prepared_inputs, prepared_compiler, agent)
            # A compiler check can finish while this candidate is still compiling with the old flags.
            # Keep that attempt as evidence, but never turn its old-profile verdict into a new green status.
            proj = db.execute("SELECT * FROM projects WHERE id=?", (fn["project_id"],)).fetchone()
            config = json.loads(proj["config"])
            used = (effective_settings or {}).get("compiler")
            own = compiler_for(config, current["vram"], current) if used else None
            stale = bool(score is not None and used and any(used.get(k) != own.get(k) for k in ("toolchain", "flags")))
            if restoring_exact and not (matched and score==0 and prepared_header is not None and prepared_inputs is not None):
                raise NetworkError('Saved-match restoration requires a fresh exact source/header verdict.')
            if prepared_header is not None:
                from .app.source_preparation import promote_context
                if stale or score is None or (current['best_score'] is not None and score >= current['best_score']
                        and not (restoring_exact and current['status']=='open' and matched and score==0)):
                    raise NetworkError("The prepared candidate no longer improves this function. Run the pass again.")
                ctx_version = promote_context(self, db, current, prepared_inputs, prepared_header, agent)
                current = db.execute("SELECT * FROM functions WHERE id=?", (fn['id'],)).fetchone()
            if via == 'agent' and score is not None and config.get('kind') != 'fork':
                tested = current if prepared_header is not None else fn
                handoff_inputs = agent_notes.rom_inputs(store.one, proj, tested, ctx_version, used)
            attempt = db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,created_at,via,handoff_inputs,diff_digest) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (fn["id"], agent.id, score, compiled, ctx_version, source, now, via, handoff_inputs,
                        diff_digest(mismatch_rows) if score else None)).lastrowid
            self.repair_feedback.attempt(db, current, attempt, ctx_version, effective_settings,
                                         mismatch_rows if score and score > 0 else ())
            if mismatch_rows or matched:
                from .app.stub_candidates import record as record_stub
                record_stub(db, fn["id"], source, () if matched else mismatch_rows)
            if matched and not stale:
                from .match_bundle import capture as capture_bundle
                capture_bundle(db,current,attempt,source,ctx_version,effective_settings)
                self.repair_feedback.capture(db, current, source, agent.id, via, ctx_version, attempt)
            if not matched and not stale and (not used or all(used.get(k)==own.get(k) for k in ("toolchain","flags"))):
                from .match_bundle import failed_recheck
                if failed_recheck(db,fn,attempt,source,score):
                    self._event(db,fn['project_id'],agent.id,'regression',fn['name'])
            db.execute("UPDATE functions SET attempts=attempts+1,last_checked=? WHERE id=?", (now, fn["id"]))
            from . import candidate_quality
            reported = not matched and candidate_quality.reported_source(self, current, source)
            # a `switch` without its labels is a wrong program: never the best, and any real program replaces one
            from .app.lost_labels import lost_labels
            if score is not None and not stale and not reported and best and not lost_labels(source):
                wrong = lost_labels(current['best_source'])
                improved = db.execute("UPDATE functions SET best_score=?, best_source=?, best_agent_id=?, last_improved=CASE WHEN ? THEN ? ELSE last_improved END "
                                      "WHERE id=? AND status='open' AND (? OR best_source IS NULL OR best_score IS NULL OR best_score > ?)",
                                      (score, source, agent.id, score < (fn["n_insns"] or 0) * 100, now, fn["id"], wrong, score)).rowcount
                if improved:
                    if via == 'agent' and score > 0:
                        claim_routing.remember_focus(db, current, proj['arch'], mismatch_rows, handoff_inputs, ctx_version)
                    from .app.permuter_inputs import external_seed
                    external_seed(db, current, source, agent.name)
            if (via == "agent" and not stale and current['status'] == 'open'
                    and current['abandons'] >= ESCALATE_AFTER and agent.name not in NON_MODEL_AGENTS):
                claim_routing.tested(db, proj, current, agent, matched and score == 0 and not retain_match_credit)
            if matched and not stale and replacement and already_matched and score == 0:
                self._replace_match(db, current, agent, source)
            elif matched and not stale and not retain_match_credit:
                db.execute("UPDATE functions SET status='matched', matched_source=?, matched_agent_id=?, "
                           "matched_at=?, best_score=0, best_source=? WHERE id=?",
                           (source, agent.id, now, source, fn["id"]))
                self._release_matched_claim(db,fn['id'],agent.id)
                if not already_matched:
                    self._event(db, fn["project_id"], agent.id, "match", fn["name"])
            db.execute('UPDATE attempts SET score_before=?,score_improved=?,steering=? WHERE id=?',
                       (current['best_score'], int(bool(improved or (matched and not stale and current['status'] != 'matched'))),
                        steering, attempt))

        if stale:
            raise NetworkError("Compiler settings changed while this candidate was compiling. Your attempt is saved; compile it again with today's settings.")
        if not matched and fn["status"] == "open":
            try:
                self.check_attempt_limit(agent, fn)
            except NetworkError:
                pass  # the attempt itself still returns its diff; the next claim moves on
        if matched and not retain_match_credit and not replacement:
            store.after_commit(lambda: self.on_match(store.one("SELECT * FROM projects WHERE id=?", fn["project_id"]), fn["id"], agent))
            from .app import global_types
            store.after_commit(lambda: global_types.learn(self, store.one("SELECT * FROM projects WHERE id=?", fn["project_id"]), fn, source))
        elif improved:
            self.on_improvement(store.one("SELECT * FROM projects WHERE id=?", fn["project_id"]), fn["id"])

    PARENT_ROWS_KEPT = 64

    def _steering(self, fn, source: str, score: int | None, rows, *, best: bool = True) -> str | None:
        """The steering tag of an attempt (steering.py): set only on a variant that beats the function's saved best
        and adds dead-looking code, so most attempts cost nothing here. Never blocks or raises: a variant that can't be
        classified is recorded untagged. Remembers the rows of every improving variant, the next one's parent."""
        try:
            if score is None or not rows or not best or fn["status"] == "matched":
                return None
            parent, parent_score = fn["best_source"], fn["best_score"]
            improves = parent_score is None or score < parent_score
            if improves:
                kept = self.__dict__.setdefault("_parent_rows", {})
                kept[fn["id"], hashlib.sha256(source.encode()).hexdigest()] = list(rows)
                while len(kept) > self.PARENT_ROWS_KEPT:
                    del kept[next(iter(kept))]
            if not improves or not parent or parent == source or not steering.dead_looking(parent, source):
                return None
            return steering.encode(steering.classify(self.parent_rows(fn, parent), rows, parent, source))
        except Exception:
            logging.getLogger("decompdecomp").debug("steering tag skipped", exc_info=True)
            return None

    def parent_rows(self, fn, source: str):
        """The judge's rows for `source` (a variant's parent) against the target: what this process judged most
        recently, else compiled again in ROM mode. None: a project's build can't compile a second source beside the
        one on disk, so a variant whose parent this process never judged goes untagged there."""
        key = (fn["id"], hashlib.sha256(source.encode()).hexdigest())
        found = getattr(self, "_parent_rows", {}).get(key)
        if found is not None:
            return found
        store = self.project_store(fn["project_id"])
        proj = store.one("SELECT * FROM projects WHERE id=?", fn["project_id"])
        if not getattr(self, "is_rom", lambda _: False)(proj):
            return None
        ctx = self._context(proj["id"], fn["unit"])
        result = self._attempt_compilation(proj, ctx["header"], source, fn)
        if not result.ok:
            return None
        cand, verdict, _ = self._evaluate(fn, proj, result.obj)
        return None if cand is None else self._score_candidate(fn, proj, cand, verdict).rows

    def _replace_match(self, db, current, agent: Agent, source: str) -> None:
        """An already matched function's new exact source (the judge verified it) is the saved one. The previous
        matching source is kept as an exact attempt, so history has it whatever wrote it, and the function goes back
        to unpolished: polishing's own path (RomPolish._readable) writes readable=1 afterwards."""
        self.keep_matching_history(db, current, current['matched_source'])
        db.execute("UPDATE functions SET matched_source=?, best_source=?, best_score=0, readable=0, "
                   "unpolished_source=NULL WHERE id=?", (source, source, current['id']))
        self._event(db, current['project_id'], agent.id, "rematch", current['name'])

    def keep_matching_history(self, db, current, old: str | None) -> None:
        """`old`, a source that matched, stays among the function's attempts (once), before a new one replaces it."""
        if old and not db.execute("SELECT 1 FROM attempts WHERE function_id=? AND score=0 AND source=?",
                                  (current['id'], old)).fetchone():
            db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,created_at) "
                       "VALUES(?,?,0,1,0,?,?)", (current['id'], current['matched_agent_id'] or 0, old,
                                                 current['matched_at'] or time.time()))

    def _release_matched_claim(self, db, function_id, matching_agent_id=None):
        """The saved match owns the function; notify its displaced worker only after commit."""
        owner=db.execute('SELECT c.agent_id,f.name,f.project_id FROM claims c JOIN functions f ON f.id=c.function_id '
                         'WHERE c.function_id=?',(function_id,)).fetchone()
        if owner and owner['agent_id']!=matching_agent_id and (notify:=getattr(self,'on_external_match',None)):
            def handoff():
                try:notify(owner['agent_id'],owner['name'],owner['project_id'])
                except Exception:
                    # Worker notification must never turn a committed match into a failed save.
                    logging.getLogger('decompdecomp').exception('Could not redirect worker after an external match')
            self.project_store(owner['project_id']).after_commit(handoff)
        db.execute('DELETE FROM claims WHERE function_id=?',(function_id,))

    def on_improvement(self, proj, function_id: int) -> None:
        """A better unfinished candidate was saved; subclasses may schedule bounded reuse."""

    def on_match(self, proj, function_id: int, agent: Agent | None = None, *, after: bool = True) -> None:
        """A function just matched (subclasses try its code on its twins)."""

    # -------------------------------------------------------- shared context

    def edit_context(self, agent: Agent, project: str | None, old: str, new: str, message: str,
                     function: str | None = None, *, progress=None) -> str:
        """Exact-string edit of a header. Accepted only if every already-matched function compiled against
        that header still matches with the new one — that's the project's test suite. `progress`: told how far
        that check has got."""
        if function:
            fn = self._function(function, project)
            proj = self.project_store(fn["project_id"]).one("SELECT * FROM projects WHERE id=?", fn["project_id"])
            unit = self._effective_unit(fn, self._unit_contexts(proj["id"]))
        else:
            proj = self._project(project)
            if self._unit_contexts(proj["id"]):
                raise NetworkError(f"{proj['slug']} has one header per source file: pass `function` to edit the "
                                   f"header that function compiles against")
            unit = ""
        store = self.project_store(proj["id"])
        if not message.strip():
            raise NetworkError("give a short commit message explaining the change")
        for _ in range(3):
            ctx = self._context(proj["id"], unit)
            header = ctx["header"]
            if old:
                from .textedit import replace_once

                new_header = replace_once(header, old, new, "the header")
            else:
                new_header = header.rstrip("\n") + "\n\n" + new.strip("\n") + "\n"
            members = self._matched_using(proj, unit)
            from .context_preflight import conflicts
            incompatible=conflicts(new_header,members)
            if incompatible:
                listing='\n'.join(f'- {fn}: conflicting extern {name}' for fn,name in incompatible[:8])
                return ('❌ REJECTED by declaration preflight; no regression compiles run. Keep declarations candidate-local.\n'+listing)
            # Rejections only: exact header bytes and all judge inputs distinguish trials. A short
            # process-local lifetime also limits effects of external tool/environment changes.
            symbols = store.all('SELECT * FROM symbols WHERE project_id=? ORDER BY name',proj['id'])
            state = repr((dict(proj),unit,ctx['version'],header,new_header,
                          [dict(m) for m in members],[dict(row) for row in symbols],
                          self._generation.get(proj['id'],0)))
            key=hashlib.sha256(state.encode()).hexdigest()
            with store.lock:
                gate = self._context_trial_locks.get((proj['id'], unit))
                if gate is None:
                    gate = _WeakRLock()
                    self._context_trial_locks[(proj['id'], unit)] = gate
            with gate:
                cached=self._context_rejections.get(key)
                if cached and time.monotonic()-cached[0]<120:
                    if self._context(proj['id'],unit)['version']!=ctx['version']:
                        continue
                    return 'Cached rejected header edit (no regression compiles run).\n'+cached[1]
                broken = self.regression_test(proj, new_header, only=members, progress=progress)
                if broken:
                    listing = "\n".join(f"- {name}: {why}" for name, why in broken[:10])
                    result=(f"❌ REJECTED: the edit breaks {len(broken)} already-matched function(s), so the header "
                            f"stays at v{ctx['version']}.\n{listing}\nKeep the declaration candidate-local unless a safe shared change is needed.")
                    self._context_rejections[key]=(time.monotonic(),result)
                    while len(self._context_rejections)>32:
                        self._context_rejections.popitem(last=False)
                    return result
            with store.tx() as db:
                if self._latest_version(db, proj["id"], unit) != ctx["version"]:
                    continue  # someone else committed meanwhile: re-apply on top and re-test
                version = self._next_version(db, proj["id"])
                db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                           "VALUES(?,?,?,?,?,?,?)", (proj["id"], version, new_header, agent.id, message.strip(), time.time(), unit))
                self._event(db, proj["id"], agent.id, "context", f"v{version}{f' ({unit})' if unit else ''}: {message.strip()}")
            return f"✅ header is now v{version} (all {len(members)} matched functions that use it still match)."
        raise NetworkError("the header is being edited heavily right now; re-read it and retry")

    def rename_symbol(self, agent: Agent, project: str | None, old: str, new: str, message: str = "") -> str:
        """Project-wide refactor: rename an identifier (field, type, global, function param...) in every
        header *and* in every matched source / best attempt, then regression-test the result.
        The rename is textual (whole words), so it is meant for unique names like `unk_1C` or `func_80012345`."""
        proj = self._project(project)
        store = self.project_store(proj["id"])
        ident = re.compile(r"^[A-Za-z_]\w*$")
        if not (ident.match(old) and ident.match(new)):
            raise NetworkError("old and new must be C identifiers")
        word = re.compile(rf"\b{re.escape(old)}\b")
        for _ in range(3):
            units = self._unit_contexts(proj["id"])
            current = {u: self._context(proj["id"], u) for u in ({""} | units)}
            changed = {u: word.sub(new, c["header"]) for u, c in current.items() if word.search(c["header"])}
            if not changed:
                raise NetworkError(f"`{old}` does not occur in any header")
            matched = store.all("SELECT * FROM functions WHERE project_id=? AND status='matched'", proj["id"])
            rewritten = {r["id"]: word.sub(new, r["matched_source"]) for r in matched}
            header_for = lambda fn: changed.get(self._effective_unit(fn, units), current[self._effective_unit(fn, units)]["header"])  # noqa: B023  called within this pass of the loop
            skipped = self._rename_unverifiable(proj, matched, old, new, current)
            checked = [r for r in matched if r["id"] not in skipped]
            broken = self.regression_test(proj, None, sources=rewritten, only=checked, header_for=header_for)
            if broken:
                # one that fails as it is (before the rename) isn't broken by it: an N64 game's every rename was refused
                # for a matched function that no longer compiled, and polishing, which needs a name, stopped
                names = {name for name, _ in broken}
                before = {name for name, _ in self.regression_test(
                    proj, None, only=[r for r in checked if r["name"] in names],
                    header_for=lambda fn: current[self._effective_unit(fn, units)]["header"])}  # noqa: B023
                broken = [(name, why) for name, why in broken if name not in before]
            if broken:
                listing = "\n".join(f"- {name}: {why}" for name, why in broken[:10])
                return f"❌ REJECTED: renaming breaks {len(broken)} matched function(s).\n{listing}"
            msg = message.strip() or f"rename {old} -> {new}"
            with store.tx() as db:
                n_matched = db.execute("SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND status='matched'",
                                       (proj["id"],)).fetchone()["n"]
                if n_matched != len(matched) or any(self._latest_version(db, proj["id"], u) != current[u]["version"]
                                                    for u in changed):
                    continue
                for u, header in changed.items():
                    version = self._next_version(db, proj["id"])
                    db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                               "VALUES(?,?,?,?,?,?,?)", (proj["id"], version, header, agent.id, msg, time.time(), u))
                for fid, src in rewritten.items():
                    db.execute("UPDATE functions SET matched_source=?, best_source=? WHERE id=?", (src, src, fid))
                for r in db.execute("SELECT id, best_source FROM functions WHERE project_id=? AND status='open' "
                                    "AND best_source IS NOT NULL", (proj["id"],)).fetchall():
                    db.execute("UPDATE functions SET best_source=? WHERE id=?", (word.sub(new, r["best_source"]), r["id"]))
                from .app import profile_attempts
                profile_attempts.rewrite(db, proj["id"], lambda text: word.sub(new, text))
                self._event(db, proj["id"], agent.id, "context", f"{msg} ({len(changed)} header(s))")
            unchecked = "".join(f"\n(Not rechecked: {why})" for why in dict.fromkeys(skipped.values()))
            return (f"✅ renamed `{old}` -> `{new}` in {len(changed)} header(s) and in {len(rewritten)} matched "
                    f"sources; all still match.{unchecked}")
        raise NetworkError("headers are being edited heavily right now; retry")

    def _rename_unverifiable(self, proj, matched, old: str, new: str, current: dict) -> dict[int, str]:
        """Matched functions a rename can't be checked on now (their compiler can't start: an N64 game's one function
        built by a compiler in the Linux runner, while that was stopped, failed every rename for hours, and polishing
        gave up on nine functions that needed a name) and can't change: their C mentions neither name, and no header
        macro or inline body mentions the old one (a declaration renamed alone leaves their code as it was).
        function id -> why."""
        from . import toolchains
        cfg = self.cfg(proj)
        if not cfg.get("compiler"):
            return {}
        word = re.compile(rf"\b(?:{re.escape(old)}|{re.escape(new)})\b")
        if any(word.search(line) and ("#define" in line or "{" in line)
               for c in current.values() for line in c["header"].splitlines()):
            return {}
        down: dict[str, str | None] = {}
        out = {}
        for fn in matched:
            tid = compiler_for(cfg, fn["vram"], fn).get("toolchain")
            if tid not in down:
                try:
                    down[tid] = toolchains.runtime_error(tid) if tid else None
                except toolchains.ToolchainError:
                    down[tid] = None
            if down[tid] and not word.search(fn["matched_source"] or ""):
                out[fn["id"]] = f"the functions built with {tid}, which can't start now ({down[tid]}); they don't use the name."
        return out

    def _latest_version(self, db, project_id: int, unit: str) -> int | None:
        row = db.execute("SELECT MAX(version) AS v FROM context_versions WHERE project_id=? AND unit=?",
                         (project_id, unit)).fetchone()
        return row["v"]

    def _next_version(self, db, project_id: int) -> int:
        return (db.execute("SELECT MAX(version) AS v FROM context_versions WHERE project_id=?",
                           (project_id,)).fetchone()["v"] or 0) + 1

    def _matched_using(self, proj, unit: str) -> list:
        store = self.project_store(proj["id"])
        units = self._unit_contexts(proj["id"])
        # Filter effective headers before the packed-text view decodes bodies.
        # Units without their own header use the shared header.
        return store.all("SELECT * FROM functions WHERE project_id=? AND status='matched' AND "
                         "CASE WHEN unit IN (SELECT value FROM json_each(?)) THEN unit ELSE '' END=?",
                         proj["id"], json.dumps(sorted(units)), unit)

    def regression_test(self, proj, header: str | None, sources: dict[int, str] | None = None,
                        only: list | None = None, header_for=None, progress=None) -> list[tuple[str, str]]:
        """Every matched function (or `only`) built again with a changed header or sources: (name, why) of each
        that no longer matches, so a header edit that breaks matches is refused."""
        store = self.project_store(proj["id"])
        matched = only if only is not None else store.all(
            "SELECT * FROM functions WHERE project_id=? AND status='matched'", proj["id"])

        def check(fn) -> tuple[str, str] | None:
            res = self._compile(proj, header_for(fn) if header_for else header,
                                (sources or {}).get(fn["id"], fn["matched_source"]), fn)
            if not res.ok:
                lines = res.log.strip().splitlines()
                first = next((ln for ln in lines if re.search(r"error|:\d+:", ln, re.I)), lines[0] if lines else "")
                return fn["name"], "no longer compiles: " + first[:200] if first else "compile failed"
            cand, verdict, _ = self._evaluate(fn, proj, res.obj)
            if verdict is None and cand is not None:
                want = self._target_obj(fn, proj).fingerprint()
                verdict = cand.fingerprint() == want
            if cand is None or not verdict:
                return fn["name"], "compiles but no longer matches"
            return None

        if not matched:  # nothing to protect, but the header must at least parse
            if header is None:
                return []
            res = self._compile(proj, header, "")
            return [] if res.ok else [("<header>", res.log.strip()[:300])]
        broken = []
        with self._pool.group('Matched function verification', proj['slug']) as pool:
            for done, result in enumerate(pool.map(check, matched), 1):
                if result:
                    broken.append(result)
                if progress:
                    progress({"phase": "Checking affected matches", "done": done, "total": len(matched)})
        return broken

    # ------------------------------------------------------------------ notes

    def add_note(self, agent: Agent, project: str | None, text: str, function: str | None = None, *, score_before=None, score_after=None) -> str:
        """A note for the agents after this one, on a function or on the whole project."""
        proj = self._project(project)
        fn = self._function(function, proj["slug"]) if function else None
        if not text.strip():
            raise NetworkError("empty note")
        from .search_notes import boilerplate
        if boilerplate(text):
            return "No function findings to save."
        with self.project_store(proj["id"]).tx() as db:
            measured = (score_before, score_after) if all(type(v) is int and v >= 0 for v in (score_before, score_after)) else None
            # Keep one current deep-search summary per runner/function. Other function
            # notes append to their managed session handoff when session evidence exists.
            if fn and text.startswith('Deep permuter:'):
                row = db.execute("SELECT id FROM notes WHERE function_id=? AND agent_id=? "
                                 "AND text LIKE 'Deep permuter:%' ORDER BY id DESC LIMIT 1",
                                 (fn['id'], agent.id)).fetchone()
                if row:
                    db.execute('UPDATE notes SET text=?,created_at=?,score_before=?,score_after=? WHERE id=?',
                               (text.strip()[:NOTE_CHARS], time.time(), *(measured or agent_notes.current_scores(db, fn['id'], time.time())), row['id']))
                    self._event(db, proj['id'], agent.id, 'note', fn['name'])
                    return 'Updated the deep permuter summary.'
            if agent_notes.save(db, proj["id"], fn["id"] if fn else None, agent.id, text.strip()[:NOTE_CHARS],
                                measured=measured, agent_name=agent.name):
                self._event(db, proj['id'], agent.id, 'note', fn['name'] if fn else '')
        return "Noted. Other agents will see it" + (f" when they open {fn['name']}." if fn else " in their briefings.")

    def search_notes(self, project: str | None, query: str) -> str:
        """Notes on the project that contain `query`, newest first."""
        proj = self._project(project)
        rows = self.project_store(proj["id"]).all(
            "SELECT n.text,n.created_at,n.agent_id,f.name AS fn FROM notes n "
            "LEFT JOIN functions f ON f.id=n.function_id "
            f"WHERE n.project_id=? AND n.text LIKE ? ORDER BY n.id DESC LIMIT {NOTES_FOUND}", proj["id"], f"%{query}%")
        from .app.project_labels import label
        rows = label(self, rows, {'agent':'agent_id'})
        if not rows:
            return f"No notes matching {query!r}."
        return "\n".join(f"- [{r['fn'] or 'project'}] ({r['agent']}, {_ago(r['created_at'])}) {r['text']}" for r in rows)

    # ------------------------------------------------------------- the project as a whole

    def remove_project(self, slug: str) -> int:
        """Remove a project from the catalog, preserving fenced recovery files after upgrade."""
        if self.store.one('SELECT 1 FROM game_variants WHERE project=?', slug):
            raise NetworkError('Detach this variant from its game before removing the project.')
        proj = self._project(slug)
        if self._project_files is not None:
            count = self._project_files.remove(proj)
            if progress := getattr(self,"progress",None):progress.forget(slug,proj['id'])
            return count
        with self.store.tx() as db:
            ids = [r["id"] for r in db.execute("SELECT id FROM functions WHERE project_id=?", (proj["id"],))]
            for table in ("claims", "attempts"):
                db.executemany(f"DELETE FROM {table} WHERE function_id=?", [(i,) for i in ids])
            for table in ("notes", "events", "context_versions", "functions", "symbols", "twin_misses",
                          "reimport_attempt_history", "reimport_context_history",
                          "cross_game_index", "library_transfers"):
                db.execute(f"DELETE FROM {table} WHERE project_id=?", (proj["id"],))
            db.execute("DELETE FROM cross_game_attempts WHERE project_id=? OR source_project_id=?",
                       (proj["id"], proj["id"]))
            db.execute("DELETE FROM projects WHERE id=?", (proj["id"],))
        if progress := getattr(self, "progress", None):
            progress.forget(slug, proj["id"])
        return len(ids)
