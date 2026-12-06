"""The plan the Rust deep-permute process judges a PROJECT-mode (fork) function's candidates by (`--judge rust --judge-plan`).

A fork keeps its saved C in the project's own source file and judges a candidate by building the unit with the project's build
and comparing the object with objdiff (`forkengine._attempt`). The gateway's native judge does the same in a private folder, in
parallel, as another kind of plan (`processor: "objdiff"`, gateway/src/deep_objdiff.rs); docs/RUST_OBJDIFF_JUDGE.md says what it
reproduces and what it hands back to the app's judge. Everything here is worked out once per function.

A function this cannot describe exactly gets `None` with the reason (`prepare_explained`), and the search keeps judging it through
the app (`deep_judge_worker.py`). `DECOMP_RUST_OBJDIFF=on` lets the Rust child take fork projects at all.
"""
import json
import logging
import os
import shlex
import shutil
import tempfile
from pathlib import Path

log = logging.getLogger('decompdecomp')
VERSION = 1
DEPENDENCY_FLAGS_WITH_VALUE = ('-MF', '-MT', '-MQ', '--dependency-file')
DEPENDENCY_FLAGS = ('-MMD', '-MD', '-MP', '-M', '-MM', '-MG')
STUB_MACROS = ('INCLUDE_ASM', 'GLOBAL_ASM', 'INCLUDE_RODATA_FN')
OBJECT_PREFIXES = ('', '-o', '-o=', '-fo=', '/Fo', '/Fo:', '--output=')
SHELL_WORDS = ('&&', '||', ';', '|', '>', '>>', '<', '2>&1', '&')


def enabled():
    """Whether the Rust child may search fork projects (default off until every console that can run has shown parity)."""
    return os.environ.get('DECOMP_RUST_OBJDIFF', '').strip().lower() in ('1', 'on', 'true', 'yes')


def _command(fp, unit, relative_base, relative_source):
    """(argv with {src} and {obj} in it, why not): the unit's compile as the project's own ninja runs it."""
    cfg = fp.objdiff_config()
    if (cfg.get('custom_make') or 'make') != 'ninja':
        return None, 'the project does not build with ninja (make projects are judged by the app)'
    if cfg.get('custom_args'):
        return None, 'the project passes its own arguments to ninja'
    from ..forks.project import _tool
    tool = _tool('ninja') or 'ninja'
    ok, text = fp.run([tool, '-t', 'commands', relative_base], timeout=120)
    if not ok:
        return None, 'ninja cannot list the unit\'s commands'
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None, 'ninja lists no command for the unit'
    try:
        words = shlex.split(lines[-1])
    except ValueError:
        return None, 'the unit\'s compile command cannot be read'
    if any(word in SHELL_WORDS for word in words):
        return None, 'the unit\'s compile is more than one plain command'
    argv, sources, objects, skip = [], 0, 0, False
    for index, word in enumerate(words):
        if skip:
            skip = False
            continue
        if word in DEPENDENCY_FLAGS:
            continue
        if word in DEPENDENCY_FLAGS_WITH_VALUE:
            skip = True
            continue
        if word == relative_source:
            argv.append('{src}')
            sources += 1
            continue
        matched = next((prefix for prefix in OBJECT_PREFIXES if word == prefix + relative_base), None)
        if matched is not None:
            argv.append(matched + '{obj}')
            objects += 1
            continue
        argv.append(word)
    if sources != 1 or objects != 1:
        return None, 'the unit\'s compile command does not name its source and object once each'
    return argv, ''


def _declined(why):
    from . import deep_judge_plan
    return deep_judge_plan._declined(f'a project-mode function: {why}')


def prepare_explained(net, slug, name):
    """`(prepare(...), why)`: `why` is '' when there is a plan, else the sentence for why the app's judge keeps this function."""
    from . import deep_judge_plan
    return deep_judge_plan.prepare_explained(net, slug, name)


def _utf8_offset(text, index):
    return len(text[:index].encode('utf-8'))


