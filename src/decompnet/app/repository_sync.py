"""Publish verified ROM matches into an existing exported Git build, without replacing its tree."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path

from .. import hostenv, limits, toolchains
from ..network import NetworkError
from ..project import compiler_for
from ..rom import export_workers
from . import bytematch, repository_git, repository_operations, repository_sync_build

STATE = 'decompdecomp-sync.json'
STATE_NOTES = ('skipped', 'matched_app')  # what the last run saw; nothing reads them to decide anything
MAX_CHECKOUT_CHANGES = 40


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def only_notes_differ(old, new):
    """Whether two versions of the sync state differ only in what the last run saw, not in what the sync owns."""
    def kept(state):
        return {key: value for key, value in state.items() if key not in STATE_NOTES}
    return isinstance(old, dict) and isinstance(new, dict) and kept(old) == kept(new)


def inside(root, relative):
    """Resolve a repository-relative path without following links or escaping the checkout."""
    path = root / relative
    if Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise NetworkError('Repository paths must stay inside the selected checkout.')
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise NetworkError('Sync cannot follow repository symbolic links. Replace the link and try again.')
    return path


def command(root, argv, log, timeout=1800):
    """Cancellable, capped builds; keep large compiler output out of the job's in-memory log."""
    with tempfile.TemporaryFile(mode='w+b') as output:
        proc = subprocess.Popen(limits.capped(argv), cwd=root, stdout=output, stderr=output,
                                **({'creationflags':hostenv.NO_WINDOW} if os.name == 'nt' else {'start_new_session':True}))
        started = time.monotonic()
        try:
            while proc.poll() is None:
                check = getattr(log, 'check_cancel', None)
                if check:
                    check()
                if time.monotonic()-started > timeout:
                    raise NetworkError('Repository verification timed out. The checkout was not changed.')
                time.sleep(.1)
        except BaseException:
            if os.name != 'nt':
                try:os.killpg(proc.pid,signal.SIGTERM)
                except ProcessLookupError:pass
            hostenv.stop_process_tree(proc)
            proc.wait()
            raise
        output.seek(0, 2)
        output.seek(max(0, output.tell()-4000))
        return proc.returncode, output.read().decode('utf-8', errors='replace')


