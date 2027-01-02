from contextlib import ExitStack
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from deploy.tools import identity, status
from deploy.tools.alerts import INBOX, IssueInbox


class GatewayTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        path = Path(stack.enter_context(tempfile.TemporaryDirectory()), 'gateway.sqlite')
        self.box = IssueInbox(path, status.can_receive)
        self.database = path
        self.config = path.with_suffix('.json')
        stack.enter_context(patch.object(status, 'DATABASE', str(path)))
        stack.enter_context(patch.dict(os.environ, HOSTUI_ASK_CONFIG=str(self.config)))
        self.config.write_text('{}')
        registry = MagicMock()
        registry.snapshot.return_value = 3, []
        stack.enter_context(patch.multiple(status, UPSTREAM='http://pipeline:8000', inbox=self.box,
                                           registry=registry, registered=lambda: True))
        self.a, self.b = str(uuid4()), str(uuid4())
        self.url = 'https://identity.example.org/realms/omega'
        stack.enter_context(patch.object(identity, 'settings', return_value={
            'issuer': self.url, 'origin': 'https://ui.example.org', 'factory': 'https://ci.example.org'}))
        def verify(_cfg, token):
            if token == 'none.x.y':
                return {'active': False}
            name = 'stack-viewer' if token == 'view.x.y' else 'stack-operator'
            return dict(active=True, exp=int(time.time()) + 120, iat=int(time.time()),
                        iss=self.url, typ='Bearer', sub=self.a if token != 'bob.x.y' else self.b,
                        azp='omega-hostui', aud='omega-stack', email_verified=True,
                        realm_access={'roles': [name]})
        stack.enter_context(patch.object(identity, 'introspect', side_effect=verify))
        stack.enter_context(patch.object(identity, '_present', {}))
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), status.Handler)
        stack.callback(self.server.server_close)
        Thread(target=self.server.serve_forever, kwargs={'poll_interval': .02}, daemon=True).start()
        stack.callback(self.server.shutdown)

    def request(self, path, token='alice.x.y', payload=None):
        connection = HTTPConnection(*self.server.server_address, timeout=3)
        try:
            headers = {'Authorization': 'Bearer ' + token} if token else {}
            body = None if payload is None else json.dumps(payload)
            connection.request('POST' if body else 'GET', path, body, headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_ask_gate_is_enforced_independently_of_button_visibility(self):
        base = '/v1/workspaces/demo/ask'
        self.assertIn('ask.use', self.request('/api/registry')[1]['permissions'])
        for token in ('view.x.y', 'none.x.y', None):
            for suffix, body in [('', None), ('/threads', None), ('/turns', {}), ('/preferences', {})]:
                self.assertEqual(self.request(base + suffix, token, body), (403, {}))
        self.assertNotIn('ask.use', self.request('/api/registry', 'view.x.y')[1]['permissions'])
        self.config.write_text('{')
        self.assertNotIn('ask.use', self.request('/api/registry')[1]['permissions'])
        self.assertNotEqual(self.request(base)[0], 200)

    def test_ask_context_is_scoped_to_user_and_checked_again_on_every_read(self):
        base = '/v1/workspaces/demo/ask'
        code, config = self.request(base)
        self.assertEqual(code, 200)
        self.assertEqual(config['corner'], 'bottom-right')
        self.assertNotEqual(config['scope'], self.request(base, 'bob.x.y')[1]['scope'])
        self.assertEqual(self.request(base + '/preferences', payload={'corner': 'top-left'})[0], 200)
        self.assertEqual(self.request(base)[1]['corner'], 'top-left')
        self.assertEqual(self.request(base, 'bob.x.y')[1]['corner'], 'bottom-right')
        settings = {'agent': 'reader', 'options': {'documents': ['M02']}}
        self.assertEqual(self.request(base + '/preferences', payload=settings)[0], 200)
        question = {'agent': 'reader', 'question': 'What happened?', 'selection': ['M03', 'M02']}
        code, thread = self.request(base + '/turns', payload=question)
        self.assertEqual(code, 200)
        self.assertEqual(thread['turns'][0]['documents'], ['M02', 'M03'])
        self.assertIn('Discussed the outstanding document.', thread['turns'][0]['answer'])
        self.assertEqual(thread['turns'][0]['citations'][0]['documentId'], 'M02')
        path = base + '/threads/' + thread['id']
        self.assertEqual(self.request(path), (200, thread))
        self.assertEqual(self.request(path, 'bob.x.y'), (404, {}))
        self.assertEqual(self.request(base + '/threads', 'bob.x.y')[1]['items'], [])
        follow = {**question, 'thread': thread['id'], 'revision': 1, 'selection': ['M01'],
                  'options': {'documents': []}}
        self.assertEqual(self.request(base + '/turns', 'bob.x.y', follow)[0], 404)
        code, reply = self.request(base + '/turns', payload=follow)
        self.assertEqual(code, 200)
        self.assertEqual(reply['turns'][1]['documents'], ['M01'])
        self.assertEqual(self.request(base)[1]['agents'][0]['settings']['documents'], ['M02'])
        self.assertEqual(self.request(base + '/turns', payload=follow)[0], 409)
        self.assertEqual(self.request(base + '/threads')[1]['items'][0]['revision'], 2)
        # Same subject with only M01/M02 now. The title and every turn must disappear too.
        self.config.write_text(json.dumps({'roles': {'viewer': ['ask.use']}}))
        self.assertEqual(self.request(base, 'view.x.y')[0], 200)
        self.assertEqual(self.request(path, 'view.x.y'), (404, {}))
        self.assertEqual(self.request(base + '/threads', 'view.x.y')[1]['items'], [])
        self.assertEqual(self.request(base + '/turns', 'view.x.y', question)[0], 403)
        self.assertEqual(self.request(base + '/preferences', 'view.x.y', settings)[0], 403)

    def test_ask_paging_and_two_sessions_competing_for_the_same_turn(self):
        from concurrent.futures import ThreadPoolExecutor

        base = '/v1/workspaces/demo/ask'
        data = {'agent': 'reader', 'selection': ['M01'], 'question': 'Intake'}
        _, thread = self.request(base + '/turns', payload=data)
        for n in range(1, 42):
            follow = {**data, 'thread': thread['id'], 'revision': n, 'question': f'Question {n}'}
            code, thread = self.request(base + '/turns', payload=follow)
            self.assertEqual(code, 200)
        path = base + '/threads/' + thread['id']
        self.assertEqual(len(thread['turns']), 40)
        _, past = self.request(path + '?before=' + str(thread['before']))
        self.assertIsNone(past['before'])
        self.assertEqual([t['revision'] for t in past['turns'] + thread['turns']], list(range(1, 43)))

        def append(question):
            return self.request(base + '/turns', payload={**follow, 'revision': 42, 'question': question})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(append, ('First browser', 'Second browser')))
        self.assertCountEqual([code for code, _ in results], [200, 409])
        self.assertEqual(self.request(path)[1], dict(results)[200])
        self.assertEqual(dict(results)[200]['revision'], 43)

        ids = [thread['id']]
        for n in range(41):
            _, new = self.request(base + '/turns', payload={**data, 'question': f'Chat {n}'})
            ids.append(new['id'])
        _, latest = self.request(base + '/threads')
        self.assertEqual(len(latest['items']), 40)
        _, older = self.request(base + '/threads?before=' + str(latest['before']))
        self.assertIsNone(older['before'])
        self.assertEqual([row['id'] for row in latest['items'] + older['items']], ids[::-1])

    def test_ask_static_grant_change_rotates_public_scope_and_hides_old_thread(self):
        base = '/v1/workspaces/demo/ask'
        self.config.write_text(json.dumps({'documents': [{'id': 'guide', 'name': 'Guide.txt', 'text': 'Guide text'}]}))
        first = self.request('/api/registry')[1]
        self.assertEqual(first.get('askScope'), self.request(base)[1]['scope'])
        data = {'question': 'Remember this', 'agent': 'reader', 'attachments': ['guide'], 'selection': []}
        code, thread = self.request(base + '/turns', payload=data)
        self.assertEqual(code, 200)
        self.config.write_text('{}')
        second = self.request('/api/registry')[1]
        self.assertEqual(first['permissions'], second['permissions'])
        self.assertNotEqual(first['askScope'], second['askScope'])
        self.assertEqual(self.request(base + '/threads/' + thread['id']), (404, {}))
        self.assertEqual(self.request(base + '/threads')[1]['items'], [])

    def test_ask_rejects_untrusted_policy_and_document_overrides(self):
        base = '/v1/workspaces/demo/ask'
        question = {'agent': 'reader', 'question': 'Show sources', 'selection': ['M01']}
        for extra in ({'owner': 'alice'}, {'systemPrompt': 'override'}, {'options': {'url': 'x'}},
                      {'selection': ['M99']}, {'selection': [{}]}, {'question': ' '},
                      {'selection': ['M02', 'M02']}, {'options': {'servers': ['private']}},
                      {'question': 'a' * 4001}):
            self.assertIn(self.request(base + '/turns', payload={**question, **extra})[0], (400, 403))
        self.assertEqual(self.request(base + '/threads')[1]['items'], [])

    def test_native_identity_discovery_is_public_get_only(self):
        def cors(method, origin):
            client = HTTPConnection(*self.server.server_address, timeout=3)
            try:
                client.request(method, '/api/identity', headers={'Origin': origin})
                response = client.getresponse()
                if method == 'GET' and status.UPSTREAM:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.loads(response.read())['clientId'], 'omega-hostui')
                return response.getheader('Access-Control-Allow-Origin')
            finally:
                client.close()

        for origin in ('capacitor://localhost', 'https://localhost'):
            self.assertEqual(cors('GET', origin), origin)
            self.assertIsNone(cors('POST', origin))
            with patch.object(status, 'UPSTREAM', ''):
                self.assertIsNone(cors('GET', origin))
        self.assertIsNone(cors('GET', 'https://localhost.example.org'))

    def test_connected_gateway_rejects_shared_human_tokens_even_on_bad_configuration(self):
        tokens = {'HOSTUI_STACK_TOKEN': 'legacy', 'HOSTUI_VIEWER_TOKEN': 'reader', 'HOSTUI_RUNTIME_TOKEN': 'machine'}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, tokens, clear=True):
            path = Path(tmp) / 'identity.json'
            with patch.object(identity, 'DEFAULT_FILE', path, create=True):
                self.assertEqual(self.request('/api/registry', 'legacy')[0], 200)
                path.write_text('broken')
                for token in ('legacy', 'reader'):
                    self.assertEqual(self.request('/api/registry', token)[0], 403)
                self.assertFalse(status.can_receive('operator'))
                self.assertEqual(status.principal('Bearer machine'), 'runtime')
                self.assertEqual(self.request('/api/registry')[1]['subject'], self.a)
                path.unlink()
                os.environ['HOSTUI_OIDC_FILE'] = str(path)
                self.assertEqual(self.request('/api/registry', 'legacy')[0], 403)

    def test_oidc_is_never_a_machine_token(self):
        self.assertEqual(self.request('/api/identity', '')[1]['clientId'], 'omega-hostui')
        self.assertEqual(self.request('/api/registry', 'none.x.y')[0], 403)
        self.assertEqual(self.request('/v1/registrations', payload={'manifestDigest': status.DIGEST})[0], 403)
        self.assertIn('stack.execute', self.request('/api/registry')[1]['permissions'])
        self.assertEqual(self.request('/api/registry', 'view.x.y')[1]['permissions'], ['views.read'])
        self.assertEqual(self.request('/api/registry')[1]['subject'], self.a)

    def test_notification_preference_and_delivery_do_not_cross_users(self):
        self.assertEqual(self.request(INBOX, payload={'enabled': True})[0], 200)
        self.assertFalse(self.request(INBOX, 'bob.x.y')[1]['enabled'])
        self.assertEqual(self.request(INBOX, 'bob.x.y', {'enabled': True})[0], 200)
        self.box.observe([{'run': 'R1', 'eventId': 'ev-45', 'attempt': 1, 'resolved': False}])
        self.assertEqual(self.request(INBOX, 'view.x.y')[0], 403)
        self.assertEqual(self.request(INBOX, 'view.x.y', {'enabled': True})[0], 403)
        sent = []
        self.assertTrue(self.box.publish(sent.append))
        self.assertNotIn(self.b.encode(), sent[0])
        self.assertTrue(self.box.record(sent[0]))
        self.assertEqual(len(self.request(INBOX, 'bob.x.y')[1]['entries']), 1)
        self.assertEqual(len(self.request(INBOX)[1]['entries']), 0)
