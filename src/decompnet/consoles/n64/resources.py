"""Moved to `decompassets.n64.resources`, the standalone asset library
(RetroReversing/decomp-assets); this name stays for the rest of the app
(both names are one module, so a patch through either is seen by both)."""

import sys

from decompassets.n64 import resources

# A thread importing this name while another still runs this file gets this module object: it reads the library's.
__getattr__ = resources.__getattribute__
sys.modules[__name__] = resources
