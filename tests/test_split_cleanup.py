"""split_function cleanup: when a function is split, the head's extent changes, so its old best attempt no longer
describes it (reset best_source, not just best_score); and a head trimmed down to pure NOP padding is not a function
to match, so it is marked done ('asm') rather than left as an open sliver agents keep claiming."""

import shutil

import pytest

from decompnet import toolchains
from decompnet.app.engine import RomNetwork

from .test_rom import built  # noqa: F401  (fixture that builds the demo ROM)

pytestmark = pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ld.lld") or not shutil.which("llvm-objcopy"),
                                reason="needs gcc-2.7.2-kmc, ld.lld and llvm-objcopy to build the demo ROM")

SLUG = "demo-quest-64"
FN = "func_800007C4"


@pytest.fixture
def net(built, tmp_path):  # noqa: F811
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    assert net.import_rom(built, confirmed=True, log=lambda *_: None) == SLUG
    return net


def test_split_resets_the_heads_stale_best(net):
    agent, _ = net.local_agent("tester")
    pid = net._function(FN, SLUG)["project_id"]
    with net.store.tx() as db:  # an earlier agent's best attempt for the whole function
        db.execute("UPDATE functions SET best_source=?, best_score=? WHERE project_id=? AND name=?",
                   ("int stale(void){return 0;}", 123, pid, FN))
    net.split_function(agent, SLUG, FN, "0x800007D0")
    head = net._function(FN, SLUG)
    assert head["best_source"] is None        # the extent changed -> the old best no longer describes it
    assert head["best_score"] is None


def test_split_marks_a_pure_padding_head_done(net):
    agent, _ = net.local_agent("tester")
    pid = net._function(FN, SLUG)["project_id"]
    unit = net._function(FN, SLUG)["unit"]
    vram, rom = 0x80010000, 0x10000
    lines = "".join(f"/* {rom + 4 * i:X} {vram + 4 * i:08X} 00000000 */  nop\n" for i in range(3))
    asm = f"glabel padfn\n{lines}endlabel padfn\n"
    with net.store.tx() as db:  # three alignment NOPs, as the analysis sometimes glues ahead of a real function
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,target,relocs,asm,seed,unit,vram,rom_offset,"
                   "status,best_source,best_score) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (pid, "padfn", 12, 3, b"\x00" * 12, "[]", asm, None, unit, vram, rom, "open",
                    "int was_here(void){return 1;}", 400))
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                   (pid, "padfn", vram, 12, "func"))
    net._syms.pop(pid, None)  # the symbol cache predates the row we just inserted
    net.split_function(agent, SLUG, "padfn", f"0x{vram + 8:08X}")   # head = the leading NOPs
    head = net._function("padfn", SLUG)
    assert head["status"] == "asm", head["status"]   # pure padding -> marked done, out of the open pool
    assert head["best_source"] is None               # and its stale best cleared


def _insert_padding(net):
    """Insert 'padfn' = three alignment NOPs carrying a stale best; return its vram."""
    pid = net._function(FN, SLUG)["project_id"]
    unit = net._function(FN, SLUG)["unit"]
    vram, rom = 0x80010000, 0x10000
    lines = "".join(f"/* {rom + 4 * i:X} {vram + 4 * i:08X} 00000000 */  nop\n" for i in range(3))
    asm = f"glabel padfn\n{lines}endlabel padfn\n"
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,target,relocs,asm,seed,unit,vram,rom_offset,"
                   "status,best_source,best_score) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (pid, "padfn", 12, 3, b"\x00" * 12, "[]", asm, None, unit, vram, rom, "open",
                    "int was_here(void){return 1;}", 400))
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                   (pid, "padfn", vram, 12, "func"))
    net._syms.pop(pid, None)  # the symbol cache predates the row we just inserted
    return vram


