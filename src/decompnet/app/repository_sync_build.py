"""Verify complete exported builds, retaining candidates only if the assembled image is unchanged."""
import hashlib
import json
import re
from pathlib import Path

from .. import hostenv
from ..network import NetworkError

CACHED_BUILD = '''import build
from pathlib import Path
original=build.build_objects
def cached(todo):
    original([item for item in todo if item[0]!='c' or not (build.ROOT/item[2]).is_file()
              or (build.ROOT/item[2]).stat().st_mtime < (build.ROOT/item[1]).stat().st_mtime])
build.build_objects=cached
raise SystemExit(0 if build.build() else 1)
'''


def _identity(fn):
    return fn['name'],fn['vram'],fn.get('rom')


def remove(manifest, failed):
    """Take a rejected addition's entry and compiler out of the build again."""
    original=failed['function']
    manifest['functions']=[original if _identity(f)==_identity(original) else f for f in manifest['functions']]
    for index,value in enumerate(manifest.get('compiler_ranges',[])):
        if value==failed['range']:
            manifest['compiler_ranges'].pop(index);break
    if failed.get('profile_key') is not None:
        profiles=manifest.setdefault('function_compilers',{})
        if failed.get('old_profile') is None:profiles.pop(failed['profile_key'],None)
        else:profiles[failed['profile_key']]=failed['old_profile']


def _unlinkable(text, rollbacks):
    """The additions whose objects the linker's errors name."""
    if not re.search(r'^error: \S.*\bld\b.* exited with ', text, re.M):
        return []
    objects = set(re.findall(r'\bbuild/(src/[^\s:()]+)\.o\b', text))
    return [name for name, value in rollbacks.items() if str(Path(value['path']).with_suffix('')) in objects]


def _link_alone(stage, names, rollbacks):
    """Build these additions as matching-only entries: their own verified link, with no relocation or name left for
    the whole game's. Those that already are, or that this build.py can't, are returned."""
    if 'def normalize_entry(' not in (stage/'build.py').read_text(encoding='utf-8'):
        return names
    path=stage/'build.json'
    manifest=json.loads(path.read_text(encoding='utf-8'))
    wanted={_identity(rollbacks[name]['function']):name for name in names}
    changed=set()
    for fn in manifest['functions']:
        name=wanted.get(_identity(fn))
        if name is not None and not fn.get('entry_only'):
            fn.update(entry_only=True,own={})
            changed.add(name)
            # (a retry keeps newer objects, and this one has to be made again)
            (stage/'build'/Path(rollbacks[name]['path']).with_suffix('.o')).unlink(missing_ok=True)
    if changed:
        path.write_text(json.dumps(manifest,indent=1)+'\n',encoding='utf-8')
    return [name for name in names if name not in changed]


def unlinkable_sources(text):
    """The C files whose objects the linker's errors name, whoever added them."""
    if not re.search(r'^error: \S.*\bld\b.* exited with ', text, re.M):
        return set()
    return {path + '.c' for path in re.findall(r'\bbuild/(src/[^\s:()]+)\.o\b', text)}


def link_sources_alone(stage, sources):
    """Build the functions compiled from these C files as matching-only entries, like `_link_alone`, for matches that
    are already in the build (an incoming match from another computer, not one this sync adds). Returns those
    changed."""
    if not sources or 'def normalize_entry(' not in (stage/'build.py').read_text(encoding='utf-8'):
        return set()
    path=stage/'build.json'
    manifest=json.loads(path.read_text(encoding='utf-8'))
    changed=set()
    for fn in manifest['functions']:
        if fn.get('c') in sources and not fn.get('entry_only'):
            fn.update(entry_only=True,own={})
            changed.add(fn['c'])
            (stage/'build'/Path(fn['c']).with_suffix('.o')).unlink(missing_ok=True)
    if changed:
        path.write_text(json.dumps(manifest,indent=1)+'\n',encoding='utf-8')
    return changed


