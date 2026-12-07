"""The N64 renderer's self-test picture, now `decompnet.consoles.n64.render_selftest` (the Porting tab runs it too):
this name is that module, so `from tests.n64_render_selftest import ...` keeps working."""

import sys

from decompnet.consoles.n64 import render_selftest

sys.modules[__name__] = render_selftest
