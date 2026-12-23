"""Warm proposal workers forked from one process, instead of a fresh interpreter for each.

The Deep Permuter's lanes each keep their own proposal workers (deep_proposals.Pool), and close one after a minute idle.
Most requests now go to the Rust lane process (rust_generate.py), so a lane asks a worker for something about once a
minute: in a pass with 128 lanes the median worker answered one request in its 60 seconds and 966 were started in 15
minutes. Each start spent about a second of processor importing the repair library (draft_repairs lists every declared
repair's families and checks its native code), 60% of all the workers' processor; the requests themselves took 8%.

So the app starts one zygote: an interpreter that imports all that once (deep_proposal_worker.warm) and then forks a
worker for each request to start one. A lane gets the zygote's socket in DECOMP_PROPOSAL_ZYGOTE and sends it the three
ends of the new worker's stdin, stdout and stderr (SCM_RIGHTS); the zygote answers with the forked worker's pid. The
worker speaks the same protocol on the same pipes as a started one, so deep_proposals.Worker reads it the same way.

Where it can't be used, a worker is started as before: Windows (no fork), Linux with systemd (each worker has its own
memory cap there, limits.capped, which a forked one would not), `DECOMP_PROPOSAL_FORK=0`, or a zygote that isn't
answering yet or has stopped. The zygote ends when the process that started it does (its stdin closes).
"""
import json
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

ENV = 'DECOMP_PROPOSAL_ZYGOTE'
_lock = threading.Lock()
_owned = None  # (process, socket path) of the zygote this process started


def enabled():
    if os.name == 'nt' or not hasattr(os, 'fork') or not hasattr(socket, 'send_fds'):
        return False
    if os.environ.get('DECOMP_PROPOSAL_FORK', '1').strip().lower() in ('0', 'off', 'false', 'no'):
        return False
    from .. import limits
    return limits._systemd_run() is None  # (a forked worker would escape the per-worker memory cap)


def address():
    """The zygote's socket path for this process's workers (and the lanes it starts), starting one if this process owns
    none; None where workers are started instead. Doesn't wait for the zygote to be ready: until it is, spawn() says no."""
    given = os.environ.get(ENV)
    if given:
        return given
    if os.environ.get('DECOMP_PROPOSAL_WORKER') or not enabled():
        return None
    global _owned
    with _lock:
        if _owned is not None and _owned[0].poll() is None:
            return _owned[1]
        from . import process_names
        folder = tempfile.mkdtemp(prefix='dd-pz-')
        path = os.path.join(folder, 's')
        if len(path.encode()) > 96:  # (macOS: a socket path, with '.new', is at most 104 bytes)
            os.rmdir(folder)
            folder = tempfile.mkdtemp(prefix='dd-pz-', dir='/tmp')
            path = os.path.join(folder, 's')
        process = subprocess.Popen([process_names.python('deep-proposals'), '-m', 'decompnet.app.proposal_zygote', path],
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   env={**os.environ, 'DECOMP_PROPOSAL_WORKER': '1'}, start_new_session=True)
        from . import deep_memory
        deep_memory.watch(process)
        _owned = (process, path)
        return path


