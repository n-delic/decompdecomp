"""User-created MCP credentials: one project per connection, no plaintext tokens saved."""
import secrets
import uuid
from contextlib import ExitStack

from ..network import Network, NetworkError


def connections(settings):
    return settings.data.get('manual_mcp', [])


ALL = '*'  # a connection for every project: the agent picks one with choose_project


def is_all(settings, agent_id):
    return any(item['id'] == agent_id and item['slug'] == ALL for item in connections(settings))


def choose(net, settings, agent_id, slug):
    """An all-projects connection's agent picks the project its next tool calls work on (kept across restarts)."""
    for item in connections(settings):
        if item['id'] == agent_id and item['slug'] == ALL:
            net.project_row(slug)
            item['chosen'] = slug
            settings.save()
            return slug
    raise NetworkError('This connection is fixed to one project; create an "All projects" connection to choose.')


def project_for(net, settings, agent_id):
    for item in connections(settings):
        if item['id'] == agent_id:
            slug = item.get('chosen') if item['slug'] == ALL else item['slug']
            if not slug:
                return None
            try:
                # Existence only. project_row() first syncs saved progress, which queues behind the project lock
                # that a saved-file check or a compile holds: every tool call of every connection then parked here
                # for minutes before it began (before_dispatch_ms in slow-tool-calls.log), filling the work lane.
                Network._project(net, slug)
            except NetworkError:
                return None
            return slug
    return None


def create(net, settings, slug):
    if not slug:
        raise NetworkError('Choose a project for this connection.')
    if slug != ALL:
        net.project_row(slug)
    name = 'manual-' + uuid.uuid4().hex[:16]
    token = net.register_agent(name, 'you', origin='manual-mcp')
    agent = net.authenticate(token)
    item = {'id': agent.id, 'name': name, 'slug': slug}
    settings.data['manual_mcp'] = [*connections(settings), item]
    settings.save()
    return {**item, 'token': token}


def revoke(net, settings, agent_id):
    """Invalidate first, drain in-flight attempts, then free only this connection's claims."""
    with net.store.lock:
        if not any(item['id']==agent_id for item in connections(settings)):
            return
        net.__dict__.setdefault('_revoked_manual_agents',set()).add(agent_id)
        locks=[lock for (aid,_),lock in net._attempt_locks.items() if aid==agent_id]
        settings.data['manual_mcp']=[item for item in connections(settings) if item['id']!=agent_id]
        settings.save()
    # Never hold the database lock while waiting for a compiler. Its accepted result
    # finishes first; already-authenticated queued submissions fail the revocation gate.
    with ExitStack() as pending:
        for lock in locks:pending.enter_context(lock)
        net.release_stopped([agent_id])
    with net.store.tx() as db:
        # The token stays invalid after a restart too. Retain the identity so its notes,
        # attempts and matches cannot be attributed to a later agent if SQLite reuses the row ID.
        db.execute('UPDATE agents SET token_hash=?, origin=? WHERE id=? AND origin=?',
                   ('revoked:' + secrets.token_hex(16), 'manual-mcp:revoked', agent_id, 'manual-mcp'))
