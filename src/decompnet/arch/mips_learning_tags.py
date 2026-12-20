"""What a MIPS function's assembly is made of, in the words the matching evidence uses (Arch.learning_tags).

The brief's "Recorded evidence that may apply" section (app/learnings_relevance.py) ranks docs/learnings entries for
one function. Its instructions alone match entries that name them (`trunc.w.s`, `dsra32`), but many entries say what
the code does instead ("the loop", "a jump table", "a u8 field"). This reads those shapes from the disassembly and
gives each the words an entry would use for it: {label: [terms]}, and each notable instruction (not one of COMMON)
as a shape of its own, labelled in backticks. Terms are lowercase; app/learnings_relevance.py
matches a plain word as a whole word and anything else as a substring."""
import re

LINE = re.compile(r"^\s*(?:/\*.*?\*/\s*)?([a-z][a-z0-9.]*)\s*(.*)$")
LABEL = re.compile(r"^\s*(\.?L[0-9A-Fa-f_]+|[A-Za-z_.$][\w.$]*):")
BRANCH_TARGET = re.compile(r"(\.?L[0-9A-Fa-f_]+)\s*$")
BRANCH = re.compile(r"^b(?:eq|ne|gez|gtz|lez|ltz|eqz|nez|c1[ft])l?$|^b$")
NARROW = {"lb", "lbu", "lh", "lhu", "sb", "sh"}
WIDE = {"ld", "sd", "dsll", "dsrl", "dsra", "dsll32", "dsrl32", "dsra32", "daddu", "dsubu", "daddiu", "dmult",
        "dmultu", "ddiv", "ddivu", "dsllv", "dsrlv", "dsrav"}
CONVERT = re.compile(r"^(?:cvt|trunc|round|floor|ceil)\.")

TERMS = {
    "loop": ["loop", "induction", "strength reduc", "for (", "while (", "do {"],
    "switch": ["switch", "jump table", "jtbl", "case "],
    "float": ["float", "f32", "single precision", "fpu"],
    "double": ["double", "f64"],
    "float conversion": ["cvt.", "trunc.w", "conversion", "convert"],
    "64-bit": ["long long", "s64", "u64", "64-bit", "doubleword"],
    "narrow": ["u8", "s8", "u16", "s16", "halfword", "byte", "char", "short", "lbu", "lhu", "andi"],
    "division": ["division", "divide", "divisor", "modulo", "remainder", "mfhi", "mflo", "magic"],
    "leaf": ["leaf"],
    "indirect call": ["function pointer", "jalr", "callback", "indirect call"],
    "recursion": ["recurs"],
    "copy": ["struct copy", "record copy", "word copy", "memcpy", "grouped cop"],
}
# Instructions nearly every function has, or that a shape above already stands for: naming them says nothing about
# which evidence applies (every entry quotes `jr`, `lw` and `nop`). Any other instruction is notable: `trunc.w.s`,
# `dsra32`, `mflo`, `cfc1`, and the entries that name it are about code like this.
COMMON = {"addiu", "addu", "subu", "lw", "sw", "lui", "jr", "jal", "j", "b", "nop", "beq", "bne", "beqz", "bnez", "move",
          "or", "ori", "and", "andi", "xor", "xori", "nor", "sll", "srl", "sra", "sllv", "srlv", "srav", "slt", "slti",
          "sltu", "sltiu", "li", "la", "negu", "not", "bgez", "bltz", "blez", "bgtz", "beql", "bnel", "beqzl", "bnezl",
          "bgezl", "bltzl", "blezl", "bgtzl", "lb", "lbu", "lh", "lhu", "sb", "sh", "lwc1", "swc1", "mtc1", "mfc1",
          "ldc1", "sdc1", "mov.s", "mov.d", "jalr", "lwl", "lwr", "swl", "swr", "addi", "sub", "add"}


def _instructions(asm):
    """[(mnemonic, operands, label or None for the label just before it)] of splat/spimdisasm-style text."""
    out, label = [], None
    for raw in (asm or "").splitlines():
        line = raw.split("#", 1)[0]
        if line.strip().startswith(("glabel", "endlabel", "dlabel", ".")) and not LABEL.match(line):
            continue
        if found := LABEL.match(line):
            label = found[1]
            continue
        found = LINE.match(line)
        if not found:
            continue
        out.append((found[1], found[2].strip(), label))
        label = None
    return out


def read(asm, name=None):
    """{label: terms} for the shapes `asm` (one function's disassembly) shows."""
    ops = _instructions(asm)
    if not ops:
        return {}
    mnemonics = [op for op, _, _ in ops]
    seen = set(mnemonics)
    labels = {label: index for index, (_, _, label) in enumerate(ops) if label}
    found = set()
    for index, (op, operands, _) in enumerate(ops):
        if BRANCH.match(op) and (target := BRANCH_TARGET.search(operands)) and labels.get(target[1], index + 1) <= index:
            found.add("loop")
        if op == "jr" and "$ra" not in operands and "ra" != operands.strip("$ "):
            found.add("switch")
        if op in ("jalr",):
            found.add("indirect call")
        if op in ("jal",) and name and operands.strip() == name:
            found.add("recursion")
        if CONVERT.match(op):
            found.add("float conversion")
    if any(op.endswith(".s") or op in ("lwc1", "swc1", "mtc1", "mfc1") for op in seen):
        found.add("float")
    if any(op.endswith(".d") for op in seen):
        found.add("double")
    if seen & WIDE:
        found.add("64-bit")
    if seen & NARROW:
        found.add("narrow")
    if seen & {"div", "divu", "ddiv", "ddivu"} or ("mfhi" in seen and seen & {"mult", "multu"}):
        found.add("division")
    if not seen & {"jal", "jalr"}:
        found.add("leaf")
    loads = 0
    for op in mnemonics:  # four or more loads in a row, then a store: a record copied word by word
        if op in ("lw", "lwc1"):
            loads += 1
        elif op in ("sw", "swc1") and loads >= 4:
            found.add("copy")
            break
        else:
            loads = 0
    shapes = {label: TERMS[label] for label in sorted(found)}
    shapes.update({f"`{op}`": [op] for op in sorted(seen - COMMON)})
    return shapes