def verify_image(stage, manifest, inside):
    original=manifest.get('cartridge',{}).get('image',manifest['image'])
    output=inside(stage,manifest['output']).read_bytes()
    expected=manifest.get('cartridge',{}).get('sha1',manifest['sha1'])
    if hashlib.sha1(output).hexdigest()!=expected or output!=inside(stage,original).read_bytes():
        raise NetworkError('The rebuilt image differs from the original. The checkout was not changed.')


def verify(stage, root, manifest, files, accepted, skipped, rollbacks, command, inside, log):
    """A reported failing addition can revert independently; unrelated failures leave the whole checkout alone."""
    retry=False
    while accepted:
        progress=getattr(log,'progress',None)
        if progress:progress({'phase':'Verifying complete build','finished':0,'total':1})
        log('Verifying the complete repository build; this may take several minutes…')
        script=(stage/'build.py').read_text(encoding='utf-8')
        cached=retry and 'def build_objects(' in script and 'def build(' in script
        argv=[hostenv.console_python(),'-c',CACHED_BUILD] if cached else [hostenv.console_python(),'build.py']
        code,text=command(stage,argv,log)
        if not code:
            verify_image(stage, manifest, inside)
            return manifest
        hit=re.search(r'in or after ([^);\n]+)',text)
        failed=rollbacks.pop(hit[1],None) if hit else None
        reason='Individual check passed, but the full rebuilt image differed.'
        if not failed and (hit:=re.search(r'^error: compiling (\S+) failed:',text,re.M)):
            failed=rollbacks.pop(next((name for name,value in rollbacks.items() if value['path']==hit[1]),None),None)
            reason='Individual check passed, but its file did not compile in the full build.'
        if not failed and (unlinkable:=_unlinkable(text,rollbacks)):
            remaining=_link_alone(stage,unlinkable,rollbacks)
            if len(remaining)<len(unlinkable):
                manifest=json.loads((stage/'build.json').read_text(encoding='utf-8'))
                log(f'{len(unlinkable)-len(remaining)} function(s) could not be linked with the whole game: '
                    'building them as matching-only entries instead.')
                retry=True
                continue
            failed=rollbacks.pop(remaining[0])
            reason='Individual check passed, but it could not be linked in the full build.'
        if not failed:
            raise NetworkError('Full repository build failed. The checkout was not changed.\n'+text)
        relative=failed['path'];target=inside(stage,relative);old=inside(root,relative)
        if old.is_file():target.write_bytes(old.read_bytes())
        else:target.unlink(missing_ok=True)
        manifest=json.loads((stage/'build.json').read_text(encoding='utf-8'))
        remove(manifest,failed)
        (stage/'build.json').write_text(json.dumps(manifest,indent=1)+'\n',encoding='utf-8')
        files.discard(relative);accepted.remove(failed['app_name'])
        if (moved:=failed.get('moved_from')):  # filed in a folder: its file stays where it was
            if inside(root,moved).is_file():inside(stage,moved).write_bytes(inside(root,moved).read_bytes())
            files.discard(moved)
        skipped.append({'function':failed['app_name'],'reason':reason+' Repository source retained. '+text[-800:]})
        log(failed['app_name']+': full-build verification rejected the addition; retrying the remaining candidates.')
        retry=True
    # No additions survived. Keep only the review report; the original checkout remains the checkpoint.
    files.clear()
    return json.loads((root/'build.json').read_text(encoding='utf-8'))


def remove_unused_headers(stage, files):
    """Do not publish a generated header when every candidate using it was rejected."""
    # (a filed function's old file is listed to be removed, and is gone: repository_sync.integrate)
    sources=[(stage/name).read_text(encoding='utf-8') for name in files if name.startswith('src/') and (stage/name).is_file()]
    for name in list(files):
        if name.startswith('include/') and not any('"'+Path(name).name+'"' in source for source in sources):
            files.remove(name)
