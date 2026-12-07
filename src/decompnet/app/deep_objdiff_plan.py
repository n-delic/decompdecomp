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
import re
import shlex
import shutil
import subprocess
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


# Programs a compile may run after its first command, on the object it made (`cc ... && strip x.o`, `cpp ... && cc1 ... && as ...`):
# compilers, assemblers and object tools, each given only the private object's own files. Anything else (a script that writes
# elsewhere, a checksum of the whole ROM) keeps the app's judge.
FOLLOW_PROGRAMS = re.compile(r'^(?:[\w.+-]*-)?(?:strip|objcopy|as|gcc|cc|cpp|cc1\w*|wibo)(?:\.exe)?$')
FOLLOW_SCRIPTS = ('set_o32abi_bit.py', 'modern-asn64.py')
PYTHON = re.compile(r'^python(?:3(?:\.\d+)?)?(?:\.exe)?$')
ASSIGNMENT = re.compile(r'^[A-Za-z_]\w*=')
DERIVED = re.compile(r'^[\w.]+$')


def _steps(line):
    """The commands of one ninja command line, `&&` between them, or (None, why). Each is an argv; variables set for it
    (`A=b cc ...`, `(export A=b; cc ...)`) become `env A=b cc ...`, which is the same thing without a shell."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars='();&|<>')
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None, 'the unit\'s compile command cannot be read'
    steps, index, carried = [], 0, []
    while index < len(tokens):
        grouped = tokens[index] == '('
        if grouped:
            index += 1
        env, words = [], []
        while index < len(tokens) and tokens[index] not in ('&&', ')'):
            token = tokens[index]
            if grouped and token == 'export' and not words:
                index += 1
                while index < len(tokens) and ASSIGNMENT.match(tokens[index]):
                    env.append(tokens[index])
                    index += 1
                if index >= len(tokens) or tokens[index] != ';':
                    return None, 'the unit\'s compile is more than plain commands'
                index += 1
                continue
            if (token == '>' and words and index + 1 < len(tokens) and not set(tokens[index + 1]) & set('();&|<>')
                    and (index + 2 == len(tokens) or tokens[index + 2] in ('&&', ')'))):
                # one redirection of the standard output, ending the command (asm-processor's first pass: `_convert` takes
                # it only there, `asm_processor.py -O2 src/x.c > build/src/x.c`)
                words += ['>', tokens[index + 1]]
                index += 2
                continue
            if token in SHELL_WORDS or set(token) <= set('();&|<>'):
                return None, 'the unit\'s compile is more than plain commands'
            if not words and ASSIGNMENT.match(token):
                env.append(token)
            else:
                words.append(token)
            index += 1
        if grouped:
            if index >= len(tokens) or tokens[index] != ')':
                return None, 'the unit\'s compile is more than plain commands'
            index += 1
        if not words:
            return None, 'the unit\'s compile has an empty command'
        if words[0] == 'export' and len(words) > 1 and all(ASSIGNMENT.match(word) for word in words[1:]) and not env:
            # `export A=b && cc ...` (a Makefile's recipe line): the variables are the later commands' of the line
            if index >= len(tokens):
                return None, 'the unit\'s compile ends with an export'
            carried.extend(words[1:])
        else:
            env = [*carried, *env]
            steps.append((['env', *env] if env else []) + words)
        if index < len(tokens):
            if tokens[index] != '&&' or index + 1 >= len(tokens):
                return None, 'the unit\'s compile is more than plain commands'
            index += 1
    if not steps:
        return None, 'ninja lists no command for the unit'
    return steps, ''


def _follow_allowed(step, root):
    """Whether a command after the first may run on a candidate's private object (FOLLOW_PROGRAMS, FOLLOW_SCRIPTS)."""
    words = [word for word in (step[1:] if step[0] == 'env' else step) if not ASSIGNMENT.match(word)]
    if not words:
        return False
    name = Path(words[0]).name
    if PYTHON.match(name):
        script = next((word for word in words[1:] if not word.startswith('-')), None)
        if script is None or Path(script).name not in FOLLOW_SCRIPTS:
            return False
        return root is not None and Path(root).resolve() in (Path(root) / script).resolve().parents
    return bool(FOLLOW_PROGRAMS.match(name))