def git(root, *args):
    """Read checkout state with bounded Git commands, without committing or contacting a remote."""
    exe = shutil.which('git')
    if not exe:
        raise NetworkError('Install Git before syncing a repository.')
    try:
        res = subprocess.run([exe, '-C', str(root), *args], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:  # a slow disk or a busy computer: automatic commits try again by themselves
        raise NetworkError('Git took more than 30 seconds to read this checkout. Try again when the computer is less '
                           'busy.') from None
    if res.returncode:
        raise NetworkError('Git could not read this checkout: '+res.stderr.decode(errors='replace')[-300:])
    return res.stdout


def checkout_changes(raw, *, only=None):
    """Describe staged and working-tree changes, preserving renamed and unusual file names."""
    records = iter(raw.split(b'\0'))
    changes = []
    labels = {'M': 'modified', 'A': 'added', 'D': 'deleted', 'R': 'renamed',
              'C': 'copied', 'T': 'type changed', 'U': 'conflicted'}
    for record in records:
        if not record:
            continue
        code = record[:2].decode('ascii', errors='replace')
        current = record[3:].decode('utf-8', errors='replace')
        paths = {current}
        name = json.dumps(current, ensure_ascii=True)
        if 'R' in code or 'C' in code:
            previous = next(records).decode('utf-8', errors='replace')
            paths.add(previous)
            original = json.dumps(previous, ensure_ascii=True)
            name = f'{original} -> {name}'
        if only is not None and (not only(paths) if callable(only) else paths.isdisjoint(only)):
            continue
        if code == '??':
            state = 'untracked'
        elif code in {'DD', 'AU', 'UD', 'UA', 'DU', 'AA', 'UU'}:
            state = 'conflicted'
        else:
            state = '; '.join(f"{labels.get(flag, 'changed')} ({area})"
                              for flag, area in zip(code, ('staged', 'unstaged')) if flag != ' ')
        changes.append(f'  {state}: {name}')
    return changes


def checkout(folder, *, clean=True, blocking=None):
    """Validate the checkout root, normally requiring it to be clean before export verification."""
    root = Path(folder).expanduser().resolve()
    if not root.is_dir() or Path(git(root,'rev-parse','--show-toplevel').decode().strip()).resolve() != root:
        raise NetworkError('Choose the root folder of a local Git checkout.')
    if not clean:
        return root  # Metadata-only callers do not need a potentially huge worktree/untracked scan.
    raw = git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if raw and clean:
        changes = checkout_changes(raw, only=blocking)
        if not changes:
            return root
        # Large autosaved projects can have thousands of dirty files; keep the error readable.
        shown = changes[:MAX_CHECKOUT_CHANGES]
        count = f"{len(changes)} path{'s' if len(changes) != 1 else ''}"
        location = json.dumps(str(root), ensure_ascii=True)
        details = f'\n\nExisting changes in {location} ({count}):\n' + '\n'.join(shown)
        if len(changes) > len(shown):
            details += f'\n  ... and {len(changes) - len(shown)} more. Open this checkout in Git to see all changes.'
        raise NetworkError(f'Commit or move the checkout’s existing changes ({count}) before syncing. '
                           'Nothing was overwritten.' + details)
    return root


def keep_existing(root, blocking, log):
    """Commit leftover build-file changes (an interrupted sync's new C file, a hand edit) so the sync can go on.

    "Commit or move the checkout's existing changes" stopped every click on a file the app itself had left behind;
    committing it keeps the work (nothing is overwritten or lost) and the user still reviews it before pushing.
    Conflicts and an already staged index are left alone: `checkout` still reports those."""
    raw = git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if not raw or git(root, 'diff', '--cached', '--name-only'):
        return
    records, paths = iter(raw.split(b'\0')), set()
    for record in records:
        if not record:
            continue
        code, names = record[:2].decode('ascii', errors='replace'), {record[3:].decode('utf-8', errors='replace')}
        if 'R' in code or 'C' in code:
            names.add(next(records).decode('utf-8', errors='replace'))
        if 'U' in code or code in {'DD', 'AA'}:
            return
        if blocking(names):
            paths |= names
    if not paths:
        return
    log(f"Committing {len(paths)} existing change{'s' if len(paths) != 1 else ''} in the checkout before syncing.")
    repository_git.commit_files(root, paths, log, 'Keep existing checkout changes before a decompdecomp sync\n\n'
                                'These build files were changed or added in the checkout outside a sync.')


def project_checkout(proj, cfg):
    """Recover the checkout bound at import, including a progress save inside a repository."""
    for folder in (cfg.get('progress_folder'), dict(proj).get('root')):
        if not folder:
            continue
        path = Path(folder).expanduser()
        if not path.is_dir():
            continue
        for parent in (path, *path.parents):
            if (parent / '.git').is_dir() or (parent / '.git').is_file():
                return str(parent)
    return ''


def status(net, slug):
    """Prefer an explicit export destination, otherwise show the project's existing checkout."""
    # The stored row, without a saved-file sync: the window polls this, and during a project's recheck after a
    # restart each poll waited for it (six at once, up to 132 s). It reads only the settings and the folder.
    proj = net.project_row(slug, sync=False)
    cfg = net.cfg(proj)
    folder = cfg.get('repository_sync_folder') or project_checkout(proj, cfg)
    message = ''
    if not net.is_rom(proj):
        message = 'Imported projects already keep their source in their own checkout.'
    elif folder and progress_checkout(net, slug, Path(folder)):
        message = ('This checkout receives saved progress automatically. Commit and push includes matches, '
                   'drafts, notes and settings; newer helper work stays uncommitted.')
    return {'folder': folder, 'supported': net.is_rom(proj), 'message': message,
            'mode': 'progress' if folder and net.is_rom(proj) and progress_checkout(net, slug, Path(folder)) else 'export'}


def progress_checkout(net, slug, root):
    """Only the project's bound save is eligible; an arbitrary dirty repository is never adopted."""
    from . import saves
    if (root/'build.json').is_file() or (root/'build.py').is_file():
        return False
    proj = net.project_row(slug, sync=False)  # (settings only: status polls this)
    cfg = net.cfg(proj)
    folder = Path(cfg.get('progress_folder') or Path(proj['root']) / saves.SAVE_FOLDER).resolve()
    return folder.is_relative_to(root.resolve()) and (folder/saves.MANIFEST).is_file()


def copy_checkout(root, stage, *, live=lambda name: False):
    """Stage tracked files and private build inputs without linking back to writable originals."""
    # Copy tracked files and the private inputs a generated build needs. Never hard-link writable files.
    paths = git(root,'ls-files','-z').decode().split('\0')
    for name in filter(None, paths):
        source = inside(root,name)
        if not source.is_file():
            if live(name):continue  # (the app's save moved or removed it since its last commit)
            raise NetworkError('Sync needs a checkout with all tracked files present.')
        target = inside(stage,name);target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)
    for name in ('asm','assets'):
        source = root/name
        if source.exists():
            for item in source.rglob('*'):
                inside(root,str(item.relative_to(root)))
            shutil.copytree(source,stage/name,dirs_exist_ok=True)


def source_text(source, old, new):
    """Rename only identifier tokens, retaining literals and formatting used by period compilers."""
    # Only replace the function's identifier tokens; preserve literal contents and line numbers.
    tokens = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*',re.S)
    return tokens.sub(lambda m:new if m.group()==old else m.group(),source)


