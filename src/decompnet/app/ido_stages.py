"""ido_stages: what IDO's code generator wrote for a candidate, before its assembler scheduled it (compiler_passes).

GCC near-matches have pass dumps (compiler_diagnostics); IDO has none, and its near-misses were worked blind. IDO is
a pipeline of programs: cfe (C to ucode), uopt (the ucode optimizer, which allocates registers), ugen (ucode to
assembly) and as1 (the assembler, which expands macros, schedules and fills delay slots). `cc -keep` leaves each
stage's file in the compile's folder, and ugen's is readable assembly: the registers uopt and ugen chose, in the order
ugen wrote them, with the C line of each. A register that already differs from the target there was chosen by
uopt/ugen (the variables and expressions decide it); a row that only differs in order after as1 was decided by as1's
scheduler (statement order and dependencies decide it). The ucode files (.B before uopt, .O after) are binary and
nothing here reads them yet (ROADMAP.md).

Only the statically recompiled IDO (ido-static-recomp's `cc`) runs here: the IRIX-emulated builds go through their
own driver (consoles/n64/irix.py), which keeps no stage files. On a case-insensitive disk as1's func.o lands in uopt's
func.O, so the judge's object is still the compiler's final one; `output_unchanged` checks it against a normal
compile all the same."""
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
EXCERPT_CHARS = 12000  # of one function's ugen assembly an agent is shown
STAGE_BYTES = 4 * 1024 * 1024  # of func.s read at all
# Directives that say nothing about which instructions ugen chose or their order.
_QUIET = re.compile(r'\s*\.(option|set|frame|mask|fmask|livereg|cpload|cprestore|verstamp|align|text|data|bss|'
                    r'rdata|sdata|globl|extern|lcomm|comm|ent|end|aent|file|loc|bgnb|endb|vreg|type|size)\b')
_LOC = re.compile(r'\s*\.loc\s+(\d+)\s+(\d+)')
_FILE = re.compile(r'\s*\.file\s+(\d+)\s+"([^"]*)"')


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
    """The candidate compiled twice, normally and with `-keep`, under the function's own IDO profile: the ugen stage
    of `name`, and whether -keep left the function's code alone. Nothing is recorded or judged. Returns a dict with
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
        kept = compile_source(replace(cfg, cmd=[*cfg.cmd, '-keep']), header, source)
    if not kept.ok:
        return {'skipped': 'This IDO build did not accept -keep.', 'error': kept.log[:500]}
    try:
        before, after = extract_function(baseline.obj, name), extract_function(kept.obj, name)
        equal = bool(before and after and before.fingerprint() == after.fingerprint()
                     and allocated_output(baseline.obj) == allocated_output(kept.obj))
    except (ValueError, KeyError, ELFError) as error:
        return {'skipped': 'Unsupported object format: ' + str(error)[:150]}
    text = function_assembly(captured.get('ugen') or '', name)
    if text is None:
        return {'skipped': f'ugen wrote no assembly for {name}.', 'output_unchanged': equal}
    stage = {'bytes': len(text), 'excerpt': text[:excerpt_chars], 'excerpt_cut': len(text) > excerpt_chars}
    return {'toolchain': tid, 'original_flags': profile.get('flags', []), 'diagnostic_flags': ['-keep'],
            'output_unchanged': equal, 'stages': {'ugen': stage},
            **({'files': {'s': captured['ugen']}} if keep_files and captured.get('ugen') else {})}


def render(result, revision):
    """The tool's text: the ugen stage and how to read it against the diff."""
    out = [f"IDO stages for revision {revision} ({result.get('toolchain')}, flags "
           f"{' '.join(result.get('original_flags') or [])} -keep; diagnostic only, nothing recorded)."]
    if not result.get('output_unchanged'):
        out.append('Warning: -keep changed the generated code; read the stage as a lead only.')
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
            (stage.get('excerpt') or '').rstrip()]
    return '\n'.join(out) + '\n\nIDO has no public source; its stage files are the evidence.'
