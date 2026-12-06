"""Whether a look-alike donor touches memory the way the target does, before its C is tried (#twin-gate).

Instruction-mix similarity (similarity.rank) can rate a function that unlinks a list entry through a pointer as close
to one that scans a global table with loads only: no rewrite turns one into the other, and its draft stayed at the
score of a different function. Both are told apart by two facts every compiler keeps: whether the code stores to memory
and whether it names a data address. Only clear mismatches count (stores on one side and none on the other, a data
address on one side and none on the other), so real twins, which share both, pass. The processor reads the facts
(`Arch.access_shape`); one without a reader never refuses."""
from ..arch import get as arch_for


def conflict(arch_id: str, ops_a, relocs_a, ops_b, relocs_b) -> str | None:
    """Why donor `a` cannot become target `b`, or None. `ops_*`: mnemonics, `relocs_*`: (offset, type, address)."""
    read = arch_for(arch_id).access_shape
    if read is None or not ops_a or not ops_b:
        return None
    (stores_a, data_a), (stores_b, data_b) = read(ops_a, relocs_a), read(ops_b, relocs_b)
    if bool(stores_a) != bool(stores_b):
        return f"the donor {'stores' if stores_a else 'never stores'} to memory and the target {'never does' if stores_a else 'does'}"
    # one way only: a donor may name data the target builds another way (aligned runs rename those), but a target that
    # names a global its donor never touches has nothing to take the name from
    if data_b and not data_a:
        return "the target names a data address and the donor names none"
    return None
