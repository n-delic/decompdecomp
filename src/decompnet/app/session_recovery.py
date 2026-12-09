"""Durable CLI conversation IDs and function handoffs for interrupted workers."""
import uuid


def _transcript_store(net,slug):
    from .transcripts import service
    return service(net).for_project(slug).store


def checkpoint(net, session):
    actor = net.store.one('SELECT id FROM agents WHERE name=?', session.agent_name)
    if actor is None:return
    rows = net.project_store(session.slug).all('SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id '
                         'JOIN projects p ON p.id=f.project_id WHERE c.agent_id=? AND p.slug=? ORDER BY f.id',
                         actor['id'], session.slug)
    if rows:
        session.options['resume_functions'] = [row['name'] for row in rows]


def _persistent(session) -> bool:
    return bool(session.options.get('focus_id') or session.options.get('compact_context'))


def conversation(session, value):
    try:
        value = str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        return False
    key = 'focus_conversation' if _persistent(session) else 'resume_conversation'
    session.options[key] = value
    return True


def completed(session, net=None):
    """An ordinary completed turn keeps the normal fresh-session policy; focused and compact-context sessions persist."""
    if not _persistent(session):
        session.options.pop('resume_conversation', None)
        session.options.pop('resume_functions', None)
        if net is not None:
            with _transcript_store(net,session.slug).tx() as db:
                db.execute('DELETE FROM settings WHERE key=?', ('helper-conversation:' + session.id,))


def handoff(session):
    names = session.options.get('resume_functions') or []
    if not names:
        return ''
    return ('\nRESTART RECOVERY: You were working on ' + ', '.join(names) +
            '. Continue the saved investigation. First read current project state and reacquire each function '
            'through the normal claim tool if it is still eligible. Respect other workers and already-saved matches. '
            'Your previous context may describe old claims or tool connections; use the current tools/settings.\n')


def api_messages(net, session, identity, messages=None):
    """Store only complete tool exchanges; endpoint identity prevents cross-model replay."""
    import json
    key = 'helper-conversation:' + session.id
    if messages is not None:
        value = json.dumps({'identity':identity, 'messages':messages})
        if len(value.encode()) <= 16 * 1024 * 1024:
            with _transcript_store(net,session.slug).tx() as db:
                if not db.execute('SELECT 1 FROM settings WHERE key IN (?,?)',
                                  ('helper-transcripts-removed:'+str(session.id),
                                   'helper-transcript-session-cleared:'+str(getattr(session,'session_id',0)))).fetchone():
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key,value))
        return None
    row = _transcript_store(net,session.slug).one('SELECT value FROM settings WHERE key=?', key)
    if not row:
        return None
    try:
        value = json.loads(row['value'])
        saved = value['messages']
        if value['identity'] == identity and isinstance(saved, list) and len(saved) >= 2:
            return saved
    except (ValueError, KeyError, TypeError):
        pass
    return None
