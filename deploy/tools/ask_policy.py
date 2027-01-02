"""Server-owned AskΩ agent, document and permission boundaries for HostUI."""
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from . import identity, workspace
else:
    import identity
    import workspace


BASE = '/v1/workspaces/demo/ask'
CORNERS = ('bottom-right', 'bottom-left', 'top-right', 'top-left')
GRANTS = ('ask.use', 'ask.documents', 'ask.prompt', 'ask.mcp')
FIELDS = {'documents': 'ask.documents', 'addendum': 'ask.prompt', 'servers': 'ask.mcp'}
DEFAULT_FILE = Path('/var/lib/omega-hostui/ask.json')
READER = {'id': 'reader', 'name': 'Document reader', 'type': 'reader'}
# The same fictional projection as HostUI's workspace. Never accept document text from the client.
RECORDS = {
    'M01': ('Intake confirmation.eml', 'Avery Chen', '2026-12-15T09:20:00Z', 'Intake confirmed for the morning review.'),
    'M02': ('File transfer.txt', 'Jordan Ellis', '2026-12-15T10:15:00Z', 'The sample files are ready for review.'),
    'M03': ('Review call.txt', 'Avery Chen', '2026-12-16T14:00:00Z', 'Discussed the outstanding document.'),
    'M04': ('Evidence review.ics', 'Morgan Rao', '2026-12-17T11:30:00Z', 'Meet in the records room.'),
    'M05': ('Follow-up requested.txt', 'Jordan Ellis', '2026-12-18T16:00:00Z', 'Please confirm the next review date.'),
    'M06': ('Extraction retry.txt', 'Morgan Rao', '2026-12-20T12:00:00Z', 'The second extraction attempt completed.'),
}


class Rejected(Exception):
    def __init__(self, code):
        self.code = code


def require(condition, code=400):
    if not condition:
        raise Rejected(code)


def text(value, cap, *, empty=False):
    require(isinstance(value, str) and (empty or value.strip()) and len(value) <= cap and '\0' not in value)
    value.encode('utf-8')
    return value.strip()


