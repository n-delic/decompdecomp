"""ido_stages: what IDO's code generator wrote for a candidate, before its assembler scheduled it (compiler_passes).

GCC near-matches have pass dumps (compiler_diagnostics); IDO has none, and its near-misses were worked blind. IDO is
a pipeline of programs: cfe (C to ucode), uopt (the ucode optimizer, which allocates registers), ugen (ucode to
assembly) and as1 (the assembler, which expands macros, schedules and fills delay slots). `-Wc,-l,func.s` asks ugen
for a listing of what it wrote: readable assembly with the registers uopt and ugen chose, in the order ugen wrote
them, with the C line of each. (`-keep` writes it too on IDO 7.1 but not on 5.3, and on a case-insensitive disk as1's
func.o lands in uopt's func.O; the listing flag does neither.) A register that already differs from the target there was chosen by
uopt/ugen (the variables and expressions decide it); a row that only differs in order after as1 was decided by as1's
scheduler (statement order and dependencies decide it). How uopt picks the order and the registers:
docs/learnings/finding/ido-uopt-register-priority-and-order.md, and RULES below. The ucode stages are binary and
nothing here reads them yet (ROADMAP.md).

Only the statically recompiled IDO (ido-static-recomp's `cc`) runs here: the IRIX-emulated builds go through their
own driver (consoles/n64/irix.py), which keeps no stage files. `output_unchanged` checks the listing left the
function's code alone."""
import re
from dataclasses import replace
from pathlib import Path

from elftools.common.exceptions import ELFError

from .. import toolchains
from ..compiler import capture_artifacts, compile_source
from ..elfobj import extract_function
from ..project import compiler_config
from .compiler_diagnostics import allocated_output

STAGES = ('ugen',)
LISTING = ('-Wc,-l,func.s',)  # ugen's own listing (cc's pass letter for ugen is c), on IDO 5.3 and 7.1 alike
# uopt's debug listings (-zdbug:5 the live ranges, :6 the colouring order) into a file in the compile folder. Only the
# listing builds print them (ido_allocation.py); -Wo passes an option to uopt.
ALLOCATION = {'regs.L': ('-Wo,-zdbug:5', '-Wo,-l,regs.L'), 'order.L': ('-Wo,-zdbug:6', '-Wo,-l,order.L')}
# How uopt allocates (docs/learnings/finding/ido-uopt-register-priority-and-order.md, from a decompilation of its
# allocator, checked with its own debug listing): what an agent needs to move a register.
RULES = ('How uopt allocates (values live across blocks; ugen gives in-block temporaries $t6-$t9): it tries '
         '$v0 $v1 $a0-$a3 $t0-$t5, then $s0-$s7, and gives each value its cheapest register, the first on a tie '
         '(a value live across a call costs a move in a caller-saved one, so it takes the lowest unused $s; an '
         'argument prefers the register it arrives in). In a leaf function values are coloured in the order they '
         'first appear in the C (first assignment or use; not declaration order), so swapping two first '
         'assignments swaps their registers. In a non-leaf function the highest priority goes first: '
         '(loads + stores, each x10 per loop level) / blocks it lives in; one more use inside a loop overtakes, '
         'a shorter range helps, and priority <= 0 stays in memory.')
EXCERPT_CHARS = 12000  # of one function's ugen assembly an agent is shown
STAGE_BYTES = 4 * 1024 * 1024  # of func.s read at all
# Directives that say nothing about which instructions ugen chose or their order.
_QUIET = re.compile(r'\s*\.(option|set|frame|mask|fmask|livereg|cpload|cprestore|verstamp|align|text|data|bss|'
                    r'rdata|sdata|globl|extern|lcomm|comm|ent|end|aent|file|loc|bgnb|endb|vreg|type|size)\b')
_LOC = re.compile(r'\s*\.loc\s+(\d+)\s+(\d+)')
_FILE = re.compile(r'\s*\.file\s+(\d+)\s+"([^"]*)"')


def _short_tmp():
    """The listing compile's TMPDIR as `.tmp`, relative: the same private folder (the compile runs in its own
    folder, compiler._private_tmp), by a short name. With a listing, ugen reads the symbol table it keeps in TMPDIR
    through a fixed-size path: past about 116 characters (a data home under /var/folders, as the tests' is) it says
    "Cannot read symbol table file", on 5.3 and 7.1 alike; normal compiles don't read it. Windows runs IDO's MSYS
    build, with no /usr/bin/env to set it, so the folder stays as the app names it there."""
    return ['/usr/bin/env', 'TMPDIR=.tmp', 'TMP=.tmp', 'TEMP=.tmp'] if Path('/usr/bin/env').is_file() else []


