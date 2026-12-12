#!/usr/bin/env python3
"""Which register the target gives each of the candidate's pseudos, and which priority changes global.c would need.

For a GCC 2.x (MIPS) near-match whose rows are register rows. It compiles the candidate the way the app does
(`preprocess.py`'s text and cc1 line, plus `-dp -dl -dg`), pairs each assembly line's insn uid with the pseudos the
`.lreg` dump gives that insn and with the judge's rows, and counts, for every pseudo, the register the target has
where ours has the pseudo's register (its *role*). Then it replays global.c's colouring from the `.greg` dump:

  allocnos in priority order (global.c's `allocno_compare`: the integer `floor_log2(refs) * refs / live * 10000`,
  ties by allocno number, from the `Register N used R times across L insns` lines; `live` is already doubled for a
  pseudo with a REG_EQUIV, update_equiv_regs); each runs find_reg's two passes. A value that crosses a call
  (`crosses N calls`) never takes a call-clobbered register. Pass 0 takes the first register in number order that no
  conflicting allocno holds, is not a hard conflict, was already used (the call-clobbered ones count as used, and so do
  local-alloc's registers) and that no *lower-priority* conflicting allocno prefers (prune_preferences); pass 1 drops
  the last two conditions. Then the allocno's own `;; N preferences` register wins if that pass left it free.
  A replay that disagrees with the compiler on an allocno says so; the earlier, looser replay missed the call rule and
  the integer priorities, and on a 947-instruction N64 matrix function (SN GCC 2.7.2) agreed on 106 of 127 allocnos
  where this one agrees on all 127.

On a 681-instruction decoder (KMC GCC 2.7.2) the replay gave our own assignment for 84 of 85 allocnos (the 85th was
spilled), so its "what if" is worth reading: `--whatif N` scales one allocno's priority at a time (x0.25 .. x4) and keeps
the change that makes the most allocnos land in their target register, N rounds. A pseudo it names wants more or fewer
references or a longer or shorter life, or (the usual answer there) to be one of the function's long-lived variables:
an inner loop's temporary that the table shows in a long-lived variable's target register was that variable in the
original (decomp-repair `block_temp_role_merge`; docs/learnings/function/bit-stream-decoder-frame-slot-and-allocation-simulator.md).
A what-if of x0.5 on a pointer is often a REG_EQUIV the original had and the candidate lacks: a single set whose
value cse knew as a constant (a REG_EQUAL note) has its live length doubled by update_equiv_regs, which halves its
priority; a pointer variable computed from another variable cse had forgotten gets no note.

    alloc_roles.py CAND.c --slug SLUG --function FUNC [--whatif 8] [--all]

Diagnostic only, no claim needed (the judge worker, like fast_judge.py). The role votes are a heuristic pairing of
assembly lines with rows; a pseudo whose votes split was probably two variables in the original.
"""
import argparse
import collections
import math
import re
import subprocess
import sys
import tempfile
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claimlost  # noqa: E402
import fast_judge  # noqa: E402
import preprocess  # noqa: E402

NAMES = ['zero', 'at', 'v0', 'v1', 'a0', 'a1', 'a2', 'a3', 't0', 't1', 't2', 't3', 't4', 't5', 't6', 't7',
         's0', 's1', 's2', 's3', 's4', 's5', 's6', 's7', 't8', 't9', 'k0', 'k1', 'gp', 'sp', 'fp', 'ra']
SAVED = (16, 17, 18, 19, 20, 21, 22, 23, 30)
FIRST_PSEUDO = 64
# mips.h: FIXED_REGISTERS and CALL_USED_REGISTERS for the general registers (FIRST_PSEUDO_REGISTER is 76: the
# conflict lists also name hi, lo and the float registers, which no general allocno can take).
FIXED = frozenset((0, 1, 26, 27, 28, 29, 31))
CALL_USED = frozenset(range(0, 16)) | frozenset((24, 25, 26, 27, 28, 29, 31))


