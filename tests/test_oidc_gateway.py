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