def listing_tool(tid):
    """The installed IDO build that prints uopt's listings for the compiler `tid` (`ido-7.1-listing`), or None."""
    tool = f'{tid}-listing'
    return tool if toolchains.known(tool) and toolchains.installed(tool) else None


def procedure(listing, name):
    """The part of a uopt listing about one function: from its first timing line (`... OF name`) to the next
    function's, the file's other functions (the header's statics) left out."""
    lines, out, inside = listing.split('\n'), [], False
    for line in lines:
        if 'SECONDS IN' in line:
            inside = re.search(rf'\b(?:OF|of) {re.escape(name)}\s*$', line) is not None
        if inside:
            out.append(line)
    return '\n'.join(out)


def _allocation(cfg, tid, header, source, name, baseline):
    """uopt's table for `name` from the listing build (ido_allocation.table), or a note why there is none."""
    from . import ido_allocation
    if not optimizes(cfg.cmd):
        return {'allocation_note': 'uopt does not run at these flags (it needs -O2 or above, and plain -g turns it '
                                   'off), so cfe and ugen chose every register.'}
    tool = listing_tool(tid)
    if tool is None:
        known = toolchains.known(f'{tid}-listing')
        return {'allocation_note': "uopt can print its own priorities and colouring order for your C"
                                   + (f': install "{toolchains.get(f"{tid}-listing").name}" in Compilers & tools.'
                                      if known else f', but no listing build is pinned for {tid}.')}
    cc = toolchains.path(tool) / Path(cfg.cmd[0]).name
    listings = {}
    for file, flags in ALLOCATION.items():
        found = {}

        def collect(work, file=file, found=found):
            path = Path(work) / file
            if path.is_file() and not path.is_symlink():
                found['text'] = path.read_bytes()[:STAGE_BYTES].decode(errors='replace')

        with capture_artifacts(collect):
            run = compile_source(replace(cfg, cmd=[*_short_tmp(), str(cc), *cfg.cmd[1:], *flags]), header, source)
        try:
            same = run.ok and _same(baseline.obj, run.obj, name)
        except (ValueError, KeyError, ELFError):
            same = False
        if not same:
            return {'allocation_note': f'{tool} did not compile this candidate to the same code as {tid}, '
                                       'so its listing is not shown.'}
        listings[file] = procedure(found.get('text') or '', name)
    text = ido_allocation.table(listings['regs.L'], listings['order.L'], source, name, header)
    return {'allocation': text} if text else {'allocation_note': f'uopt coloured nothing in {name}: every value lives '
                                                                  'in one block, where ugen gives the registers.'}


def optimizes(words):
    """Whether IDO runs uopt for this command: -O2 or -O3, and no -g, -g1 or -g2 (which keep it from optimising;
    -g3 doesn't). The last -O wins, as in cc."""
    level = 1 if '-O' in words else 0
    for w in words:
        if re.fullmatch(r'-O[0-4]', w):
            level = int(w[2])
    return level >= 2 and not any(w in ('-g', '-g1', '-g2') for w in words)


def _same(a, b, name):
    before, after = extract_function(a, name), extract_function(b, name)
    return bool(before and after and before.fingerprint() == after.fingerprint()
                and allocated_output(a) == allocated_output(b))


def supported(tid):
    """Whether `tid` is an IDO this module can read: a pinned, installed statically recompiled `cc`."""
    if not tid or not toolchains.installed(tid):
        return False
    tc = toolchains.get(tid)
    return (tid.startswith('ido-') or toolchains.compiler_family(tid) == 'ido') and not tc.driver


def function_assembly(text, name):
    """ugen's assembly for `name` (its `.ent` to its `.end`), one instruction or label a line, each instruction with
    the C line it came from (`func.c` lines are the candidate's own; another file is named). None if absent."""
    files, current, out, inside = {}, '', [], False
    for raw in text.split('\n'):
        if m := _FILE.match(raw):
            files[m.group(1)] = m.group(2)
            continue
        if re.match(rf'\s*\.ent\s+{re.escape(name)}\b', raw):
            inside = True
            continue
        if not inside:
            continue
        if re.match(rf'\s*\.end\s+{re.escape(name)}\b', raw):
            return '\n'.join(out)
        if m := _LOC.match(raw):
            where = files.get(m.group(1), '')
            current = m.group(2) if where in ('', 'func.c') else f'{where}:{m.group(2)}'
            continue
        if not raw.strip() or raw.lstrip().startswith('#') or _QUIET.match(raw) or raw.strip() == f'{name}:':
            continue
        line = raw.strip().replace('\t', ' ')
        out.append(line if line.endswith(':') else f'  {("L" + current) if current else "":>6}  {line}')
    return '\n'.join(out) if inside else None