def prepare(net, slug, name):
    """(plan path, stage folder) for the fork function `name`, or None. The caller removes the stage folder."""
    from .. import toolchains
    from ..forks import linkedimages, objdiff
    from ..forks.project import ForkError
    from ..forks.untyped_entries import view
    from ..network import NetworkError

    if not enabled():
        return _declined('DECOMP_RUST_OBJDIFF is off')
    if slug in getattr(net, 'links', ()):
        return _declined('a room\'s project is judged by the app')
    try:
        proj, fp, cfg = net.forks.get(slug)
        fn = net._function(name, slug)
        engine = net.forks
        meta = engine._meta(fn)
        unit = fp.unit(fn['unit'])
    except (ForkError, NetworkError, KeyError) as error:
        return _declined(f'the project cannot be read ({error})')
    if fp.objdiff_config().get('rom_reference_manifest'):
        return _declined('a ROM-backed reference project is judged by the app')
    if unit.base is None or not unit.source or unit.target is None:
        return _declined('the unit has no source, object or target')
    if unit.scaffold or unit.scaffold_dir:
        return _declined('a candidate scaffold unit is judged by the app')
    if unit.mappings:
        return _declined('the unit has objdiff symbol mappings')
    if Path(unit.source).suffix.lower() in ('.s', '.asm'):
        return _declined('the unit\'s source is assembly')
    if fp.source_is_linked(unit):
        return _declined('the unit is linked into the game (the whole image is verified)')
    entry = next((u for u in fp.objdiff_config().get('units', []) if u.get('name') == unit.name), {})
    if linkedimages.stale(fp.root, entry, {}):
        return _declined('the unit\'s saved object is stale')
    if fp.build_problem() is not None:
        return _declined('the project\'s build is broken')
    root = fp.root.resolve()
    source_path = (fp.root / unit.source).resolve()
    if root not in source_path.parents or root not in Path(unit.base).resolve().parents:
        return _declined('the unit\'s source or object is outside the project')
    try:
        before = source_path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return _declined('the unit\'s file cannot be read')
    if any(macro in before for macro in STUB_MACROS):
        return _declined('the unit\'s file has assembly placeholders (objdiff\'s stub rule)')
    names = engine._names(meta, fn)
    hit, span = engine._find(before, names)
    if span is None:
        return _declined('the function\'s definition is not in its unit\'s file')
    if engine._hidden(fp, before, span[0]):
        return _declined('the definition is parked in an #if the build leaves out')
    from .forkengine import _pragmas_around
    if _pragmas_around(before, span[0], span[1])[0] != span[0]:
        return _declined('the definition is inside a #pragma wrapper')
    current = engine._current_source(fp, fn)
    if current is None or current.strip() != before[span[0]:span[1]].strip():
        return _declined('the saved definition is not the unit file\'s own text')
    symbol = meta.get('symbol') or fn['name']
    held = engine._held(proj, unit.name, before)
    scores, builds = engine._baseline(proj, fp, unit, before)
    if scores is None:
        return _declined('the unit does not build or objdiff cannot measure it')
    protected = sorted(n for n, pct in scores.items() if n != symbol and n not in held and pct is not None and pct >= 100)
    relative_base = fp._target(unit.base)
    argv, why = _command(fp, unit, relative_base, unit.source)
    if argv is None:
        return _declined(why)
    try:
        exe = str(toolchains.binary('objdiff-cli'))
    except Exception as error:  # noqa: BLE001 - not installed here: the app reports it when it judges
        return _declined(f'objdiff-cli is not installed ({error})')
    options = [f'{key}={objdiff._option(value)}' for key, value in fp.diff_options(unit).items()]
    stage = Path(tempfile.mkdtemp(prefix='deep-objdiff-'))
    try:
        target = view(Path(unit.target), stage / 'target')
        plan = {
            'version': VERSION,
            'processor': 'objdiff',
            'stage': str(stage),
            'include': '',
            'argv': argv,
            'wrap': [],
            'prelude': '',
            'source_name': 'func' + Path(unit.source).suffix,
            'timeout_ms': 120_000,
            'aliases': [],
            'target': None,
            'comparison': None,
            'align_branches': False,
            'rom_offset': 0,
            'project_inputs': None,
            'max_bytes': 64 * 1024,
            'cplusplus_retry': False,
            'source': current,
            'objdiff': {
                'cwd': str(fp.root),
                'source_dir': str(source_path.parent),
                'source_token': unit.source,
                'extension': Path(unit.source).suffix,
                'before': before,
                'start': _utf8_offset(before, span[0]),
                'end': _utf8_offset(before, span[1]),
                'function_names': names,
                'target': str(target),
                'exe': exe,
                'options': options,
                'symbol': symbol,
                'n_insns': int(fn['n_insns'] or 0),
                'protected': protected,
                'cheat': csource_cheat_pattern(),
            },
        }
        (stage / 'draft.c').write_text(current, encoding='utf-8', newline='\n')
        path = stage / 'plan.json'
        path.write_text(json.dumps(plan), encoding='utf-8')
        return str(path), stage
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def csource_cheat_pattern():
    """The words the app's fork judge refuses in a candidate (`forkengine._CHEAT`): the gateway declines any candidate that has one."""
    from . import forkengine
    return forkengine._CHEAT.pattern
