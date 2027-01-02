"""Stack readiness solution and same-origin HostUI gateway."""
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import signal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if __package__:
    from . import ask, identity
    from .alerts import INBOX, IssueInbox
    from .registry import Registry, register, registration_settings
    from .workspace import BASE, DEMO_RECORDS, PERMISSIONS, Views, principal
else:
    import ask
    import identity
    from alerts import INBOX, IssueInbox
    from registry import Registry, register, registration_settings
    from workspace import BASE, DEMO_RECORDS, PERMISSIONS, Views, principal

UPSTREAM = os.getenv('PIPELINE_HEALTH_URL')
DIST = Path(os.getenv('HOSTUI_DIST', '/app/hostui')).resolve()
MANIFEST = {'id': 'omega-stack', 'api': 1, 'action': 'pipeline.readiness', 'version': '1.0.0'}
PACKAGE = json.dumps(MANIFEST, sort_keys=True, separators=(',', ':')).encode()
DIGEST = 'sha256:' + hashlib.sha256(PACKAGE).hexdigest()
DATABASE = os.getenv('HOSTUI_DB', '/tmp/omega-registry.sqlite')
registry = Registry(DATABASE, int(os.getenv('HOSTUI_GENERATION') or 1),
                    int(os.getenv('HOSTUI_LEASE_SECONDS') or 30)) if UPSTREAM else None
views = Views(DATABASE) if UPSTREAM else None


def can_receive(actor):
    if identity.present(actor):
        return {'notifications.manage', 'errors.read'} <= set(PERMISSIONS.get('operator', ()))
    permissions = PERMISSIONS.get(actor, ())
    return (actor == 'operator' and 'errors.read' in permissions and 'notifications.manage' in permissions
            and principal('Bearer ' + os.getenv('HOSTUI_STACK_TOKEN', '')) == actor)


inbox = IssueInbox(DATABASE, can_receive) if UPSTREAM else None


def load_run():
    with open(os.getenv('HOSTUI_DEMO_RUN', '/app/r1.json'), encoding='utf-8') as source:
        run = json.load(source)
    if (not isinstance(run, dict) or run.get('workspaceId') != 'demo' or run.get('runId') != 'R1'
            or not isinstance(run.get('errors'), list) or not all(isinstance(item, dict) for item in run['errors'])):
        raise ValueError('Invalid run projection')
    return run


def ready():
    if UPSTREAM:
        with urlopen(UPSTREAM, timeout=4) as response:
            return response.status == 200 and json.load(response) == {'status': 'ok'}
    import psycopg
    with psycopg.connect(connect_timeout=3) as conn:
        return conn.execute("SELECT PostGIS_Version(), '[1]'::vector").fetchone() is not None


def locations():
    """Run the fictional demo projection in PostGIS. The browser never chooses SQL or a table."""
    import psycopg
    with psycopg.connect(connect_timeout=3) as conn:
        points = conn.execute('''
            WITH fixes(id, record, at_utc, geom, radius) AS (VALUES
              ('M01', 'M01', '2026-12-15T09:20:00Z', ST_Point(-79.3832, 43.6532, 4326), 0),
              ('M02', 'M02', '2026-12-15T10:15:00Z', ST_Point(-79.3871, 43.6426, 4326), 125),
              ('M02-b', 'M02', '2026-12-15T10:45:00Z', ST_Point(-79.3967, 43.648, 4326), 0),
              ('M04', 'M04', '2026-12-17T11:30:00Z', ST_Point(-79.3903, 43.6595, 4326), 0))
            SELECT id, record, at_utc, ST_Y(geom), ST_X(geom), radius FROM fixes ORDER BY at_utc
        ''').fetchall()
    return [{'id': key, 'recordId': record, 'at': at, 'lat': lat, 'lng': lng, 'radiusMeters': radius,
             'evidence': 'Estimated' if radius else 'Observed'} for key, record, at, lat, lng, radius in points]


def runtime_request(path):
    request = Request(UPSTREAM.removesuffix('/health') + path)
    request.add_unredirected_header('Authorization', 'Bearer ' + os.getenv('HOSTUI_RUNTIME_TOKEN', ''))
    return request


def registered():
    if (os.getenv('HOSTUI_STACK_DIGEST') != DIGEST or not registry or not registry.snapshot()[1]
            or principal('Bearer ' + os.getenv('HOSTUI_RUNTIME_TOKEN', '')) != 'runtime'):
        return False
    try:
        request = runtime_request('/manifest')
        with urlopen(request, timeout=3) as response:
            return (response.geturl() == request.full_url and response.status == 200
                    and response.read(len(PACKAGE) + 1) == PACKAGE)
    except OSError:
        return False