BROKEN_CHECKS = 5  # this many crashes before any check completes: the repository's build tools are broken


def _crash(text):
    """The error a crashed `build.py check` ended with, or '': a function that differs prints why, with no traceback."""
    if 'Traceback (most recent call last)' not in text:
        return ''
    return next((line.strip() for line in reversed(text.splitlines()) if line.strip()), '')


CHECKS_AT_ONCE = 100  # (a few seconds each time: progress still moves, and Stop still works)


def _checks(stage, names, log):
    """Each function's (name, exit code, output) from `build.py check`, many in one run when the repository's
    build.py can. A run that stops altogether is repeated one function at a time, to say which one stopped it."""
    batches = 'def check_many(' in (stage/'build.py').read_text(encoding='utf-8')
    results = stage/'build'/'decompdecomp-checks.json'
    for start in range(0, len(names), CHECKS_AT_ONCE):
        batch, found = names[start:start+CHECKS_AT_ONCE], {}
        if batches and len(batch) > 1:
            log(f'Checking {len(batch)} functions in the repository build ({start+len(batch)} of {len(names)})…')
            results.unlink(missing_ok=True)
            code, _ = command(stage, [hostenv.console_python(), 'build.py', 'check-many', str(results.relative_to(stage)), *batch], log)
            if not code and results.is_file():
                found = json.loads(results.read_text(encoding='utf-8'))
        for name in batch:
            if name in found:
                identical, text = found[name]
                yield name, 0 if identical else 1, text
            else:
                log('Checking '+name+' in the repository build…')
                yield name, *command(stage, [hostenv.console_python(), 'build.py', 'check', name], log)


UNVERIFIED = re.compile(r'unverified constant at 0x([0-9A-Fa-f]+) \((\d+) bytes\)')


def mapping_candidates(manifest, image_size, address, size):
    """Where a constant the build can't read may be in the game file: at the same offset as the code just after it,
    then the code just before it (a game's read-only data sits beside the code that reads it, linked with it).
    Each is only a candidate: it stays only when `build.py check` then finds exactly the compiled bytes there."""
    code = [s for s in manifest.get('segments', []) if s.get('kind') == 'code' and s.get('vram') is not None
            and s.get('end') is not None and s['end'] > s['start']]
    after = sorted((s for s in code if s['vram'] >= address + size), key=lambda s: s['vram'])[:1]
    before = sorted((s for s in code if s['vram'] + s['end'] - s['start'] <= address), key=lambda s: -s['vram'])[:1]
    found = []
    for s in after + before:
        start = address - s['vram'] + s['start']
        # (never inside a code segment's own bytes: those are already mapped, and code is not this data)
        if 0 <= start and start + size <= image_size and not any(c['start'] < start + size and start < c['end'] for c in code):
            found.append({'rom_start': start, 'rom_end': start + size, 'vram': address})
    return found


def _retry_with_proven_mappings(stage, manifest_path, rejected, checking, skipped, files, accepted, rollbacks, log):
    """Check again the functions rejected only for constants in data the build has no mapping for (a jump table in a
    game's read-only data), with a mapping taken from the code beside it. The check compares every one of those
    constants with the game's bytes, so a mapping is kept only once it is proven, never guessed."""
    trial = json.loads(manifest_path.read_text(encoding='utf-8'))
    image_size = inside(stage, trial['image']).stat().st_size
    reasons = {entry['function']: entry for entry in skipped}
    for attempt in range(2):  # (the code after the data, then the code before it)
        waiting = {}
        for name in rejected:
            row = checking[name][0]
            entry = reasons.get(row['name'])
            constants = [(int(a, 16), int(n)) for a, n in UNVERIFIED.findall(entry['reason'])] if entry else []
            if not constants:
                continue
            mappings = []
            for address, size in constants:
                options = mapping_candidates(trial, image_size, address, size)
                if len(options) <= attempt:
                    break
                mappings.append(options[attempt])
            else:
                waiting[name] = mappings
        if not waiting:
            return
        log(f'Checking {len(waiting)} function(s) again with their data mapped beside the code that reads it…')
        base = trial.get('data_mappings', [])
        for name, mappings in waiting.items():
            trial['data_mappings'] = base + mappings
            manifest_path.write_text(json.dumps(trial, indent=1)+'\n', encoding='utf-8')
            (_, code, text), = _checks(stage, [name], log)
            if code:
                reasons[checking[name][0]['name']]['reason'] = text[-1200:]
                continue
            base = trial['data_mappings']  # (proven: kept for the next ones)
            row, relative, header, _, rollback = checking[name]
            skipped.remove(reasons.pop(row['name']))
            rejected.remove(name)
            rollbacks[name] = rollback
            files.update((relative, header))
            accepted.append(row['name'])
            log(row['name']+': matched with its read-only data mapped and checked against the game.')
        trial['data_mappings'] = base
        manifest_path.write_text(json.dumps(trial, indent=1)+'\n', encoding='utf-8')


