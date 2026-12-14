"""Own the optional compiler RAM workspace for one app process, never its saved work."""
import atexit
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


class Workspace:
    def __init__(self):
        self.device = None
        self.path = None
        self.error = ''

    @staticmethod
    def run(*args):
        return subprocess.run(args, check=True, capture_output=True, timeout=30).stdout

    def start(self, enabled, logger):
        # An explicit path (including the old launcher) belongs to its caller.
        if not enabled or os.environ.get('DECOMP_COMPILER_TMPDIR'):
            return
        try:
            if sys.platform == 'darwin':
                # New macOS versions provide RAM image attachment through diskutil.
                try:
                    self.run('diskutil', 'image', 'attach', '--help')
                except (OSError, subprocess.SubprocessError):
                    raw = self.run('hdiutil', 'attach', '-nomount', '-plist', 'ram://2097152')
                else:
                    raw = self.run('diskutil', 'image', 'attach', '--noMount', '--plist', 'ram://2097152')
                attached = plistlib.loads(raw)
                device = attached['system-entities'][0]['dev-entry']
                if not re.fullmatch(r'/dev/disk[0-9]+', device):
                    raise ValueError('The RAM disk returned an unexpected device name.')
                info = plistlib.loads(self.run('diskutil', 'info', '-plist', device))
                if (info.get('VirtualOrPhysical') != 'Virtual' or info.get('BusProtocol') != 'Disk Image'
                        or info.get('TotalSize') != 1073741824):
                    raise ValueError('The RAM disk identity could not be verified.')
                self.device = device
                volume = f'decompdecomp-ram-{os.getpid()}'
                self.run('diskutil', 'eraseVolume', 'HFS+', volume, device)
                info = plistlib.loads(self.run('diskutil', 'info', '-plist', device))
                mount = Path(info['MountPoint'])
                if mount != Path('/Volumes') / volume or not mount.is_dir():
                    raise ValueError('The RAM disk mount could not be verified.')
                self.path = mount / 'compiler'
                self.path.mkdir(mode=0o700)
            elif sys.platform.startswith('linux'):
                if self.run('stat', '-f', '-c', '%T', '/dev/shm').strip() != b'tmpfs':
                    raise ValueError('/dev/shm must be mounted as tmpfs.')
                self.path = Path(tempfile.mkdtemp(prefix='decompdecomp-compiler.', dir='/dev/shm'))
            else:
                raise ValueError('Automatic compiler RAM disks support macOS and Linux.')
            os.environ['DECOMP_COMPILER_TMPDIR'] = str(self.path)
            atexit.register(self.close)
            logger.info('Compiler RAM workspace: %s', self.path)
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
            self.error = f'Compiler RAM disk unavailable; using normal compiler scratch. {error}'
            logger.warning('%s', self.error)
            self.close()

    def close(self):
        """Called after workers stop, and before exec so a restart creates its own disk."""
        if self.path and os.environ.get('DECOMP_COMPILER_TMPDIR') == str(self.path):
            os.environ.pop('DECOMP_COMPILER_TMPDIR', None)
        try:
            if self.device:
                self.run('diskutil', 'eject', self.device)
            elif self.path:
                shutil.rmtree(self.path)
        except (OSError, subprocess.SubprocessError):
            return  # Do not interrupt saving or shutdown; atexit can retry.
        self.device = self.path = None