ASM_PROCESSOR = 'asm_processor.py'


def _asm_processor(step, root):
    """Whether the step is the project's own asm-processor (`python3 tools/asm-processor/asm_processor.py ...`)."""
    words = [word for word in (step[1:] if step[0] == 'env' else step) if not ASSIGNMENT.match(word)]
    if not words or not PYTHON.match(Path(words[0]).name):
        return False
    script = next((word for word in words[1:] if not word.startswith('-')), None)
    return (script is not None and Path(script).name == ASM_PROCESSOR and root is not None
            and Path(root).resolve() in (Path(root) / script).resolve().parents)


def _make_tool(fp):
    """The project's make program when it builds with make (objdiff.json `custom_make` unset, `make` or `gmake`), else None."""
    name = fp.objdiff_config().get('custom_make') or 'make'
    return name if Path(name).stem.lower() in ('make', 'gmake') else None


def _unplannable_build(fp):
    """Why the project's build gives no command to plan with ('' when it does): ninja without its own arguments, or make run
    in the project's own folder (its recipe read from a dry run, `_make_steps`)."""
    cfg = fp.objdiff_config()
    if _make_tool(fp):
        if fp._build_dir() != '.':
            return 'the project\'s make runs in another folder (-C)'
        if fp._docker_only_macos():
            return 'the project builds in Docker'
        return ''
    if (cfg.get('custom_make') or 'make') != 'ninja':
        return 'the project builds with neither ninja nor make'
    if cfg.get('custom_args'):
        return 'the project passes its own arguments to ninja'
    return ''


NOISE_PROGRAMS = ('echo', 'printf', 'true', ':')
MAKE_SAYS = re.compile(r'^g?make(?:\[\d+\])?: ', re.M)
MAKE_PROGRAMS = re.compile(r'^g?make(?:\.exe)?$')