class Handler(BaseHTTPRequestHandler):
    def native_origin(self):
        # Packaged Capacitor assets have local origins. Never enable CORS on the runtime API.
        origin = self.headers.get('Origin')
        path = self.path.partition('?')[0]
        if (UPSTREAM and origin in ('capacitor://localhost', 'https://localhost') and
                (path.startswith('/v1/workspaces/') or path == '/api/solutions/omega-stack/pipeline.readiness'
                 or (path == '/api/identity' and self.command == 'GET'))):
            return origin
        return None

    def do_OPTIONS(self):
        method = self.headers.get('Access-Control-Request-Method')
        requested = {name.strip().lower() for name in self.headers.get('Access-Control-Request-Headers', '').split(',')}
        if (not self.native_origin() or method not in ('GET', 'POST', 'DELETE') or
                'authorization' not in requested or not requested <= {'authorization', 'content-type'}):
            return self.reply(403, {})
        self.reply(204, b'')

    def reply(self, status, data, content_type='application/json'):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(status)
        if origin := self.native_origin():
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Origin', origin)
            if self.command == 'OPTIONS' and status == 204:
                self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE')
                self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, code='-', size='-'):
        # Shared view identifiers and user-supplied query parameters are private.
        self.log_message('%s %s', self.command, code)

    def actor(self):
        headers = self.headers.get_all('Authorization', [])
        if len(headers) != 1:
            return None
        return principal(headers[0]) or (identity.authenticate(headers[0]) if UPSTREAM else None)

    def do_POST(self):
        if not registry:
            return self.reply(404, {})
        role = self.actor()
        if not role:
            return self.reply(403, {})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            limit = 65536 if self.path.startswith(ask.BASE + '/') else 8192
            if not 0 < length <= limit:
                return self.reply(400, {})
            data = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            return self.reply(400, {})
        if self.path.startswith(ask.BASE + '/'):
            return self.reply(*ask.handle(DATABASE, role, self.command, self.path, data, self.actor))
        if self.path == INBOX and self.command == 'POST':
            if 'notifications.manage' not in PERMISSIONS.get(identity.role_of(role), ()):
                return self.reply(403, {})
            return self.notifications(identity.owner(role), data)
        if self.path.startswith(BASE):
            return self.reply(*views.handle(role, self.command, self.path, data))
        if self.path != '/v1/registrations' or self.command != 'POST':
            return self.reply(404, {})
        if role != 'runtime' or not isinstance(data, dict) or data.get('manifestDigest') != DIGEST or os.getenv('HOSTUI_STACK_DIGEST') != DIGEST:
            return self.reply(403, {})
        self.reply(*registry.accept(data, time.time()))

    do_DELETE = do_POST

    def health(self):
        try:
            ok = ready()
        except Exception as exc:
            self.log_error('Pipeline readiness failed: %s', type(exc).__name__)
            ok = False
        self.reply(200 if ok else 503, {'status': 'ok' if ok else 'unavailable'})

    def serve_asset(self, path):
        file = (DIST / ('index.html' if path == '/' else path.lstrip('/'))).resolve()
        if not file.is_relative_to(DIST) or not file.is_file():
            return self.reply(503 if path == '/' else 404, {})
        self.reply(200, file.read_bytes(), mimetypes.guess_type(file.name)[0] or 'application/octet-stream')

    def demo_locations(self):
        request = runtime_request('/locations')
        try:
            with urlopen(request, timeout=4) as response:
                data = json.load(response)
        except (HTTPError, OSError, ValueError):
            return self.reply(503, {})
        allowed = DEMO_RECORDS.get(identity.role_of(self.actor()), ())
        self.reply(200, [item for item in data if item.get('recordId') in allowed])

    def notifications(self, role, data):
        status, preference = inbox.status(role)
        if status != 200:
            return self.reply(status, {})
        if isinstance(data, dict) and set(data) == {'enabled'}:
            if not inbox.preference(role, data['enabled']):
                return self.reply(400, {})
        elif data == {'replay': 'ev-45'} and preference['enabled']:
            try:
                issues = [item for item in load_run()['errors'] if item.get('eventId') == 'ev-45']
                if not issues:
                    return self.reply(404, {})
                inbox.observe(issues, replay_for=role)
            except (OSError, ValueError):
                return self.reply(503, {})
        else:
            return self.reply(400, {})
        self.reply(*inbox.status(role))

    def run_projection(self, path, permissions):
        try:
            run = load_run()
        except (OSError, ValueError):
            return self.reply(503, {})
        issues = run.pop('errors', [])
        if path == '/v1/workspaces/demo/runs/R1':
            return self.reply(200, run)
        if 'errors.read' not in permissions:
            return self.reply(403, {})
        if path == '/v1/workspaces/demo/errors':
            return self.reply(200, issues)
        if path == '/v1/workspaces/demo/errors/ev-45/airflow' and 'airflow.open' in permissions:
            return self.reply(200, {'url': os.environ['HOSTUI_AIRFLOW_TASK_URL']})
        return self.reply(404, {})

    def do_GET(self):
        path = self.path.partition('?')[0]
        if path == '/health' or (path == '/' and not UPSTREAM):
            return self.health()
        if not UPSTREAM:
            if path == '/manifest' and self.actor() == 'runtime':
                return self.reply(200, PACKAGE)
            if path == '/locations' and self.actor() == 'runtime':
                try:
                    return self.reply(200, locations())
                except Exception as error:
                    self.log_error('Location projection unavailable: %s', type(error).__name__)
                    return self.reply(503, {})
            return self.reply(404, {})
        if path == '/' or path.startswith('/assets/'):
            return self.serve_asset(path)
        if path == '/api/identity':
            config = identity.public_config()
            return self.reply(200, config) if config else self.reply(404, {})
        actor = self.actor()
        role = identity.role_of(actor)
        if role not in PERMISSIONS:
            return self.reply(403, {})
        permissions = PERMISSIONS[role]
        if 'errors.read' in permissions and os.getenv('HOSTUI_AIRFLOW_TASK_URL'):
            permissions += ('airflow.open',)
        if path == ask.BASE or path.startswith(ask.BASE + '/'):
            return self.reply(*ask.handle(DATABASE, actor, 'GET', self.path))
        if path == INBOX:
            if 'notifications.manage' not in permissions:
                return self.reply(403, {})
            return self.reply(*inbox.status(identity.owner(actor)))
        if path.startswith(('/v1/workspaces/demo/runs/', '/v1/workspaces/demo/errors')):
            return self.run_projection(path, permissions)
        if path.startswith(BASE):
            return self.reply(*views.handle(actor, 'GET', path))
        if path in ('/api/registry', '/v1/workspaces/stack/solutions'):
            extra, ask_scope = ask.registry_access(actor)
            permissions += extra
            revision, _ = registry.snapshot()
            available = 'stack.execute' in permissions and registered()
            return self.reply(200, {'workspace': 'stack', 'principal': role, 'permissions': permissions,
                                    **({'subject': actor.subject} if isinstance(actor, identity.Actor) else {}),
                                    **({'askScope': ask_scope} if ask_scope else {}),
                                    'demoRecordIds': DEMO_RECORDS.get(role, ()),
                                    'entries': [{**MANIFEST, 'digest': DIGEST}] if available else [], 'revision': revision})
        if path == '/v1/workspaces/demo/locations' and 'locations.read' in permissions and registered():
            return self.demo_locations()
        if path == '/api/solutions/omega-stack/pipeline.readiness' and 'stack.execute' in permissions and registered():
            return self.health()
        self.reply(404, {})


if __name__ == '__main__':
    token = os.getenv('HOSTUI_RUNTIME_TOKEN')
    if not UPSTREAM and token:
        # Fail before advertising readiness. An exception in the worker alone leaves HTTP alive.
        registration_settings(os.environ)
    server = ThreadingHTTPServer(('0.0.0.0', 3000 if UPSTREAM else 8000), Handler)
    stop = Event()
    brokers = os.getenv('KAFKA_BOOTSTRAP_SERVERS')
    workers = []
    if registry and brokers:
        workers.append(Thread(target=registry.relay, args=(brokers, stop), daemon=True))
        workers.append(Thread(target=inbox.relay, args=(brokers, stop, load_run), daemon=True))
    elif not UPSTREAM and token:
        url = os.getenv('HOSTUI_REGISTRY_URL', 'http://web:3000/v1/registrations')
        workers.append(Thread(target=register, args=(url, token, DIGEST, stop), daemon=True))
    for worker in workers:
        worker.start()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    server.timeout = 0.5
    while not stop.is_set():
        server.handle_request()
    for worker in workers:
        worker.join(timeout=4)
    server.server_close()
