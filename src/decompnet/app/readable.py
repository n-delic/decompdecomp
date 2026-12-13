"""Matched code made readable: real names, types and comments, and still byte for byte.

C that matches is often hard to read: func_002C73A8, arg0, var_v1, casts and odd orders that only exist so the
compiler emits the same bytes. People who port or mod a game need code they understand. So helpers can work on
matched functions too: rename what they can tell (rename_symbol), describe structs and constants in the shared header
(edit_context), and rewrite the function with good names, types and a comment saying what it does. A rewrite counts
only when the function still matches byte for byte; otherwise it's refused and the matching C stays. The project
shows two numbers: matched, and readable.

In project mode (GameCube, Wii, PC, DS, public decomps) the matching C is the project's own source file: a rewrite is
judged as any compile of a matched function is there (ForkEngine.attempt): kept and committed only when it still
matches and the file's other matched functions do too, else the file is put back as it was. The decomp is never left
broken by polishing.

Then each source file is tidied (project mode): once every function of the game's in it is readable, claim_readable
hands the file out with a list (the types it shares with other files in one header, fields and classes named, the
globals it still knows by address named, dead declarations gone, one naming style) and tidy_done says it's done.
Polishing one function at a time left an Xbox game's types as the first guesses were, declared again in three files,
with duplicate and unused declarations around them. Its edits go through edit_file, which keeps every match.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from .. import scoring
from ..forks.csource import _blank, find
from ..forks.project import ForkProject
from ..network import GAME_CODE, IN_BUILD, Agent, NetworkError
from . import polish_checklist, polish_edits, polish_scaffolding
from .function_names import needs_name


def steering_checklist(net, fn, source: str) -> str:
    """Polishing's lines about code recorded as dead-looking (steering.py): pieces that only steered the compiler
    are tried out first (the judge still decides, as for every rewrite); pieces that emit target instructions stay."""
    from .. import steering
    flat = " ".join(source.split())
    found = [decoded for row in net.project_store(fn["project_id"]).all(
        "SELECT steering FROM attempts WHERE function_id=? AND steering IS NOT NULL ORDER BY id DESC LIMIT 40", fn["id"])
        if (decoded := steering.decode(row["steering"])) and any(c in flat for c in decoded["added"])]
    scaffolding = [c for f in found if f["tag"] == steering.STEERING for c in f["added"]]
    original = [c for f in found if f["tag"] == steering.ORIGINAL for c in f["added"]]
    text = ""
    if scaffolding:
        text += ("- try removing these first, recorded as steering only (they emit nothing the target has): "
                 + "; ".join(f"`{c}`" for c in dict.fromkeys(scaffolding)) + ". Keep one only if the rewrite stops matching.\n")
    if original:
        text += ("- keep these, recorded as matching a target instruction (plausibly original code): "
                 + "; ".join(f"`{c}`" for c in dict.fromkeys(original)) + ".\n")
    return text

CLAIM_SECONDS = 30 * 60
# The order polishing takes functions in (starred ones first): SMALL_INSNS to BIG_INSNS biggest first, where the logic
# people want to read is; then bigger ones, smallest first (a readable rewrite of 2,000 instructions is a project of
# its own, and they waited for good behind a ceiling of 400); then small ones, biggest first. Smallest first, polishing
# spent a session on empty functions in Mario Kart 64; a floor of 8 instructions then left 15 of a small Xbox game's 33
# functions with address names, constructors and getters among them, and nothing names a callee from its caller's
# polish. So every size comes, in that order.
SMALL_INSNS, BIG_INSNS = 8, 400
ORDER = (f"boost DESC, CASE WHEN n_insns > {BIG_INSNS} THEN 1 WHEN n_insns < {SMALL_INSNS} THEN 2 ELSE 0 END, "
         f"CASE WHEN n_insns > {BIG_INSNS} THEN n_insns ELSE -n_insns END")
POLISH_TRIES = 3  # hand-outs whose rewrite failed (polish_failed) since it was last made readable: then it's skipped
# Hand-outs that ended without a judged rewrite: a helper whose session ended, or that let it go, says nothing about
# the function. Counting each as a try gave up on 199 of an N64 game's last 207 functions, only 8 of which any
# rewrite had failed on: most tries had gone to polishes refused for reasons since fixed, or never submitted.
# A function nobody finishes is still let go after this many.
POLISH_CLAIMS = 10
# C before the function above this many characters isn't shown in its brief, and make_readable takes the function alone
# and puts it back under it. A twin's C keeps the declarations of the file it came from and blank lines that hold the
# function at its line: an N64 game's audio library functions came to 7,500 lines (64,000 characters), a brief agents
# couldn't read, so each was handed out 10 times without a rewrite.
BIG_PREAMBLE = 8_000
BRIEF_C = 24_000  # characters of a function's C a claim shows; the rest is paged (get_function section=matched)
# what polishing takes (claim) and what a polishing helper's session counts as left (agents.Manager._left): the game's
# own matched code that isn't readable yet and isn't given up on: one no rewrite kept matching was handed out again
# and again, to every helper, being the biggest. (TODO and GIVEN_UP each take one ?, the project's id, after the
# caller's own)
GIVEN_UP = ("SELECT p.detail FROM events p WHERE p.project_id=? AND p.kind IN ('polish','polish_failed') AND p.id > "
            "COALESCE((SELECT MAX(r.id) FROM events r WHERE r.project_id=p.project_id AND r.kind IN ('readable','polish_retry') "
            "AND r.detail=p.detail), 0) "
            f"GROUP BY p.detail HAVING SUM(p.kind='polish_failed') >= {POLISH_TRIES} OR SUM(p.kind='polish') >= {POLISH_CLAIMS}")
TODO = f"status='matched' AND readable=0 AND {GAME_CODE} AND name NOT IN ({GIVEN_UP})"


def _left_as_it_is(name: str, without: str) -> str:
    """What a helper is told of a function or file it held that has had its tries: they count every helper's tries,
    not this one's, so it says it was tried rather than you tried it (#108)."""
    return f"You held {name}; it has had its tries without {without}, so it's left as it is now.\n\n"


