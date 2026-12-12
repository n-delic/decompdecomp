"""Keep actionable compiler errors and private compiler logs; never put reference logs in exports."""
import logging
import os
import re
import stat
import tempfile
import time
from pathlib import Path

from ..writer_gate import WriterGate

LOG_MAX_AGE = 30 * 24 * 60 * 60
LOG_MAX_BYTES = 50 << 20
_TRUNCATED = b"\n[Compiler output truncated. Middle omitted.]\n"
_log = logging.getLogger(__name__)


def _prune_logs(target, new_size):
    cutoff = time.time() - LOG_MAX_AGE
    retained = []
    total = new_size
    for path in target.parent.iterdir():
        if path == target or not re.fullmatch(r"[0-9]+\.log", path.name):
            continue
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                continue
            if info.st_mtime < cutoff:
                path.unlink()
                continue
        except FileNotFoundError:
            continue
        retained.append((info.st_mtime_ns, path, info.st_size))
        total += info.st_size

    for _, path, size in sorted(retained):
        if total <= LOG_MAX_BYTES:
            break
        path.unlink(missing_ok=True)
        total -= size


def _save_log(target, output):
    data = output.encode("utf-8", errors="replace")
    truncated = len(data) > LOG_MAX_BYTES
    if truncated:
        room = LOG_MAX_BYTES - len(_TRUNCATED)
        head = room // 2
        tail = room - head
        # Drop partial UTF-8 characters at the cut points.
        data = (
            data[:head].decode("utf-8", errors="ignore").encode("utf-8")
            + _TRUNCATED
            + data[-tail:].decode("utf-8", errors="ignore").encode("utf-8")
        )

    # Worker processes share this cache. Keep replacement and eviction in the
    # same critical section so one worker cannot evict another's fresh write.
    with WriterGate(target.parent / "retention").hold():
        stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(data)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        try:
            _prune_logs(target, len(data))
        except OSError as error:
            _log.warning("Couldn't clean up source preparation compiler logs: %s", error)
    return truncated


def compile_error(net, fn, output):
    output=str(output)
    lines=output.splitlines()
    first=next((i for i,line in enumerate(lines) if re.search(r'\b(?:fatal\s+)?error\b',line,re.I)),0)
    summary='\n'.join(lines[first:first+5])[:1000] or 'No compiler diagnostic was returned.'
    workspace=getattr(net,'workspace',None)
    if workspace:
        try:
            folder=Path(workspace)/'.decomp'/'logs'/'source-preparation'
            folder.mkdir(parents=True,exist_ok=True,mode=0o700)
            target=folder/f'{int(fn["id"])}.log'
            truncated = _save_log(target, output)
            label = 'Compiler log excerpt' if truncated else 'Full compiler log'
            summary += f'\n{label}: {target}'
        except OSError:
            summary+='\nThe full compiler log could not be saved.'
    return summary


def allocations(source, rows):
    """Only a sole differing immediate near a recognized allocation call supports this advisory."""
    if not re.search(r'\bsizeof\s*\(',source):return []
    rows=rows or [];changed=[(i,r) for i,r in enumerate(rows) if len(r)!=3 or r[0]!=' ']
    if len(changed)!=1:return []
    i,row=changed[0]
    if len(row)!=3:return []
    pattern=r'addiu\s+(\$\w+),\s*\$zero,\s*(0x[0-9a-fA-F]+|[0-9]+)'
    a=re.fullmatch(pattern,row[1]);b=re.fullmatch(pattern,row[2])
    if not a or not b or a[1]!=b[1]:return []
    target,candidate=int(a[2],0),int(b[2],0)
    if not (0<target<16*1024*1024 and 0<candidate<16*1024*1024) or target==candidate:return []
    if not any(re.fullmatch(r'(?:jal|bl|call)\s+(?:alHeapDBAlloc|malloc|calloc)',r[1].strip())
               for r in rows[i+1:i+13] if len(r)==3):return []
    return [f'Only an immediate near an allocation differs: target {target}, candidate {candidate}. '
            'Check the allocation extent against sizeof in the reference context and the target argument setup. '
            'This does not establish a missing field or padding; preserve observed field offsets and rejudge any repair.']
