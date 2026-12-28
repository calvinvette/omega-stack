import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from deploy.tools import identity


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.uid = str(uuid4())
        self.issuer = 'https://id.example.org:8443/realms/omega'
        self.claims = dict(active=True, iss=self.issuer, aud='omega-stack', azp='omega-hostui',
                           typ='Bearer', email_verified=True, sub=self.uid, iat=990, exp=1060,
                           realm_access={'roles': ['stack-operator']}, preferred_username='tester')

    def test_saved_views_follow_subject_not_role(self):
        from deploy.tools.workspace import BASE, Views
        alice = identity.actor_for(self.claims, self.issuer, 1000)
        bob = identity.actor_for(dict(self.claims, sub=str(uuid4())), self.issuer, 1000)
        viewer = identity.Actor(self.issuer, self.uid, 'viewer', 1060)
        view = dict(name='Private', kind='', columns=['title'], query='', sorts=[], size=3, page=0)
        with tempfile.TemporaryDirectory() as tmp:
            views = Views(Path(tmp, 'saved.sqlite'))
            status, item = views.handle(alice, 'POST', BASE, {'view': view})
            self.assertEqual(status, 200)
            path = BASE + '/' + item['id']
            self.assertEqual(views.handle(bob, 'GET', BASE), (200, []))
            self.assertEqual(views.handle(bob, 'GET', path)[0], 404)
            self.assertEqual(views.handle(bob, 'DELETE', path, {'version': 1})[0], 404)
            self.assertEqual(views.handle(viewer, 'POST', BASE, {'view': view})[0], 403)
            self.assertEqual(views.handle(viewer, 'GET', path)[1]['references'], ('M01', 'M02'))
            _, shared = views.handle(alice, 'POST', path + '/share', {'version': 1, 'shared': True})
            self.assertNotIn('link', views.handle(bob, 'GET', BASE + '/' + shared['link'])[1])
            self.assertEqual(views.handle(bob, 'POST', BASE, {'view': view})[0], 200)

    def test_distinguish_user_and_role(self):
        actor = identity.actor_for(self.claims, self.issuer, 1000)
        self.assertEqual(actor.subject, self.uid)
        self.assertEqual(actor.role, 'operator')
        self.assertEqual(identity.owner(actor), self.issuer + '#' + self.uid)
        self.assertEqual(identity.role_of(actor), 'operator')
        self.assertEqual(identity.role_of('runtime'), 'runtime')
        self.assertEqual(identity.owner('viewer'), 'viewer')
        downgraded = dict(self.claims, preferred_username='new-name', realm_access={'roles': ['stack-viewer']})
        viewer = identity.actor_for(downgraded, self.issuer, 1000)
        self.assertEqual(viewer.role, 'viewer')
        self.assertEqual(identity.owner(actor), identity.owner(viewer))
        self.assertNotEqual(identity.owner(actor), identity.owner(identity.actor_for(
            dict(self.claims, sub=str(uuid4())), self.issuer, 1000)))

    def test_reject_cross_service_runtime_and_invalid_claims(self):
        for key, value in [('active', False), ('active', 1), ('typ', 'ID'), ('typ', 'Refresh'),
                           ('iss', 'https://example.org'), ('sub', 'operator'), ('sub', self.uid.upper()),
                           ('aud', 'omega-factory'), ('aud', ['omega-stack', 'omega-factory']),
                           ('azp', 'omega-factory-ui'), ('email_verified', 'true'), ('email_verified', False),
                           ('exp', 1000), ('exp', True), ('iat', 1070), ('exp', None),
                           ('realm_access', None), ('realm_access', {'roles': 'stack-operator'}),
                           ('realm_access', {'roles': ['runtime', 'factory-operator']}), ('realm_access', {})]:
            with self.subTest(claim=key, value=value):
                self.assertIsNone(identity.actor_for(dict(self.claims, **{key: value}), self.issuer, 1000))

    def test_never_accept_unverified_or_cached_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, 'stack.json')
            file.write_text(json.dumps({'issuer': self.issuer, 'origin': 'https://id.example.org:8444',
                                        'secret': 'a' * 48, 'factory': 'https://id.example.org:8445'}))
            file.chmod(0o600)
            with patch.dict(os.environ, {'HOSTUI_OIDC_FILE': str(file)}), \
                    patch.object(identity, 'introspect', side_effect=[self.claims, {'active': False}, OSError()]) as verify, \
                    patch.object(identity.time, 'time', return_value=1000):
                public = identity.public_config()
                self.assertEqual(set(public), {'issuer', 'clientId', 'origin', 'factory'})
                self.assertNotIn('a' * 48, json.dumps(public))
                for value in ('', 'Basic a', 'Bearer static', 'Bearer .././.', 'Bearer a.b.c\n'):
                    self.assertIsNone(identity.authenticate(value))
                self.assertEqual(verify.call_count, 0)
                self.assertEqual(identity.authenticate('Bearer a.b.c').subject, self.uid)
                self.assertIsNone(identity.authenticate('Bearer a.b.c'))
                self.assertIsNone(identity.authenticate('Bearer a.b.c'))
                self.assertEqual(verify.call_count, 3)
                file.write_text(json.dumps({'issuer': 'http://evil.example', 'secret': 'bad'}))
                self.assertIsNone(identity.public_config())