def integrate(net, proj, root, stage, log, *, rows=None, stop_if_broken=False, parallel=False):
    """Check additions independently; preserve curated C and update only files owned by a prior sync. `parallel`
    prepares several matches at once, for a caller that doesn't hold the project's lock (the workers may need it)."""
    store = net.project_store(proj['id'])
    manifest_path = stage/'build.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    cfg = net.cfg(proj)
    # A compressed cartridge's export hashes its expanded analysis image separately.
    # Identity belongs to the original cartridge; both inputs must still verify below.
    identity = manifest.get('cartridge', {}).get('sha1', manifest.get('sha1'))
    if not identity or identity != (cfg.get('rom') or {}).get('sha1'):
        raise NetworkError('The repository and project must use the same game fingerprint.')
    if not isinstance(manifest.get('functions'),list) or not (stage/'build.py').is_file() or any(
            not isinstance(fn,dict) or not {'name','seg','vram'} <= fn.keys() for fn in manifest.get('functions',[])):
        raise NetworkError('This checkout needs a decompdecomp build.json/build.py export. Other build layouts are not supported yet.')
    image = inside(root,manifest['image'])
    if not image.is_file() or hashlib.sha1(image.read_bytes()).hexdigest() != manifest['sha1']:
        raise NetworkError('Prepare this checkout with its verified game file before syncing.')
    for name in [manifest['image'], *(([manifest['cartridge']['image']]) if manifest.get('cartridge') else [])]:
        if name == manifest.get('cartridge', {}).get('image'):
            if hashlib.sha1(inside(root,name).read_bytes()).hexdigest() != identity:
                raise NetworkError('The original cartridge checksum differs. Restore the verified original before syncing.')
        src=inside(root,name);dst=inside(stage,name);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
    previous = json.loads((stage/STATE).read_text(encoding='utf-8')) if (stage/STATE).exists() else {'owned':{}}
    owned = previous.get('owned',{})
    # Overlays can share an address: the place in the game tells their functions apart.
    by_address = {}
    for f in manifest['functions']:
        by_address.setdefault(f['vram'], []).append(f)
    def function_for(row):
        found = by_address.get(row['vram'], [])
        offset = dict(row).get('rom_offset')
        return next((f for f in found if offset is not None and f.get('rom') == offset),
                    found[0] if len(found) == 1 else None)
    if rows is None:
        rows = store.all("SELECT * FROM functions WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL ORDER BY vram",proj['id'])
    skipped=[];accepted=[];files=set();rollbacks={};crashes=[];completed=False;waiting=[];claimed=set();moved={}
    for index,row in enumerate(rows):
        progress=getattr(log,'progress',None)
        if progress:progress({'phase':'Reading matched C','finished':index,'total':len(rows),'accepted':0})
        fn=function_for(row)
        if not fn:
            skipped.append({'function':row['name'],'reason':'No corresponding repository function boundary.'});continue
        relative=fn.get('c') or f"src/{fn['seg']}/{fn['name']}.c"
        # filed in a folder (app/source_folders.py): it moves there, as the original source would have it
        filed=dict(row).get('source_folder')
        if filed and relative.endswith(('.c','.cpp')):
            wanted=f"src/{filed}/{fn['name']}{Path(relative).suffix}"
            if wanted!=relative:
                moved[fn['name']]=relative
                relative=wanted
        if not relative.startswith('src/') or not relative.endswith(('.c','.cpp')):
            raise NetworkError('Unsupported source layout: sync only manages source files under src/.')
        target=inside(stage,relative)
        if target.exists() and relative not in owned:
            continue  # a hand-maintained checkpoint is not ours to replace
        if relative in owned and digest(inside(root,relative)) != owned[relative]:
            owned.pop(relative)
            skipped.append({'function':row['name'],'reason':'Preserved committed manual edits; this file is no longer managed by sync.'})
            continue
        # Unchanged managed files need no new compiler run. Reuse only a header
        # actually present in this checkout, compared byte-for-byte with current or
        # recorded exact-attempt context; transformed candidates are checked below.
        from .function_names import canonical_source
        from .repository_candidates import contexts
        unchanged=False
        if target.exists():
            for h in contexts(net,proj,row):
                ctx=source_text(toolchains.source_prelude(toolchains.get(compiler_for(cfg,row['vram'], row)['toolchain']),row['matched_source']+'\n'+h)+h,row['name'],fn['name'])
                hn='decompdecomp_sync_'+hashlib.sha256(ctx.encode()).hexdigest()[:20]+'.h'
                original=source_text(canonical_source(row,row['matched_source']),row['name'],fn['name'])
                original=re.sub(r'(?m)^([ \t]*#[ \t]*include[ \t]*)"context\.h"',lambda m,hn=hn:m[1]+'"'+hn+'"',original)
                if target.read_text(encoding='utf-8')==f'#include "{hn}"\n#line 1 "func.c"\n'+original+'\n':
                    unchanged=True;break
        if unchanged:continue
        if fn['name'] in claimed:  # (`build.py check` finds a function by name)
            skipped.append({'function':row['name'],'reason':f"Another match is already being checked as {fn['name']}."});continue
        claimed.add(fn['name']);waiting.append((row,fn,relative,target))
    if not waiting:
        return manifest,owned,files,accepted,skipped,rollbacks
    from ..project import function_compiler_key
    from .repository_candidates import select
    script=(stage/'build.py').read_text(encoding='utf-8')
    before=manifest_path.read_bytes();trial=json.loads(before);checking={}
    entries={(f['name'],f['vram'],f.get('rom')):f for f in trial['functions']}
    check_cancel=getattr(log,'check_cancel',None) or (lambda:None)
    progress=getattr(log,'progress',None)
    with (export_workers.ordered(lambda item:select(net,proj,item[0]),waiting,check_cancel) if parallel
          else nullcontext(select(net,proj,item[0]) for item in waiting)) as selected:
        for index,((row,fn,relative,target),(prepared,reason)) in enumerate(zip(waiting,selected)):
            if progress:progress({'phase':'Preparing matched C','finished':index,'total':len(waiting),'accepted':0})
            if prepared is None:
                skipped.append({'function':row['name'],'reason':reason});continue
            profile=compiler_for(cfg,row['vram'], row)
            candidate,private_header,entry_only=prepared
            # build.py compiles a file as its name says; `check`, like the app, also tries C++ for what isn't C.
            cpp=getattr(prepared,'language','c')=='c++'
            if cpp and relative.endswith('.c'):
                if target.exists():
                    skipped.append({'function':row['name'],'reason':f'This match now compiles only as C++, and the repository has {relative}. Its source was kept.'});continue
                relative=relative[:-2]+'.cpp'
                target=inside(stage,relative)
                if target.exists():
                    skipped.append({'function':row['name'],'reason':f'Preserved the existing {relative}.'});continue
            if entry_only and 'def normalize_entry(' not in script:
                skipped.append({'function':row['name'],'reason':'This exact candidate needs verified-entry extraction. Update the exported build.py before syncing non-contiguous constant pools.'});continue
            context=source_text(toolchains.source_prelude(toolchains.get(profile['toolchain']),candidate+'\n'+private_header)+private_header,row['name'],fn['name'])
            header='include/decompdecomp_sync_'+hashlib.sha256(context.encode()).hexdigest()[:20]+'.h'
            source=source_text(candidate,row['name'],fn['name'])
            source=re.sub(r'(?m)^([ \t]*#[ \t]*include[ \t]*)"context\.h"',lambda m,header=header:m[1]+'"'+Path(header).name+'"',source)
            rendered=f'#include "{Path(header).name}"\n#line 1 "func.c"\n'+source+'\n'
            if target.exists() and target.read_text(encoding='utf-8')==rendered:
                continue
            existing_header=inside(stage,header)
            if existing_header.exists() and existing_header.read_text(encoding='utf-8')!=context:
                skipped.append({'function':row['name'],'reason':'Preserved manual edits to a sync header. Rename the edited header or restore its original contents before updating this source.'})
                continue
            old_source=target.read_bytes() if target.exists() else None
            inside(stage,header).parent.mkdir(parents=True,exist_ok=True);inside(stage,header).write_text(context,encoding='utf-8')
            target.parent.mkdir(parents=True,exist_ok=True);target.write_text(rendered,encoding='utf-8')
            if cpp or fn['name'] in moved:  # (build.py only finds a .c file by itself, in its segment's folder)
                entries[fn['name'],fn['vram'],fn.get('rom')]['c']=relative
            # A build.py that looks up each source's function also reads that function's own compiler profile.
            scoped=fn.get('rom') is not None and re.search(r'\bfunction_of\b',script) is not None
            profile_key=function_compiler_key(fn)
            old_profile=trial.get('function_compilers',{}).get(profile_key)
            added=None
            if scoped:
                trial.setdefault('function_compilers',{})[profile_key]={**profile,'vram':fn['vram'],'function':fn['name']}
            else:
                added={**profile,'start':row['vram'],'end':row['vram']+1}
                trial.setdefault('compiler_ranges',[]).insert(0,added)
            checking[fn['name']]=(row,relative,header,old_source,
                {'path':relative,'function':dict(fn),'range':added,'profile_key':profile_key if scoped else None,
                 'old_profile':old_profile,'app_name':row['name']})
    for symbol in store.all('SELECT name,address FROM symbols WHERE project_id=?',proj['id']):
        trial['symbols'].setdefault(symbol['name'],symbol['address'])
    for symbol in store.all('SELECT name,vram FROM functions WHERE project_id=?',proj['id']):
        trial['symbols'].setdefault(symbol['name'],symbol['vram'])
    # Every candidate's file and compiler are in place at once: each is checked by itself, and the rejected ones
    # are then taken out again.
    manifest_path.write_text(json.dumps(trial,indent=1)+'\n',encoding='utf-8')
    rejected=[]
    for index,(name,code,text) in enumerate(_checks(stage,list(checking),log)):
        if progress:progress({'phase':'Checking matched C','finished':index,'total':len(checking),'accepted':len(accepted)})
        row,relative,header,_,rollback=checking[name]
        crash=_crash(text) if code else ''
        if crash:crashes.append(crash)
        else:completed=True
        if stop_if_broken and not completed and len(crashes)>=BROKEN_CHECKS:
            break
        if code:
            rejected.append(name)
            skipped.append({'function':row['name'],'reason':text[-1200:]});log(row['name']+': kept the repository version; standalone check failed.');continue
        rollbacks[name]=rollback
        files.update((relative,header));accepted.append(row['name'])
        old=moved.get(name)
        if old and old!=relative and old in owned and digest(inside(root,old))==owned[old]:
            # its file before it was filed: the sync wrote it and nobody edited it, so it goes (a move in Git)
            inside(stage,old).unlink(missing_ok=True)
            files.add(old);rollback['moved_from']=old
    if rejected and not (stop_if_broken and crashes and not completed):
        before_retry=set(rejected)
        _retry_with_proven_mappings(stage, manifest_path, rejected, checking, skipped, files, accepted, rollbacks, log)
        for name in before_retry-set(rejected):  # (accepted now: moved like the others)
            _,relative,_,_,rollback=checking[name]
            old=moved.get(name)
            if old and old!=relative and old in owned and digest(inside(root,old))==owned[old]:
                inside(stage,old).unlink(missing_ok=True)
                files.add(old);rollback['moved_from']=old
    if stop_if_broken and crashes and not completed:
        raise NetworkError('The repository’s `build.py check` stopped with an error instead of checking any function: '
                           f'{crashes[-1][:500]} Update build.py and export_entry.py together from a current export. '
                           'No files were changed.')
    manifest=json.loads(manifest_path.read_text(encoding='utf-8')) if accepted else json.loads(before)
    for name in rejected:
        _,relative,_,old_source,rollback=checking[name]
        if old_source is None:inside(stage,relative).unlink()
        else:inside(stage,relative).write_bytes(old_source)
        if accepted:repository_sync_build.remove(manifest,rollback)
    manifest_path.write_bytes((json.dumps(manifest,indent=1)+'\n').encode() if accepted else before)
    return manifest,owned,files,accepted,skipped,rollbacks


