"""Cheap, read-only inventory of app work; controls delegate to each worker's existing safe stop path."""
import os
import threading
import time

from ..network import NetworkError
from . import native_library, rt64_autobuild, workers
from .thread_activity import Sampler


def _duration(seconds):
    return f'{seconds//60}m {seconds%60:02d}s' if seconds >= 60 else f'{seconds}s'


class Monitor:
    def __init__(self, net, jobs, manager):
        self.net, self.jobs, self.manager = net, jobs, manager
        self._sample = None
        self.thread_sampler = Sampler()
        self._lock = threading.Lock()

    def snapshot(self):
        now = time.monotonic()
        cpu = sum(os.times()[:2])
        with self._lock:
            previous = self._sample
            # Repeated requests share a sample, rather than measuring near-zero intervals.
            if previous is None or now-previous[0] >= 1:
                percent = None if previous is None else max(0, 100*(cpu-previous[1])/(now-previous[0]))
                self._sample = (now, cpu, percent)
            percent = self._sample[2]
        rows = []
        def add(kind, key, title, state, project='', detail='', stoppable=True):
            rows.append(dict(kind=kind, key=str(key), title=title, state=state, project=project,
                             detail=str(detail or ''), stoppable=stoppable, cpu_percent=None))
        if compiling := native_library.compiler.snapshot():
            add('native', 'library', 'Compiling the repair library', compiling['state'], detail=compiling['detail'])
        if library := native_library.repair_library.snapshot():  # (cargo runs to its end: there is nothing to stop)
            add('native', 'repair-library', 'Building the Rust repair library', library['state'], detail=library['detail'], stoppable=False)
        if building := rt64_autobuild.build.snapshot():
            add('native', 'rt64', 'Building the RT64 adapter', building['state'], detail=building['detail'])
        startup = getattr(self.net, 'startup', None)
        startup_tasks = startup.snapshot() if startup is not None else []
        for task in startup_tasks:
            add('startup', task['key'], task['title'], task['state'], task['project'], task['detail'])
        autosave = getattr(self.net, 'autosave', None)
        autosaves = autosave.snapshot() if autosave is not None else []
        for task in autosaves:
            add('autosave', task['key'], 'Project autosave', task['state'], task['key'],
                'Automatic checks paused; explicit saves and judging still verify files.'
                if task['state'] == 'paused' else ('Pausing at the next safe checkpoint; saved work is kept.'
                if task['state'] == 'pausing' else task['detail']))
        with self.jobs._lock:
            for jid, job in list(self.jobs.jobs.items()):
                if job['state'] != 'running':
                    continue
                progress = job.get('progress') or {}
                stopping = self.jobs.cancel_events.get(jid)
                add('job', jid, job['kind'], 'stopping' if stopping and stopping.is_set() else 'running',
                    project=progress.get('slug') or job.get('activity_project') or '', detail=progress.get('phase') or 'Working; stop takes effect at the next cancellation checkpoint.')
        for attr, label in [('drafter','Machine drafts'), ('permuter','Background permuter'), ('twins','Identical-function reuse')]:
            component = getattr(self.net, attr, None)
            for slug, state in list(getattr(component, 'jobs', {}).items()):
                if state.state in ('running', 'update_wait'):
                    stopping = getattr(state, 'stop', None)
                    add(attr, slug, label, 'stopping' if stopping and stopping.is_set() else state.state, slug,
                        getattr(state, 'current', '') or 'Waiting or processing queued functions')
        for slug, state in list(self.net.autopilots.items()):
            if state.get('state') in ('running','update_wait'):
                add('autopilot',slug,'Autopilot','stopping' if state['stop'].is_set() else state['state'],slug,state.get('phase',''))
        for sid, session in list(self.manager.sessions.items()):
            if session.state in ('starting','working','waiting','stopping'):
                add('agent',sid,session.label,session.state,session.slug,session.why)
        with self.net.progress.activity_lock:
            activity = list(self.net.progress.activity.items())
        for slug, state in activity:
            if not state.get('paused'):
                add('verification',slug,'Saved-file verification','running',slug,state.get('phase',''),False)
        for attr, label in [('rooms','Hosted room'),('links','Room connection')]:
            for slug in list(getattr(self.net, attr, {})):
                add('service',f'{attr}:{slug}',label,'service',slug,'Managed in Decompile together',False)
        for attr, label in [('rangechecks','Compiler range checks'),('filecompilers','File compiler checks')]:
            component = getattr(self.net, attr, None)
            for slug in list(getattr(component, '_draining', set())):
                add('service',f'{attr}:{slug}',label,'queued or running',slug,'Automatic evidence checks; managed in project settings',False)
        for surveys, label in [(getattr(self.net,'surveys',{}),'Compiler survey'),
                               (getattr(getattr(self.net,'filecompilers',None),'surveys',{}),'File compiler survey')]:
            for slug, state in list(surveys.items()):
                if state.get('state') == 'running':
                    add('service',f'survey:{label}:{slug}',label,'running',slug,'No safe stop available for this automatic check',False)
        from . import repository_operations
        # Who holds each Git repository and who waits for it: commits and pushes queue instead of failing.
        for repo in repository_operations.snapshot():
            name = repo['repository']
            if holder := repo['holder']:
                add('repository', 'holder:'+name, 'Repository: '+holder['operation'], 'running', holder['project'],
                    f"{name} · {holder['phase']} · {_duration(holder['elapsed_seconds'])}", False)
            for item in repo['queued']:
                count = f" · {item['requests']} identical requests" if item['requests'] > 1 else ''
                add('repository', f"queued:{name}:{item['project']}:{item['operation']}", 'Repository queue: '+item['operation'],
                    'queued', item['project'], f"{name} · #{item['position']} in line · waiting {_duration(item['wait_seconds'])}{count}"
                    ' · Stop it from its own panel', False)
        from . import lane_status, process_names
        # A `rust-deep-lanes-<owner>` process serves every project of the process that started it, so its name can't say
        # which game it searches for: one row per project it is searching now, with the pid to find it in `ps`.
        for lane in lane_status.snapshot(lane_status.folder(self.net)):
            shown = process_names.name('rust', 'deep-lanes', lane['owner'])
            for slug, functions in sorted(lane['projects'].items()):
                named = ', '.join(sorted(f for f in functions if f)[:5]) + (' …' if len(functions) > 5 else '')
                add('rust-lanes', f"{lane['pid']}:{slug}", 'Rust search process', 'running', slug,
                    f"{shown} · pid {lane['pid']} · {len(functions)} search{'es' if len(functions) != 1 else ''}"
                    + (f': {named}' if named else '') + ' · Stop it from the project’s permuter controls', False)
        from . import purpose_work
        rows.extend(purpose_work.snapshot())
        thread_details = self.thread_sampler.snapshot()
        for row in rows:
            if row['kind'] == 'purpose':
                for thread in thread_details:
                    if thread['native_id'] in row['thread_ids']:
                        thread['role'] = row['title']
                        thread['purpose'] = 'Dedicated to '+row['title']+('. Project: '+row['project'] if row['project'] else '')+'.'
        claimed = set()
        for row in rows:
            kind, key = row['kind'], row['key']
            ids, names = [], []
            if kind == 'purpose':
                ids = row['thread_ids']
            elif kind == 'startup':
                ids = [next((t['thread_id'] for t in startup_tasks if t['key'] == key), None)]
            elif kind == 'autosave':
                ids = [next((t['thread_id'] for t in autosaves if t['key'] == key), None)]
            elif kind == 'job':
                job = self.jobs.jobs.get(key, {})
                ids = [job.get('thread_id')]
            elif kind == 'agent':
                thread = getattr(self.manager.sessions.get(key), 'thread', None)
                ids = [getattr(thread, 'native_id', None)]
            elif kind in ('drafter','permuter','twins','autopilot'):
                names = [f"{'drafts' if kind == 'drafter' else kind}-{key}"]
            elif kind == 'service' and key.startswith('links:'):
                slug = key.partition(':')[2]
                names = [f'link-{slug}', f'room-heartbeat-{slug}']
            # Named controllers have one thread per project. Ambiguous names stay separate.
            for name in names:
                matches = [t for t in thread_details if t['name'] == name]
                if len(matches) == 1:
                    ids.append(matches[0]['native_id'])
            row['thread_ids'] = [t['native_id'] for t in thread_details
                                 if t['native_id'] is not None and t['native_id'] in ids and t['native_id'] not in claimed]
            claimed.update(row['thread_ids'])
        threads = [t['name'] for t in thread_details]
        from ..ui_diagnostics import snapshot
        return dict(slow_operations=snapshot(),items=rows, cpu_percent=percent, cores=os.cpu_count() or 1, threads=threads, thread_details=thread_details,
                    workers=workers.WORKERS, default_workers=workers.default_workers(),
                    cpu_note='App Python process only; 100% means one CPU core. Compiler subprocesses and the window are excluded. Purpose-owned worker groups report their active threads; idle server and library threads remain read only.')

    def stop(self, kind, key):
        if kind == 'purpose':
            from . import purpose_work
            purpose_work.stop(key)
        elif kind == 'native':
            (rt64_autobuild.build if key == 'rt64' else native_library.compiler).stop()
        elif kind == 'startup':
            startup = getattr(self.net, 'startup', None)
            if startup is None or not startup.cancel(key):
                raise NetworkError('This startup task has already finished. Refresh the list.')
        elif kind == 'autosave':
            if getattr(self.net, 'autosave', None) is None:
                raise NetworkError('Project autosave is not available. Refresh the list.')
            self.net.autosave.pause(key)
        elif kind == 'job':
            if not self.jobs.cancel(key):
                raise NetworkError('This job has already finished. Refresh the list.')
        elif kind in ('drafter','permuter','twins'):
            component = getattr(self.net, kind)
            if key not in component.jobs:
                raise NetworkError('This background worker no longer exists. Refresh the list.')
            component.stop(key)
        elif kind == 'autopilot':
            self.net.stop_autopilot(key)
        elif kind == 'agent':
            if key not in self.manager.sessions:
                raise NetworkError('This agent has already stopped. Refresh the list.')
            self.manager.stop(key)
        else:
            raise NetworkError('This service cannot be stopped here. Use its project controls.')
        return {'requested':True}

    def resume(self, kind, key):
        if kind != 'autosave' or getattr(self.net, 'autosave', None) is None:
            raise NetworkError('This worker cannot be resumed here. Refresh the list.')
        self.net.autosave.pause(key, False)
        return {'requested':True}
