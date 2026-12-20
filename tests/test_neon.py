import unittest
from deploy.neon import control


class NeonTests(unittest.TestCase):
    def test_reserved_parent_and_bad_refs(self):
        for name in ('main', '', '../x', '-agent', 'with space', 'x\n', 'a//b'):
            with self.assertRaises(ValueError):
                control.child_name(name)
        self.assertNotEqual(control.child_name('feature/a'), control.child_name('feature-a'))

    def test_timeline_links_to_exact_parent(self):
        parent, child = 'a' * 32, 'b' * 32
        self.assertEqual(control.fork_request(child, parent, '0/1AF8'), {
            'new_timeline_id': child, 'ancestor_timeline_id': parent,
            'ancestor_start_lsn': '0/1AF8', 'pg_version': 17})
        with self.assertRaises(ValueError):
            control.fork_request(parent, parent, '0/1AF8')

    def test_lake_branch_response_is_plain_text(self):
        from unittest.mock import patch
        details = '[{"Config":{"Env":["LAKEFS_INSTALLATION_ACCESS_KEY_ID=test","LAKEFS_INSTALLATION_SECRET_ACCESS_KEY=test"]},"NetworkSettings":{"Ports":{"8000/tcp":[{"HostPort":"8000"}]}}}]'
        with patch.object(control, 'pod', return_value=details), patch.object(control, 'urlopen') as call:
            call.return_value.__enter__.return_value.read.return_value = b'6d5ab5a1'
            self.assertEqual(control.lake('branches', {'name': 'demo'}), '6d5ab5a1')

    def test_resume_only_completed_expired_branches(self):
        from unittest.mock import patch
        for phase in ('ready', 'provisioning'):
            with patch.object(control, 'read', return_value={'phase': phase}):
                with self.assertRaises(ValueError):
                    control.resume('demo', '1h')
        with self.assertRaises(ValueError):
            control.resume('main', '1h')

    def test_delete_protects_main(self):
        with self.assertRaises(ValueError):
            control.discard('main')

    def test_ttl(self):
        self.assertEqual(control.lifetime('24h'), 86400)
        for invalid in ('0h', '-1h', '1', '999d'):
            with self.assertRaises(ValueError):
                control.lifetime(invalid)

    def test_only_the_registered_pageserver_generation_can_delete_layers(self):
        from deploy.neon.authority import respond
        tenant = 'a' * 32
        with self.assertRaises(ValueError):
            respond(tenant, '/re-attach', {'node_id': 2})
        with self.assertRaises(ValueError):
            respond(tenant, '/other', {})
        data = respond(tenant, '/re-attach', {'node_id': 1})['tenants']
        self.assertEqual([(r['id'], r['gen']) for r in data], [(tenant, 1)])
        checks = [{'id': tenant, 'gen': 1}, {'id': tenant, 'gen': 2}, {'id': 'b'*32, 'gen': 1}]
        result = respond(tenant, '/validate', {'tenants': checks})['tenants']
        self.assertEqual([r['valid'] for r in result], [True, False, False])

    def test_hba_blocks_inherited_logins(self):
        rules = control.access_rules('omega_agent')
        self.assertIn('host legal_cases omega_agent 0.0.0.0/0 scram-sha-256', rules)
        self.assertNotIn('host all all 0.0.0.0/0 trust', rules)
        self.assertIn('host all all 0.0.0.0/0 reject', rules)