def _build_path(path):
    """A path the build sync owns or reads, as opposed to the app's own progress save, which it keeps writing. The
    save also updates the summary in the root README.md (save_readme._update_root), which the sync never writes."""
    return path not in ('progress', 'README.md') and not path.startswith('progress/')


def run(net, slug, folder, log=print, *, commit_push=False, automatic=False):
    """Stage, verify and publish commit-ready source additions; preserve the live checkout on failure.

    `automatic` (auto_repository_sync, after automatic match commits): progress/ and the root README.md's summary
    are the app's live save, which it keeps writing, so they neither block the sync nor are part of its commit. The verified build files are committed locally and never pushed; the ByteMatch report waits on the local
    report branch for the next push. An existing report can also be refreshed without new matches."""
    store = net.project_store(slug)
    root=checkout(folder, clean=False)
    # progress/ and the root README.md are the app's live save, which it keeps writing: they never block a sync,
    # automatic or by hand, or "Update build files" failed on every click while helpers worked (the panel says
    # app-saved progress can be committed). Other edits in the checkout still block it.
    blocking = lambda paths: any(_build_path(p) for p in paths)
    saving = commit_push and not automatic  # this run rewrites progress/ itself and commits it
    # User-started: queue for the repository like a push instead of failing while an automatic commit holds it.
    check = getattr(log, 'check_cancel', None) or (lambda: None)
    label = 'Syncing verified matches into the build' if automatic else 'Syncing saved progress'
    with repository_operations.push(root, slug, log, check, label=label, background=automatic) as output:
        log = output
        proj=net.project_row(slug)
        if not net.is_rom(proj):
            raise NetworkError('This project already works in its checkout. Commit its source there; no export sync is needed.')
        root=checkout(folder, clean=False)
        if progress_checkout(net, slug, root):
            from . import repository_progress
            return repository_progress.run(net, slug, root, log, commit_push=commit_push)
        keep_existing(root, blocking, log)
        checkout(root, blocking=blocking)
        head=git(root,'rev-parse','HEAD')
        upstream = None
        if commit_push and not automatic:
            upstream = repository_git.prepare(root, log)
        if not (root/'build.json').is_file() or not (root/'build.py').is_file():
            raise NetworkError('Choose an existing decompdecomp build.json/build.py export checkout. No files were changed.')
        baseline={p: digest(inside(root,p)) for p in filter(None,git(root,'ls-files','-z').decode().split('\0'))
                  if saving or _build_path(p)}
        bytematch_report=None
        with tempfile.TemporaryDirectory(prefix='decomp-repository-sync-') as temp:
            stage=Path(temp);log('Copying checkout into a private verification folder…');copy_checkout(root,stage,live=lambda name:not _build_path(name))
            from . import build_tools
            upgraded=build_tools.upgrade(root,stage,command,log)
            upgraded_manifest=(stage/'build.json').read_bytes() if upgraded else None
            manifest,owned,files,accepted,skipped,rollbacks=integrate(net,proj,root,stage,log,stop_if_broken=automatic,parallel=True)
            if accepted:
                manifest=repository_sync_build.verify(stage,root,manifest,files,accepted,skipped,rollbacks,command,inside,log)
                repository_sync_build.remove_unused_headers(stage,files)
                if accepted:
                    files.add('build.json')
                    build_tools.refresh(stage,log)
                    update_objdiff(stage,manifest);files.update({'objdiff.json'} if (stage/'objdiff.json').exists() else set())
                    if bytematch.write_workflow(stage,manifest,slug):files.add(bytematch.WORKFLOW_PATH)
                    bytematch_report=bytematch.generate_report(
                        stage, command, log, install=automatic, verified_manifest=manifest,
                        sdk_entries=bytematch.verified_sdk_entries(store, proj, net),
                        functions=bytematch.app_functions(store, proj),
                    )
            if upgraded:
                if not accepted:  # (a rejected match may have left symbols behind)
                    inside(stage,'build.json').write_bytes(upgraded_manifest)
                files.update(upgraded)
            if not accepted and (stage/'objdiff.json').is_file() and bytematch.managed_workflow(stage):
                workflow_changed = bytematch.write_workflow(stage, manifest, slug)
                has_report = repository_git.git(root, 'rev-parse', '--verify', '--quiet',
                                                'refs/heads/' + bytematch.REPORT_BRANCH, missing=True)
            else:
                workflow_changed, has_report = False, True
            if workflow_changed or not has_report or (not accepted and bytematch.stale(root, manifest)):
                # First reports and format upgrades also need a verified build.
                log('Verifying the complete repository build before refreshing the ByteMatch report…')
                code, text = command(stage, [hostenv.console_python(), 'build.py'], log)
                if code:
                    raise NetworkError('Full repository build failed. The checkout was not changed.\n'+text)
                repository_sync_build.verify_image(stage, manifest, inside)
                bytematch_report = bytematch.generate_report(
                    stage, command, log, install=automatic, verified_manifest=manifest,
                    sdk_entries=bytematch.verified_sdk_entries(store, proj, net),
                    functions=bytematch.app_functions(store, proj),
                )
                if bytematch_report is not None:
                    files.add(bytematch.WORKFLOW_PATH)
            if bytematch_report is not None and bytematch.write_workflow(stage, manifest, slug, report=bytematch_report):
                files.add(bytematch.WORKFLOW_PATH)
            if automatic and not accepted and not upgraded and bytematch_report is None:
                log('No new verified matches to add to the build.')
                return {'folder':str(root),'accepted':[],'skipped':skipped,'changes':'','verified_build':False,
                        'committed':None}
            for name in files:
                if name.startswith('src/'):
                    if inside(stage,name).is_file():owned[name]=digest(inside(stage,name))
                    else:owned.pop(name,None)  # (a filed function's file before it moved)
            previous=json.loads((stage/STATE).read_text(encoding='utf-8')) if (stage/STATE).exists() else {}
            report={'format':1,'owned':owned,'accepted':sorted(set(previous.get('accepted',[])+accepted)),'skipped':skipped,
                    'verified_build':bool(accepted) or previous.get('verified_build',False),'matched_app':store.one("SELECT COUNT(*) n FROM functions WHERE project_id=? AND status='matched'",proj['id'])['n']}
            if build_tools.current(stage):report[build_tools.RECORD]=build_tools.hashes(stage)
            elif previous.get(build_tools.RECORD):report[build_tools.RECORD]=previous[build_tools.RECORD]
            # A sync by hand that changed nothing must not leave the checkout dirty with only its list of rejections:
            # nobody would commit that, and it stopped the next pull.
            if commit_push or not only_notes_differ(previous, report):
                (stage/STATE).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');files.add(STATE)
            if commit_push and not automatic:
                from . import saves
                log('Saving all portable progress, including drafts, notes and compiler settings…')
                destination = inside(stage, 'progress')
                snapshot, _ = saves._render(net, slug, destination, chosen=True)
                if (destination/'README.md').is_file():
                    snapshot['README.md'] = (destination/'README.md').read_text(encoding='utf-8')
                previous_save = saves._read_owned(inside(root, 'progress'))
                saves._publish(destination, snapshot, previous_save, chosen=True)
                files.update('progress/' + name for name in snapshot.keys() | previous_save.keys())
                # The save also rewrote the progress cards and the root README's summary (save_readme.update). Left
                # out of the commit, the live copies the app keeps current stayed uncommitted after every push.
                from . import save_readme
                files.update(name for name in ('README.md', *('progress/' + card for card in save_readme.CARDS))
                             if inside(stage, name).is_file())
            # Recheck before writing: never overwrite work made while the long build ran.
            checkout(root, blocking=blocking)
            if saving:
                # The fresh save replaces the app's own progress files, untracked ones included.
                for name in files:
                    if not _build_path(name):baseline.setdefault(name,digest(inside(root,name)))
            if git(root,'rev-parse','HEAD')!=head or any(digest(inside(root,p))!=v for p,v in baseline.items()):
                raise NetworkError('The checkout changed during verification. Retry after its edits finish.')
            progress=getattr(log,'progress',None)
            if progress:progress({'phase':'Publishing verified changes','finished':0,'total':1})
            publish(root,stage,files,baseline,log)
        if not automatic or net.cfg(net.project_row(slug)).get('repository_sync_folder') != str(root):
            net._update_cfg(slug,lambda cfg:cfg.update(repository_sync_folder=str(root)))
        if automatic:
            count = len(accepted)
            title = (f'Add {count} verified match{"es" * (count != 1)} to the build' if count else
                     'Refresh verified ByteMatch progress' if bytematch_report is not None else
                     'Update to the standalone build')
            commit = repository_git.commit_files(
                root, files, log, title + '\n\n'
                'Synced by decompdecomp after automatic match commits; every function passed `build.py check` and '
                'the whole image rebuilt identically.'
                + ('\n' + build_tools.UPGRADED if upgraded else ''))
            if bytematch_report is not None:
                bytematch.store_report_branch(root, bytematch_report, log)
            log(f'{title}: commit {commit[:12]}.')
            return {'folder':str(root),'accepted':accepted,'skipped':skipped,'changes':'','verified_build':True,
                    'committed':commit}
        changed=git(root,'status','--short','--untracked-files=all').decode()
        log('Sync complete. Review and commit these files:\n'+changed if changed else
            'Sync complete. No files in the checkout changed.')
        result = {'folder':str(root),'accepted':accepted,'skipped':skipped,'changes':changed,'verified_build':bool(accepted)}
        if commit_push:
            if bytematch_report is not None:
                bytematch.push_report_branch(root, bytematch_report, upstream, log)
            result.update(repository_git.finish(root, files, upstream, log))
        return result


