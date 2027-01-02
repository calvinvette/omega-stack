"""HostUI AskΩ gateway. All durable state lives beside the HostUI registry."""
from contextlib import closing
import json
import re
import sqlite3
import time
from uuid import uuid4

if __package__:
    from .ask_policy import BASE, CORNERS, Policy, Rejected, registry_access as registry_access, require, text
    from . import identity
else:
    from ask_policy import BASE, CORNERS, Policy, Rejected, registry_access as registry_access, require, text
    import identity


SCHEMA = '''
CREATE TABLE IF NOT EXISTS ask_preferences (
    owner TEXT NOT NULL, agent TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(owner, agent));
CREATE TABLE IF NOT EXISTS ask_threads (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, agent TEXT NOT NULL, title TEXT NOT NULL,
    revision INTEGER NOT NULL, last_turn INTEGER NOT NULL, updated INTEGER NOT NULL,
    documents TEXT NOT NULL, servers TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ask_by_owner ON ask_threads(owner, last_turn DESC);
CREATE TABLE IF NOT EXISTS ask_turns (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, thread TEXT NOT NULL REFERENCES ask_threads(id),
    revision INTEGER NOT NULL, payload TEXT NOT NULL, UNIQUE(thread, revision));
'''
PAGE = 40


def reader(question, docs):
    """Offline evidence preview for the bundled workspace. No external calls."""
    if not docs:
        return ('Select worklist documents or type **@** to add a source. The document reader searches excerpts.', [])
    terms = set(re.findall(r'\w{3,}', question.casefold()))
    lines, sources = [], []
    for i, doc in enumerate(docs, 1):
        sentences = re.split(r'(?<=[.!?])\s+|\n+', doc['text'])
        excerpt = max(sentences, key=lambda s: len(terms.intersection(re.findall(r'\w+', s.casefold()))))[:420]
        sources.append({'id': str(i), 'documentId': doc['id'], 'name': doc['name'], 'quote': excerpt})
        lines.append(f'- {excerpt} [^{i}]')
    return ('**Source excerpts**\n\n' + '\n'.join(lines), sources)


def preferences(db, policy):
    values = {row['agent']: json.loads(row['value']) for row in db.execute(
        'SELECT agent, value FROM ask_preferences WHERE owner=?', (policy.owner,))}
    corner = values.pop('', 'bottom-right')
    return corner, values


def save_preferences(db, policy, data):
    require(isinstance(data, dict))
    with db:
        db.execute('BEGIN IMMEDIATE')
        if set(data) == {'corner'}:
            key, value = '', data['corner']
            require(value in CORNERS)
        else:
            require(set(data) == {'agent', 'options'} and data['options'])
            key = data['agent']
            patch = policy.validate(policy.agent(key), data['options'])
            value = {**preferences(db, policy)[1].get(key, {}), **patch}
        db.execute('INSERT OR REPLACE INTO ask_preferences VALUES (?,?,?)', (policy.owner, key, json.dumps(value)))
    return policy.catalog(*preferences(db, policy))


def visible(row, policy):
    if row is None or row['agent'] not in policy.agents:
        return False
    agent = policy.agents[row['agent']]
    return (set(json.loads(row['documents'])) <= policy.documents.keys()
            and set(json.loads(row['servers'])) <= set(agent['servers']))


def summary(row):
    return {key: row[key] for key in ('id', 'title', 'agent', 'revision', 'updated')}


def thread(db, policy, key):
    require(isinstance(key, str) and re.fullmatch('[a-f0-9]{32}', key))
    row = db.execute('SELECT * FROM ask_threads WHERE owner=? AND id=?', (policy.owner, key)).fetchone()
    require(visible(row, policy), 404)
    return row


def history(db, policy, key, before):
    if key:
        row = thread(db, policy, key)
        turns = db.execute('SELECT payload FROM ask_turns WHERE thread=? AND revision<? '
                           'ORDER BY revision DESC LIMIT ?', (key, min(before, row['revision'] + 1), PAGE)).fetchall()
        items = [json.loads(turn[0]) for turn in reversed(turns)]
        cursor = items[0]['revision'] if items and items[0]['revision'] > 1 else None
        return {**summary(row), 'turns': items, 'before': cursor}
    items, cursor = [], None
    for row in db.execute('SELECT * FROM ask_threads WHERE owner=? AND last_turn<? ORDER BY last_turn DESC',
                          (policy.owner, before)):
        if visible(row, policy):
            if len(items) == PAGE:
                return {'items': items, 'before': cursor}
            items.append(summary(row))
            cursor = row['last_turn']
    return {'items': items, 'before': None}