def priority(refs, live):
    """global.c's allocno_compare key: an integer, so allocnos a hair apart tie and fall back to allocno order."""
    if refs <= 0:
        return 0
    return int(math.floor(math.log2(refs)) * refs / (live if live else -1) * 10000)


def parse_lreg(text):
    """({pseudo: (refs, live)}, {insn uid: [pseudos it mentions]})."""
    usage = {int(p): (int(u), int(l)) for p, u, l in
             re.findall(r'^Register (\d+) used (\d+) times across (\d+) insns', text, re.M)}
    insns = {}
    for block in re.split(r'\n(?=\()', text):
        head = re.match(r'\((?:insn|jump_insn|call_insn) (\d+) ', block)
        if head:
            insns[int(head[1])] = [int(r) for r in re.findall(r'\(reg(?:/\w+)*:\w+ (\d+)', block)]
    return usage, insns


def parse_calls(text):
    """{pseudo: calls it crosses}, from the `.lreg` lines (`...; dies in 2 places; crosses 6 calls; ...`)."""
    return {int(p): int(c) for p, c in
            re.findall(r'^Register (\d+) used \d+ times across \d+ insns;[^\n]*?crosses (\d+) calls?', text, re.M)}


def parse_greg(text):
    """({pseudo: hard register number}, {allocno: [conflicts]}, {allocno: [preferred registers]})."""
    disposition = {}
    if ';; Register dispositions:' in text:
        block = text.split(';; Register dispositions:')[1].split('\n\n')[0]
        disposition = {int(p): int(h) for p, h in re.findall(r'(\d+) in (\d+)', block)}
    conflicts = {int(p): [int(x) for x in rest.split()] for p, rest in re.findall(r'^;; (\d+) conflicts: ([^\n]*)', text, re.M)}
    prefs = {int(p): [int(x) for x in rest.split()] for p, rest in re.findall(r'^;; (\d+) preferences: ([^\n]*)', text, re.M)}
    return disposition, conflicts, prefs


def simulate(prio, conflicts, prefs, order=None, calls=None, local=()):
    """global.c's colouring replayed (find_reg, prune_preferences): {allocno: hard register or None}.

    CALLS is parse_calls' {pseudo: calls crossed} (none given: no allocno crosses a call); LOCAL the hard registers
    local-alloc already gave other pseudos (regs_used_so_far starts with them and the call-clobbered ones)."""
    calls = calls or {}
    order = order or sorted(conflicts, key=lambda p: (-prio.get(p, 0), p))
    rank = {p: i for i, p in enumerate(order)}
    near = {p: {q for q in conflicts.get(p, ()) if q in conflicts and q != p} for p in conflicts}
    hard = {p: {r for r in conflicts.get(p, ()) if r not in conflicts and r < 32} for p in conflicts}
    someone = {}
    for p in conflicts:
        own = set(prefs.get(p, ()))
        someone[p] = {r for q in near[p] if rank.get(q, -1) > rank.get(p, -1) for r in prefs.get(q, ()) if r not in own}
    used_so_far = set(CALL_USED) | set(local)
    reg = {}
    for p in order:
        if p not in conflicts:
            continue
        used1 = set(FIXED) | hard[p] | {reg[q] for q in near[p] if reg.get(q) is not None}
        if calls.get(p, 0):
            used1 |= CALL_USED
        choice, used = None, used1
        for first_pass in (True, False):
            used = (used1 | (set(range(32)) - used_so_far) | someone[p]) if first_pass else used1
            choice = next((r for r in range(32) if r not in used), None)
            if choice is not None:
                break
        if choice is not None:
            choice = next((r for r in prefs.get(p, ()) if r < 32 and r not in used), choice)
            used_so_far.add(choice)
        reg[p] = choice
    return reg


def _registers(text):
    out = []
    for token in re.findall(r'\$(\w+)', text):
        out.append(NAMES[int(token)] if token.isdigit() and int(token) < 32 else token)
    return out