TIDY = """\
TIDY A FILE: {unit} ({source}). Every function of the game's in it is readable now; the file around them isn't
yet. Make it read like code a person wrote, one edit_file at a time: each edit must build and keep every match, or
it's undone. Find what else declares the same things with search_code (headers, other source files, a build's own
driver files) and read_file them.
1. Types: a struct or class declared in more than one file goes in one header in include/ (create it with an include
   guard), then each copy is replaced by an #include of it, one file per edit.
2. Names: fields, classes and parameters named for what the code does with them (the functions' comments say);
   code that is a class's method written as one, Class::method, where it still matches; a function or global whose
   name doesn't fit what it does or holds (read_data shows what a global holds) renamed with rename_symbol.
3. Globals and functions it still knows by address (D_..., func_...): read_data shows what a global holds (a string,
   a table, a constant); rename_symbol each once you can tell.
4. Duplicate declarations, ones nothing uses, stray stubs: gone.
5. One naming style: the one most of the file uses.
Then tidy_done("{unit}", summary): what you changed, in a sentence or two.{data}"""
# The globals a file declares, read for its tidy brief: helpers named two getters of class-name strings "static
# data" though read_data was in their brief, and in the tidy's; what each one holds, given up front, can't be missed
EXTERN_DATA = re.compile(r"^[ \t]*extern\s+(?!\"C\")[^;(){}=]*?\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*;", re.M)
DATA_READ, DATA_SHOWN = 32, 40  # bytes read of each, globals listed at most


def _folder_line(net, fn) -> str:
    """ROM projects: the folders already chosen, so helpers file a function with its kind instead of inventing a
    new folder each time (app/source_folders.py)."""
    from .source_folders import listing
    return ("- once you know what it belongs to, set_source_folder files it in the exported source. "
            + listing(net.project_store(fn["project_id"]), fn["project_id"]) + "\n")


class Readability:
    def __init__(self, net):
        self.net = net
        self._tidying: dict[tuple[int, str], tuple[int, float]] = {}  # (project, unit) -> (agent, until)
        self._polish_locks = {}  # function id -> reentrant plan/submission lock
        self._tidy_lock = threading.Lock()  # (helpers claim at once: one file, one helper)
        self._retried: set[int] = set()  # projects whose unread given-up functions were looked for (_retry_unread)

    def _untidy(self, proj) -> list[str]:
        """The project's source files (units) to tidy, most functions first: every function of the game's in them
        readable, none tidied yet, and not given up on (POLISH_TRIES tidy jobs without tidy_done). Project mode only:
        a ROM project's C is the database's, one function at a time."""
        if self.net.is_rom(proj):
            return []
        rows = self.net.project_store(proj['id']).all(
            "SELECT unit, COUNT(*) AS n FROM functions WHERE project_id=? AND unit != '' AND "
            f"{GAME_CODE} AND {IN_BUILD} GROUP BY unit HAVING SUM(status='matched' AND readable=1) = COUNT(*) "
            "AND unit NOT IN (SELECT detail FROM events WHERE project_id=? AND kind='tidied') "
            "AND unit NOT IN (SELECT detail FROM events WHERE project_id=? AND kind='tidy' GROUP BY detail "
            f"HAVING COUNT(*) >= {POLISH_TRIES}) ORDER BY n DESC, unit", proj["id"], proj["id"], proj["id"])
        return [r["unit"] for r in rows]

    def _file_given_up(self, proj, unit: str) -> bool:
        """Whether a file was handed out POLISH_TRIES times without being tidied (rather than tidied while held)."""
        row = self.net.project_store(proj['id']).one(
            "SELECT SUM(kind='tidy') AS tried, SUM(kind='tidied') AS tidied FROM events "
            "WHERE project_id=? AND detail=? AND kind IN ('tidy', 'tidied')", proj["id"], unit)
        return (row["tried"] or 0) >= POLISH_TRIES and not row["tidied"]

    def _matching_c(self, proj, fn) -> str:
        """The C a matched function matches with: the database's in a ROM project, its source file's in a fork."""
        if self.net.is_rom(proj):
            return fn["matched_source"] or ""
        return (self.net.forks._current_source(ForkProject(Path(proj["root"])), fn, comment=True)
                or fn["matched_source"] or "")

    def counts(self, proj) -> dict:
        """The game's own code only (GAME_CODE): library code set aside is out of progress, so out of polishing too."""
        row = self.net.project_store(proj['id']).one("SELECT SUM(status='matched') AS matched, SUM(status='matched' AND readable=1) AS readable "
                                 f"FROM functions WHERE project_id=? AND {GAME_CODE}", proj["id"])
        return {"matched": row["matched"] or 0, "readable": row["readable"] or 0}

    @staticmethod
    def preamble(source: str, name: str) -> int:
        """Where the function starts in its C when what comes before it is too big to show (BIG_PREAMBLE), else 0."""
        span = find(source, name)
        return span[0] if span and span[0] > BIG_PREAMBLE else 0

    def _blocked(self, proj) -> dict[str, str]:
        """The project's compilers that can't start now (their Linux runner down, say), each with why: its default,
        its address ranges' and its functions' own. A function is handed out only when its own compiler can run."""
        from .. import toolchains
        cfg = self.net.cfg(proj)
        tids = {(cfg.get("compiler") or {}).get("toolchain")}
        tids |= {r.get("toolchain") for r in cfg.get("compiler_ranges") or []}
        tids |= {p.get("toolchain") for p in (cfg.get("function_compilers") or {}).values()}
        blocked = {}
        for tid in filter(None, tids):
            try:
                if why := toolchains.runtime_error(tid):
                    blocked[tid] = why
            except toolchains.ToolchainError:  # a compiler this copy doesn't know: its compiles say why
                pass
        return blocked

    def blocked_reason(self, slug: str) -> str:
        """Why polishing can't hand out work now (its compilers can't start), or "": a helper then waits for the
        compiler instead of ending a session that could do nothing (and being paused as failing)."""
        proj = self.net._project(slug)
        if not self.net.is_rom(proj):
            return ""
        blocked = self._blocked(proj)
        if not blocked:
            return ""
        # Only when nothing else can be handed out: one function whose own compiler needs the Linux runner (a Mac
        # without it) must not park every helper while hundreds of others compile fine.
        store = self.net.project_store(proj["id"])
        for row in store.all(f"SELECT * FROM functions WHERE project_id=? AND {TODO} "
                             "AND id NOT IN (SELECT function_id FROM claims)", proj["id"], proj["id"]):
            if self._own_compiler(proj, row) not in blocked:
                return ""
        return "; ".join(dict.fromkeys(blocked.values()))

    def _own_compiler(self, proj, fn) -> str | None:
        from ..project import compiler_for
        cfg = self.net.cfg(proj)
        return compiler_for(cfg, fn["vram"], fn).get("toolchain") if cfg.get("compiler") else None

    def _retry_unread(self, proj) -> None:
        """Give a function one fresh start (polish_retry) when it was given up on while its brief was too big to read,
        or without a single judged rewrite failing: those hand-outs say nothing about the function. Once per function, so one that fails again stays given up."""
        if proj["id"] in self._retried:
            return
        self._retried.add(proj["id"])
        store = self.net.project_store(proj['id'])
        rows = store.all(f"SELECT * FROM functions WHERE project_id=? AND status='matched' AND readable=0 AND {GAME_CODE} "
                         f"AND name IN ({GIVEN_UP}) AND name NOT IN (SELECT detail FROM events WHERE project_id=? "
                         "AND kind='polish_retry')", proj["id"], proj["id"], proj["id"])
        # nor do hand-outs whose helpers never got a rewrite judged: an N64 game's nine small functions were given up
        # on after ten hand-outs each, every one ended by a rename that couldn't run (its compiler's runner was down),
        # and four big ones whose brief was over what a helper's tool could return
        failed = {r["detail"] for r in store.all("SELECT DISTINCT detail FROM events WHERE project_id=? "
                                                 "AND kind='polish_failed'", proj["id"])}
        unread = [fn["name"] for fn in rows if fn["name"] not in failed
                  or self.preamble(self._matching_c(proj, fn), fn["name"])]
        if unread:
            with store.tx() as db:
                for name in unread:
                    self.net._event(db, proj["id"], None, "polish_retry", name)

    def left(self, proj) -> int:
        """How many functions polishing can still take, held ones included, and files to tidy: a polishing helper
        stops at none (a game with nothing left to decompile stopped its polishing helpers before they began)."""
        self._retry_unread(proj)
        return self.net.project_store(proj['id']).one(f"SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND {TODO}",
                                  proj["id"], proj["id"])["n"] + len(self._untidy(proj))

    def _tidy_job(self, agent: Agent, proj) -> tuple[str | None, str | None]:
        """A file to tidy for this agent (the one it holds, or the next nobody does), and the file it held that was let
        go, if any."""
        now = time.time()
        left = None
        with self._tidy_lock:
            self._tidying = {k: v for k, v in self._tidying.items() if v[1] > now}
            mine = next((u for (pid, u), (who, _) in self._tidying.items() if pid == proj["id"] and who == agent.id),
                        None)
            untidy = self._untidy(proj)
            if mine is not None and mine not in untidy:
                # its tries are up, or it was tidied while held: the next file, as a function given up on or made
                # readable while held is let go (#108)
                del self._tidying[(proj["id"], mine)]
                left = mine if self._file_given_up(proj, mine) else None
                mine = None
            if mine is None:
                held = {u for (pid, u) in self._tidying if pid == proj["id"]}
                mine = next((u for u in untidy if u not in held), None)
                if mine is None:
                    return None, left
            # taking a held file up again is a try too: one a helper never finished got it back every claim without a
            # try against it, so it never left and left() never reached 0, as a function did before #108
            with self.net.project_store(proj['id']).tx() as db:
                self.net._event(db, proj["id"], agent.id, "tidy", mine)
            self._tidying[(proj["id"], mine)] = (agent.id, now + CLAIM_SECONDS)
        fp = ForkProject(Path(proj["root"]))
        source = next((u.source for u in fp.units() if u.name == mine), None) or mine
        from .polish_automation import tidy
        if proj['slug'] in self.net.links:
            cleanup = "Mechanical cleanup runs on the room host."
        else:
            try:cleanup = tidy(self, agent, proj['slug'], source)
            except (NetworkError, OSError, UnicodeError) as error:
                cleanup = f"Mechanical cleanup could not run: {error}. Review the file with read_file."
        return (TIDY.format(unit=mine, source=source, data=self._data_held(agent, proj, fp, source))
                + "\n\nMechanical cleanup: " + cleanup), left

    def _data_held(self, agent: Agent, proj, fp: ForkProject, source: str) -> str:
        """What the globals a source file declares hold in the original (read_data's summary of each), for its tidy
        brief; '' when there's nothing to tell."""
        try:
            text = (fp.root / source).read_text(errors="replace", encoding="utf-8")
        except OSError:
            return ""
        lines = []
        for name in list(dict.fromkeys(EXTERN_DATA.findall(text)))[:DATA_SHOWN]:
            try:
                said = self.net.forks.read_data(agent, proj["slug"], name, DATA_READ)
            except Exception:  # not data the console can read (a name it doesn't know, no copy of the game)
                continue
            rows = said.splitlines()
            # a string before floats: read_data lists floats first, and text reads as floats too ("spark" did)
            told = next((r for r in rows if r.startswith("as a string:")), None) or \
                next((r for r in rows if r.startswith("as f32:")), None)
            told = told or (rows[0].split(": ", 1)[1] if rows and ": " in rows[0] else rows[1].strip() if len(rows) > 1 else "")
            if told:
                lines.append(f"   {name}: {told}")
        if not lines:
            return ""
        return "\n\nWhat the globals it declares hold in the original (read_data; check names against these):\n" + \
            "\n".join(lines)

    def tidy_done(self, agent: Agent, slug: str, unit: str, summary: str) -> str:
        """An agent's tidy of a file, done: recorded with what it changed (its edits were kept by edit_file only while
        every match held, so the file still matches)."""
        proj = self.net._project(slug)
        if not summary.strip():
            raise NetworkError("say what you changed in the summary, in a sentence or two")
        # under the lock and only while the claim lasts: a helper whose claim had run out could mark tidy a file
        # _tidy_job had given to another helper since, whose edits then landed in a file already counted tidy (#89)
        with self._tidy_lock:
            held = self._tidying.get((proj["id"], unit))
            if held is None or held[0] != agent.id or held[1] <= time.time():
                raise NetworkError(f"you aren't tidying {unit}: claim_readable gives you a file to tidy")
            del self._tidying[(proj["id"], unit)]
        with self.net.project_store(proj['id']).tx() as db:
            self.net._event(db, proj["id"], agent.id, "tidied", unit)
            self.net._event(db, proj["id"], agent.id, "tidy_summary", f"{unit}: {summary.strip()[:500]}")
        return f"✅ {unit} is tidy. claim_readable for the next one."

    def claim(self, agent: Agent, slug: str) -> str:
        # A reusable plan consumes ordinary claims, one function at a time. No recursion
        # or fixed run-size cap: cancellation/revision checks remain in the normal judge.
        automated = 0
        while True:
            from .polish_automation import check_stopped
            check_stopped(self.net,agent,slug)
            answer = self._claim(agent, slug)
            if answer is not None:
                return (f"Automatically polished {automated} identical helper(s), each verified here.\n\n" if automated else "") + answer
            automated += 1

    def _claim(self, agent: Agent, slug: str) -> str | None:
        """The next matched function that isn't readable yet, held for this agent, with what it needs to know."""
        proj = self.net._project(slug)
        fork = not self.net.is_rom(proj)
        self._retry_unread(proj)
        # every edit of a function whose compiler can't run fails, and each hand-out counts towards POLISH_CLAIMS:
        # an N64 game's smallest function, built with the compiler its Linux runner runs, was given up on after 10
        # hand-outs while that runner was down (and while the game's own compiler, which the check looked at, ran)
        blocked = {} if fork else self._blocked(proj)
        waiting = None
        now = time.time()
        from .local_claims import expiry_ids
        store = self.net.project_store(proj['id'])
        identities = expiry_ids(self.net, store)
        with store.tx() as db:
            self.net._expire_claims(db, **identities)
            self.net._drop_dead_claims(db, agent.id, ("open", "matched"))  # #283: set aside while it held it
            held = db.execute("SELECT f.* FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=?",
                              (agent.id,)).fetchone()
            fn = held if held is not None and held["status"] == "matched" else None
            if held is not None and fn is None:
                raise NetworkError(f"you hold {held['name']}; match it or release_function it first")
            left = None
            if fn is not None and blocked and self._own_compiler(proj, fn) in blocked:
                waiting, fn = blocked[self._own_compiler(proj, fn)], None  # kept for this agent, not counted
            elif fn is not None:
                # taking a held function up again is a try too: a helper whose every rewrite of one failed to compile
                # kept its claim (each compile renewed it) and got it back each session, 174 times in an afternoon on
                # an Xbox game, as only a new claim counted
                if db.execute(f"SELECT 1 FROM functions WHERE id=? AND {TODO}", (fn["id"], proj["id"])).fetchone():
                    self.net._event(db, proj["id"], agent.id, "polish", fn["name"])
                else:  # its tries are up, or it was set aside or made readable while held: the next one
                    db.execute("DELETE FROM claims WHERE function_id=?", (fn["id"],))
                    tried = db.execute(f"SELECT 1 WHERE ? IN ({GIVEN_UP})", (fn["name"], proj["id"])).fetchone()
                    left, fn = fn["name"] if tried else None, None
            if fn is None and waiting is None:
                # in ORDER. The game's own code: an Xbox game's matched SDK functions, set aside, would have been
                # polished with its 33
                rows = db.execute(f"SELECT * FROM functions WHERE project_id=? AND {TODO} "
                                  f"AND id NOT IN (SELECT function_id FROM claims) ORDER BY {ORDER}"
                                  + ("" if blocked else " LIMIT 1"), (proj["id"], proj["id"]))
                for row in rows:
                    if blocked and (tid := self._own_compiler(proj, row)) in blocked:
                        waiting = waiting or blocked[tid]
                        continue
                    fn = row
                    break
                if fn is not None:
                    db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fn["id"], agent.id, now, now + CLAIM_SECONDS))
                    self.net._event(db, proj["id"], agent.id, "polish", fn["name"])  # not "claim": the feed and routing tell them apart
        given_up = _left_as_it_is(left, "a rewrite that kept it matching") if left else ""
        if fn is None and waiting:
            return (f"{given_up}The compiler for what's left can't run right now: {waiting}\nNothing was handed out. "
                    "Wait a minute, then claim_readable again.")
        if fn is None:
            if fork:  # every function done: the files next
                job, file_left = self._tidy_job(agent, proj)
                if file_left:
                    given_up += _left_as_it_is(file_left, "being tidied")
                if job is not None:
                    return given_up + job
            if self.left(proj):  # what's left is held by other helpers
                return given_up + self._held_by_others(proj)
            return (given_up + "Every matched function is readable already (or has had its tries without "
                    "staying matched), and every file tidy. 🎉 Stop here: nothing is left to polish.")
        from . import polish_automation

        options = polish_checklist.read(self.net, proj["id"])
        checks = options["selected"]
        # A reused rename plan never reviews the candidate's portability.
        portability = any(check in checks for check in polish_checklist.PORTABILITY_CHECKS)
        if not portability and polish_automation.reuse(self, agent, proj, fn):
            return None
        source = self._matching_c(proj, fn)
        prepared = polish_automation.safe_brief(self.net, proj, fn, source)
        counts = self.counts(proj)
        where = f" at 0x{fn['vram']:08X}" if fn["vram"] is not None else f" in {fn['unit']}"
        names = ("- rename_symbol the globals and other functions it uses, once their purpose is clear "
                 "(read_file and search_code show what it calls and what calls it);\n"
                 "- describe structs, enums and constants in the project's headers (edit_file) and use their names here;\n"
                 if fork else
                 "- rename_symbol the globals and other functions it uses, once their purpose is clear;\n"
                 "- describe structs, enums and constants in the shared header (edit_context) and use their names here;\n")
        # helpers named two getters of class names "static data" without looking at what the globals held, and each
        # picked its own style (Shape3_Init, Shape2_init, vec3_dot_product)
        names += ("- read_data a global before you name it: what it holds (a string, a table, a constant) says what it "
                  "is; follow surrounding style for other identifiers.\n")
        start = self.preamble(source, fn["name"])
        shown, alone = source.strip(), ""
        if start:
            before = source[:start].count("\n")
            shown = source[start:].strip()
            alone = (f"(Only the function: the {before:,} lines above it, declarations and blank lines that keep it at "
                     f"line {before + 1:,}, stay as they are. Polish it in place, or give make_readable the function "
                     "alone: it goes back under them, on the same line.)\n")
        if len(shown) > BRIEF_C:
            # a 1,928-instruction function's 56,000 characters were over what a helper's tool could return: nine
            # sessions in a row saw no C at all and gave up, until its hand-outs ran out
            cut = shown.rfind("\n", 0, BRIEF_C) + 1 or BRIEF_C
            offset = len("```c\n") + source.find(shown) + cut  # in section=matched's text, after its fence
            alone += (f"(The first {cut:,} of its {len(shown):,} characters. Read the rest with get_function("
                      f"\"{fn['name']}\", section=\"matched\", start={offset}, limit=12000), page by page. Polish it "
                      "with polish_function's rename map rather than sending the whole C.)\n")
            shown = shown[:cut].rstrip() + "\n/* ... continues ... */"
        from ..release_receipts import current
        lease = current(self.net, fn, agent)
        from .tools import project_tools
        pc_tool = ("compile_64bit" in checks and not fork
                   and "check_for_pc" in project_tools(self.net, slug, agent))
        return (f"{given_up}MAKE READABLE: {fn['name']}{where}, {fn['n_insns']} instructions "
                f"({counts['readable']} of {counts['matched']} matched functions are readable so far).\n"
                f"claim_token: {lease}\n"
                "Pass this claim_token to release_function if you leave this function for another helper.\n\n"
                f"It matches today with this C:\n{alone}```c\n{shown}\n```\n\n"
                + prepared + polish_checklist.brief(options, pc_tool=pc_tool) + "\nMake it readable without changing what the compiler makes of it:\n" + names +
                "- give parameters and locals meaningful names; write one comment saying what the function does;\n"
                "- keep the statement order, casts and temporaries that matching requires.\n"
                + polish_scaffolding.brief(source)
                + ("" if fork else _folder_line(self.net, fn))
                + steering_checklist(self.net, fn, source)
                + ("- it's a big function: rename and comment in place, statement for statement; don't restructure it "
                   "(one slip anywhere in it and the rewrite is refused).\n" if fn["n_insns"] > BIG_INSNS else "") +
                "Prefer polish_function with a JSON local rename map and a one-line comment; it keeps physical lines intact. "
                f"For a larger rewrite use make_readable(\"{fn['name']}\", source). It's judged again: it must still match byte for byte, or "
                "it's refused and the matching C stays.")

    def _held_by_others(self, proj) -> str:
        """claim's answer when everything left to polish is held by other helpers: come back later, not stop. Told to
        stop, a helper left for good, and a function or file whose holder's claim then ran out had nobody to take it
        (#89)."""
        now = time.time()
        from .project_labels import label
        rows = self.net.project_store(proj['id']).all(
            "SELECT f.name, c.agent_id, c.expires_at FROM claims c "
            f"JOIN (SELECT id, name FROM functions WHERE project_id=? AND {TODO}) f ON f.id=c.function_id",
            proj['id'], proj['id'])
        held = [(r['name'], r['agent'], r['expires_at']) for r in label(self.net, rows, {'agent':'agent_id'})]
        with self._tidy_lock:
            files = [(u, who, until) for (pid, u), (who, until) in self._tidying.items()
                     if pid == proj["id"] and until > now]
        for unit, who, until in files:
            row = self.net.store.one("SELECT name FROM agents WHERE id=?", who)
            held.append((f"the file {unit}", row["name"] if row else None, until))
        held.sort(key=lambda h: h[2])
        shown = ", ".join(f"{name} ({who or '?'}, {max(0, int(until - now)) // 60} min left)"
                          for name, who, until in held[:10])
        return (f"Nothing to take right now: what's left to polish is held by other helpers: {shown}"
                f"{', ...' if len(held) > 10 else ''}. Each is free again when its helper finishes it or its claim "
                "runs out: call claim_readable again later. Don't stop.")

    def submit(self, agent: Agent, slug: str, function: str, source: str, *, synchronize: bool = True) -> str:
        """An agent's readable rewrite of a matched function: kept only when it still matches byte for byte.
        synchronize=False (a pass over many functions, as the other release's polished code): the saved files aren't
        read before and after each one, which took 12 s a function on a 2,000-function game; the progress watcher
        writes them afterwards, as for autopilot's drafts."""
        if synchronize:
            with self.net.progress.judging(slug):
                return self._submit(agent, slug, function, source)
        with self.net.progress.judging(slug, synchronize=False), self.net.progress.view():
            return self._submit(agent, slug, function, source)

    def _submit(self, agent: Agent, slug: str, function: str, source: str) -> str:
        fn = self.net._function(function, slug)
        with self._polish_locks.setdefault(fn['id'], threading.RLock()):
            return self._submit_locked(agent, slug, function, source)

    def _submit_locked(self, agent: Agent, slug: str, function: str, source: str) -> str:
        proj = self.net._project(slug)
        fn = self.net._function(function, proj["slug"])
        if fn["status"] != "matched":
            raise NetworkError(f"{fn['name']} isn't matched yet: compile_and_diff it first")
        if needs_name(fn) and polish_checklist.requires_name(self.net, proj["id"]):
            raise NetworkError(f"Give {fn['name']} a descriptive function name with rename_symbol before polishing it.")
        claim = self.net.project_store(proj['id']).one("SELECT agent_id FROM claims WHERE function_id=?", fn["id"])
        if claim is not None and claim["agent_id"] != agent.id:
            raise NetworkError(f"{fn['name']} is held by {self.net._agent_name(claim['agent_id'])}")
        original = self._matching_c(proj, fn)
        source = self._under_preamble(original, source, fn["name"])
        if " ".join(source.split()) == " ".join(original.split()):
            raise NetworkError("that's the C it has already: rename, type and comment it first")
        from . import polish_automation
        receipt = {}
        key = polish_automation.input_key(self.net, proj, fn, original, source, receipt=receipt)
        cached = polish_automation.failure(self.net, proj, fn, key, source)
        if cached:
            return cached

        def rejected(text, cacheable=False, tried=True):
            polish_automation.remember_failure(self.net, proj, fn, key, source, text, original, cacheable)
            if tried:
                self._failed(proj, fn, agent)
            return text

        if not self.net.is_rom(proj):  # the project's own file, judged and committed (or put back) as any compile
            res = self.net.forks.attempt(agent, proj["slug"], fn["name"], source, comment=True)
            if not res.get("matched"):
                return rejected(res["text"])
            return self._readable(proj, fn, agent, source, original=original)
        # ROM mode only: a project's function is replaced inside its file, whose declarations stay where they are
        source, restored = polish_scaffolding.restore(original, source, fn["name"])
        put_back = (f"\n(Put back what it removed and still uses: {len(restored)} declaration block(s), the m2c "
                    "prelude among them; keep them.)" if restored else "")
        ctx = self.net._context(proj["id"], fn["unit"])
        result = self.net._compile(proj, ctx["header"], source, fn)
        if not result.ok:
            self.net._record(fn, agent, None, source, ctx["version"])  # its compiles count, as a decompiling one's
            return rejected(f"❌ COMPILE ERROR: the matching C stays.{put_back}\n{result.log.strip()}",
                            polish_automation.deterministic_error(result.log))
        polish_automation.check_inputs(self.net, proj, fn, original, source, key, receipt, 'compile')
        cand, verdict, problems = self.net._evaluate(fn, proj, result.obj)
        if cand is None:
            self.net._record(fn, agent, None, source, ctx["version"], compiled=True)
            # the helper renamed it: its own slip, which says nothing about the function
            return rejected(f"❌ No function named `{fn['name']}` in it: keep its name (rename it with rename_symbol).",
                            tried=False)
        d = scoring.diff(self.net._target_obj(fn, proj), cand)
        self.net._record(fn, agent, d.score, source, ctx["version"])  # not as a match: it was one already
        if not (d.bytes_match if verdict is None else verdict):
            note = "\n".join(f"- {p}" for p in problems)
            scaffolding = polish_scaffolding.changed(original, source)
            return rejected(f"❌ It no longer matches (score {d.score}): the matching C stays. Keep the statements' shape and "
                    f"change names, types and comments only.\n" + (scaffolding + "\n" if scaffolding else "") + d.render()
                    + (f"\n{note}" if note else ""), cacheable=d.score > 0 and not problems)
        polish_automation.check_inputs(self.net, proj, fn, original, source, key, receipt, 'judge')
        return self._readable(proj, fn, agent, source, original=original)

    def _under_preamble(self, original: str, source: str, name: str) -> str:
        """The function alone, as a brief that left out a big preamble shows it: back under that preamble, starting on
        the line it started on. Anything else is the whole C, as before."""
        start = self.preamble(original, name)
        span = find(source, name)
        if not start or span is None:
            return source
        clean = _blank(source)
        if clean[span[1]:].strip() or re.search(r"\S", clean[:span[0]]):
            return source  # declarations or other code of its own: the agent sent the whole C
        # its comment (blanked above) stays on the function's first line, so the function keeps its line
        lead = re.sub(r"//([^\n]*)", lambda m: "/* " + m[1].replace("*/", "* /").strip() + " */", source[:span[0]])
        lead = " ".join(lead.split())
        return original[:start] + (lead + " " if lead else "") + source[span[0]:].lstrip() + \
            ("\n" if original.endswith("\n") and not source.endswith("\n") else "")

    def _failed(self, proj, fn, agent: Agent) -> None:
        """A judged rewrite didn't compile or stopped matching: its hand-out counts as a try (POLISH_TRIES), once."""
        with self.net.project_store(proj['id']).tx() as db:
            latest = db.execute("SELECT MAX(id) FROM events WHERE project_id=? AND kind='polish' AND detail=?",
                                (proj["id"], fn["name"])).fetchone()[0] or 0
            if not db.execute("SELECT 1 FROM events WHERE project_id=? AND kind='polish_failed' AND detail=? AND id>?",
                              (proj["id"], fn["name"], latest)).fetchone():
                self.net._event(db, proj["id"], agent.id, "polish_failed", fn["name"])

    def _readable(self, proj, fn, agent: Agent, source: str, *, original=None) -> str:
        """A rewrite that still matches: it's the function's C now, and the function counts as readable."""
        from .polish_history import detail as polish_detail
        store = self.net.project_store(proj['id'])
        if original is None:
            # The matching C the caller read with `fn`. Compared as None, every caller without `original` was told the
            # source changed while polishing, whatever happened (#961's check).
            original = fn['matched_source']
        baseline = polish_detail(store,fn)['unpolished_source'] if fn['readable'] else original
        with self.net.progress._project_lock(proj["slug"]), store.tx() as db:
            self.net.progress.check_result()
            latest = store.one('SELECT name,meta,status,matched_source FROM functions WHERE id=?', fn['id'])
            if (latest is None or latest['name'] != fn['name'] or latest['status'] != 'matched'
                    or self.net.is_rom(proj) and latest['matched_source'] != original):
                raise NetworkError("The matching source changed while polishing. Read the function again and retry.")
            if needs_name(latest) and polish_checklist.requires_name(self.net, proj["id"]):
                raise NetworkError(f"Give {latest['name']} a descriptive function name with rename_symbol before polishing it.")
            description = polish_edits.read_description(source, fn["name"]) or None
            db.execute("UPDATE functions SET unpolished_source=COALESCE(unpolished_source, ?), "
                       "matched_source=?, best_source=?, readable=1, description=COALESCE(?, description), "
                       "description_source=CASE WHEN ? IS NULL THEN description_source ELSE 'agent' END WHERE id=?",
                       (baseline, source, source, description, description, fn["id"]))
            db.execute("DELETE FROM claims WHERE function_id=?", (fn["id"],))
            self.net._event(db, proj["id"], agent.id, "readable", fn["name"])
            if self.net.is_rom(proj):
                attempt = db.execute('SELECT id,context_version FROM attempts WHERE function_id=? AND agent_id=? AND source=? ORDER BY id DESC LIMIT 1',
                                     (fn['id'], agent.id, source)).fetchone()
                if attempt is not None:
                    from ..match_bundle import capture
                    capture(db, fn, attempt['id'], source, attempt['context_version'], None)
                    from . import match_commits
                    self.net.project_store(proj['id']).after_commit(
                        lambda: match_commits.enqueue(self.net, self.net.project_row(proj['slug']), fn['id'], polished=True))
        from .polish_automation import learn
        learn(self.net,proj,fn,baseline,source)
        from . import global_types
        global_types.learn(self.net, proj, fn, source)
        counts = self.counts(proj)
        return (f"✅ {fn['name']} is readable now, and still matches byte for byte ({counts['readable']} of "
                f"{counts['matched']} readable). claim_readable for the next one.")
