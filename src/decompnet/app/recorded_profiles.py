"""Matches whose compiler settings went missing get them back from their own match record.

Every exact match records the compiler that judged it (`verified_matches.details['compiler']`). When the project's
settings later stop giving a function that compiler (a range taken out, a lost override), its C no longer reproduces
the bytes under what the project says, though it is still "matched": an N64 racing game had 37 libultra functions
matched with KMC GCC -O2 in a range that was later gone, all judged under the SN default. Each such match then
failed every recheck, and one failed recheck stops the automatic boundary fixes for the whole project.

Check again (engine.recheck) judges such a match under its recorded compiler and, when that still reproduces it
byte for byte and today's settings don't, gives it that compiler as its own per-function profile
(apply_function_compiler, which judges it once more). Never a range: neighbours are untouched. ROM mode only, like
per-function profiles.
"""
import json

from ..network import NetworkError
from ..project import compiler_for


def _recorded(details):
    try:
        proof = json.loads(details)
    except (TypeError, ValueError):
        return None
    compiler = proof.get('compiler') if proof.get('verdict') == 'exact' else None
    if not isinstance(compiler, dict) or not compiler.get('toolchain') or not isinstance(compiler.get('flags'), list):
        return None
    return compiler


def differing(net, proj):
    """[(function row, recorded compiler)] of the matches whose recorded compiler isn't the one their settings give."""
    store = net.project_store(proj['id'])
    if not store.one("SELECT 1 FROM sqlite_master WHERE name='verified_matches'"):
        return []
    cfg = net.cfg(proj)
    out = []
    for row in store.all("SELECT f.*, v.details AS recorded FROM functions f JOIN verified_matches v ON v.function_id=f.id "
                         "WHERE f.project_id=? AND f.status='matched' AND f.gone_mark IS NULL ORDER BY f.vram", proj['id']):
        recorded = _recorded(row['recorded'])
        if recorded is None:
            continue
        own = compiler_for(cfg, row['vram'], row)
        if (own['toolchain'], list(own['flags'])) != (recorded['toolchain'], list(recorded['flags'])):
            out.append((row, recorded))
    return out


def restore(net, slug, log=print):
    """Give back recorded compilers that today's settings lost (see the module). Returns how many were restored."""
    proj = net.project_row(slug)
    if not net.is_rom(proj) or net.fork_slug(slug):
        return 0
    check = getattr(log, 'check_cancel', lambda: None)
    restored = 0
    for row, recorded in differing(net, proj):
        check()
        fn = dict(row)
        source = fn['matched_source']
        own = compiler_for(net.cfg(proj), fn['vram'], fn)
        if net._judge_with(proj, fn, own['toolchain'], list(own['flags']), source)[0]:
            continue  # today's settings reproduce it too: nothing lost
        if not net._judge_with(proj, fn, recorded['toolchain'], list(recorded['flags']), source)[0]:
            continue  # nor does the recorded one: not a lost setting, left for the recheck to report
        try:
            net.apply_function_compiler(slug, fn['name'], recorded['toolchain'], list(recorded['flags']))
        except NetworkError as error:
            log(f"{fn['name']}: its recorded compiler was not restored ({error})")
            continue
        restored += 1
        log(f"{fn['name']}: given back {recorded['toolchain']} {' '.join(recorded['flags'])}, the compiler it matched with")
    return restored
