"""Moved to `decomprepair.mips_hazards`, the standalone repair library; this name stays for the rest of the app
(both names are one module, so a patch through either is seen by both)."""

import sys

from decomprepair import mips_hazards

# A thread importing this name while another still runs this file gets this module object: it reads the library's.
__getattr__ = mips_hazards.__getattribute__
sys.modules[__name__] = mips_hazards
