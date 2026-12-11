"""IDO 7.1's C++ driver (NCC) is an N64 per-function profile: a C++ game's float multiply keeps its source order."""
import capstone
import pytest

from decompnet import toolchains
from decompnet.compiler import compile_source
from decompnet.consoles.n64 import N64
from decompnet.elfobj import extract_function
from decompnet.project import compiler_config

# A flight game's function (IDO 7.1, built as C++): `200 - 200 * *p + 3.5` after a call that sets `p`. cfe puts the
# indirect load first in the multiply (`mul.s $f8, $f6, $f0`); NCC keeps the source order (`mul.s $f8, $f0, $f6`),
# which no C spelling of the same expression reproduced.
SOURCE = """
#ifdef __cplusplus
extern "C" {
#endif
int setter(float **out);
float probe(void)
{
    float *p;
    float v;
    v = 0.0f;
    if (setter(&p)) {
        v = 200.0f - 200.0f * *p + 3.5f;
    }
    return v;
}
#ifdef __cplusplus
}
#endif
"""


def test_ncc_is_an_n64_profile_for_explicit_use():
    compiler = next(c for c in N64.compilers if c.id == "ido-7.1-ncc")
    assert not compiler.automatic  # chosen per function by a trial, never in the routine comparisons
    spec = toolchains.get("ido-7.1-ncc")
    assert spec.platform == "N64" and spec.arch == "mips"


def _multiply(tid, tmp_path):
    cfg = compiler_config(tmp_path / tid, {"compiler": {"toolchain": tid}})
    result = compile_source(cfg, "", SOURCE)
    assert result.ok, result.log
    code = extract_function(result.obj, "probe").code
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_BIG_ENDIAN)
    insns = list(md.disasm(code, 0))
    loaded = next(i.op_str.split(",")[0] for i in insns if i.mnemonic == "lwc1" and "($sp)" not in i.op_str)
    mul = next(i for i in insns if i.mnemonic == "mul.s")
    return mul.op_str.split(", ")[1:], "$" + loaded.lstrip("$")


def test_ncc_keeps_the_multiply_source_order_cfe_reorders(tmp_path):
    if toolchains.installed("ido-7.1") is None:
        pytest.skip("needs IDO 7.1 installed (proprietary: accepted in Setup)")
    (c_first, _), c_load = _multiply("ido-7.1", tmp_path)
    (ncc_first, ncc_second), ncc_load = _multiply("ido-7.1-ncc", tmp_path)
    assert c_first == c_load  # cfe: the indirect load first
    assert ncc_second == ncc_load and ncc_first != ncc_load  # NCC: the constant first, as written


def test_ncc_mangled_single_definition_passes_bundle_recheck(tmp_path):
    """Plain C++ (no extern \"C\") under ido-7.1-ncc leaves a mangled .mdebug entry beside the
    unmangled .symtab entry; _single_definition must treat both as the same function."""
    from decompnet.rom.export import _single_definition

    if toolchains.installed("ido-7.1") is None:
        pytest.skip("needs IDO 7.1 installed (proprietary: accepted in Setup)")
    cfg = compiler_config(tmp_path / "ncc-mangled", {"compiler": {"toolchain": "ido-7.1-ncc"}})
    result = compile_source(cfg, "", "int probe(int a, float b) { return a + (int)b; }\n")
    assert result.ok, result.log
    assert _single_definition(result.obj, "probe")
    assert not _single_definition(result.obj, "other")
