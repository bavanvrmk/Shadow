"""Durable task checkpoints, action journal and verified experience retrieval."""
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS agent_tasks (
                    id TEXT PRIMARY KEY, state TEXT NOT NULL, control TEXT DEFAULT '', updated REAL);
                CREATE TABLE IF NOT EXISTS agent_actions (
                    task_id TEXT, key TEXT, status TEXT, result TEXT, updated REAL,
                    PRIMARY KEY(task_id,key));
                CREATE TABLE IF NOT EXISTS agent_experiences (
                    id TEXT PRIMARY KEY, category TEXT, strategy TEXT, verified INTEGER,
                    outcome TEXT, feedback TEXT DEFAULT '', valid INTEGER DEFAULT 1, expires REAL);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, objective, options=None):
        state = dict(id=uuid.uuid4().hex, objective=objective, options=options or {}, status='queued',
                     goals=[], plan=[], completed=[], current=None, observations=[], evidence=[],
                     failures=[], retries={}, unresolved=[], remaining=[], sources=[], artifacts=[],
                     content=None, draft=None, deliveries=[], approvals=[], pending=None, decisions=[],
                     iterations=0, replans=0, elapsed=0.0, created=time.time(), category='general')
        self.save(state)
        return state

    def save(self, state):
        with self.connect() as db:
            db.execute('INSERT INTO agent_tasks(id,state,updated) VALUES(?,?,?) '
                       'ON CONFLICT(id) DO UPDATE SET state=excluded.state,updated=excluded.updated',
                       (state['id'], json.dumps(state, ensure_ascii=False), time.time()))

    def get(self, task_id):
        with self.connect() as db:
            row = db.execute('SELECT state FROM agent_tasks WHERE id=?', (task_id,)).fetchone()
        if row is None:
            raise KeyError('Task not found')
        return json.loads(row['state'])

    def summaries(self):
        """Read only the columns used by the task history sidebar."""
        with self.connect() as db:
            rows = db.execute("""SELECT id, json_extract(state,'$.objective') AS objective,
                                 json_extract(state,'$.status') AS status,
                                 json_extract(state,'$.created') AS created
                                 FROM agent_tasks ORDER BY updated DESC LIMIT 100""")
            return [dict(row) for row in rows]

    def list(self):
        with self.connect() as db:
            rows = db.execute('SELECT state FROM agent_tasks ORDER BY updated DESC LIMIT 100').fetchall()
        return [json.loads(row['state']) for row in rows]

    def control(self, task_id, command=None):
        with self.connect() as db:
            if command is not None:
                db.execute('UPDATE agent_tasks SET control=? WHERE id=?', (command, task_id))
            row = db.execute('SELECT control FROM agent_tasks WHERE id=?', (task_id,)).fetchone()
        if row is None:
            raise KeyError('Task not found')
        return row['control']

    def action(self, task_id, key, status=None, result=None):
        with self.connect() as db:
            if status is not None:
                db.execute('INSERT INTO agent_actions VALUES(?,?,?,?,?) ON CONFLICT(task_id,key) '
                           'DO UPDATE SET status=excluded.status,result=excluded.result,updated=excluded.updated',
                           (task_id, key, status, json.dumps(result), time.time()))
            row = db.execute('SELECT * FROM agent_actions WHERE task_id=? AND key=?', (task_id,key)).fetchone()
        if row:
            return dict(status=row['status'], result=json.loads(row['result']), updated=row['updated'])

    def claim_action(self, task_id, key):
        """Atomically guard submission even if two local workers see the same checkpoint."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT status FROM agent_actions WHERE task_id=? AND key=?',(task_id,key)).fetchone()
            if row and row['status'] in ('started','uncertain','verified'):
                return False
            db.execute('INSERT INTO agent_actions VALUES(?,?,?,?,?) ON CONFLICT(task_id,key) '
                       'DO UPDATE SET status=excluded.status,result=excluded.result,updated=excluded.updated',
                       (task_id,key,'started','null',time.time()))
            return True

    def remember(self, state):
        verified = state['status'] == 'completed' and bool(state['goals'])
        # Store procedural tool names, never objective text, messages or recipients.
        strategy = dict(tools=[item['tool'] for item in state['completed']],
                        failures=[{'tool':f['tool'],'kind':f['kind']} for f in state['failures']],
                        elapsed=round(state['elapsed'],2),iterations=state['iterations'],replans=state['replans'],
                        context={'network':bool(state['options'].get('allow_network')),
                                 'mode':state['options'].get('mode'),'format':state['options'].get('format')},
                        evidence_count=len(state['evidence']),verification='All declared subgoals evidenced' if verified else 'Unverified')
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO agent_experiences '
                       '(id,category,strategy,verified,outcome,expires) VALUES(?,?,?,?,?,?)',
                       (state['id'], state['category'], json.dumps(strategy), int(verified),
                        state['status'], time.time() + 30 * 86400))

    def experiences(self, category):
        with self.connect() as db:
            rows = db.execute('SELECT id,strategy,feedback FROM agent_experiences '
                              'WHERE category=? AND verified=1 AND valid=1 AND expires>? ORDER BY expires DESC LIMIT 5',
                              (category,time.time())).fetchall()
        return [dict(row) for row in rows]

    def feedback(self, task_id, text, valid):
        with self.connect() as db:
            changed = db.execute('UPDATE agent_experiences SET feedback=?,valid=? WHERE id=?',
                                 (text[:1000], int(valid), task_id))
            if not changed.rowcount:
                raise ValueError('Feedback is available once the task finishes.')
            assessment = json.dumps({'completed': bool(valid), 'note': text[:1000]})
            db.execute("UPDATE agent_tasks SET state=json_set(state,'$.user_feedback',json(?)) WHERE id=?",
                       (assessment, task_id))
