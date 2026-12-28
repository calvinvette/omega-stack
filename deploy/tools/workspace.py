"""Trial permissions and saved worklist queries for the fictional demo workspace."""
from contextlib import closing
import json
import os
import re
import secrets
import sqlite3
from uuid import uuid4

if __package__:
    from .identity import owner, requires_oidc, role_of
else:
    from identity import owner, requires_oidc, role_of


PERMISSIONS = {
    'operator': ('stack.execute', 'views.read', 'views.write', 'views.share', 'locations.read', 'errors.read',
                 'notifications.manage'),
    'viewer': ('views.read',),
}
# Explicit scopes for the bundled fictional workspace. The browser cannot choose its role.
DEMO_RECORDS = {
    'operator': ('M01', 'M02', 'M03', 'M04', 'M05', 'M06'),
    'viewer': ('M01', 'M02'),
}
CREDENTIALS = {'operator': 'HOSTUI_STACK_TOKEN', 'viewer': 'HOSTUI_VIEWER_TOKEN', 'runtime': 'HOSTUI_RUNTIME_TOKEN'}
COLUMNS = {'title', 'kind', 'person', 'at'}
KINDS = ('', 'Email', 'Text', 'Voicemail', 'Appointment', 'Incident', 'Holiday', 'Call')
BASE = '/v1/workspaces/demo/views'
VIEW_ROUTE = re.compile(BASE + r'(?:/([a-f0-9]{32})(/share)?)?')


def principal(header):
    matches = []
    for role, name in CREDENTIALS.items():
        token = os.getenv(name, '')
        if token and secrets.compare_digest(header.encode(), ('Bearer ' + token).encode()):
            matches.append(role)
    # Reusing the machine credential as a browser credential must fail closed.
    if len(matches) != 1 or (matches[0] != 'runtime' and requires_oidc()):
        return None
    return matches[0]


def valid_view(view):
    if not isinstance(view, dict) or set(view) != {'name', 'kind', 'columns', 'query', 'sorts', 'size', 'page'}:
        return False
    if not isinstance(view['name'], str) or not 1 <= len(view['name'].strip()) <= 100:
        return False
    if not isinstance(view['query'], str) or len(view['query']) > 500 or view['kind'] not in KINDS:
        return False
    if (type(view['page']) is not int or not 0 <= view['page'] < 10**6
            or type(view['size']) is not int or view['size'] not in (3, 5, 10, 25)):
        return False
    columns = view['columns']
    if not isinstance(columns, list) or not columns or not all(isinstance(col, str) and col in COLUMNS for col in columns):
        return False
    if len(columns) != len(set(columns)) or not isinstance(view['sorts'], list):
        return False
    fields = set()
    for item in view['sorts']:
        if not isinstance(item, dict) or set(item) != {'field', 'desc'} or type(item['desc']) is not bool:
            return False
        if not isinstance(item['field'], str) or item['field'] not in COLUMNS or item['field'] in fields:
            return False
        fields.add(item['field'])
    return True


def serialize(row, role):
    result = {'view': json.loads(row['payload']), 'version': row['version']}
    if row['owner'] == owner(role):
        result.update(id=row['id'], link=row['link'])
    else:
        result['id'] = row['link']
    # Resolve records again for the current principal. Never store results in a view.
    result['references'] = DEMO_RECORDS.get(role_of(role), ())
    return result


class Views:
    def __init__(self, database):
        self.database = database
        with closing(sqlite3.connect(database)) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS views (
                id TEXT PRIMARY KEY, owner TEXT, name TEXT, version INTEGER,
                payload TEXT, link TEXT UNIQUE, UNIQUE(owner,name))''')

    def handle(self, role, method, path, data=None):
        route = VIEW_ROUTE.fullmatch(path)
        if not route:
            return 404, {}
        key, share = route.groups()
        permissions = PERMISSIONS.get(role_of(role), ())
        action = 'views.read' if method == 'GET' else 'views.share' if share else 'views.write'
        if action not in permissions:
            return 403, {}
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            if method == 'GET' and not key:
                rows = db.execute('SELECT * FROM views WHERE owner=? ORDER BY name', (owner(role),))
                return 200, [serialize(row, role) for row in rows]
            if method == 'GET' and not share:
                row = db.execute('SELECT * FROM views WHERE (id=? AND owner=?) OR link=?', (key, owner(role), key)).fetchone()
                return (200, serialize(row, role)) if row else (404, {})
            db.execute('BEGIN IMMEDIATE')
            if method == 'POST' and not key:
                return self.save(db, role, data)
            if not key:
                return 404, {}
            row = db.execute('SELECT * FROM views WHERE id=? AND owner=?', (key, owner(role))).fetchone()
            if not row:
                return 404, {}
            if (not isinstance(data, dict) or type(data.get('version')) is not int
                    or data['version'] != row['version']):
                return 409, {}
            if method == 'DELETE' and not share:
                db.execute('DELETE FROM views WHERE id=?', (key,))
                return 200, {}
            if method != 'POST' or not share or type(data.get('shared')) is not bool:
                return 400, {}
            link = (row['link'] or uuid4().hex) if data['shared'] else None
            db.execute('UPDATE views SET link=?, version=version+1 WHERE id=?', (link, key))
            return 200, serialize(db.execute('SELECT * FROM views WHERE id=?', (key,)).fetchone(), role)

    def save(self, db, role, data):
        if not isinstance(data, dict) or not valid_view(data.get('view')):
            return 400, {}
        view = data['view']
        key = data.get('id')
        if key is not None and (not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key)):
            return 400, {}
        try:
            if key:
                if type(data.get('version')) is not int:
                    return 400, {}
                sql = 'UPDATE views SET name=?, payload=?, version=version+1 WHERE id=? AND owner=? AND version=?'
                if not db.execute(sql, (view['name'], json.dumps(view), key, owner(role), data['version'])).rowcount:
                    return 409, {}
            else:
                key = uuid4().hex
                db.execute('INSERT INTO views VALUES (?,?,?,1,?,NULL)', (key, owner(role), view['name'], json.dumps(view)))
        except sqlite3.IntegrityError:
            return 409, {}
        return 200, serialize(db.execute('SELECT * FROM views WHERE id=?', (key,)).fetchone(), role)