def turn(db, policy, data, authenticate):
    require(isinstance(data, dict) and set(data) <= {
        'agent', 'question', 'thread', 'revision', 'selection', 'attachments', 'options'})
    question = text(data.get('question'), 4000)
    agent = policy.agent(data.get('agent'))
    key, rev = data.get('thread'), data.get('revision', 0)
    require(type(rev) is int and rev >= 0 and (key is None) == (rev == 0))
    previous, required, tools = [], set(), set()
    if key is not None:
        row = thread(db, policy, key)
        require(row['agent'] == agent['id'] and row['revision'] == rev, 409)
        required.update(json.loads(row['documents']))
        tools.update(json.loads(row['servers']))
        turns = db.execute('SELECT payload FROM ask_turns WHERE thread=? AND revision<=? '
                           'ORDER BY revision DESC LIMIT 12', (key, rev)).fetchall()
        previous = [json.loads(t[0]) for t in reversed(turns)]
    else:
        key = uuid4().hex
    saved = preferences(db, policy)[1].get(agent['id'], {})
    options = {**policy.settings(agent, saved), **policy.validate(agent, data.get('options', {}))}
    selected = policy.authorize_documents(data.get('selection'), worklist=True)
    extra = policy.authorize_documents(data.get('attachments', []), worklist=False)
    ids = list(dict.fromkeys(agent['defaultDocuments'] + options['documents'] + selected + extra))
    docs = [policy.documents[i] for i in ids]
    require(sum(len(d['text']) for d in docs) <= 180000, 413)
    if agent['type'] == 'reader':
        answer, citations = reader(question, docs)
    else:
        if __package__:
            from .ask_agent import complete
        else:
            from ask_agent import complete
        answer, citations = complete(agent, question, previous, docs, options['addendum'],
                                     [policy.servers[s] for s in options['servers']])
        # Credentials and authorization can change while a remote agent is responding.
        current = authenticate()
        require(current is not None and identity.owner(current) == policy.owner, 403)
        require(vars(Policy(current)) == vars(policy), 403)
    now = int(time.time() * 1000)
    payload = {'revision': rev + 1, 'question': question, 'answer': answer, 'citations': citations,
               'documents': ids, 'servers': options['servers'], 'created': now}
    required.update(ids)
    tools.update(options['servers'])
    # Never keep a SQLite write lock open during inference. Two windows cannot overwrite each other.
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not rev:
            db.execute('INSERT INTO ask_threads VALUES (?,?,?,?,0,0,?,\'[]\',\'[]\')',
                       (key, policy.owner, agent['id'], question[:90], now))
        else:
            require(thread(db, policy, key)['revision'] == rev, 409)
        seq = db.execute('INSERT INTO ask_turns(thread, revision, payload) VALUES (?,?,?)',
                         (key, rev + 1, json.dumps(payload))).lastrowid
        db.execute('UPDATE ask_threads SET revision=?,last_turn=?,updated=?,documents=?,servers=? WHERE id=?',
                   (rev + 1, seq, now, json.dumps(sorted(required)), json.dumps(sorted(tools)), key))
    return history(db, policy, key, rev + 2)


def handle(path, actor, method, route, data=None, authenticate=None):
    try:
        policy = Policy(actor)
    except (Rejected, ValueError, OSError, RecursionError):
        return 403, {}
    try:
        with closing(sqlite3.connect(path, timeout=3)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(SCHEMA)
            if method == 'GET' and route == BASE:
                return 200, policy.catalog(*preferences(db, policy))
            match = re.fullmatch(BASE + r'/threads(?:/([a-f0-9]{32}))?(?:\?before=([1-9][0-9]{0,16}))?', route)
            if method == 'GET' and match:
                return 200, history(db, policy, match[1], int(match[2] or 2**63 - 1))
            if method == 'POST' and route == BASE + '/preferences':
                return 200, save_preferences(db, policy, data)
            if method == 'POST' and route == BASE + '/turns':
                return 200, turn(db, policy, data, authenticate)
            return 404, {}
    except Rejected as error:
        return error.code, {}
    except (UnicodeError, RecursionError):
        return 400, {}
    except (OSError, sqlite3.Error, ValueError):
        return 503, {}
