"""Shared connection and durable project queue for the command-line batch runners."""
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False
    return True


def _remembered_homes():
    """The project directories the app has remembered (Settings' data directory history), both editions."""
    try:
        from decompnet import toolchains
        folder = toolchains.data_dir()
    except Exception:  # run without the app's environment: only the default homes are known
        return []
    homes = []
    for name in ('RetroReversing-directories.json', 'RetroReversing-directories-dev.json'):
        try:
            homes += json.loads((folder / name).read_text(encoding='utf-8')).get('directories') or []
        except (OSError, ValueError, AttributeError):
            pass
    return [Path(h) for h in homes if isinstance(h, str)]


def running_homes(candidates=None):
    """Homes whose server.json names a process that is still alive, in candidate order."""
    if candidates is None:
        candidates = [Path.home() / 'Decomp-RetroReversing', Path.home() / 'Decomp-RetroReversing-dev', *_remembered_homes()]
    found = []
    for home in candidates:
        home = Path(home).expanduser().resolve()
        try:
            info = json.loads((home / '.decomp' / 'server.json').read_text())
        except (OSError, ValueError):
            continue
        if isinstance(info, dict) and _alive(info.get('pid')) and home not in found:
            found.append(home)
    return found


def default_home(candidates=None):
    """--home's default: DECOMP_HOME, else the one app that is running.

    The runners used to default to the installed app's home and, with only a development copy running, waited forever
    for an app that would never answer there.
    """
    if os.environ.get('DECOMP_HOME'):
        return Path(os.environ['DECOMP_HOME']).expanduser()
    homes = running_homes(candidates)
    if len(homes) == 1:
        return homes[0]
    if not homes:
        raise SystemExit('No decompdecomp app is running. Start it, or name its data home with --home.')
    raise SystemExit('Several decompdecomp apps are running; choose one with --home:\n' + '\n'.join(f'  {h}' for h in homes))


class Reconnected(Exception):
    """The request may have reached the app; inspect the project before trying again."""


REQUEST_SECONDS = 60  # one request's wait before the app counts as busy (a loaded app answered in 60-120 s)


def _timed_out(error):
    """A request the app took too long to answer: it is running, only busy."""
    return isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError)


class App:
    def __init__(self, home, interval=5):
        self.home = Path(home).expanduser().resolve()
        self.interval = interval
        self.info = None

    def request(self, path, body=None):
        """The app's answer. While the app is away (refused, restarting) this waits for it and raises Reconnected once
        it is back, since a restart ends what was running. A slow answer is not a restart: a read is asked again, and
        a POST raises Reconnected so its caller looks at what the app did with it rather than repeating it."""
        disconnected = busy = False
        while True:
            try:
                info = json.loads((self.home / '.decomp' / 'server.json').read_text())
                port = info['port']
                changed = self.info is not None and info != self.info
                check = disconnected or changed
                request = urllib.request.Request(
                    f'http://127.0.0.1:{port}{"/api/projects?brief=1" if check else path}',
                    data=json.dumps(body).encode() if body is not None and not check else None,
                    headers={'User-Agent': f"decompdecomp-window/{info['secret']}", 'X-Decomp': '1',
                             'Content-Type': 'application/json'},
                )
                with urllib.request.urlopen(request, timeout=REQUEST_SECONDS) as response:
                    result = json.load(response)
                self.info = info
                if check:
                    print('App reconnected; checking the current project.', flush=True)
                    raise Reconnected
                if busy:
                    print('App answered again.', flush=True)
                return result
            except urllib.error.HTTPError as error:
                try:
                    detail = json.loads(error.read()).get('error', str(error))
                except (ValueError, AttributeError):
                    detail = str(error)
                if error.code not in (401, 403, 502, 503, 504) and 'shutting down' not in str(detail).lower():
                    raise RuntimeError(detail) from error
            except (OSError, ValueError, KeyError) as error:
                if _timed_out(error) and not disconnected:
                    if not busy:
                        print(f'App is busy (no answer in {REQUEST_SECONDS} s); still waiting.', flush=True)
                        busy = True
                    if body is not None:
                        raise Reconnected from None  # it may have acted on the POST: the caller checks
                    continue
            if not disconnected:
                print('App disconnected or restarting; waiting for it to return.', flush=True)
                disconnected = True
            time.sleep(self.interval)

    def read(self, path):
        while True:
            try:
                return self.request(path)
            except Reconnected:
                continue


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(state, stream, indent=2)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def queue(path, projects, selected):
    """Keep the initial order even if the app changes its recent-project ordering."""
    slugs = [p['slug'] for p in projects if not selected or p['slug'] in selected]
    missing = set(selected or ()) - {p['slug'] for p in projects}
    if missing:
        raise RuntimeError('Unknown projects: ' + ', '.join(sorted(missing)))
    selection = sorted(selected or [])
    if path.exists():
        state = json.loads(path.read_text())
        if state.get('remaining') and state.get('selection') != selection:
            raise RuntimeError(f'{path} contains a different project selection. Finish it or use another --progress-file.')
        if state.get('remaining'):
            return state
    state = {'selection': selection, 'remaining': slugs}
    save(path, state)
    return state


def finish_project(path, state):
    state['remaining'].pop(0)
    save(path, state)
