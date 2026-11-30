"""Cancellable cleanup of disposable generated split trees."""

import errno
import shutil
import time


def clear_generated(folder, log):
    """Wait for a disposable generated tree to stop changing before resplitting it."""
    waiting = False
    while True:
        if hasattr(log, 'check_cancel'):
            log.check_cancel()
        try:
            shutil.rmtree(folder)
            return
        except FileNotFoundError:
            return
        except OSError as error:
            if error.errno != errno.ENOTEMPTY:
                raise
            if not waiting:
                log('Waiting for generated files to settle before splitting again.')
                waiting = True
            time.sleep(.1)


