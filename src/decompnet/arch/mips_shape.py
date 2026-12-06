"""What a MIPS function does with memory, read from its mnemonics and relocations: how many stores it makes and how
many data addresses it builds (a HI16 relocation, the `lui` of a lui/addiu or lui/lw pair that names a global).

A look-alike donor's C can only become the target's when the two touch memory the same way: a donor that stores
through a pointer and never names a global cannot be turned into a function that only loads from one, however close
their instruction mix is (app/donor_shape.py, which reads this through `Arch.access_shape`)."""

R_MIPS_HI16 = 5  # as rom/match.py: the relocation type of the high half of an address

_STORES = frozenset({'sb', 'sh', 'sw', 'sd', 'swl', 'swr', 'sdl', 'sdr', 'sc', 'scd', 'swc1', 'swc2', 'sdc1', 'sdc2'})


def access_shape(ops, relocs) -> tuple[int, int]:
    """(stores, data addresses) of a function: `ops` its mnemonics, `relocs` its (offset, type, address) rows."""
    return sum(1 for op in ops if op in _STORES), sum(1 for _, kind, _ in relocs if kind == R_MIPS_HI16)