def _make_steps(fp, relative_base, relative_source, folder=None):
    """(steps, why): the object's own recipe as the project's make would run it, read without building anything. The dry run
    (`make -n -W <source> <object>`, the build's own invocation and environment: `ForkProject.build_invocation`) prints the
    commands that remake the object were its source changed; the unit was just built (the plan's baseline), so nothing else is
    out of date and the lines are the object's own. Each line runs in its own shell and make stops at the first that fails,
    which is `&&` between them. Messages (`echo`, `printf`) and `mkdir -p` of folders that already exist are left out (the
    private object needs no folder in the tree); a recursive make, a shell expansion, a line that works on neither the source
    nor the object, and anything `_steps` cannot read keep the app's judge."""
    from ..forks.project import _tool
    from ..limits import capped
    make = _make_tool(fp)
    cfg = fp.objdiff_config()
    # a nested candidate unit is built by make in its sub-project (`make -C game <args> <object>`, `ForkProject.build_unit`):
    # its paths are from there, and make says nothing of the folder it enters
    nested = ['-C', folder, '--no-print-directory'] if folder else []
    cmd, env = fp.build_invocation([_tool(make) or make, *nested, *cfg.get('custom_args', []), '-n', '-W', relative_source,
                                    relative_base])
    here = fp.root / folder if folder else fp.root
    env = {**env, 'LC_ALL': 'C'}
    try:
        done = subprocess.run(capped(cmd), cwd=fp.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, text=True, errors='replace', timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None, 'make cannot list the unit\'s recipe'
    if done.returncode != 0:
        return None, 'make cannot list the unit\'s recipe'
    text = re.sub(r'\\\n[ \t]*', ' ', done.stdout)
    if (said := MAKE_SAYS.search(text)) is not None:
        line = text[said.start():].splitlines()[0]
        if 'Nothing to be done' in line or 'is up to date' in line:
            return None, 'make lists no recipe for the unit\'s object'
        return None, 'the unit\'s recipe runs make again (a recursive make)'
    steps = []
    for line in (line.strip() for line in text.splitlines()):
        if not line:
            continue
        line_steps, why = _steps(line)
        if line_steps is not None and len(line_steps) == 1 and line_steps[0][0] in NOISE_PROGRAMS:
            continue
        if line_steps is None and ('asm-processor' in line or 'asm_processor' in line):
            return None, 'the unit\'s recipe runs asm-processor in steps of its own (a shell redirection)'
        if any(mark in line for mark in ('$', '`', '~', '*', '?', '[')):
            return None, 'the unit\'s recipe has shell expansions'
        if line_steps is None:
            return None, why
        if len(line_steps) == 1 and line_steps[0][0] == 'mkdir':
            folders = [word for word in line_steps[0][1:] if word != '-p']
            if '-p' in line_steps[0] and folders and all(not word.startswith('-') and (here / word).is_dir()
                                                       and fp.root.resolve() in [*(here / word).resolve().parents, fp.root.resolve()]
                                                       for word in folders):
                continue
            return None, 'the unit\'s recipe makes a folder that is not there yet'
        for step in line_steps:
            words = [word for word in (step[1:] if step[0] == 'env' else step) if not ASSIGNMENT.match(word)]
            if words and MAKE_PROGRAMS.match(Path(words[0]).name):
                return None, 'the unit\'s recipe runs make again (a recursive make)'
        steps.extend(line_steps)
    if not steps:
        return None, 'make lists no recipe for the unit\'s object'
    return _in_build_env(steps, {key: value for key, value in env.items() if key != 'LC_ALL'}), ''


def _in_build_env(steps, env):
    """The steps as the build runs them: each program found on the build's PATH (the console's tool folders first,
    `Console.project_tool_paths`: the MIPS shims' mips-linux-gnu-cpp and the pinned binutils) and the variables the build sets
    given with `env`, so the gateway runs the same programs without the app's environment."""
    path = env.get('PATH', '')
    added = [f'{key}={value}' for key, value in sorted(env.items()) if os.environ.get(key) != value and key != 'NINJA_STATUS']
    resolved = []
    for step in steps:
        own = step[1:] if step[0] == 'env' else step
        at = next(i for i, word in enumerate(own) if not ASSIGNMENT.match(word))
        program = own[at]
        if '/' not in program:
            program = shutil.which(program, path=path) or program
        own = [*own[:at], program, *own[at + 1:]]
        resolved.append(['env', *added, *own] if added or step[0] == 'env' else own)
    return resolved


def _command(fp, unit, relative_base, relative_source, ninja_file=None, folder=None):
    """(steps: argvs with {src} and {obj} in them, why not): the unit's compile as the project's own ninja runs it. The first
    step is the compiler; later ones (`&&`) are FOLLOW_PROGRAMS working on the object's own files, which become private too."""
    if (why := _unplannable_build(fp)):
        return None, why
    if _make_tool(fp):
        steps, why = _make_steps(fp, relative_base, relative_source, folder)
    else:
        from ..forks.project import _tool
        tool = _tool('ninja') or 'ninja'
        ok, text = fp.run([tool, *(['-f', str(ninja_file)] if ninja_file else []), '-t', 'commands', relative_base], timeout=120)
        if not ok:
            return None, 'ninja cannot list the unit\'s commands'
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return None, 'ninja lists no command for the unit'
        steps, why = _steps(lines[-1])
        if steps is not None and hasattr(fp, 'build_invocation'):
            # ninja runs the command with the build's environment (`ForkProject._execute`)
            steps = _in_build_env(steps, fp.build_invocation([tool])[1])
    if steps is None:
        return None, why
    return _convert(fp, steps, relative_base, relative_source, folder)


CHECK_FLAGS = ('-fsyntax-only',)
OBJECT_TOOLS = re.compile(r'^(?:[\w.+-]*-)?(?:strip|objcopy)(?:\.exe)?$')


def _convert(fp, steps, relative_base, relative_source, folder=None):
    """The compile's steps with `{src}` and `{obj}` in them, or (None, why). A syntax check (`gcc -fsyntax-only`, a Makefile's
    usual first line) writes nothing once its dependency flags are gone and runs on the private source; strip and objcopy keep
    a source path they are given as a word (`strip x.o -N src/x.c` names a symbol, not the file)."""
    out, sources, objects, compiles = [], 0, 0, 0
    root = getattr(fp, 'root', None)
    root = root / folder if root is not None and folder else root  # (scripts are named from the compile's folder)
    made = {}  # asm-processor's first pass writes the compiler's input (`> build/src/x.c`): the candidate's private file
    for words in steps:
        argv, skip, private = [], False, False
        redirect = None
        if '>' in words:
            # only asm-processor's first pass, before the compiler, writing a file the compile then reads (asm-processor
            # names that file's path in nothing it writes: the C goes to standard output)
            at = words.index('>')
            if at != len(words) - 2 or compiles or not _asm_processor(words[:at], root):
                return None, 'the unit\'s compile is more than plain commands'
            redirect, words = words[-1], words[:at]
            if redirect == relative_source or Path(redirect).is_absolute() or '..' in Path(redirect).parts:
                return None, 'asm-processor\'s first pass does not write a file of the unit\'s own'
        if _asm_processor(words, root):
            if 'global-with-filename' in words:  # (names the statics after the file asm-processor reads: the private one)
                return None, 'asm-processor names the unit\'s statics after its file'
            passes = 'post' if '--post-process' in words else 'pre'
            if (passes == 'pre') != (redirect is not None) or (passes == 'pre') == bool(compiles):
                return None, 'the unit\'s compile runs asm-processor in an order the judge does not know'
            for word in words:
                if word == relative_source:
                    argv.append('{src}')
                elif word == relative_base:
                    argv.append('{obj}')
                    private = True
                else:
                    argv.append(word)
            if passes == 'post' and (not private or argv[argv.index('--post-process') + 1:][:1] != ['{obj}']):
                return None, 'asm-processor\'s second pass does not work on the unit\'s object'
            if passes == 'pre':
                made[redirect] = '{obj}.asmproc' + Path(redirect).suffix
                argv += ['>', made[redirect]]
            out.append(argv)
            continue
        program = next((word for word in (words[1:] if words[0] == 'env' else words) if not ASSIGNMENT.match(word)), '')
        check = any(flag in words for flag in CHECK_FLAGS)
        literal_source = bool(OBJECT_TOOLS.match(Path(program).name))
        for word in words:
            if skip:
                skip = False
                continue
            if word in DEPENDENCY_FLAGS:
                continue
            if word in DEPENDENCY_FLAGS_WITH_VALUE:
                skip = True
                continue
            if word in made and not literal_source:
                argv.append(made[word])  # the compiler reads asm-processor's private output of the candidate
                sources += 0 if check else 1
                private = True
                continue
            if word == relative_source and not literal_source:
                argv.append('{src}')
                sources += 0 if check else 1
                continue
            matched = next((prefix for prefix in OBJECT_PREFIXES if word == prefix + relative_base), None)
            if matched is not None:
                argv.append(matched + '{obj}')
                objects += 1
                private = True
                continue
            # the object's own intermediate files (`x.o.i`, `x.o.s`, `x.o_`) are the private object's too
            derived = next((prefix for prefix in OBJECT_PREFIXES if word.startswith(prefix + relative_base)
                            and DERIVED.match(word[len(prefix + relative_base):])), None)
            if derived is not None:
                argv.append(derived + '{obj}' + word[len(derived + relative_base):])
                private = True
                continue
            argv.append(word)
        if check:
            if private or '{src}' not in argv:
                return None, 'a syntax check of the unit\'s compile does not check the unit\'s source alone'
            out.append(argv)
            continue
        if compiles and not (private and _follow_allowed(words, root)):
            return None, 'the unit\'s compile is more than one plain command (a later step is not a known object tool)'
        if len(steps) > 1 and not private:
            return None, 'a step of the unit\'s compile does not work on the unit\'s object'
        compiles += 1
        out.append(argv)
    if sources != 1 or objects < 1 or (compiles == 1 and objects != 1):
        return None, 'the unit\'s compile command does not name its source and object once each'
    return out, ''


def _missing_program(steps, root):
    """The first program of the compile's steps that is neither on PATH nor a file in the project, or None."""
    for step in steps:
        program = next(word for word in (step[1:] if step[0] == 'env' else step) if not ASSIGNMENT.match(word))
        if not (shutil.which(program) or ('/' in program and (Path(root) / program).is_file())):
            return program
    return None


def _relative(path, folder):
    return Path(os.path.relpath(Path(path).resolve(), Path(folder).resolve())).as_posix()


def _nested(fp, unit):
    """(the sub-project folder, relative to the root, that builds a nested candidate unit, '') or (None, why): the checks
    `ForkProject.build_unit` makes before it runs `make -C <folder> <args> <object>`."""
    child = unit.scaffold_dir
    if not isinstance(child, str):
        return None, 'the nested candidate build directory is invalid'
    root = fp.root.resolve()
    folder = (fp.root / child).resolve()
    args = fp.objdiff_config().get('custom_args', [])
    if (Path(child).is_absolute() or '..' in Path(child).parts or root not in folder.parents
            or folder not in Path(unit.base).resolve().parents or not unit.source
            or folder not in (fp.root / unit.source).resolve().parents or not _make_tool(fp)
            or not (folder / 'Makefile').is_file()
            or any(a.startswith(('-C', '--directory', '-f', '--file', '--makefile')) for a in args)):
        return None, 'the nested candidate build is not inside its project or has no supported Makefile'
    return Path(child).as_posix(), ''


def _scaffold_command(fp, unit, relative_base):
    """The compile of an app-made candidate unit (`autopilot_scaffold`), as `ForkProject.build_unit` builds it with ninja: the
    project's own C rule in a temporary manifest (forks/ninja_candidates.py); when that manifest has two rules for the object, or
    the project has no such rule but its own graph builds the object, the graph's command."""
    from ..forks import ninja_candidates
    from ..forks.project import _tool
    if unit.scaffold_dir:
        folder, why = _nested(fp, unit)
        if folder is None:
            return None, why
        return _command(fp, unit, _relative(unit.base, fp.root / folder), _relative(fp.root / unit.source, fp.root / folder),
                        folder=folder)
    if _make_tool(fp):  # (make builds a candidate unit with the project's own rules, as any other unit)
        return _command(fp, unit, relative_base, unit.source)
    tool = _tool('ninja') or 'ninja'
    with ninja_candidates.manifest(fp, unit) as manifest_path:
        if manifest_path is not None:
            argv, why = _command(fp, unit, relative_base, unit.source, ninja_file=manifest_path)
            if argv is not None:
                return argv, why
            ok, text = fp.run([tool, '-f', str(manifest_path), '-t', 'commands', relative_base], timeout=120)
            if ok or 'multiple rules generate' not in text:
                return None, why
        else:
            ok, query = fp.run([tool, '-t', 'query', relative_base], timeout=120)
            if not ok or not re.search(r'^\s+input:\s*(?!phony(?:\s|$))\S+', query, re.M):
                return None, 'the project has no C build rule for the candidate unit'
    return _command(fp, unit, relative_base, unit.source)


def _declined(why):
    from . import deep_judge_plan
    return deep_judge_plan._declined(f'a project-mode function: {why}')


def prepare_explained(net, slug, name):
    """`(prepare(...), why)`: `why` is '' when there is a plan, else the sentence for why the app's judge keeps this function."""
    from . import deep_judge_plan
    return deep_judge_plan.prepare_explained(net, slug, name)


PLACE_MARK = '\x00decomp-judge-candidate\x00'


def _with_place(engine, proj, fp, unit, fn, text):
    """(the file without the place's own separator, where a candidate goes) for a function the file does not define:
    `ForkEngine._insert_in_order` with a mark for the code, which it writes as `<mark>\\n` and the gateway as `<code>\\n`
    (deep_objdiff.rs `splice`); None when the mark is not placed once."""
    placed = engine._insert_in_order(proj, fp, unit, fn, text, PLACE_MARK + '\n')
    if placed.count(PLACE_MARK) != 1 or PLACE_MARK in text:
        return None
    at = placed.index(PLACE_MARK)
    if placed[at + len(PLACE_MARK):at + len(PLACE_MARK) + 1] != '\n':
        return None
    return placed[:at] + placed[at + len(PLACE_MARK) + 1:], at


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
    if (why := _unplannable_build(fp)):
        return _declined(why)  # (before the baseline below builds the unit)
    if unit.base is None or not unit.source or unit.target is None:
        return _declined('the unit has no source, object or target')
    folder = None
    if unit.scaffold_dir:
        folder, why = _nested(fp, unit)
        if folder is None:
            return _declined(why)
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
    names = engine._names(meta, fn)
    hit, span = engine._find(before, names)
    from ..forks import csource
    if span is None:
        # not in the file yet: `_place` puts a candidate where `_insert_in_order` says (after the closest earlier function of
        # the original that the file has, ...), the same place whatever the candidate is; the draft is the saved one
        draft = fn['best_source'] or ''
        found = engine._find(draft, names)[1] if isinstance(draft, str) else None
        if found is None or csource.is_stub(draft[found[0]:found[1]]):
            return _declined('the function\'s definition is not in its unit\'s file, and it has no saved draft')
        place, current = _with_place(engine, proj, fp, unit, fn, before), draft[found[0]:found[1]]
        if place is None:
            return _declined('the function\'s definition is not in its unit\'s file, and the place for it is unclear')
        text, at = place
        span, comment_start = (at, at), at
    elif csource.is_stub(before[span[0]:span[1]]):
        return _declined('the function is still an assembly placeholder in its unit\'s file')
    else:
        current = None
    if current is None:
        text = before
        if engine._hidden(fp, before, span[0]):
            return _declined('the definition is parked in an #if the build leaves out')
        from .forkengine import _pragmas_around
        if _pragmas_around(before, span[0], span[1])[0] != span[0]:
            return _declined('the definition is inside a #pragma wrapper')
        current = engine._current_source(fp, fn)
        if current is None or current.strip() != before[span[0]:span[1]].strip():
            return _declined('the saved definition is not the unit file\'s own text')
        # a candidate whose code starts with a comment replaces the one above the definition (`_place`, `commented`)
        comment_start = csource.comment_above(before, span[0])
    symbol = meta.get('symbol') or fn['name']
    held = engine._held(proj, unit.name, before)
    scores, builds = engine._baseline(proj, fp, unit, before)
    if scores is None:
        return _declined('the unit does not build or objdiff cannot measure it')
    protected = sorted(n for n, pct in scores.items() if n != symbol and n not in held and pct is not None and pct >= 100)
    relative_base = fp._target(unit.base)
    if unit.scaffold:
        steps, why = _scaffold_command(fp, unit, relative_base)
    else:
        steps, why = _command(fp, unit, relative_base, unit.source)
    if steps is None:
        return _declined(why)
    stdout = [step[-1] if len(step) > 2 and step[-2] == '>' else None for step in steps]
    steps = [step[:-2] if out is not None else step for step, out in zip(steps, stdout)]
    here = fp.root / folder if folder else fp.root  # (the compile's working directory)
    asm_processor = any(_asm_processor(step, here) for step in steps)
    if not asm_processor and any(macro in before for macro in STUB_MACROS) and any(
            'asm-processor' in word or 'asm_processor' in word for step in steps for word in step):
        # asm-processor other than its two passes around the compiler (above) reads the C file itself (its GLOBAL_ASM blocks
        # and line numbers), which a candidate's private copy with its `#line` changes; other placeholders (INCLUDE_ASM's `.include "asm/..."`) name files from the project
        # root, which the private compile's working directory is too, so they build as in the tree
        return _declined('the unit\'s assembly placeholders go through asm-processor')
    if (program := _missing_program(steps, here)) is not None:
        # the project's own build cannot run either: every candidate would fail in both judges
        return _declined(f'the compile\'s program {program} is not installed here')
    argv, post = steps[0], steps[1:]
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
                'compile_cwd': str(here) if folder else None,
                'source_dir': str(source_path.parent),
                'source_token': _relative(fp.root / unit.source, here) if folder else unit.source,
                'extension': Path(unit.source).suffix,
                'before': text,
                'start': _utf8_offset(text, span[0]),
                'comment_start': _utf8_offset(text, comment_start),
                'end': _utf8_offset(text, span[1]),
                'function_names': names,
                'target': str(target),
                'exe': exe,
                'options': options,
                'symbol': symbol,
                'n_insns': int(fn['n_insns'] or 0),
                'protected': protected,
                'cheat': csource_cheat_pattern(),
                'post': post,
                # each step's standard output (asm-processor's first pass writes the compiler's input) and whether the
                # candidate goes through asm-processor (the gateway then writes it without its own `#line` and gives
                # asm-processor's `#line` the tree's file name: deep_objdiff.rs `as_the_trees`)
                'stdout': stdout,
                'asm_processor': asm_processor,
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
