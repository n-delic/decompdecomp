"""Old GCC's own steps run directly, without its driver, when that provably builds the same object.

An old `gcc` driver only starts three programs (the preprocessor, cc1 and the assembler) through temporary files,
and costs a process of its own each compile: about 2 of a KMC GCC compile's 15.6 ms on an M-series Mac, with a deep
pass compiling hundreds a second. The driver's exact commands are learned once per compiler command (its `-v`
report on a probe), then the probe is compiled both ways and the plan is used only if the two objects are
byte-identical. Anything unusual (another driver, a sandbox, a different set of steps) keeps the driver.

agbcc (Game Boy Advance) has no driver of its own: its command is a shell script that runs the Arm preprocessor's
driver, agbcc and the assembler, five processes a compile. Its steps are learned and proved the same way, without
the shell and the driver: three processes. A deep pass starting about 1,100 processes a second spent most of its
processor time in the system (measured 53 ms of a small compile against 40 ms).
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

_PLANS: dict = {}
_LOCK = threading.Lock()
ROOT = '\x00ROOT\x00'
TOOL = '\x00TOOL\x00'
STEPS = ('cpp', 'cccp', 'cc1', 'as')
PROBE = '''typedef struct { int a; short b; float c; double d; } S;
extern S table[]; extern int g(int, ...);
static int h(unsigned char *p, int n) { int s = 0; while (n--) s += *p++ << (n & 7); return s; }
int probe(int x, S *s) {
    int i, t = 0;
    for (i = 0; i < x; i++) { t += table[i].a * s->b; if (t > 99) t -= g(i, s->d); }
    s->c = (float)t * 1.5f; s->d += 0.25;
    return t + h((unsigned char *)s, sizeof *s);
}
'''


# The agbcc packs' command (toolchains.toml, and old_agbcc and agbcc_arm made from it): anything else keeps the shell.
_AGBCC = re.compile(
    r'src="\$1"; obj="\$2"; inc="\$3"; shift 3; '
    r'"(?P<cpp>[^"]+)" -nostdinc -undef -I "(?P<tc_include>[^"]+)" -I "\$inc" "\$src" -o "\$obj\.i" && '
    r'"(?P<cc>[^"]+)"(?P<cc_quiet> -quiet)? "\$@" "\$obj\.i" -o "\$obj\.s" && '
    r'"(?P<as>[^"]+)" -mcpu=arm7tdmi -o "\$obj" "\$obj\.s"')


def _agbcc(argv):
    """The parts of an agbcc pack's shell command, or None for any other command."""
    if len(argv) < 7 or argv[0] != '/bin/sh' or argv[1] != '-c':
        return None
    return _AGBCC.fullmatch(argv[2])


def _tool_dir(argv):
    for arg in argv:
        if arg.startswith('-B') and len(arg) > 2:
            return arg[2:].rstrip('/')
    return None


def eligible(argv, sandbox):
    if sandbox != 'none':
        return False
    if _agbcc(argv):
        return True
    return Path(argv[0]).name == 'gcc' and _tool_dir(argv) is not None and '-c' in argv and '-o' in argv


def _template(argv, root):
    return tuple(arg.replace(root, ROOT) for arg in argv)


def _learn_agbcc(template):
    """agbcc's three programs run directly: the preprocessor itself (as the driver's `-v` report names it), the
    compiler and the assembler, through `func.i` and `func.s`. None unless they build the script's object."""
    with tempfile.TemporaryDirectory(prefix='decompnet-agbcc-plan-') as tmp:
        work = Path(tmp)
        (work / 'include').mkdir()
        (work / 'include' / 'context.h').write_text('')
        (work / 'func.c').write_text('#include "context.h"\n' + PROBE)
        argv = [arg.replace(ROOT, tmp) for arg in template]
        parts = _agbcc(argv)
        script = subprocess.run(argv, cwd=tmp, capture_output=True, text=True, timeout=60)
        if script.returncode != 0 or not (work / 'func.o').is_file():
            return None
        reference = (work / 'func.o').read_bytes()
        source, inc = argv[4], argv[6]
        preprocessed, assembly = f'{tmp}/func.i', f'{tmp}/func.s'
        report = subprocess.run([parts['cpp'], '-v', '-nostdinc', '-undef', '-I', parts['tc_include'], '-I', inc,
                                 source, '-o', preprocessed], cwd=tmp, capture_output=True, text=True, timeout=60)
        if report.returncode != 0:
            return None
        cc1 = [words for words in (shlex.split(line) for line in report.stderr.splitlines() if line.startswith(' '))
               if words and Path(words[0]).name == 'cc1' and '-E' in words]
        if len(cc1) != 1:
            return None
        steps = [[word for word in cc1[0] if word != '-v'],
                 [parts['cc'], *(['-quiet'] if parts['cc_quiet'] else []), *argv[7:], preprocessed, '-o', assembly],
                 [parts['as'], '-mcpu=arm7tdmi', '-o', f'{tmp}/func.o', assembly]]
        plan = [[word.replace(tmp, ROOT) for word in step] for step in steps]
        (work / 'func.o').unlink()
        if _run(plan, tmp, 60).returncode != 0 or not (work / 'func.o').is_file():
            return None
        if (work / 'func.o').read_bytes() != reference:
            return None
        return tuple(tuple(step) for step in plan)