def test_both_padding_halves_are_retired(net):
    # Splitting the three-NOP function at vram+8 leaves a two-NOP head and a one-NOP tail: both are pure alignment
    # padding, so both are retired and the reply offers neither as work (the review's case: the tail used to stay
    # open and the reply pointed the user straight at a lone NOP).
    agent, _ = net.local_agent("tester")
    vram = _insert_padding(net)
    reply = net.split_function(agent, SLUG, "padfn", f"0x{vram + 8:08X}")
    assert net._function("padfn", SLUG)["status"] == "asm"          # the head sliver retired...
    assert net._function("func_80010008", SLUG)["status"] == "asm"  # ...and the tail sliver too
    assert "both" in reply.lower() and "set aside" in reply.lower(), reply
    assert "Continue with" not in reply, reply                      # neither dead sliver is offered


def test_padding_head_shows_alignment_reason(net):
    from decompnet.network import set_aside
    agent, _ = net.local_agent("tester")
    vram = _insert_padding(net)
    net.split_function(agent, SLUG, "padfn", f"0x{vram + 8:08X}")
    aside = set_aside(net._function("padfn", SLUG))
    assert "padding" in aside["set_aside"].lower(), aside   # a real reason, not the
    assert aside["set_aside"] != "hand-written assembly"    # generic fallback


JR_RA = 0x03E00008  # jr $ra: a real MIPS instruction (non-zero), not padding


def _insert_words(net, name, words):
    """Insert a function `name` whose instructions are the given 32-bit `words`, carrying a stale best; return vram."""
    pid = net._function(FN, SLUG)["project_id"]
    unit = net._function(FN, SLUG)["unit"]
    vram, rom = 0x80010000, 0x10000
    dis = {0x00000000: "nop", JR_RA: "jr $ra"}
    lines = "".join(f"/* {rom + 4 * i:X} {vram + 4 * i:08X} {w:08X} */  {dis[w]}\n" for i, w in enumerate(words))
    asm = f"glabel {name}\n{lines}endlabel {name}\n"
    target = b"".join(w.to_bytes(4, "big") for w in words)
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,target,relocs,asm,seed,unit,vram,rom_offset,"
                   "status,best_source,best_score) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (pid, name, 4 * len(words), len(words), target, "[]", asm, None, unit, vram, rom, "open",
                    "int was_here(void){return 1;}", 400))
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                   (pid, name, vram, 4 * len(words), "func"))
    net._syms.pop(pid, None)  # the symbol cache predates the row we just inserted
    return vram


def test_split_marks_a_pure_padding_tail_done(net):
    from decompnet.network import set_aside
    agent, _ = net.local_agent("tester")
    vram = _insert_words(net, "mixfn", [JR_RA, 0x0, 0x0])    # jr $ra, its delay-slot NOP, then a trailing NOP
    reply = net.split_function(agent, SLUG, "mixfn", f"0x{vram + 8:08X}")  # tail = the trailing NOP, past the delay slot
    tail = net._function("func_80010008", SLUG)
    assert tail["status"] == "asm", tail["status"]          # the pure-padding tail is retired...
    assert "padding" in set_aside(tail)["set_aside"].lower(), set_aside(tail)
    assert net._function("mixfn", SLUG)["status"] != "asm"  # ...the real head stays workable
    assert "continue with mixfn" in reply, reply            # and the reply keeps the user on the head


def test_split_does_not_retire_a_tail_that_starts_in_a_delay_slot(net):
    # Splitting right after a jump puts the branch's delay-slot NOP at the head of the "tail". That NOP belongs to
    # the head (rom/split.py keeps it), so the tail must NOT be retired as alignment padding even though its bytes
    # are all NOPs -- otherwise the split quietly drops the delay slot.
    agent, _ = net.local_agent("tester")
    vram = _insert_words(net, "jrfn", [JR_RA, 0x0, 0x0])          # jr $ra, delay-slot NOP, trailing NOP
    net.split_function(agent, SLUG, "jrfn", f"0x{vram + 4:08X}")  # the tail begins at the delay slot
    tail = net._function("func_80010004", SLUG)
    assert tail["status"] != "asm", tail["status"]               # not retired: its first word is the head's delay slot


