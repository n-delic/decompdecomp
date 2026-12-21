"""The plan the Rust deep-permute process judges a function's candidates by (`decomp-mcp-gateway deep-permute --judge rust`).

The gateway compiles, links and scores each candidate itself (gateway/src/deep_judge.rs), so Python's interpreter lock no longer
sits between a search and its compiler. What it needs is what the app's own judge would use, worked out once here: the compile
command with its headers staged on disk (`compiler._compile_here`'s setup), the target and comparison the ROM link scores
against (`rom/desktop_judge.py`'s batch request) and the project's ROM inputs. A function this cannot describe exactly gets
`None`, and the search keeps judging it through the app (`deep_judge_worker.py`), as before.

What makes a function eligible is what the native path reproduces: a ROM-mode function of a console the gateway links
(MIPS: `rust_desktop_judge`; ARM and Thumb: `rust_deep_judge`, whose misses alone are native), compiled by a plain command with no sandbox wrapper, WSL or VM, in a local or room ROM project (in a room, misses are judged natively while improvements and exact matches still go through the app's judge and `deep_room`; `DECOMP_RUST_ROOM_JUDGE=off` keeps rooms on the app's judge). Imports and fork-mode rooms are declined.
The plan's compile is the driver's command; the app may run the same compile as the compiler's own steps (`direct_gcc.py`), which a
probe proved to give the same object.

A toolchain that compiles C++ too retries a C source that does not compile as C++ (`compiler.build`). The plan says so
(`cplusplus_retry`), and the gateway retries a failed C compile as `func.cpp` with the same command itself, exactly as the app does:
before, every such failure went to the app's judge, which kept a Python judge process busy in nearly every search of such a game. (On 27 of 3,788 open functions of one N64 game this was the only reason the native judge was not used.)"""
import atexit
import hashlib
import importlib
import json
import logging
import os
import shutil
import tempfile
import threading
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path

log = logging.getLogger('decompdecomp')
VERSION = 1


_LAST = threading.local()
_DISABLED = ('0', 'off', 'false', 'no')
_HEADER_SUFFIXES = ('.h', '.hpp', '.hxx', '.inc', '.inl')
_INCLUDE_LOCK = threading.Lock()
_CACHE_ROOT: Path | None = None
_BASE_INCLUDE_CACHE: OrderedDict[tuple, Path] = OrderedDict()
_MAX_BASE_INCLUDE_CACHE = 32
_INCLUDE_CACHE: OrderedDict[tuple, Path] = OrderedDict()
_MAX_INCLUDE_CACHE = 128
_INPUTS_LOCK = threading.Lock()
_INPUTS_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_MAX_INPUTS_CACHE = 8
_MAX_INPUTS_CACHE_BYTES = 128 * 1024 * 1024  # 128 MiB of serialized project_inputs JSON (keeps >= 1 active project)


def _cleanup_include_cache():
    global _CACHE_ROOT
    with _INCLUDE_LOCK:
        root, _CACHE_ROOT = _CACHE_ROOT, None
        _BASE_INCLUDE_CACHE.clear()
        _INCLUDE_CACHE.clear()
    if root is not None:
        shutil.rmtree(root, ignore_errors=True)


atexit.register(_cleanup_include_cache)


def _cache_root() -> Path:
    global _CACHE_ROOT
    if _CACHE_ROOT is None or not _CACHE_ROOT.is_dir():
        from .. import compiler
        _CACHE_ROOT = Path(tempfile.mkdtemp(prefix='deep-judge-include-cache-', dir=compiler.scratch_parent()))
        (_CACHE_ROOT / 'base').mkdir(exist_ok=True)
        (_CACHE_ROOT / 'inc').mkdir(exist_ok=True)
        _BASE_INCLUDE_CACHE.clear()
        _INCLUDE_CACHE.clear()
    return _CACHE_ROOT


