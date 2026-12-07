"""The N64 renderer's test kit, now `decompnet.consoles.n64.render_kit` (the Porting tab runs it too):
this name is that module, so `from tests.n64_render_kit import ...` keeps working."""

import sys

from decompnet.consoles.n64 import render_kit

sys.modules[__name__] = render_kit
