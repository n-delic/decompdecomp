"""The gateway's copies of the app's SQL functions (gateway/src/sql_functions.rs) stay what the app's schema needs.

The app registers Python functions on its connections and its triggers call them; SQLite compiles a trigger's body when it prepares
the statement that fires it, so a gateway connection without them cannot write a table that has such a trigger at all ("no such
function: payload_digest": a native search's remembered misses were lost that way). Three things keep that from happening again:
the golden file the gateway's tests replay is what the app's own functions answer; every table the gateway's sources write is checked
against the functions its triggers call; and the gateway registers all of them."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GATEWAY = ROOT / 'gateway' / 'src'
GOLDEN = ROOT / 'tests' / 'golden'

# files whose connections belong to another database (the hosted service's own) or only read
OTHER_DATABASES = {'hosted.rs'}
WRITE = re.compile(r'\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM)\s+([a-z_][a-z0-9_]*)', re.I)


def registered_by_the_app():
    names = set()
    for path in (ROOT / 'src' / 'decompnet').rglob('*.py'):
        names.update(re.findall(r"create_function\(\s*'([a-z_]+)'", path.read_text(encoding='utf-8')))
    names.discard('storage_migration_admin')  # a migration guard of the app's own connections: no trigger or statement here uses it
    return names


def tables_the_gateway_writes():
    tables = set()
    for path in GATEWAY.glob('*.rs'):
        if path.name in OTHER_DATABASES:
            continue
        text = path.read_text(encoding='utf-8')
        text = text.split('#[cfg(test)]')[0]  # the tests' own scratch tables are not the app's
        for line in text.splitlines():
            if line.lstrip().startswith('//'):
                continue
            tables.update(table.lower() for table in WRITE.findall(line))
    return tables - {'set', 'or', 'select', 'values'}


@pytest.fixture(scope='module')
def app_schema():
    from decompnet.app.engine import RomNetwork
    folder = Path(tempfile.mkdtemp())
    net = RomNetwork(folder / 'db.sqlite', folder)
    return net.store.all("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL")


def test_the_golden_files_are_what_the_apps_functions_answer():
    out = subprocess.run([sys.executable, str(ROOT / 'tools' / 'gen_sql_golden.py'), '--check'], capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stdout + out.stderr


def test_the_gateway_writes_the_tables_this_test_expects():
    """If this changes, look at the triggers of the new table in the next test's failure message before adding it here."""
    tables = tables_the_gateway_writes()
    assert {'reuse_trials', 'repair_input_effects', 'settings', 'deep_permutation_passes'} <= tables, tables


def test_every_app_function_a_trigger_of_a_written_table_calls_is_registered_by_the_gateway(app_schema):
    golden = json.loads((GOLDEN / 'sql_functions.json').read_text())
    gateway_has = set(golden['registered'])
    functions = registered_by_the_app()
    assert {'payload_digest', 'payload_pack', 'unhex'} <= functions
    written = tables_the_gateway_writes()
    # what a written table's triggers write to is written too: follow `INSERT INTO <t>` / `UPDATE <t>` inside trigger bodies
    pending, seen = list(written), set()
    needs = {}
    while pending:
        table = pending.pop()
        if table in seen:
            continue
        seen.add(table)
        for row in app_schema:
            if row['type'] == 'trigger' and row['tbl_name'] == table:
                called = {name for name in functions if re.search(rf'\b{name}\s*\(', row['sql'])}
                if called:
                    needs.setdefault(table, set()).update(called)
                pending.extend(t.lower() for t in WRITE.findall(row['sql']) if t.lower() not in seen)
    missing = {table: sorted(names - gateway_has) for table, names in needs.items() if names - gateway_has}
    assert not missing, ('a trigger of a table the gateway writes calls app SQL functions the gateway does not register: '
                         f'{missing}. Add them to gateway/src/sql_functions.rs with the app\'s semantics and to tools/gen_sql_golden.py.')
    assert needs.get('reuse_trials') == {'payload_digest', 'payload_pack', 'unhex'}


def test_the_gateway_registers_what_the_golden_file_says_and_every_writing_connection_uses_it():
    text = (GATEWAY / 'sql_functions.rs').read_text()
    golden = json.loads((GOLDEN / 'sql_functions.json').read_text())
    for name in golden['registered']:
        assert f'"{name}"' in text
    for source in ('deep_records.rs', 'deep_frontier.rs', 'write_queue.rs'):
        assert 'sql_functions::' in (GATEWAY / source).read_text(), f'{source} opens a connection that writes without the functions'


def test_the_gateway_reads_no_view_whose_definition_calls_an_app_function(app_schema):
    """The gateway's connections have no `payload_read`/`header_read`: it reads long text itself (native.rs `stored_text`). A SELECT from one
    of the app's views over those functions would fail the way a write to a trigger table does."""
    functions = registered_by_the_app()
    views = {row['name'] for row in app_schema if row['type'] in ('view', 'index') and any(re.search(rf'\b{name}\s*\(', row['sql']) for name in functions)}
    assert views, 'the app has views over its SQL functions: this test is looking at the wrong thing'
    text = '\n'.join(path.read_text(encoding='utf-8').split('#[cfg(test)]')[0] for path in GATEWAY.glob('*.rs') if path.name not in OTHER_DATABASES)
    used = sorted(name for name in views if re.search(rf'\b(?:FROM|JOIN)\s+{name}\b', text, re.I))
    assert not used, f'the gateway selects from views that call app SQL functions: {used}'