def _fingerprint_dir(folder: Path) -> tuple:
    """Fast mtime+size fingerprint of every file under `folder` so edited headers invalidate the cache."""
    entries = []
    stack = [(folder, '')]
    while stack:
        current, rel = stack.pop()
        with os.scandir(current) as it:
            for entry in it:
                child_rel = f'{rel}/{entry.name}' if rel else entry.name
                if entry.is_dir(follow_symlinks=True):
                    stack.append((Path(entry.path), child_rel))
                else:
                    st = entry.stat(follow_symlinks=True)
                    entries.append((child_rel, st.st_mtime_ns, st.st_size))
    entries.sort()
    return tuple(entries)


def _base_include_dir(include_dirs) -> tuple[tuple, Path | None]:
    """Return `(base_key, cached_base_dir)` for `include_dirs`, copying and CRLF-stripping headers at most once per fingerprint."""
    if not include_dirs:
        return (), None
    resolved = tuple(str(Path(folder).resolve()) for folder in include_dirs)
    fingerprint = tuple(_fingerprint_dir(Path(folder)) for folder in resolved)
    base_key = (resolved, fingerprint)
    with _INCLUDE_LOCK:
        cached = _BASE_INCLUDE_CACHE.get(base_key)
        if cached is not None and cached.is_dir():
            _BASE_INCLUDE_CACHE.move_to_end(base_key)
            return base_key, cached
        root = _cache_root()
    tmp_dir = Path(tempfile.mkdtemp(prefix='tmp-', dir=root / 'base'))
    try:
        for folder in include_dirs:
            shutil.copytree(folder, tmp_dir, dirs_exist_ok=True)
        for item in tmp_dir.rglob('*'):
            if item.is_file() and item.suffix.lower() in _HEADER_SUFFIXES:
                data = item.read_bytes()
                if b'\r\n' in data:  # old GCCs don't continue a macro before CRLF, even in copied headers
                    item.write_bytes(data.replace(b'\r\n', b'\n'))
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    digest = hashlib.sha256(repr(base_key).encode('utf-8')).hexdigest()[:16]
    with _INCLUDE_LOCK:
        existing = _BASE_INCLUDE_CACHE.get(base_key)
        if existing is not None and existing.is_dir():
            _BASE_INCLUDE_CACHE.move_to_end(base_key)
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return base_key, existing
        target = root / 'base' / digest
        if target.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        else:
            tmp_dir.rename(target)
        _BASE_INCLUDE_CACHE[base_key] = target
        _BASE_INCLUDE_CACHE.move_to_end(base_key)
        # Evict only the in-memory index; on-disk dirs stay until process exit so in-flight turns keep reading them.
        while len(_BASE_INCLUDE_CACHE) > _MAX_BASE_INCLUDE_CACHE:
            _BASE_INCLUDE_CACHE.popitem(last=False)
        return base_key, target


def _staged_include_dir(include_dirs, header: str) -> Path:
    """Shared read-only `include/` dir for `(include_dirs, header)` outside any turn's `stage`, so `shutil.rmtree(stage)` keeps it."""
    base_key, base_dir = _base_include_dir(include_dirs)
    header_hash = hashlib.sha256(header.encode('utf-8')).hexdigest()
    inc_key = (base_key, header_hash)
    with _INCLUDE_LOCK:
        cached = _INCLUDE_CACHE.get(inc_key)
        if cached is not None and (cached / 'context.h').is_file():
            _INCLUDE_CACHE.move_to_end(inc_key)
            return cached
        root = _cache_root()
    tmp_dir = Path(tempfile.mkdtemp(prefix='tmp-', dir=root / 'inc'))
    try:
        if base_dir is not None:
            for entry in base_dir.iterdir():
                if entry.name == 'context.h':
                    continue
                dest = tmp_dir / entry.name
                try:
                    os.symlink(entry, dest)
                except OSError:
                    if entry.is_dir():
                        shutil.copytree(entry, dest)
                    else:
                        shutil.copy2(entry, dest)
        (tmp_dir / 'context.h').write_text(header, encoding='utf-8', newline='\n')
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    digest = hashlib.sha256(f'{repr(base_key)}:{header_hash}'.encode('utf-8')).hexdigest()[:16]
    with _INCLUDE_LOCK:
        existing = _INCLUDE_CACHE.get(inc_key)
        if existing is not None and (existing / 'context.h').is_file():
            _INCLUDE_CACHE.move_to_end(inc_key)
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return existing
        target = root / 'inc' / digest
        if target.exists() and (target / 'context.h').is_file():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        else:
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            tmp_dir.rename(target)
        _INCLUDE_CACHE[inc_key] = target
        _INCLUDE_CACHE.move_to_end(inc_key)
        # Evict only the in-memory index; on-disk dirs stay until process exit so in-flight turns keep reading them.
        while len(_INCLUDE_CACHE) > _MAX_INCLUDE_CACHE:
            _INCLUDE_CACHE.popitem(last=False)
        return target