def test_padding_head_only_points_at_tail(net):
    agent, _ = net.local_agent("tester")
    vram = _insert_words(net, "mixfn", [0x0, 0x0, JR_RA])    # two leading NOPs, then real code
    reply = net.split_function(agent, SLUG, "mixfn", f"0x{vram + 8:08X}")  # head = the leading NOPs
    assert net._function("mixfn", SLUG)["status"] == "asm"          # the padding head is retired...
    assert net._function("func_80010008", SLUG)["status"] != "asm"  # ...the real tail stays workable
    assert "func_80010008" in reply, reply                          # and the reply sends the user there


def test_retiring_a_padding_head_releases_its_claim(net):
    # An agent that claims a function then splits its leading alignment NOPs off gets the head retired ('asm');
    # its claim must go too, or the dead sliver is handed straight back on the next claim and asking for a
    # different function says "you already hold <it>".
    agent, _ = net.local_agent("tester")
    vram = _insert_words(net, "mixfn", [0x0, 0x0, JR_RA])          # two leading NOPs, then real code
    net.claim_row(agent, SLUG, "mixfn")
    head_id = net._function("mixfn", SLUG)["id"]
    assert net.store.one("SELECT 1 FROM claims WHERE function_id=?", head_id) is not None
    net.split_function(agent, SLUG, "mixfn", f"0x{vram + 8:08X}")  # head = the leading NOPs -> retired
    assert net._function("mixfn", SLUG)["status"] == "asm"
    assert net.store.one("SELECT 1 FROM claims WHERE function_id=?", head_id) is None   # the claim is released
    nxt = net.claim_row(agent, SLUG)                               # a fresh function, not the dead sliver
    assert nxt is not None and nxt["status"] != "asm" and nxt["name"] != "mixfn", nxt


def test_split_keeps_a_supplied_boundary_reason_over_padding(net):
    # resolve_boundary cuts a function and passes the user/agent's reason as tail_meta; when that tail is also
    # zero fill, _cut must keep the reason instead of replacing it with the generic "alignment padding" label.
    from decompnet.network import set_aside
    agent, _ = net.local_agent("tester")
    vram = _insert_words(net, "mixfn", [JR_RA, 0x0, 0x0])          # jr $ra, its delay-slot NOP, then a trailing NOP
    proj = net._project(SLUG)
    fn = net._function("mixfn", SLUG)
    # Split past the delay slot so the tail is the lone trailing NOP -- pure padding, which makes tail_padding true
    # and so exercises _cut's reason-keeping (editing.py:116-119). A +4 split lands in the delay slot: the guard
    # leaves tail_padding false and that branch never runs, so the test would pass even with the logic removed.
    net._cut(proj, fn, vram + 8, "pad_tail", net.symbols(proj["id"]), agent.id, "boundary",
             "mixfn ends early", {"asm_code": "data table, not code"})
    aside = set_aside(net._function("pad_tail", SLUG))
    assert aside["set_aside"] == "data table, not code", aside     # the supplied reason survived


def test_split_past_a_functions_end_adds_the_function_the_split_missed(net):
    """A packed N64 shooter's leaf after another function's end was in no function; a person names its address."""
    agent, _ = net.local_agent("tester")
    pid = net._function(FN, SLUG)["project_id"]
    store = net.project_store(pid)
    rows = store.all("SELECT name,vram,size,target,rom_offset FROM functions WHERE project_id=? AND status!='asm' "
                     "ORDER BY vram", pid)
    head, missed = next((a, b) for a, b in zip(rows, rows[1:]) if a["vram"] + a["size"] == b["vram"])
    with store.tx() as db:  # as if the split had never found it
        db.execute("DELETE FROM functions WHERE project_id=? AND name=?", (pid, missed["name"]))
        db.execute("DELETE FROM symbols WHERE project_id=? AND name=?", (pid, missed["name"]))
    reply = net.split_function(agent, SLUG, head["name"], f"0x{missed['vram']:08X}", "found_again")
    assert reply.startswith("✅ new function found_again")
    added = net._function("found_again", SLUG)
    assert (added["vram"], added["rom_offset"], added["target"]) == (missed["vram"], missed["rom_offset"], missed["target"])
    assert added["status"] == "open" and net._function(head["name"], SLUG)["size"] == head["size"]
