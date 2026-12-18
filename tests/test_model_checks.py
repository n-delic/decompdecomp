"""Model filtering must not hydrate unrelated attempts or change historical session attribution."""
import re
import sqlite3
from types import SimpleNamespace

import pytest

from decompnet import model_checks
from decompnet.network import NetworkError


class History:
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.attempt_rows = []
        self.db.executescript('''
            CREATE TABLE projects(id INTEGER PRIMARY KEY,slug TEXT UNIQUE);
            CREATE TABLE functions(id INTEGER PRIMARY KEY,project_id INTEGER);
            CREATE TABLE agents(id INTEGER PRIMARY KEY,name TEXT UNIQUE);
            CREATE TABLE attempts(function_id INTEGER,agent_id INTEGER,created_at REAL);
            CREATE INDEX idx_attempts_agent_time ON attempts(agent_id,created_at);
            CREATE TABLE helpers(project TEXT,name TEXT,model TEXT);
            CREATE TABLE helper_sessions(id INTEGER PRIMARY KEY,project TEXT,agent TEXT,model TEXT,started_at REAL,ended_at REAL);
            INSERT INTO projects VALUES(1,'game'),(2,'other');
            INSERT INTO functions VALUES(1,1),(2,1),(3,1),(4,1),(5,2);
            INSERT INTO agents VALUES(1,'old-worker'),(2,'other-model'),(3,'new-worker');
            INSERT INTO helpers VALUES('game','new-worker','model-a#high');
            INSERT INTO helper_sessions VALUES
                (1,'game','old-worker','model-a#low',10,20),
                (2,'game','old-worker','model-b',21,29),
                (3,'game','old-worker','model-a',30,NULL),
                (4,'game','old-worker','model-a#high',12,18),
                (5,'other','other-model','model-a',0,NULL);
            INSERT INTO attempts VALUES(1,1,10),(2,1,20),(3,1,40),(4,1,25),(4,2,15),(5,1,15),(1,1,15);
        ''')
        self.db.executemany('INSERT INTO attempts VALUES(1,1,?)', [(0,)]*20000)

    def all(self, sql, *args):
        rows = self.db.execute(sql, args).fetchall()
        if re.search(r'\b(?:FROM|JOIN)\s+attempts\b', sql, re.I):
            self.attempt_rows.append(len(rows))
        return rows

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()


@pytest.fixture
def history():
    store = History()
    yield store
    store.db.close()


def test_model_filter_only_returns_distinct_functions_inside_own_project_sessions(history):
    seen = []
    net = SimpleNamespace(store=history, project_store=lambda project: seen.append(project) or history)
    assert model_checks.tried(net, 'game', SimpleNamespace(name='new-worker')) == {1,2,3}
    assert seen == ['game']
    assert history.attempt_rows == [3]  # no transfer of 20,000 unrelated historical attempts


def test_new_model_without_recorded_sessions_never_reads_attempts(history):
    history.db.execute("UPDATE helpers SET model='brand-new-model'")
    net = SimpleNamespace(store=history, project_store=lambda project: history)
    assert model_checks.tried(net, 'game', SimpleNamespace(name='new-worker')) == set()
    assert history.attempt_rows == []


def test_session_fallback_uses_latest_model_without_helper_record(history):
    net = SimpleNamespace(store=history, project_store=lambda project: history)
    assert model_checks.tried(net, 'game', SimpleNamespace(name='old-worker')) == {1,2,3}


def test_changed_helper_model_uses_its_own_historical_windows(history):
    history.db.execute("UPDATE helpers SET model='model-b#low'")
    net = SimpleNamespace(store=history, project_store=lambda project: history)
    assert model_checks.tried(net, 'game', SimpleNamespace(name='new-worker')) == {4}


def test_no_session_table_returns_empty_without_loading_attempts(history):
    history.db.execute('DROP TABLE helper_sessions')
    net = SimpleNamespace(store=history, project_store=lambda project: history)
    assert model_checks.tried(net, 'game', SimpleNamespace(name='new-worker')) == set()
    assert history.attempt_rows == []


def test_missing_model_identity_still_rejects_filter(history):
    net = SimpleNamespace(store=history, project_store=lambda project: history)
    with pytest.raises(NetworkError, match='explicit model'):
        model_checks.tried(net, 'game', SimpleNamespace(name='unknown'))
    assert history.attempt_rows == []


def test_session_windows_drive_the_attempts_index_whatever_the_statistics(history):
    """Given a game's statistics, SQLite walked project -> functions -> every attempt and scanned all the model's
    session windows for each one: 15 s a check with 2,193 windows. The windows must stay the outer loop."""
    history.db.executescript('''
        CREATE INDEX idx_functions_project ON functions(project_id);
        CREATE INDEX idx_attempts_history ON attempts(function_id,agent_id,created_at);
        ANALYZE;
        DELETE FROM sqlite_stat1;
        INSERT INTO sqlite_stat1 VALUES('attempts','idx_attempts_agent_time','12854 401 1'),
            ('attempts','idx_attempts_history','12854 9 1 1'),('functions','idx_functions_project','3000 3000'),
            ('projects','sqlite_autoindex_projects_1','1 1');
        ANALYZE sqlite_schema;
    ''')
    plans = []
    run = history.all

    def all(sql, *args):
        if 'json_each' in sql and 'attempts' in sql:
            plans.append([row[3] for row in history.db.execute('EXPLAIN QUERY PLAN ' + sql, args)])
        return run(sql, *args)

    history.all = all
    net = SimpleNamespace(store=history, project_store=lambda project: history)
    assert model_checks.tried(net, 'game', SimpleNamespace(name='new-worker')) == {1, 2, 3}
    assert plans and plans[0][0].startswith('SCAN s'), plans