def _project_inputs(net, proj, fn, processor: str, symbols) -> tuple[dict, str]:
    """`(project_inputs dict, pre-serialized JSON)` with the project-global symbols/segments/images cached per `(net, project, symbols)`."""
    from ..rom.verifier_link import own_slot_data

    cache_key = (id(net), proj['id'], processor)
    root_str = str(proj['root'])
    proj_cfg = proj['config'] if 'config' in proj.keys() else None
    n_names = len(symbols.by_name)
    n_addrs = len(symbols.by_addr)
    with _INPUTS_LOCK:
        entry = _INPUTS_CACHE.get(cache_key)
        if (entry is not None and entry['symbols'] is symbols and entry['n_names'] == n_names
                and entry['n_addrs'] == n_addrs and entry['root'] == root_str and entry['config'] == proj_cfg):
            _INPUTS_CACHE.move_to_end(cache_key)
            cached = entry
        else:
            cached = None
    if cached is None:
        if processor == 'mips':
            root = Path(root_str)
            cfg = net.cfg(proj)
            has_yaml = any(root.glob('*.yaml'))
            images = []
            if has_yaml:
                from .engine.core import _load_images
                images = _load_images(net, proj)
            segments = [{'exclusive_ram_id': '', **segment} for segment in cfg['segments']]
            base_inputs = {
                'root': str(root),
                'image': cfg['rom']['file'],
                'image_sha1': cfg['rom'].get('sha1'),
                'segments': segments,
                'images': images,
                'scopes': symbols.scopes,
                'names': {name: symbol.address for name, symbol in symbols.by_name.items()},
                'addresses': {address: (symbol.name, symbol.size) for address, symbol in symbols.by_addr.items()},
            }
            base_json = json.dumps(base_inputs)[:-1]
        else:  # (the ARM link only resolves names: it never reads the ROM, gateway/src/deep_arm.rs)
            has_yaml = False
            base_inputs = {'names': {name: symbol.address for name, symbol in symbols.by_name.items()}}
            base_json = json.dumps(base_inputs)
        cached = {
            'symbols': symbols,
            'n_names': n_names,
            'n_addrs': n_addrs,
            'root': root_str,
            'config': proj_cfg,
            'has_yaml': has_yaml,
            'base_inputs': base_inputs,
            'base_json': base_json,
        }
        with _INPUTS_LOCK:
            _INPUTS_CACHE[cache_key] = cached
            _INPUTS_CACHE.move_to_end(cache_key)
            total_bytes = sum(len(item['base_json']) for item in _INPUTS_CACHE.values())
            while len(_INPUTS_CACHE) > 1 and (len(_INPUTS_CACHE) > _MAX_INPUTS_CACHE or total_bytes > _MAX_INPUTS_CACHE_BYTES):
                _, evicted = _INPUTS_CACHE.popitem(last=False)
                total_bytes -= len(evicted['base_json'])
    if processor == 'mips':
        slot_images = own_slot_data(net, proj, fn) if cached['has_yaml'] else []
        inputs = {**cached['base_inputs'], 'slot_images': slot_images}
        inputs_json = f'{cached["base_json"]}, "slot_images": {json.dumps(slot_images)}}}'
        return inputs, inputs_json
    return cached['base_inputs'], cached['base_json']


def clear_caches():
    """Drop in-memory caches (for tests); keeps on-disk dirs until process exit so active turns are unaffected."""
    from . import context_trim
    with _INCLUDE_LOCK:
        _BASE_INCLUDE_CACHE.clear()
        _INCLUDE_CACHE.clear()
    with _INPUTS_LOCK:
        _INPUTS_CACHE.clear()
    context_trim.clear_cache()


