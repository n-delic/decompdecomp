"""A look-alike donor that touches memory differently from the target is refused before its C is tried."""
import pytest

from decompnet import similarity
from decompnet.app import donor_shape

HI16, LO16 = 5, 6


def words(*values):
    return b"".join(v.to_bytes(4, "big") for v in values)


# a scan of a global pointer table: loads only, one global address (lui/addiu)
SCAN = words(0x3C0E0000, 0x25CE0000, 0x8DC20000, 0x10400007, 0x00000000, 0x8C580000, 0x8F190000,
             0x1499FFFA, 0x25CE0004, 0x03E00008, 0x00000000)
# an unlink through a pointer: stores, no global
UNLINK = words(0x8C820000, 0x8C830004, 0x10600002, 0x00000000, 0xAC620000, 0x10400002, 0x00000000,
               0xAC430004, 0x03E00008, 0xAC800000)
SCAN_RELOCS = [(0, HI16, 0x80100000), (4, LO16, 0x80100000)]


def ops(code):
    return similarity.mips_mnemonics(code, True)


def test_donor_that_stores_where_the_target_only_loads_is_refused():
    why = donor_shape.conflict("mips", ops(UNLINK), [], ops(SCAN), SCAN_RELOCS)
    assert why and "stores" in why


def test_donor_without_a_data_address_is_refused_when_the_target_names_one():
    loads = words(0x8C820000, 0x8C830004, 0x03E00008, 0x00000000)
    assert donor_shape.conflict("mips", ops(loads), [], ops(SCAN), SCAN_RELOCS) == \
        "the target names a data address and the donor names none"


def test_real_twins_pass():
    assert donor_shape.conflict("mips", ops(SCAN), SCAN_RELOCS, ops(SCAN), [(0, HI16, 0x80200000), (4, LO16, 0x80200000)]) is None
    assert donor_shape.conflict("mips", ops(UNLINK), [], ops(UNLINK), []) is None


@pytest.mark.parametrize("arch", ["ppc", "x86", "arm", "unknown"])
def test_a_processor_without_a_reader_never_refuses(arch):
    assert donor_shape.conflict(arch, ["a"], [], ["b"], [(0, HI16, 1)]) is None