def _instruction_shape(instruction):
    opcode, _, operands = instruction.strip().partition(" ")
    registers = tuple(_registers(operands))
    if opcode == "sll" and registers == ("zero", "zero"):
        return "nop", ()
    if opcode in ("beq", "bne", "beql", "bnel") and len(registers) == 2 and "zero" in registers:
        if registers[0] == registers[1]:
            return opcode, registers
        zero_branch = {"beq": "beqz", "bne": "bnez", "beql": "beqzl", "bnel": "bnezl"}
        return zero_branch[opcode], tuple(reg for reg in registers if reg != "zero")
    if opcode in ("addu", "or") and len(registers) == 3 and "zero" in registers[1:]:
        source = next((reg for reg in registers[1:] if reg != "zero"), "zero")
        return "move", (registers[0], source)
    if opcode in ("addiu", "ori") and len(registers) == 2 and registers[1] == "zero":
        return "li", registers[:1]
    return opcode, registers


def role_votes(asm, insns, disposition, rows, function=None):
    """Count target register roles after aligning compiler and assembled instructions."""
    if function:
        label = re.search(rf"^[ \t]*{re.escape(function)}:[ \t]*$", asm, re.M)
        if label:
            asm = asm[label.end():]
            end = re.search(rf"^[ \t]*\.end[ \t]+{re.escape(function)}(?:\s|$)", asm, re.M)
            if end:
                asm = asm[:end.start()]
    lines = []
    for line in asm.splitlines():
        match = re.match(r"\s+([a-z][a-z.0-9]*)\b\s*([^#]*)(?:#\s*(\d+)\s.*)?$", line)
        if match:
            shape = _instruction_shape(f"{match[1]} {match[2]}")
            uid = int(match[3]) if match[3] else None
            lines.append((shape, uid))
    ours = [(_instruction_shape(row[2]), row[1]) for row in rows if row[2]]
    matcher = SequenceMatcher(None, [shape for shape, _ in lines], [shape for shape, _ in ours], autojunk=False)
    votes = collections.defaultdict(collections.Counter)
    for left, right, size in matcher.get_matching_blocks():
        for offset in range(size):
            (opcode, candidate_regs), uid = lines[left + offset]
            target = ours[right + offset][1]
            if uid not in insns or not target:
                continue
            target_op, target_regs = _instruction_shape(target)
            if opcode != target_op or len(candidate_regs) != len(target_regs):
                continue
            pseudos = {p for p in insns[uid] if p >= FIRST_PSEUDO and 0 <= disposition.get(p, -1) < len(NAMES)}
            for candidate_reg, target_reg in zip(candidate_regs, target_regs):
                owners = [p for p in pseudos if NAMES[disposition[p]] == candidate_reg]
                if len(owners) == 1 and target_reg in NAMES:
                    votes[owners[0]][target_reg] += 1
    return votes


def targets(votes, conflicts, share=0.75):
    out = {}
    for p, counts in votes.items():
        if p in conflicts and counts:
            name, n = counts.most_common(1)[0]
            if n >= share * sum(counts.values()):
                out[p] = NAMES.index(name)
    return out


def whatif(prio, conflicts, prefs, want, rounds, calls=None, local=()):
    """[(allocno, factor, mismatches after)]: greedy priority scalings that bring the replay nearer the target."""
    def misses(p):
        reg = simulate(p, conflicts, prefs, calls=calls, local=local)
        return sum(1 for a, t in want.items() if reg.get(a) != t)
    current, base, steps = dict(prio), misses(prio), []
    for _ in range(rounds):
        best = None
        for p in conflicts:
            for factor in (0.25, 0.5, 0.7, 0.85, 1.15, 1.4, 2, 4):
                trial = dict(current)
                trial[p] = int(current.get(p, 0) * factor)
                m = misses(trial)
                if best is None or m < best[0] or (m == best[0] and abs(factor - 1) < abs(best[2] - 1)):
                    best = (m, p, factor)
        if best is None or best[0] >= base:
            break
        base = best[0]
        current[best[1]] = int(current[best[1]] * best[2])
        steps.append((best[1], best[2], base))
    return steps


