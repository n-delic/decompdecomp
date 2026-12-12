"""alloc_roles.py (the match-function skill) replays global.c's colouring from a greg dump and reads the target's
register for each pseudo from the judge's rows."""
import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "match-function" / "scripts"


def _module():
    spec = importlib.util.spec_from_file_location("alloc_roles", SCRIPTS / "alloc_roles.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Three allocnos that all conflict; 72 has the highest priority, 73 prefers $a1, 85 is the lowest.
LREG = """Register 72 used 8 times across 4 insns; GR_REGS or none.
Register 73 used 4 times across 8 insns; GR_REGS or none.
Register 85 used 6 times across 4 insns; GR_REGS or none.

(insn 10 9 11 (set (reg:SI 85)
        (plus:SI (reg/v:SI 72)
            (reg/v:SI 73))) 3 {addsi3_internal} (nil)
    (nil))
"""
GREG = """;; 3 regs to allocate: 72 73 85
;; 72 conflicts: 72 73 85 2
;; 73 conflicts: 72 73 85
;; 73 preferences: 5
;; 85 conflicts: 72 73 85 2

;; Register dispositions:
72 in 3  73 in 5  85 in 4
"""


def test_the_replay_gives_the_compilers_registers():
    roles = _module()
    usage, insns = roles.parse_lreg(LREG)
    disposition, conflicts, prefs = roles.parse_greg(GREG)
    prio = {p: roles.priority(*usage[p]) for p in conflicts}
    assert insns[10] == [85, 72, 73]
    # 72 first: $v0 is a hard conflict, so $v1; 85 next: $v0 and $v1 taken, $a1 is 73's preference, so $a0; 73 its $a1
    assert roles.simulate(prio, conflicts, prefs) == disposition


def test_votes_pair_the_assembly_lines_with_the_rows():
    roles = _module()
    usage, insns = roles.parse_lreg(LREG)
    disposition, conflicts, prefs = roles.parse_greg(GREG)
    asm = "\taddu\t$4,$3,$5 \t\t#  10 addsi3_internal\n"
    rows = [("r", "addu $v1, $a0, $a1", "addu $a0, $v1, $a1")]
    votes = roles.role_votes(asm, insns, disposition, rows)
    assert votes[85]["v1"] == 1 and votes[72]["a0"] == 1
    assert roles.targets(votes, conflicts) == {85: 3, 72: 4, 73: 5}



def test_votes_resume_after_assembler_expansion_and_skip_other_functions():
    roles = _module()
    asm = (
        "other:\n\taddu\t$4,$3,$5 # 1 addsi3_internal\n\t.end other\n"
        "draw:\n\taddiu\t$7,$0,32 # 9 movsi_internal\n"
        + "\tnop\n" * 15
        + "\taddu\t$4,$3,$5 # 10 addsi3_internal\n\t.end draw\n"
    )
    rows = [(" ", "li $a3, 0x20", "li $a3, 0x20")]
    rows.extend([(" ", "nop", "nop")] * 15)
    rows.extend([(">", "", "nop")] * 16)
    rows.append(("r", "addu $v1, $a0, $a1", "addu $a0, $v1, $a1"))
    votes = roles.role_votes(asm, {1: [86], 10: [85, 72, 73]}, {86: 4, 85: 4, 72: 3, 73: 5}, rows, function="draw")
    assert 86 not in votes
    assert votes[85] == {"v1": 1}
    assert votes[72] == {"a0": 1}

def test_the_what_if_names_the_priority_that_moves_a_pseudo():
    roles = _module()
    usage, _ = roles.parse_lreg(LREG)
    _, conflicts, prefs = roles.parse_greg(GREG)
    prio = {p: roles.priority(*usage[p]) for p in conflicts}
    # the target has 85 in $v1 and 72 in $a0: 85 must be coloured before 72
    steps = roles.whatif(prio, conflicts, prefs, {85: 3, 72: 4}, 3)
    assert steps and steps[-1][2] == 0



# Four allocnos, the shape of a matrix function's address pointers (SN GCC 2.7.2). 400 and 401 tie on global.c's
# integer priority (6 refs over 348 insns: 344), so allocno order decides; 402 crosses no call; 403
# comes last and prefers $s0. Local-alloc already gave $s2 to 410.
CALL_LREG = """Register 400 used 6 times across 348 insns; crosses 3 calls; GR_REGS or none; pointer.
Register 401 used 6 times across 348 insns; dies in 2 places; crosses 1 call; GR_REGS or none; pointer.
Register 402 used 4 times across 10 insns; GR_REGS or none.
Register 403 used 3 times across 300 insns; crosses 2 calls; GR_REGS or none.
"""
CALL_GREG = """;; 400 conflicts: 400 401 402 403 2 3
;; 401 conflicts: 400 401 402 2 3
;; 402 conflicts: 400 401 402 403
;; 403 conflicts: 400 402 403
;; 403 preferences: 16

;; Register dispositions:
400 in 18  401 in 16  402 in 2  403 in 16  410 in 18
"""


def test_the_replay_follows_find_reg_across_calls():
    roles = _module()
    usage, _ = roles.parse_lreg(CALL_LREG)
    disposition, conflicts, prefs = roles.parse_greg(CALL_GREG)
    calls = roles.parse_calls(CALL_LREG)
    assert calls == {400: 3, 401: 1, 403: 2}
    prio = {p: roles.priority(*usage[p]) for p in conflicts}
    assert prio[400] == prio[401] == 344
    local = {h for p, h in disposition.items() if p not in conflicts and h < 32}
    # 402 first: $v0. 400 (the lower allocno of the tie) crosses calls, so no clobbered register; its first pass skips
    # $s0 (403, lower, prefers it) and $s1 (nobody used it yet) and takes local-alloc's $s2. 401 finds no used saved
    # register free, so its second pass gives $s0; 403 does not meet 401 and gets its $s0 in the first pass.
    assert roles.simulate(prio, conflicts, prefs, calls=calls, local=local) == {402: 2, 400: 18, 401: 16, 403: 16}
    # One insn less for 401 (345) puts it first: it takes $s2, 400 falls to $s0 and 403 to $s2.
    prio[401] = roles.priority(6, 347)
    assert roles.simulate(prio, conflicts, prefs, calls=calls, local=local) == {402: 2, 401: 18, 400: 16, 403: 18}
