"""Optional CPU-only repairs after a real agent submission, before returning another model turn."""
import difflib
import logging
import re

from ..network import NetworkError
from . import agent_tokens, local_experiments

log = logging.getLogger("decompdecomp")


DEFAULT_TRIALS = 3
SUBMISSION_TOOLS = {"compile_and_diff", "compile_patch"}


def configure(net, data):
    net.agent_local_repairs = {
        'enabled': bool(data.get('agent_local_enabled', True)),
        'trials': max(1, min(6, int(data.get('agent_local_trials', DEFAULT_TRIALS)))),
        'seconds': max(1, min(15, int(data.get('agent_local_seconds', 5)))),
    }


def _near(score, rows):
    if score is None or score <= 0:
        return False
    if score <= 50:
        return True
    changed = [row[0] for row in rows or [] if row[0] != ' ']
    # One wrong immediate can cost 150 points even when every opcode agrees.
    markers = set(changed)
    return bool(markers) and (markers <= {'r', 'o'}
                              or (len(changed) <= 2 and markers <= {'i', 'r', 'o'}
                                  and len(rows) >= 2 * len(changed)))


def promising(best, previous, measured):
    """Use the pre-submission best and compare displayed diffs within one build scope."""
    score, rows = measured.get('score'), measured.get('rows')
    if not rows or not _near(score, rows) or (best is not None and score > best):
        return False
    comparable = (previous and previous.get('score') == best and measured.get('input_scope') is not None
                  and previous.get('input_scope') == measured['input_scope'])
    if best is None or (score < best and not _near(best, previous.get('rows') if comparable else None)):
        return True
    return bool(score == best and comparable and previous.get('rows') and previous['rows'] != rows)


def submit(net, agent, slug, name, args, handler):
    """Serialize a submitted revision and its optional follow-up against the same claim."""
    config = getattr(net, 'agent_local_repairs', {})
    function = args.get('function', '')
    if not config.get('enabled') or name not in SUBMISSION_TOOLS or not function or ',' in function:
        return handler(net, agent, slug, **args)
    fn = net._function(function, slug)
    with net.attempt_turn(agent, fn):
        fn = net._function(function, slug)
        previous = getattr(net, '_agent_outcomes', {}).get((agent.id, fn['id']))
        text = handler(net, agent, slug, **args)
        return after_tool(net, agent, slug, name, args, text, fn['best_score'], previous)


def after_tool(net, agent, slug, name, args, text, best=None, previous=None):
    config = getattr(net, 'agent_local_repairs', {})
    function = args.get('function', '')
    if not config.get('enabled') or name not in SUBMISSION_TOOLS or not function or ',' in function:
        return text
    if 'COMPILE ERROR' in text or text.startswith(('error:', '❌', '🔁 REPEAT:')):
        return text
    try:
        fn = net._function(function, slug)
        store = net.project_store(fn['project_id'])
        if fn['status'] != 'open' or not store.held_one(
                'SELECT 1 FROM claims WHERE function_id=? AND agent_id=?', fn['id'], agent.id):
            return text
        if net.attempt_limit_note(agent, function, slug):
            return text
        measured = getattr(net, '_agent_outcomes', {}).get((agent.id, fn['id']))
        if not measured or not promising(best, previous, measured):
            return text
        source, revision = agent_tokens.candidate(net, agent, slug, function)
        if measured['source'] != source:
            return text
        before = store.one('SELECT MAX(id) AS id FROM attempts WHERE function_id=? AND agent_id=?',
                           fn['id'], agent.id)['id'] or 0
        local_experiments.run(net,agent,slug,function,revision,max_trials=config['trials'],seconds=config['seconds'],
                              provenance_kind='automatic agent local pass', submission=measured)
        chosen,current=agent_tokens.candidate(net,agent,slug,function)
        trials = store.one('SELECT COUNT(*) AS n FROM attempts WHERE function_id=? AND agent_id=? AND id>?',
                           fn['id'], agent.id, before)['n']
        changed=chosen!=source
        if not trials and not changed:
            return text
        status = net._function(function, slug)['status']
        held = store.held_one('SELECT 1 FROM claims WHERE function_id=? AND agent_id=?', fn['id'], agent.id)
        # The final revision/budget replaces the pre-pass lines rather than contradicting them.
        text=re.sub(r'\nBudget:[^\n]*|\nCandidate revision [^\n]*','',text)
        message=f'\nAutomatic local pass: {trials} compile attempts; '+('MATCH! Saved by the normal judge.' if status=='matched' else 'selected an improvement.' if changed else 'kept your candidate.')
        if changed:
            text='Submission before the local pass:\n'+text
            selected=getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id'])) or {}
            if status=='open' and selected.get('score') is not None:
                message+=f" Score {selected['score']}; get_diff shows the selected instructions."
            lines=list(difflib.unified_diff(source.splitlines(),chosen.splitlines(),n=1,lineterm=''))
            message+='\nSelected changes:\n'+'\n'.join(lines[:35])[:2000]
            if len(lines)>35 or sum(map(len,lines))>2000:message+='\nDiff truncated; get_candidate recovers the selected C.'
        if status == 'open' and held:
            state = net.stall_status(fn['id'], agent.id)
            message += f"\nBudget: {max(0, state['after'] - state['no_better'])}/{state['after']} without improvement remaining."
        elif status == 'open':
            message += '\nClaim ended. Claim another eligible function.'
        return text+message+f'\nCandidate revision {current}.'
    except NetworkError:
        return text+'\nAutomatic local pass skipped because the claim or work budget changed.'
    except Exception:
        log.exception('Optional local repair failed for %s/%s', slug, function)
        return text + '\nAutomatic local repair stopped. Your submission was judged. Read get_candidate for the latest saved revision.'
