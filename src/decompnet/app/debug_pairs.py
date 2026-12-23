"""Source variants that pay off only together with `-g`, judged as pairs by the compiler preflight.

Old GCC's debug line entries change what the assembler schedules and pads, so some functions are exact only with `-g`
AND a source change, and neither alone looks closer (all KMC GCC 2.7.2 N64 functions):

- a zeroing function whose saved C kept a `do { } while (0)`: 60 fenced with or without -g, 100 opened, 0 opened with -g;
- a float leaf missing a `nop` before a `mul.s`: 200 with -g as written, 0 with one particular line layout;
- a sound updater declaring a value it never returned: 100 with -g alone, 160 as `void` alone, 0 both;
- a vector normalise: 160, and 200 with -g, so -g was dropped; with its load temporaries inlined too it is exact.

A search that keeps only what scores better never tries the second half, and a repair rule cannot change flags. So the
pairs are made here, at most MAX_PAIRS per saved C, whether or not `-g` helps the C as it is; the rewrites themselves are
decomprepair's. ROM mode only, as the preflight is: an imported project's flags are its build's own, and the
compilers of the project-mode consoles have no such effect of -g. The opened fences and the `void` child are always worth their one or two compiles; the families that
move code about lines are tried only where the target's assembly shows a mark of `-g` (`wants_g`), or a matched
function near it has -g in its profile (`_near_g`: a delay slot left empty after a `bnez` shows nothing by itself)."""
import itertools
import logging
import re

log = logging.getLogger("decompdecomp")

VOID_RULE = 'rule:valueless_return_void'
# What the target's `-g` marks call for, run on the saved C. The library's first ones gate themselves further.
LIBRARY = ('debug_nop_line_layout', 'rule:debug_statement_run_line_join', 'ido_same_line_block_collapse',
           'rule:condition_field_pointer_local_before_if',
           # `x = a * b / c` as `x = a * b; x /= c`: a `nop` before the `mul.s` that only -g and the split give together
           'compound_operand_split')
PACKAGE = ('reload_temp_inline', 'join_tail_arm_inline', 'debug_assembler_layout')
PER_FAMILY = 8
MAX_PAIRS = 32
_INSTRUCTION = re.compile(r'^[ \t]*(?:/\*.*?\*/[ \t]*)?([a-z][a-z0-9.]*)(?:[ \t]+([^\n#]*))?$', re.M)
_FLOAT_REGISTER = re.compile(r'\$f\w+')


def wants_g(asm) -> bool:
    """Whether the target shows what `-g` leaves behind: a `nop` in front of a floating multiply that does not follow one
    (the assembler's after a line entry), a stack release with the return's delay slot left empty after it, a store left
    in front of a jump whose own slot is empty, or a `nop` after an `mtc1` whose register the next instruction doesn't
    compute with (a float literal's load: a 332-instruction function had one after nearly every one, and its draft went
    from 2040 to 480 with -g; where the next instruction computes with it, builds without -g have the nop as often).

    Counted over the matched KMC GCC functions of three N64 games (1,594 built with -g, 2,376 without): the `mtc1` mark is
    in 364 of the first and 87 of the second, the store in 59 and 27. A mark is a reason to spend compiles, not a proof."""
    code = [(name, (args or '').replace(' ', '')) for name, args in _INSTRUCTION.findall(asm or '')
            if name not in ('glabel', 'endlabel', 'nonmatching', 'jlabel', 'dlabel', 'alabel')]
    for (first, a), (second, _), (third, _) in zip(code, code[1:], code[2:]):
        if second == 'nop' and third.startswith('mul.') and not first.startswith('mul'):
            return True
        if first == 'addiu' and a.startswith('$sp,$sp,') and second == 'jr' and third == 'nop':
            return True
        if first in ('sb', 'sh', 'sw', 'swc1') and second in ('j', 'b') and third == 'nop':
            return True
    for (first, a), (second, _), (reader, read) in zip(code, code[1:], [*code[2:], ('', '')]):
        if first == 'mtc1' and second == 'nop' and ',' in a:
            # (`$fv0f` is the other half of the double `$fv0`: a compare of the double reads both)
            loaded = a.split(',')[1].rstrip('f')
            if reader in ('swc1', 'sdc1') or loaded not in {name.rstrip('f') for name in _FLOAT_REGISTER.findall(read)}:
                return True
    return False