def names(values, cap=64):
    require(isinstance(values, list) and len(values) <= cap)
    require(all(isinstance(v, str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}', v) for v in values))
    require(len(values) == len(set(values)))
    return values


def entries(items):
    require(isinstance(items, list) and all(isinstance(x, dict) for x in items))
    names([x.get('id') for x in items])
    for item in items:
        text(item.get('name'), 160)
    return {x['id']: x for x in items}


def check_endpoint(item):
    url = text(item.get('url'), 2048)
    parts = urlsplit(url)
    require(parts.hostname and not parts.username and not parts.password and not parts.fragment)
    require(parts.scheme == 'https' or (parts.scheme == 'http' and parts.hostname in ('127.0.0.1', '::1', 'localhost')))
    if 'tokenFile' in item:
        require(Path(text(item['tokenFile'], 1024)).is_absolute())


def configuration():
    path = Path(os.environ.get('HOSTUI_ASK_CONFIG', DEFAULT_FILE))
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if 'HOSTUI_ASK_CONFIG' in os.environ:
            raise
        return {}
    require(len(raw) <= 2_000_000)
    config = json.loads(raw)
    require(isinstance(config, dict) and set(config) <= {'agents', 'documents', 'servers', 'roles'})
    return config


class Policy:
    def __init__(self, actor):
        role = identity.role_of(actor)
        require(role in workspace.PERMISSIONS, 403)
        self.owner = identity.owner(actor)
        config = configuration()
        roles = config.get('roles', {'operator': list(GRANTS)})
        require(isinstance(roles, dict) and set(roles) <= set(workspace.PERMISSIONS))
        grants = names(roles.get(role, []))
        require(set(grants) <= set(GRANTS))
        require('ask.use' in grants, 403)
        self.grants = grants
        self.documents = {}
        for key in workspace.DEMO_RECORDS.get(role, ()):
            if key in RECORDS:
                name, person, at, excerpt = RECORDS[key]
                self.documents[key] = {'id': key, 'name': name, 'worklist': True,
                                       'text': excerpt, 'person': person, 'at': at}
        for key, doc in entries(config.get('documents', [])).items():
            require(key not in RECORDS)
            if role in names(doc.get('roles', ['operator'])):
                self.documents[key] = {'id': key, 'name': doc['name'], 'worklist': False,
                                       'text': text(doc.get('text'), 64000)}
        self.servers = {}
        for key, server in entries(config.get('servers', [])).items():
            check_endpoint(server)
            require(names(server.get('tools'), 16))
            if role in names(server.get('roles', ['operator'])):
                self.servers[key] = server
        self.agents = {}
        for key, agent in entries(config.get('agents', [READER])).items():
            if role not in names(agent.get('roles', list(workspace.PERMISSIONS))):
                continue
            kind = agent.get('type')
            require(kind in ('reader', 'openai', 'graphrag'))
            if kind != 'reader':
                check_endpoint(agent)
                text(agent.get('systemPrompt'), 16000)
                if kind == 'openai':
                    text(agent.get('model'), 256)
            fixed = names(agent.get('defaultDocuments', []))
            allowed = names(agent.get('servers', []), 8)
            require(not allowed or kind != 'reader')
            defaults = names(agent.get('defaultServers', []), 8)
            require(set(defaults) <= set(allowed))
            # A required source cannot be silently omitted for a less privileged user.
            if not set(fixed) <= self.documents.keys() or not set(defaults) <= self.servers.keys():
                continue
            choices = [s for s in allowed if s in self.servers]
            fields = [field for field, grant in FIELDS.items() if grant in grants]
            if 'addendum' in fields and (kind == 'reader' or agent.get('allowAddendum') is not True):
                fields.remove('addendum')
            if 'servers' in fields and not choices:
                fields.remove('servers')
            self.agents[key] = {**agent, 'fields': fields, 'defaultDocuments': fixed,
                                'servers': choices, 'defaultServers': defaults}
        require(self.agents, 403)
        # The registry refresh invalidates open chats when access changes, even within a role.
        access = {key: [agent['fields'], agent['defaultDocuments'], agent['servers'], agent['defaultServers']]
                  for key, agent in self.agents.items()}
        grant = ['demo', self.owner, role, sorted(grants), sorted(self.documents), access]
        self.scope = hashlib.sha256(json.dumps(grant, sort_keys=True).encode()).hexdigest()

    def agent(self, key):
        require(isinstance(key, str) and key in self.agents, 403)
        return self.agents[key]

    def authorize_documents(self, ids, worklist=None):
        for key in names(ids):
            require(key in self.documents, 403)
            if worklist is not None:
                require(self.documents[key]['worklist'] == worklist)
        return ids

    def validate(self, agent, patch):
        require(isinstance(patch, dict) and set(patch) <= FIELDS.keys())
        require(set(patch) <= set(agent['fields']), 403)
        result = {}
        if 'addendum' in patch:
            result['addendum'] = text(patch['addendum'], 2000, empty=True)
        if 'documents' in patch:
            result['documents'] = self.authorize_documents(patch['documents'])
        if 'servers' in patch:
            require(set(names(patch['servers'], 8)) <= set(agent['servers']), 403)
            result['servers'] = patch['servers']
        return result

    def settings(self, agent, saved):
        values = {'documents': [], 'servers': agent['defaultServers'], 'addendum': ''}
        for field, value in saved.items():
            try:
                values.update(self.validate(agent, {field: value}))
            except Rejected:
                # Revoked document/tool selections and addenda are never returned or applied.
                if field == 'servers' and 'servers' in agent['fields']:
                    values['servers'] = []
        return values

    def catalog(self, corner, settings):
        agents = []
        for key, agent in self.agents.items():
            choices = [{'id': s, 'name': self.servers[s]['name']} for s in agent['servers']]
            agents.append({'id': key, 'name': agent['name'], 'type': agent['type'],
                           'defaultDocuments': agent['defaultDocuments'], 'fields': agent['fields'],
                           'servers': choices, 'settings': self.settings(agent, settings.get(key, {}))})
        docs = [{k: d[k] for k in ('id', 'name', 'worklist')} for d in self.documents.values()]
        return {'scope': self.scope, 'corner': corner, 'documents': docs, 'agents': agents}


def registry_access(actor):
    try:
        policy = Policy(actor)
        return tuple(policy.grants), policy.scope
    except (OSError, ValueError, Rejected, RecursionError):
        return (), None