def compile_dumps(judge, source, folder):
    text, words = preprocess.preprocess_like_app(judge.slug, judge.name, source)
    src = Path(folder) / 'cand.i'
    src.write_text(text)
    out = Path(folder) / 'cand.s'
    if not words:
        return '', '', ''
    fill = {'IN.i': str(src), 'OUT.s': str(out)}
    extra = list(getattr(judge, 'extra_flags', []))  # the flags the judge scored with (--flags), so the dumps are that compile's
    subprocess.run([fill.get(w, w) for w in words] + extra + ['-dp', '-dl', '-dg'], cwd=folder, capture_output=True, timeout=300)
    dump = lambda ext: next((p.read_text() for p in Path(folder).glob(f'*.{ext}')), '')  # noqa: E731
    return out.read_text() if out.exists() else '', dump('lreg'), dump('greg')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('source')
    ap.add_argument('--slug', required=True)
    ap.add_argument('--function', required=True)
    ap.add_argument('--whatif', type=int, default=0, help='greedy rounds of priority what-ifs')
    ap.add_argument('--all', action='store_true', help='list every allocno, not only the misplaced ones')
    ap.add_argument('--flags', metavar="'-mfp32 ...'", help="extra compiler flags added to the function's own, as "
                    "fast_judge.py --flags takes them (default $DD_EXTRA_FLAGS): the dumps are of that compile")
    args = ap.parse_args(argv)
    claimlost.warn()
    source = Path(args.source).read_text()
    judge = fast_judge.Judge(args.slug, args.function, extra_flags=args.flags.split() if args.flags is not None else None)
    score, rows = judge.rows(source)
    with tempfile.TemporaryDirectory() as folder:
        asm, lreg, greg = compile_dumps(judge, source, folder)
    if not lreg or not greg:
        raise SystemExit('cc1 wrote no lreg/greg dump (a GCC-family compiler is needed): run preprocess.py to see why')
    usage, insns = parse_lreg(lreg)
    disposition, conflicts, prefs = parse_greg(greg)
    prio = {p: priority(*usage.get(p, (0, 1))) for p in conflicts}
    votes = role_votes(asm, insns, disposition, rows, function=args.function)
    want = targets(votes, conflicts)
    calls = parse_calls(lreg)
    local = {h for p, h in disposition.items() if p not in conflicts and h < 32}
    replay = simulate(prio, conflicts, prefs, calls=calls, local=local)
    agree = sum(1 for p in conflicts if replay.get(p) == disposition.get(p))
    print(f'score {score}; replay of global.c agrees with the compiler on {agree} of {len(conflicts)} allocnos')
    off = [p for p in conflicts if replay.get(p) != disposition.get(p)]
    if off:
        name = lambda h: NAMES[h] if h is not None and h < 32 else 'stack'  # noqa: E731
        print('  the replay differs on ' + ', '.join(f'{p} ({name(disposition.get(p))}, replay {name(replay.get(p))})' for p in off[:10]))
    for p in sorted(conflicts, key=lambda p: -prio[p]):
        mine = disposition.get(p)
        name = NAMES[mine] if mine is not None and mine < 32 else 'stack'
        target = want.get(p)
        misplaced = target is not None and target != mine
        if misplaced or args.all:
            mark = f'  <-- target {NAMES[target]}' if misplaced else ''
            print(f'  pseudo {p:4d} {name:5s} priority {prio[p]:6d} {usage.get(p)} votes {dict(votes.get(p, {}))}{mark}')
    for p, factor, left in whatif(prio, conflicts, prefs, want, args.whatif, calls=calls, local=local):
        print(f'what-if: pseudo {p} priority x{factor} ({prio[p]}): {left} allocnos still off target')
    judge.close()


if __name__ == '__main__':
    main()
