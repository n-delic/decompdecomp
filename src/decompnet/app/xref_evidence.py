"""Resolve an address from a scoped cross-reference without guessing its bank."""


def row(net, project, refs, address):
    store = net.project_store(project['id'])
    name = refs.get('names', {}).get(address)
    if name:
        return store.one('SELECT * FROM functions WHERE project_id=? AND name=? AND gone_mark IS NULL',
                         project['id'], name)
    rows = store.all('SELECT * FROM functions WHERE project_id=? AND vram=? AND gone_mark IS NULL LIMIT 2',
                     project['id'], address)
    return rows[0] if len(rows) == 1 else None