def diagnose(profile, header, source, name, *, root='.', excerpt_chars=EXCERPT_CHARS, keep_files=False):
    """The candidate compiled twice, normally and with ugen's listing, under the function's own IDO profile: the ugen stage
    of `name`, and whether the listing left the function's code alone. Nothing is recorded or judged. Returns a dict with
    'skipped' (a sentence) when it can't."""
    tid = profile.get('toolchain', '')
    if 'cmd' in profile or not supported(tid):
        return {'skipped': 'IDO stages need a pinned, installed IDO (static recompilation); nothing is downloaded.'}
    cfg = compiler_config(Path(root), {'compiler': {'toolchain': tid, 'flags': profile.get('flags', [])}})
    if cfg.wsl or cfg.linux_vm:
        return {'skipped': 'This IDO runs through WSL or the Linux VM, which keep no stage files.'}
    baseline = compile_source(cfg, header, source)
    if not baseline.ok:
        return {'skipped': 'The candidate does not compile.', 'error': baseline.log[:500]}
    captured = {}

    def collect(work):
        path = Path(work) / 'func.s'
        if path.is_file() and not path.is_symlink():
            captured['ugen'] = path.read_bytes()[:STAGE_BYTES].decode(errors='replace').replace('\r\n', '\n')

    with capture_artifacts(collect):
        kept = compile_source(replace(cfg, cmd=[*_short_tmp(), *cfg.cmd, *LISTING]), header, source)
    if not kept.ok:
        return {'skipped': 'This IDO build did not accept a ugen listing.', 'error': kept.log[:500]}
    try:
        equal = _same(baseline.obj, kept.obj, name)
    except (ValueError, KeyError, ELFError) as error:
        return {'skipped': 'Unsupported object format: ' + str(error)[:150]}
    text = function_assembly(captured.get('ugen') or '', name)
    if text is None:
        return {'skipped': f'ugen wrote no assembly for {name}.', 'output_unchanged': equal}
    stage = {'bytes': len(text), 'excerpt': text[:excerpt_chars], 'excerpt_cut': len(text) > excerpt_chars}
    return {'toolchain': tid, 'original_flags': profile.get('flags', []), 'diagnostic_flags': list(LISTING),
            'output_unchanged': equal, 'stages': {'ugen': stage}, **_allocation(cfg, tid, header, source, name, baseline),
            **({'files': {'s': captured['ugen']}} if keep_files and captured.get('ugen') else {})}


def render(result, revision):
    """The tool's text: the ugen stage and how to read it against the diff."""
    out = [f"IDO stages for revision {revision} ({result.get('toolchain')}, flags "
           f"{' '.join(result.get('original_flags') or [])} {' '.join(LISTING)}; diagnostic only, nothing recorded)."]
    if not result.get('output_unchanged'):
        out.append('Warning: the listing changed the generated code; read the stage as a lead only.')
    stage = (result.get('stages') or {}).get('ugen') or {}
    out += ['',
            "## ugen: the assembly IDO's code generator wrote, before as1 (registers final, order not yet scheduled)",
            "Read it against your diff: a register that already differs from the target here was chosen by uopt/ugen "
            "(change the variables, their types or the expressions that use them); an instruction that is right here "
            "but in another place after as1 was moved by as1's scheduler (change statement order or what depends on "
            "what). as1 still expands macros (mul to mult/mflo, `lw $7, g` to lui+lw, ble to slt+beq/blez, li to "
            "lui/ori), fills delay slots and may drop a move, so this has fewer rows than the object. Lxx is the line "
            "of your C each instruction came from.",
            f"({stage.get('bytes', 0)} bytes{', excerpt cut' if stage.get('excerpt_cut') else ''})",
            (stage.get('excerpt') or '').rstrip(), '']
    if result.get('allocation'):
        out += ["## uopt's allocation (its own listing, from the same code)", result['allocation'], '']
    elif result.get('allocation_note'):
        out += [result['allocation_note'], '']
    return '\n'.join(out + [RULES])