class Forked:
    """A forked worker, shaped like the subprocess.Popen deep_proposals.Worker otherwise holds. The zygote reaps its
    children, so the exit status is unknown (`exit_unknown`): poll() only says whether it is still there."""
    exit_unknown = True

    def __init__(self, pid, stdin, stdout, stderr):
        self.pid, self.stdin, self.stdout, self.stderr = pid, stdin, stdout, stderr
        self.returncode = None

    def poll(self):
        if self.returncode is None:
            try:
                os.kill(self.pid, 0)
            except ProcessLookupError:
                self.returncode = 0
            except PermissionError:
                self.returncode = 0  # (the pid is someone else's now)
        return self.returncode

    def wait(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if end is not None and time.monotonic() >= end:
                raise subprocess.TimeoutExpired('proposal worker', timeout)
            time.sleep(.02)
        return self.returncode

    def send_signal(self, number):
        if self.poll() is None:
            try:
                os.kill(self.pid, number)
            except (ProcessLookupError, PermissionError):
                pass

    def terminate(self):
        self.send_signal(signal.SIGTERM)

    def kill(self):
        self.send_signal(signal.SIGKILL)


def spawn(env):
    """A warm worker forked by the zygote with `env` added to its environment, or None (start one instead)."""
    path = address()
    if not path:
        return None
    ends = []
    try:
        stdin_r, stdin_w = os.pipe()
        ends += [stdin_r, stdin_w]
        stdout_r, stdout_w = os.pipe()
        ends += [stdout_r, stdout_w]
        stderr_r, stderr_w = os.pipe()
        ends += [stderr_r, stderr_w]
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(10)
            connection.connect(path)
            socket.send_fds(connection, [json.dumps(env).encode()], [stdin_r, stdout_w, stderr_w])
            answer = b''
            while not answer.endswith(b'\n'):
                part = connection.recv(64)
                if not part:
                    break
                answer += part
        pid = int(answer)
    except (OSError, ValueError):
        for end in ends:
            try:
                os.close(end)
            except OSError:
                pass
        return None
    for end in (stdin_r, stdout_w, stderr_w):
        os.close(end)
    return Forked(pid, os.fdopen(stdin_w, 'wb'), os.fdopen(stdout_r, 'rb'), os.fdopen(stderr_r, 'rb'))


def _child(fds, env):
    """(In the forked worker.) Take the requester's pipes as stdin, stdout and stderr and serve requests."""
    code = 0
    try:
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        os.setsid()  # (its own group, as a started worker has: Worker.close stops the group)
        for number, fd in enumerate(fds):
            os.dup2(fd, number)
        for fd in fds:
            os.close(fd)
        os.environ.update(env)
        from . import deep_proposal_worker
        deep_proposal_worker.main()
    except SystemExit as stop:
        code = stop.code if isinstance(stop.code, int) else 1
    except BaseException:  # noqa: BLE001 (say why on its stderr, then end without returning into the zygote's loop)
        import traceback
        traceback.print_exc()
        code = 1
    finally:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        os._exit(code)


def serve(path):
    owner = os.dup(0)  # EOF here: the process that started the zygote has ended
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)  # (fd 0 is a worker's request pipe once forked; the zygote never reads sys.stdin)
    os.close(devnull)
    from . import deep_proposal_worker
    deep_proposal_worker.warm()
    if threading.active_count() > 1:  # forking a process with other threads can copy a held lock: start workers instead
        sys.exit('proposal zygote: warm-up started a thread, so workers are started instead of forked')
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)  # (the kernel reaps the workers)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path + '.new')
    listener.listen(64)
    os.rename(path + '.new', path)  # (requesters see the socket only once it accepts)
    try:
        while True:
            ready, _, _ = select.select([listener, owner], [], [])
            if owner in ready and not os.read(owner, 4096):
                return
            if listener not in ready:
                continue
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(10)
                try:
                    message, fds, _, _ = socket.recv_fds(connection, 1 << 16, 3)
                except OSError:
                    continue
                if len(fds) != 3:
                    for fd in fds:
                        os.close(fd)
                    continue
                try:
                    env = {str(k): str(v) for k, v in json.loads(message).items()}
                except (ValueError, AttributeError):
                    env = None
                pid = os.fork() if env is not None else -1
                if pid == 0:
                    listener.close()
                    connection.close()
                    os.close(owner)
                    _child(fds, env)
                for fd in fds:
                    os.close(fd)
                if pid > 0:
                    try:
                        connection.sendall(b'%d\n' % pid)
                    except OSError:
                        os.kill(pid, signal.SIGKILL)
    finally:
        listener.close()
        for name in (path, path + '.new'):
            try:
                os.unlink(name)
            except OSError:
                pass
        try:
            os.rmdir(os.path.dirname(path))
        except OSError:
            pass


if __name__ == '__main__':
    serve(sys.argv[1])
