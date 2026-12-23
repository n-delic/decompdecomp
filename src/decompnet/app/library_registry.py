"""The library's self-declared repairs, run by every lane with no wiring in the app.

A decomp-repair module that declares `REPAIR` (decomprepair.registry) is run here with the context it says it needs:
the draft pass (`draft_repairs`, which the Deep Permuter's beam also asks with no limit) and the Deep Permuter's local
lane iterate `registry.all()` instead of one hand-written call per module, so a new module needs a library release and
the pin bump, and nothing in the app (tests/test_library_family_wiring.py checks that every declaration can run).
Modules wired by hand before the registry (about 700, listed in the library's tests/registry_legacy.txt) keep their calls
in `draft_repairs` and `deep_permuter`; `EXPLICIT` lists any declared module that is still wired by hand so the registry
skips it (a module is never run twice).

The JSON rules are the exception to "a library release and the pin bump": the installed Python package lists only the
rules its own (older) rule engine reads, while the pinned Rust library (repair_library.toml) ships its own `rules/` and
runs them. `library_rules` adds the Rust library's rules the package does not list, so a rule shipped since the package's
tag is offered by every lane too (none of the 177 shipped since was: prove_chain on an IDO game never saw the rules that
closed two of its functions)."""
import os

from decomprepair import registry

from . import rules_signature  # noqa: F401  (installs the cheaper rules.signature)

EXPLICIT = frozenset()   # declared modules that stay wired by hand because the order of their call matters


RULE_CALL = 'library_registry.run_rule'  # generation_calls.CALLS: how the local lane's subprocess runs a library rule
_RULES = [None, []]  # (what the rule folders were, the rules the Rust library listed then)


def _changed(folder):
    try:
        return os.stat(folder).st_mtime_ns if folder else None
    except OSError:
        return None


def library_rules():
    """The pinned Rust library's JSON rules that the installed package's registry does not list (`decompnet.repairs._registry`
    repairs, whose `variants` asks the library), or [] without a built library. Read again when a rule file changes."""
    from decomprepair import rules
    shipped = os.environ.get('DECOMP_REPAIR_SHIPPED_RULES')
    # (its time too: newer releases' rules arrive in that same folder, app/rule_updates.py)
    key = (rules.signature(), shipped, _changed(shipped), os.environ.get(rules.ENVIRONMENT))
    if _RULES[0] != key:
        try:
            from ..repairs import _registry as rust
            listed = [repair for repair in rust.declared() if repair.rule]
        except Exception:  # noqa: BLE001 - no built library (CI, a fresh install): the package's rules only, as before
            listed = []
        known = {repair.module for repair in registry.all()}
        _RULES[:] = [key, [repair for repair in listed if repair.module not in known]]
    return _RULES[1]


def everything():
    """The package's declared repairs and the library's rules it lacks (`library_rules`), lowest `order` first."""
    declared, extra = list(registry.all()), library_rules()
    return sorted([*declared, *extra], key=lambda repair: getattr(repair, 'order', 1000)) if extra else declared


def run_rule(module, **context):
    """[(family, source)] of a library rule (`library_rules`), for the local lane's subprocess (RULE_CALL)."""
    from ..repairs import _registry as rust
    return rust.run_json(module, context)


def runnable(lane, arch=None, unlimited=False, directives=False):
    """The declared repairs for `lane` ('draft' or 'local'), in registry order. A draft pass with no limit is the beam's.
    `directives`: only the repairs that read the function's own `#` lines (the registry's `directives` flag, a library newer
    than the one that added it has it), which the draft pass runs on a function it otherwise masks."""
    lanes = (lane, 'beam') if lane == 'draft' and unlimited else (lane,)
    return [repair for repair in everything()
            if repair.module not in EXPLICIT and any(repair.runs_in(item, arch) for item in lanes)
            and (not directives or getattr(repair, 'directives', False))]


def wanted(repair):
    """Whether a generation session that names its families (repair_generation.session) asks for one of this repair's:
    the hand-wired modules are skipped by their FAMILIES, but a declared module is called through the registry, which
    has none, so every Rust module ran for a prove_chain that named one family (a 5,820-instruction function: 943 s)."""
    from . import repair_generation
    return any(repair_generation.wanted(family) for family in repair.families) if repair.families else True


def families():
    """Every family name the declared repairs label children with: what the agents are told they may ask for."""
    return tuple(family for repair in everything() for family in repair.families)


def draft_context(source, name, header, arch, asm, flags, words=None, callees='', tables=None, rows=None):
    """What the declared repairs may ask for. `words`: {symbol: the 32-bit word at its address} for the function's float
    constants (float_literal_words.read), the game data the library can't read itself. `callees`: the matched C of the
    function's callees (capture_followup_repairs.callee_evidence), a callee's own parameters for a family that changes a
    call (missing_call_argument_local); a library older than the registry's `callees` key never asks for it.
    `rows`: the judge's differing rows for the source, which the library's measured repairs read
    (swap_measured_mixed_width_spills, in the beam and local lanes). Always present, empty when the caller has none:
    the registry hands a module every key it needs that isn't OPTIONAL, so without it every unlimited draft pass (the
    beam, prove_chain) and the Deep Permuter's local lane stopped with KeyError 'rows' (a 643-instruction N64 function)."""
    return dict(source=source, name=name, header=header or '', arch=arch, asm=asm or '', flags=tuple(flags or ()),
                words=dict(words or {}), callees=callees or '',
                tables=[[low, list(targets)] for low, targets in tables or ()], rows=list(rows or ()))


def local_calls(context):
    """The Deep Permuter's local lane calls (name, args, kwargs) for the declared repairs: the subprocess runs
    `registry.run`, which labels what each returns. `context` holds what the lane has (see `draft_context`)."""
    arch = context.get('arch')
    library = {repair.module for repair in library_rules()}
    return [(RULE_CALL if repair.module in library else 'decomprepair.registry.run', (repair.module,),
             {key: list(value) if isinstance(value, tuple) else value for key, value in repair.arguments(context).items()})
            for repair in runnable('local', arch)]