def _learn(template):
    if _agbcc(template):
        return _learn_agbcc(template)
    tool = _tool_dir(template)
    with tempfile.TemporaryDirectory(prefix='decompnet-gcc-plan-') as tmp:
        work = Path(tmp)
        (work / 'include').mkdir()
        (work / 'include' / 'context.h').write_text('')
        (work / 'func.c').write_text('#include "context.h"\n' + PROBE)
        argv = [arg.replace(ROOT, tmp) for arg in template]
        report = subprocess.run([argv[0], '-v', *argv[1:]], cwd=tmp, capture_output=True, text=True, timeout=60)
        if report.returncode != 0 or not (work / 'func.o').is_file():
            return None
        driver = (work / 'func.o').read_bytes()
        steps = []
        for line in report.stderr.splitlines():
            if not line.startswith(' ' + tool + '/'):
                continue
            words = line.strip().replace(tool, TOOL).split(' ')
            program = Path(words[0].replace(TOOL, tool)).name
            if program not in STEPS:
                continue  # (cpp's report of its include folders, under the same folder)
            words = [w.replace(TOOL, tool) for w in words]
            if '-v' in words[1:]:
                words.remove('-v')  # (added by the probe's own -v)
            steps.append(words)
        if [Path(s[0]).name for s in steps] not in (['cpp', 'cc1', 'as'], ['cccp', 'cc1', 'as']):
            return None
        temporary = re.compile(r'\S*/cc\w{6}\.(i|s)$')
        plan = []
        for step in steps:
            out = []
            for word in step:
                found = temporary.match(word)
                if found:
                    word = f'{ROOT}/func.{found.group(1)}'
                out.append(word.replace(tmp, ROOT))
            plan.append(out)
        # The proof: the probe built both ways, byte for byte. Otherwise the driver stays.
        (work / 'func.o').unlink()
        if _run(plan, tmp, 60).returncode != 0 or not (work / 'func.o').is_file():
            return None
        if (work / 'func.o').read_bytes() != driver:
            return None
        return tuple(tuple(step) for step in plan)


class _Done:
    def __init__(self, returncode, stdout, stderr):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _run(plan, root, timeout, run=None):
    out, err = [], []
    for step in plan:
        argv = [word.replace(ROOT, root) for word in step]
        proc = (run(argv) if run is not None else
                subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=timeout))
        out.append(proc.stdout or '')
        err.append(proc.stderr or '')
        if proc.returncode != 0:
            return _Done(proc.returncode, ''.join(out), ''.join(err))
    for leftover in ('func.i', 'func.s'):
        try:
            os.unlink(os.path.join(root, leftover))
        except OSError:
            pass
    return _Done(0, ''.join(out), ''.join(err))


def plan(argv, root, sandbox):
    """The driver's steps for this command with `root` as the work folder, or None: use the driver."""
    if os.environ.get('DECOMP_DIRECT_GCC', '1') == '0' or not eligible(argv, sandbox):
        return None
    template = _template(argv, root)
    with _LOCK:
        if template in _PLANS:
            return _PLANS[template]
    try:
        learned = _learn(template) if shutil.which(template[0]) or Path(template[0]).is_file() else None
    except (OSError, ValueError, subprocess.SubprocessError):  # (ValueError: a report that isn't text or words)
        learned = None
    with _LOCK:
        _PLANS[template] = learned
    return learned


def run(steps, root, execute):
    """Run a learned plan in `root`; `execute(argv)` runs one step as the driver would have run (sandbox, limits,
    timeout) and returns a completed process."""
    return _run(steps, root, None, execute)