def debug_flags(net, own) -> list[str] | None:
    """`own`'s flags with `-g`, where that is a debug-line switch that changes the code (old GCC): None under it
    already, for IDO (its -g is an optimisation level: app/neighbour_levels.py) and for every other family."""
    if not hasattr(net, 'debug_flag_variants') or str(own['toolchain']).startswith('ido'):
        return None
    flags = own['flags'].split() if isinstance(own['flags'], str) else list(own['flags'])
    debug = [*(flag for flag in flags if flag not in ('-g', '-g0', '-g1', '-g2', '-g3')), '-g']
    return debug if debug != flags and debug in [list(v) for v in net.debug_flag_variants(own['toolchain'], flags)] else None


def _near_g(net, proj, fn, own):
    try:
        from .profile_hypotheses import neighbours
        return any('-g' in flags for flags in neighbours(net, proj, fn, own))
    except Exception as error:  # noqa: BLE001 - one signal of two: without it the assembly's marks still count
        log.debug("debug pairs: no neighbour profiles: %s", error)
        return False


def _library(module, context):
    """The pinned Rust library's children, or [] where it isn't built or predates the module."""
    try:
        from ..repairs import _registry
        return [source for _, source in _registry.run_json(module, context)]
    except Exception as error:  # noqa: BLE001 - one more text to judge: without it the pass goes on as before
        log.debug("debug pairs: %s not run: %s", module, error)
        return []


def _package(module, context):
    """The installed library's children, for the families that declare nothing to the registry."""
    try:
        import importlib
        variants = importlib.import_module('decompnet.repairs.' + module).variants
        names = ('flags', 'header', 'arch') if module == 'debug_assembler_layout' else ()
        return [source for _, source in variants(context['source'], context['name'], *(context[name] for name in names))]
    except Exception as error:  # noqa: BLE001 - as above
        log.debug("debug pairs: %s not run: %s", module, error)
        return []


def probes(net, proj, fn, own, header) -> list[tuple[list[str], str]]:
    """[(flags, source)] to judge for `fn`'s saved C, or [] for a compiler whose `-g` is not a debug-line switch."""
    source = dict(fn).get('best_source')
    if not source or not hasattr(net, 'debug_flag_variants'):
        return []
    flags = list(own['flags'])
    variants = [list(item) for item in net.debug_flag_variants(own['toolchain'], flags)]
    debug = [*(flag for flag in flags if flag not in ('-g', '-g0', '-g1', '-g2', '-g3')), '-g']
    if debug not in variants and debug != flags:
        return []  # (IDO's -g is an optimisation level, and other families have no such variants)
    from .profile_probe import plain_form
    out = []
    if plain := plain_form(source, fn['name'], header):
        out += [(item, plain) for item in variants if item != flags]
    if dict(proj).get('arch') == 'mips':
        context = {'source': source, 'name': fn['name'], 'header': header, 'arch': 'mips',
                   'asm': dict(fn).get('asm') or '', 'flags': debug}
        if debug != flags:  # (under its own -g the ordinary repair lanes already try the rule)
            out += [(debug, child) for child in _library(VOID_RULE, context)]
        if wants_g(context['asm']) or _near_g(net, proj, fn, own):
            found = [_library(module, context)[:PER_FAMILY] for module in LIBRARY]
            found += [_package(module, context)[:PER_FAMILY] for module in PACKAGE]
            # one of each family in turn, so none waits behind another's long list
            out += [(debug, child) for group in itertools.zip_longest(*found) for child in group
                    if child is not None and child != source]
    unique = list(dict.fromkeys((tuple(item), text) for item, text in out))
    return [(list(item), text) for item, text in unique[:MAX_PAIRS]]