def _declined(why):
    log.info('deep judge: the native judge is not used (%s)', why)
    _LAST.why = why
    return None


def prepare_explained(net, slug, name, profile=None):
    """`(prepare(...), why)`: `why` is '' when there is a plan, else the sentence for why the app's judge keeps this function."""
    _LAST.why = ''
    return prepare(net, slug, name, profile), getattr(_LAST, 'why', '')


def _unnative_invocation(mode, invocation):
    """Why the gateway cannot run this compiler invocation itself, or ''. Each cause is named: the log once said "a none sandbox"
    when the real cause was WSL, a Linux VM or a C++ retry. (A C++ retry no longer is one: the plan carries `cplusplus_retry`.)"""
    if mode != 'none':
        return f'the compiler runs in a {mode} sandbox'
    if getattr(invocation, 'wsl', False):
        return 'the compiler runs through WSL'
    if getattr(invocation, 'linux_vm', False):
        return 'the compiler runs in a Linux VM'
    return ''


def processor_of(console, proj):
    """'mips' or 'arm' when the gateway's deep judge links this project's functions itself, else ''."""
    if proj['arch'] == 'mips':
        return 'mips' if getattr(console, 'rust_desktop_judge', False) else ''
    return getattr(console, 'rust_deep_judge', '')


def room_judge_enabled() -> bool:
    """Whether the native Rust judge may score misses on ROM-mode room projects (default on; `DECOMP_RUST_ROOM_JUDGE=off` disables).
    Improvements (`0 < score < best`) and exact matches (`score == 0`) still route to the app's judge (`deep_room.best` / `deep_room.submit`)."""
    return os.environ.get('DECOMP_RUST_ROOM_JUDGE', '').strip().lower() not in _DISABLED


