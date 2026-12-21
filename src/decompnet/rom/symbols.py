"""The app's symbol table, `repairs/owned/symbols.py`: this name stays for the rest of the app (both names are one module, so
a patch through either is seen by both). It is the app's own copy on both repair backends: the library's last Python
release still has the original, which knows nothing of a project's overlay segments."""

import sys

from ..repairs.owned import symbols

# A thread importing this name while another still runs this file gets this module object: it reads the real one's.
__getattr__ = symbols.__getattribute__
sys.modules[__name__] = symbols
