"""Moved to `decomprepair.permuter_dependencies`, the standalone repair library; this name stays for the rest of the app
(both names are one module, so a patch through either is seen by both)."""

import sys

from decomprepair import permuter_dependencies

# A thread importing this name while another still runs this file gets this module object: it reads the library's.
__getattr__ = permuter_dependencies.__getattribute__
sys.modules[__name__] = permuter_dependencies