def prepare(net, slug, name, profile=None):
    """(plan dict, stage folder) for `name` in `slug`, or None when the app's own judge must judge it. The caller removes the
    stage folder when the search is over.

    `profile` ({'toolchain', 'flags'}): the plan compiles with those settings instead of the function's own, the invocation
    `_judge_with` builds for them (engine/judging.py), so the pre-search profile checks can be scored natively
    (native_profile_judge.py)."""
    from .. import compiler, scoring
    from ..network import Network
    from ..rom import match
    from ..rom.verifier_link import comparison_input

    proj = net.project_row(slug)
    fn = net._function(name, slug)
    in_room = slug in getattr(net, 'links', ())
    if net.fork_slug(slug) and not in_room:
        if profile is not None:
            return _declined('a project-mode game has no profile checks here')
        from . import deep_objdiff_plan
        return deep_objdiff_plan.prepare(net, slug, name)  # (a project is judged by objdiff, not linked: gateway/src/deep_objdiff.rs)
    if net.fork_slug(slug) or not net.is_rom(proj):
        return _declined('imports and project-mode games are judged by the app')
    if in_room and not room_judge_enabled():
        return _declined('rooms are judged by the app (DECOMP_RUST_ROOM_JUDGE=off)')
    console = net.console(proj)
    processor = processor_of(console, proj)
    if not processor or 'rom_offset' not in fn.keys():
        return _declined(f'{console.name}: the gateway does not link this console natively')
    target = net._rom_target(fn)
    canonical = net._target_obj(fn, proj)
    if processor == 'mips':
        if type(target) is not match.RomTarget:
            return _declined('an overlay or special target')
        if not scoring.native_mips_comparison(canonical, canonical):
            return _declined('the comparison is not native')
    try:
        if profile is None:
            cfg, invocation = Network._invocation(proj, fn)
        else:  # (what `_judge_with` compiles with: the profile alone, at its timeout)
            from ..project import compiler_config
            invocation = compiler_config(Path(proj['root']), {'compiler': {'toolchain': profile['toolchain'],
                                                                           'flags': list(profile['flags']), 'timeout': 20}})
    except Exception as error:  # noqa: BLE001 - a setup problem is the app's to report when it judges
        return _declined(f'the compiler is not set up ({error})')
    mode = compiler._sandbox_mode(invocation)
    reason = _unnative_invocation(mode, invocation)
    if reason:
        return _declined(reason)
    ctx = net._context(proj['id'], fn['unit'])
    header = ctx['header']
    if header.startswith(compiler.DONOR_UNIT_HEADER):
        return _declined('a donor unit')
    symbols = net.symbols(proj['id'])
    try:
        _inputs, inputs_json = _project_inputs(net, proj, fn, processor, symbols)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return _declined(f'the project inputs cannot be read ({error})')
    from . import context_trim
    fn_dict = dict(fn)
    meta = json.loads(fn_dict.get('meta') or '{}')
    naming = meta.get('naming') or {}
    aliases = {naming.get('original_name'), naming.get('previous_name')}
    if fn['vram'] is not None:
        aliases.add(f"func_{fn['vram']:08X}")
    aliases.discard(None)
    aliases.discard(fn['name'])
    staged_header = context_trim.verified_header(
        invocation,
        header,
        project_id=proj['id'],
        fn_id=fn['id'],
        fn_name=fn['name'],
        best_source=fn_dict.get('best_source') or '',
        asm=fn_dict.get('asm') or '',
        aliases=aliases,
        extra_texts=(fn_dict.get('relocs') or '', fn_dict.get('seed') or ''),
    )
    # With the app's other compile scratch (the compiler RAM disk when there is one): in the system temp folder, a
    # deep search's thousands of compiles a minute kept fseventsd above 100% CPU, and a stopped one left its stage.
    stage = Path(tempfile.mkdtemp(prefix='deep-judge-', dir=compiler.scratch_parent()))
    try:
        include = _staged_include_dir(invocation.include_dirs, staged_header)
        intrinsics = importlib.import_module(invocation.intrinsics).header() if invocation.intrinsics else ''
        marker = '\0argv'
        wrapped = compiler._wrap(invocation, stage, [marker])
        plan_target = {**asdict(target), 'code': target.code.hex()}
        direct_steps = None
        if mode == 'none' and invocation.source_extension == 'c':
            from .. import direct_gcc
            probe_root = direct_gcc.ROOT
            subst = {'{src}': f'{probe_root}/func.c', '{obj}': f'{probe_root}/func.o', '{include}': f'{probe_root}/include'}
            probe_argv = [subst.get(a, a).replace('{include}', subst['{include}']) for a in invocation.cmd]
            learned = direct_gcc.plan(probe_argv, probe_root, mode)
            if learned:
                direct_steps = [
                    [
                        word
                        .replace(f'{direct_gcc.ROOT}/include', '{include}')
                        .replace(f'{direct_gcc.ROOT}/func.c', '{src}')
                        .replace(f'{direct_gcc.ROOT}/func.o', '{obj}')
                        .replace(direct_gcc.ROOT, '{root}')
                        for word in step
                    ]
                    for step in learned
                ]
        plan = {
            'version': VERSION,
            'processor': processor,
            'stage': str(stage),
            'include': str(include),
            'argv': list(invocation.cmd),
            'wrap': wrapped[:wrapped.index(marker)],
            'prelude': invocation.prelude + intrinsics,
            'source_name': f'func.{invocation.source_extension}',
            'timeout_ms': max(1, int(min(invocation.timeout, compiler.limits.compiler_time_limit()) * 1000)),
            'aliases': sorted(aliases),
            'target': plan_target,
            'comparison': comparison_input(canonical) if processor == 'mips' else None,
            'align_branches': bool(scoring.ALIGN_BRANCH_TARGETS),
            'rom_offset': fn['rom_offset'],
            'max_bytes': compiler.MAX_SOURCE_BYTES,
            # the toolchain compiles C++ too: a C source that fails to compile is retried as C++ by the app (compiler.build)
            'cplusplus_retry': bool(invocation.cplusplus and invocation.source_extension == 'c'),
            'context_version': int(ctx['version']) if ctx and ctx['version'] is not None else 0,
        }
        if direct_steps:
            plan['direct_steps'] = direct_steps
        path = stage / 'plan.json'
        plan_head = json.dumps(plan)[:-1]
        path.write_text(f'{plan_head}, "project_inputs": {inputs_json}}}', encoding='utf-8')
        return str(path), stage
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise

