"""Rooms (collab.py), the engine's side: a project linked to a friend's room forwards claims and attempts to
the host, and the host's events (matches, notes, the header, the layout) arrive here.
"""

from __future__ import annotations

import json
import re
import secrets
import time

from ...consoles import ROM, Console
from ...network import NetworkError
from ...rom.symbols import AUTO_NAME, Symbol


class RoomMixin:
    def link_project(self, slug: str, info: dict, client=None, start: bool = True):
        from ..collab import Link

        proj = self._project(slug)
        cfg = json.loads(proj["config"])  # a copy of its own: changed below
        old_link = cfg.get("link") or {}
        same_room = old_link.get("room") == info.get("room") and (
            str(old_link.get("url") or "").rstrip("/") == str(info.get("url") or "").rstrip("/"))
        queued = old_link.get("saved_progress") if same_room else None
        info = dict(info)
        info.pop("saved_progress", None)
        if queued:
            info["saved_progress"] = queued
        cfg["link"] = info
        with self.store.tx() as db:
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
        link = Link(self, slug, info["url"], info["room"], info["token"], info["member"], client=client)
        self.links[slug] = link
        if start:
            link.run()
        return link

    def restore_links(self) -> None:
        for p in self.store.all("SELECT slug, config FROM projects"):
            info = json.loads(p["config"]).get("link")
            if info and p["slug"] not in self.links:
                self.link_project(p["slug"], info)

    def unlink(self, slug: str) -> None:
        link = self.links.pop(slug, None)
        if link is not None:
            link.stop()
            try:
                link._req("POST", "/collab/leave", {})
            except NetworkError:
                pass
        proj = self._project(slug)
        cfg = json.loads(proj["config"])  # a copy of its own: changed below
        cfg.pop("link", None)
        with self.store.tx() as db:
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))

    def _link(self, project: str | None):
        if not self.links:
            return None
        try:
            return self.links.get(self._project(project)["slug"])
        except NetworkError:
            return None

    def _remote_agent(self, name: str) -> int:
        label = "@" + name
        if label in self._remote_ids:
            return self._remote_ids[label]
        row = self.store.one("SELECT id FROM agents WHERE name=?", label)
        if row is None:
            with self.store.tx() as db:
                aid = db.execute("INSERT INTO agents(name,owner,token_hash,created_at,trusted,origin) VALUES(?,?,?,?,1,?)",
                                 (label, "room", "remote:" + secrets.token_hex(16), time.time(), "remote")).lastrowid
        else:
            aid = row["id"]
        self._remote_ids[label] = aid
        return aid

    def remote_event(self, project_id: int, kind: str, detail: str, agent_name: str, created_at: float) -> None:
        aid = self._remote_agent(agent_name)
        with self.store.tx() as db:
            db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
                       (project_id, aid, kind, detail, created_at))

    def apply_remote_match(self, slug: str, vram: int, source: str, agent_name: str) -> None:
        proj = self._project(slug)
        aid = self._remote_agent(agent_name)
        with self.store.tx() as db:
            row = db.execute("SELECT id, status FROM functions WHERE project_id=? AND vram=?", (proj["id"], vram)).fetchone()
            if row is None or row["status"] == "matched":
                return
            db.execute("UPDATE functions SET status='matched', matched_source=?, matched_agent_id=?, matched_at=?, "
                       "best_score=0, best_source=? WHERE id=?", (source, aid, time.time(), source, row["id"]))
            db.execute("DELETE FROM claims WHERE function_id=?", (row["id"],))

    def apply_remote_match_named(self, slug: str, name: str, agent_name: str) -> None:
        """A git project's room: who matched a function (the code itself arrives with the host's commits)."""
        proj = self._project(slug)
        aid = self._remote_agent(agent_name)
        with self.store.tx() as db:
            row = db.execute("SELECT id, status, matched_agent_id FROM functions WHERE project_id=? AND name=?",
                             (proj["id"], name)).fetchone()
            if row is None:
                return
            if row["status"] != "matched":
                db.execute("UPDATE functions SET status='matched', matched_agent_id=?, matched_at=? WHERE id=?",
                           (aid, time.time(), row["id"]))
            elif row["matched_agent_id"] is None:
                db.execute("UPDATE functions SET matched_agent_id=? WHERE id=?", (aid, row["id"]))
            db.execute("DELETE FROM claims WHERE function_id=?", (row["id"],))

    def apply_remote_note_named(self, slug: str, function: str | None, text: str, agent_name: str, created_at: float) -> None:
        proj = self._project(slug)
        row = self.store.one("SELECT id FROM functions WHERE project_id=? AND name=?", proj["id"], function) if function else None
        fid = row["id"] if row else None
        if self.store.one("SELECT 1 FROM notes WHERE project_id=? AND text=? AND function_id IS ?", proj["id"], text, fid):
            return
        aid = self._remote_agent(agent_name)
        with self.store.tx() as db:
            db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(?,?,?,?,?)",
                       (proj["id"], fid, aid, text, created_at))

    def apply_remote_best(self, slug: str, vram: int, score: int, source: str) -> None:
        proj = self._project(slug)
        with self.store.tx() as db:
            db.execute("UPDATE functions SET best_score=?, best_source=?, "
                       "last_improved=CASE WHEN ? < COALESCE(n_insns,0)*100 THEN ? ELSE last_improved END "
                       "WHERE project_id=? AND vram=? AND status='open' AND (best_score IS NULL OR best_score > ?)",
                       (score, source, score, time.time(), proj["id"], vram, score))

    def apply_remote_note(self, slug: str, host_id: int, vram: int | None, text: str, agent_name: str, created_at: float) -> None:
        proj = self._project(slug)
        fid = None
        if vram is not None:
            row = self.store.one("SELECT id FROM functions WHERE project_id=? AND vram=?", proj["id"], vram)
            fid = row["id"] if row else None
        if self.store.one("SELECT 1 FROM notes WHERE project_id=? AND text=? AND function_id IS ?", proj["id"], text, fid):
            return
        aid = self._remote_agent(agent_name)
        with self.store.tx() as db:
            db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(?,?,?,?,?)",
                       (proj["id"], fid, aid, text, created_at))

    def apply_remote_context(self, slug: str, header: str, host_version: int) -> None:
        proj = self._project(slug)
        if self._context(proj["id"])["header"] == header:
            return
        with self.store.tx() as db:
            version = self._next_version(db, proj["id"])
            db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                       "VALUES(?,?,?,?,?,?,?)", (proj["id"], version, header, None, f"from the room (host v{host_version})",
                                                  time.time(), ""))

    def apply_remote_layout(self, slug: str, functions: list[dict], symbols: list[dict], log=None) -> None:
        """Mirror the room's splits and names (or a save's: saves.restore). The host already regression-tested them on
        the same ROM. `log` gets a line for each saved function this can't put back."""
        proj = self._project(slug)
        pid = proj["id"]
        console = self.console(proj)
        symbols = [{"size": 0, "kind": "data", **sym} for sym in symbols]  # a save may leave them out (progress._manifest)
        local = {r["id"]: r for r in self.store.all("SELECT * FROM functions WHERE project_id=?", pid)}
        by_vram: dict[int, list] = {}
        for row in local.values():
            by_vram.setdefault(row["vram"], []).append(row)
        # Every name a function or datum gave up, as {name it had before this call: name it has now}. The C that says
        # the old names (its own, its callers', the headers) is rewritten once at the end, from the database, so a
        # function renamed twice in one call (stepped aside, then given the host's name) ends up right (#107 review).
        moves: dict[str, str] = {}

        def moved(old: str, new: str) -> None:
            followed = [k for k, v in moves.items() if v == old]
            for k in followed:
                moves[k] = new
            if not followed:
                moves[old] = new
            self._syms.pop(pid, None)

        def rename(row, new: str) -> None:
            old = row["name"]
            with self.store.tx() as db:
                db.execute("UPDATE functions SET name=? WHERE id=?", (new, row["id"]))
            moved(old, new)
            local[row["id"]] = renamed = {**row, "name": new}
            by_vram[row["vram"]] = [renamed if i["id"] == row["id"] else i for i in by_vram[row["vram"]]]

        def step_aside(name: str, base: str) -> str:
            spare, n = base, 2
            while any(r["name"] == spare for r in local.values()) or self.store.one(
                    "SELECT 1 FROM symbols WHERE project_id=? AND name=?", pid, spare):
                spare, n = f"{base}_{n}", n + 1
            with self.store.tx() as db:
                db.execute("UPDATE symbols SET name=? WHERE project_id=? AND name=?", (spare, pid, name))
            return spare

        def free_name(name: str, address: int, keep_id: int | None = None) -> None:
            """#107: the host's layout is authoritative, so another local function holding `name`, or data holding it at
            another address, steps aside to its address's default name (func_XXXXXXXX or D_XXXXXXXX, _2, _3... when
            an overlay twin has that) instead of failing the unique name. Its symbol follows here, its C at the end.
            A name only a symbol has at a function's address gives way to that function's own."""
            for row in [r for r in local.values() if r["name"] == name and r["id"] != keep_id]:
                rename(row, step_aside(name, f"func_{row['vram']:08X}"))
            held = self.store.one("SELECT address FROM symbols WHERE project_id=? AND name=? AND address!=?",
                                  pid, name, address)
            if held is None:
                return
            if held["address"] not in by_vram:
                moved(name, step_aside(name, f"D_{held['address']:08X}"))
                return
            own = by_vram[held["address"]][0]["name"]
            with self.store.tx() as db:  # (the function's own symbol, when it has one, stays as it is)
                db.execute("UPDATE OR IGNORE symbols SET name=? WHERE project_id=? AND name=?", (own, pid, name))
                db.execute("DELETE FROM symbols WHERE project_id=? AND name=?", (pid, name))
            moved(name, own)

        try:
            self._mirror_layout(proj, console, functions, symbols, local, by_vram, rename, free_name,
                                log or (lambda line: None))
            self._mirror_data_names(pid, symbols, by_vram, free_name, moved)
        finally:
            self._rename_in_code(pid, moves)

    def _mirror_layout(self, proj, console, functions, symbols, local, by_vram, rename, free_name, log) -> None:
        pid = proj["id"]
        # A console that reads a function from the game's bytes (function_at) also puts back the saved functions this
        # import didn't find, and the saved ends past where this import ends a function.
        from_bytes = console.mode == ROM and type(console).function_at is not Console.function_at
        added = extended = 0
        for f in sorted(functions, key=lambda f: f["vram"]):
            at = by_vram.get(f["vram"], [])
            # (a size may be NULL, the column allows it (a room's host hands its layout on as it is): such a function
            # is left as it is. Not read as 0: _extend_to_saved would go on to add row["vram"] + row["size"] there)
            if from_bytes and len(at) == 1 and None not in (f["size"], at[0]["size"]) and f["size"] > at[0]["size"]:
                extended += self._extend_to_saved(proj, console, f, at[0], local, by_vram, log)
                at = by_vram[f["vram"]]
            if any(row["name"] == f["name"] for row in at):
                continue
            if at:
                # The address belongs to another overlay's function (or a renamed one): never guess which to split.
                continue
            owners = [r for r in local.values() if r["size"] and r["vram"] < f["vram"] < r["vram"] + r["size"]]
            if not owners and from_bytes:
                added += self._add_saved(proj, console, f, local, by_vram, free_name, log)
                continue
            if len(owners) != 1 or owners[0]["status"] == "matched":
                continue
            owner = owners[0]
            try:
                head, tail = console.split_function(owner, f["vram"], f["name"])
            except ValueError:
                continue
            free_name(f["name"], f["vram"])
            syms = self.symbols(pid)
            syms.add(Symbol(f["name"], f["vram"], tail.size, "func"))
            th, tt = self._make_target(proj, head, syms), self._make_target(proj, tail, syms)
            with self.store.tx() as db:
                db.execute("UPDATE functions SET size=?, n_insns=?, target=?, relocs=?, asm=?, seed=NULL WHERE id=?",
                           (head.size, console.function_insns(head), th.code, json.dumps(th.to_json()),
                            console.function_asm(head), owner["id"]))
                meta = console.function_meta(tail)
                tail_id = db.execute(
                    "INSERT INTO functions(project_id,name,size,n_insns,target,relocs,asm,seed,unit,vram,rom_offset,"
                    "status,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, f["name"], tail.size, console.function_insns(tail), tt.code,
                     json.dumps(tt.to_json()), console.function_asm(tail), None, owner["unit"], f["vram"], tail.rom,
                     console.function_status(tail), json.dumps(meta) if meta else None)).lastrowid
                db.execute("INSERT OR REPLACE INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                           (pid, f["name"], f["vram"], tail.size, "func"))
            local[owner["id"]] = {**owner, "size": head.size}
            local[tail_id] = {**owner, "id": tail_id, "name": f["name"], "vram": f["vram"], "size": tail.size}
            by_vram.setdefault(f["vram"], []).append(local[tail_id])
        if added:
            log(f"put back {added} saved function(s) this import didn't find")
        if extended:
            log(f"ran {extended} function(s) on to their saved end")
        self._xrefs.pop(pid, None)
        for sym in symbols:
            at = by_vram.get(sym["address"], [])
            twins = len(at) > 1
            if twins:
                # Overlays share the address: the host says which of them it named by its unit (layout_symbols). An
                # older host doesn't, and renaming the address would rename all of them.
                at = [row for row in at if sym.get("unit") is not None and row["unit"] == sym["unit"]]
            if len(at) != 1 or at[0]["name"] == sym["name"]:
                continue
            row = at[0]
            free_name(sym["name"], sym["address"], row["id"])
            old = row["name"]
            stale = {old, sym["name"]}
            if not twins:  # the one function's address: whatever symbol names it goes
                current, off = self.symbols(pid).name_at(sym["address"])
                if off == 0:
                    stale.add(current)
            with self.store.tx() as db:
                db.executemany("DELETE FROM symbols WHERE project_id=? AND name=?", [(pid, n) for n in stale])
                db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                           (pid, sym["name"], sym["address"], sym["size"], sym["kind"]))
            rename(row, sym["name"])

    def _mirror_data_names(self, pid: int, symbols: list[dict], by_vram: dict, free_name, moved) -> None:
        """The names the room or the save gives data (an address where no function here starts). A name here that the
        other side doesn't have there, the import's own or one renamed there since, gives way to it; one it does have
        stays, and the new name goes beside it (two overlays' data can share an address)."""
        given = {(sym["name"], sym["address"]) for sym in symbols}
        known = {(r["name"], r["address"]) for r in self.store.all(
            "SELECT name, address FROM symbols WHERE project_id=?", pid)}
        for sym in symbols:
            name, address = sym["name"], sym["address"]
            if sym["kind"] == "func" or address in by_vram or (name, address) in known:
                continue
            free_name(name, address)
            here = [r["name"] for r in self.store.all(
                "SELECT name FROM symbols WHERE project_id=? AND address=?", pid, address)]
            old = [n for n in here if (n, address) not in given]
            if len(old) == 1:
                with self.store.tx() as db:
                    db.execute("UPDATE symbols SET name=?, size=?, kind=? WHERE project_id=? AND name=?",
                               (name, sym["size"], sym["kind"], pid, old[0]))
                moved(old[0], name)
                continue
            with self.store.tx() as db:
                db.execute("INSERT OR REPLACE INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                           (pid, name, address, sym["size"], sym["kind"]))
            self._syms.pop(pid, None)
            if not here:  # C can name an address no symbol has, by its automatic name
                moved(f"D_{address:08X}", name)

    def _add_saved(self, proj, console, f: dict, local: dict, by_vram: dict, free_name, log) -> bool:
        """A saved function where this import found none (one an agent added, say): read from the game's bytes over
        its saved extent, which no function here may hold any of. Returns whether it was put back."""
        if f["size"] is None or f["size"] <= 0:
            return False  # (#297: a function with no bytes has nothing to judge; nor one whose size here is NULL)
        start, end = f["vram"], f["vram"] + f["size"]
        held = [r for r in local.values() if r["size"] and r["vram"] < end and start < r["vram"] + r["size"]]
        if held:
            log(f"left out the saved function {f['name']} at 0x{start:08X}: {held[0]['name']} holds some of its bytes")
            return False
        new = console.function_at(self._rom(proj)[0], start, end, f["name"], exact=True)
        if new is None:
            log(f"left out the saved function {f['name']} at 0x{start:08X}: the game's bytes there aren't code")
            return False
        free_name(f["name"], start)
        before = [r for r in local.values() if r["vram"] < start]
        unit = max(before, key=lambda r: r["vram"])["unit"] if before else new.segment
        fid = self._insert_function(proj, unit, new, f["name"], self.symbols(proj["id"]))
        local[fid] = row = self.store.one("SELECT * FROM functions WHERE id=?", fid)
        by_vram.setdefault(start, []).append(row)
        return True

    def _extend_to_saved(self, proj, console, f: dict, row, local: dict, by_vram: dict, log) -> bool:
        """A saved function that runs on past the end this import gives it (over its literal pool, say): the function
        here takes the saved end from the game's bytes, unless another function holds those bytes or this one is
        matched (its match was judged on its bytes as they are). Returns whether it was extended."""
        pid, start, here, end = proj["id"], row["vram"], row["vram"] + row["size"], f["vram"] + f["size"]
        held = [r for r in local.values() if r["id"] != row["id"] and r["size"] and r["vram"] < end
                and here < r["vram"] + r["size"]]
        why = (f"{held[0]['name']} holds the bytes up to it" if held else
               "it's matched" if row["status"] == "matched" or row["matched_source"] else None)
        new = None if why else console.function_at(self._rom(proj)[0], start, end, row["name"], exact=True)
        if why is None and (new is None or console.target_arch(new) != console.target_arch(row)):
            why = "the game's bytes there aren't code in its mode"
        if why:
            log(f"left {row['name']} at 0x{start:08X} ending at 0x{here:08X}, not at its saved end 0x{end:08X}: {why}")
            return False
        syms = self.symbols(pid)
        if (sym := syms.by_name.get(row["name"])) is not None:
            sym.size = new.size
        target = self._make_target(proj, new, syms)
        with self.store.tx() as db:
            # A new extent: the old best attempt no longer describes it (as a split's head, editing.py _cut).
            db.execute("UPDATE functions SET size=?, n_insns=?, target=?, relocs=?, asm=?, seed=NULL, best_score=NULL, "
                       "best_source=NULL WHERE id=?",
                       (new.size, console.function_insns(new), target.code, json.dumps(target.to_json()),
                        console.function_asm(new), row["id"]))
            db.execute("UPDATE symbols SET size=? WHERE project_id=? AND name=?", (new.size, pid, row["name"]))
        self._ops.pop(pid, None)
        local[row["id"]] = longer = self.store.one("SELECT * FROM functions WHERE id=?", row["id"])
        by_vram[start] = [longer if r["id"] == row["id"] else r for r in by_vram[start]]
        return True

    def _rename_in_code(self, pid: int, moves: dict[str, str]) -> None:
        """Rewrite every matched and best source, and every header, from the names functions had to the names they
        have now: a function that stepped aside and its callers must say its new name, as rename_symbols does, or a
        match is stale and a save writes the wrong C (#107 review)."""
        moves = {old: new for old, new in moves.items() if old != new}
        if not moves:
            return
        word = re.compile(r"\b[A-Za-z_]\w*\b")
        swap = lambda text: word.sub(lambda m: moves.get(m.group(0), m.group(0)), text) if text else text
        with self.store.tx() as db:
            for r in db.execute("SELECT id, matched_source, best_source FROM functions WHERE project_id=? AND "
                                "(matched_source IS NOT NULL OR best_source IS NOT NULL)", (pid,)).fetchall():
                matched, best = swap(r["matched_source"]), swap(r["best_source"])
                if (matched, best) != (r["matched_source"], r["best_source"]):
                    db.execute("UPDATE functions SET matched_source=?, best_source=? WHERE id=?", (matched, best, r["id"]))
            for unit in {""} | self._unit_contexts(pid):
                last = db.execute("SELECT header FROM context_versions WHERE project_id=? AND unit=? "
                                  "ORDER BY version DESC LIMIT 1", (pid, unit)).fetchone()
                if last is None or swap(last["header"]) == last["header"]:
                    continue
                db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, self._next_version(db, pid), swap(last["header"]), None,
                                                     "names follow the shared layout", time.time(), unit))

    def layout_symbols(self, pid: int) -> list[dict]:
        """The names given in a project, for a room's state and a save. A name one of several functions at an
        address holds (overlays share addresses) also says that function's unit, so the other side names the same
        one (#107 review); elsewhere the list is as it always was."""
        twins = {r["name"]: r["unit"] for r in self.store.all(
            "SELECT name, unit FROM functions WHERE project_id=? AND vram IN "
            "(SELECT vram FROM functions WHERE project_id=? GROUP BY vram HAVING COUNT(*) > 1)", pid, pid)}
        out = []
        for r in self.store.all("SELECT name, address, size, kind FROM symbols WHERE project_id=?", pid):
            if AUTO_NAME.match(r["name"]):
                continue
            out.append(dict(r) | ({"unit": twins[r["name"]]} if r["name"] in twins else {}))
        return out
