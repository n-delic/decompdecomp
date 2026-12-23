"""Bound local startup probes and recognize explicit transport failures after a CLI handshake."""
import re


def failure(session, net):
    # A model's final message is evidence of a transport failure only with an explicit
    # connection/timeout signature, not a generic claim of being blocked.
    from .transcripts import service
    transcripts=service(net).for_project(session.slug)
    transcripts.flush(session.session_id)  # (text is buffered for a second; the reply just pushed may not be stored yet)
    row=transcripts.store.one("SELECT text FROM helper_messages WHERE session_id=? AND kind='text' ORDER BY id DESC LIMIT 1",session.session_id)
    text=row['text'] if row else ''
    # A session that already made tool calls had a working connection: its closing "claim_function is unavailable in
    # this session" only reports that the app assigned no further function (a flag match, an empty queue). Read as a
    # transport failure twice in a row it paused terra agents after matches. Only an explicit timeout counts then.
    worked=int((getattr(session,'usage',None) or {}).get('tool_calls') or 0)>0
    soft='' if worked else r'|unavailable|not (?:exposed|available)'
    if re.search(r'(?:MCP[^\n]{0,100}(?:-32001|timed? out|timeout%s)|(?:project_info|claim_function|decomp tools)[^\n]{0,120}(?:timed? out|timeout%s)|connection (?:check )?(?:failed|failure)[^\n]{0,160}(?:tool|MCP|timed? out|timeout))'%(soft,soft),text,re.I):
        return 'The CLI reported a local tool connection failure. Saved candidates and held claims are retained; reconnecting without a no-compilation penalty.'
    return None