def update_objdiff(stage, manifest):
    """Refresh existing unit metadata from the successfully linked source selections."""
    path=stage/'objdiff.json'
    if not path.exists():return
    data=json.loads(path.read_text(encoding='utf-8'));functions={f"{f['seg']}/{f['name']}":f for f in manifest['functions']}
    for unit in data.get('units',[]):
        fn=functions.get(unit.get('name'))
        if not fn:continue
        source=fn.get('c') or f"src/{fn['seg']}/{fn['name']}.c"
        if inside(stage,source).is_file():
            unit.setdefault('metadata',{}).update(complete=True,source_path=source)
            unit['base_path']='build/'+str(Path(source).with_suffix('.o')).replace('\\','/')
    path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def publish(root,stage,files,baseline,log,*,progress=None):
    """Publish owned files atomically and roll back earlier writes if another destination changed."""
    backups={};written=[]
    try:
        for done, name in enumerate(sorted(files)):
            if progress is not None:progress(done, len(files))
            check=getattr(log,'check_cancel',None)
            if check:check()
            target=inside(root,name)
            expected=baseline.get(name)
            if digest(target)!=expected:
                raise NetworkError('A sync destination changed during publication. Its edits were preserved.')
            backups[name]=target.read_bytes() if target.exists() else None
            target.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as temp:
                source = inside(stage,name)
                if source.exists():temp.write(source.read_bytes())
                temporary=Path(temp.name)
            if source.exists():os.replace(temporary,target)
            else:
                temporary.unlink();target.unlink(missing_ok=True)
            written.append(name)
    except BaseException:
        for name in reversed(written):
            target=inside(root,name)
            if digest(target)!=digest(inside(stage,name)):continue
            if backups[name] is None:target.unlink()
            else:target.write_bytes(backups[name])
        raise
