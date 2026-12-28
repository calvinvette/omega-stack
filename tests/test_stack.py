import importlib.util
import json
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'deploy/tools'))
import branch
import sharing

spec = importlib.util.spec_from_file_location('render', ROOT / 'deploy/k8s/render.py')
kube = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kube)


class StackTests(unittest.TestCase):
    def test_refs(self):
        ids = set()
        for ref in ['a/b', 'a-b', 'A-B', 'a' * 200, 'feature/東京']:
            name = branch.branch_id(ref)
            self.assertRegex(name, r'^git-[a-z0-9-]{1,59}$')
            self.assertLessEqual(len(branch.database(name)), 63)
            ids.add(name)
        self.assertEqual(len(ids), 5)
        with self.assertRaises(ValueError):
            branch.fork('main', 'main')

    def test_sharing_boundary(self):
        signer = Mock()
        for name in ['../postgres/database.dump', '/key.parquet', 's3://other/f.parquet',
                     '%2e%2e/private.parquet', 'subdir/file.parquet', 'file.parquet?version=1']:
            with self.assertRaises(ValueError):
                sharing.file_action({'path': name}, 'abc', signer)
        signer.generate_presigned_url.assert_not_called()
        sharing.file_action({'path': 'part-1.snappy.parquet', 'size_bytes': 12}, 'abc', signer)
        self.assertEqual(signer.generate_presigned_url.call_args.kwargs['Params']['Key'],
                         'abc/tables/locations/part-1.snappy.parquet')

    def test_manifest(self):
        mgr = runpy.run_path(str(ROOT / 'scripts/config-manager'))
        manifest = mgr['load_manifest']()
        self.assertEqual(mgr['render_env'](manifest, {}, [], example=True),
                         (ROOT / '.env.example').read_text())
        self.assertTrue(all(v['example'].startswith(('example-', 'changeme'))
                            for v in manifest if v['sensitive'] and v['example']))

    def test_cluster_contract(self):
        docs = list(kube.render('registry.test/ns'))
        self.assertEqual(docs, [doc for n in range(len(kube.CONFIG['stages']))
                                for doc in kube.render('registry.test/ns', n)])
        self.assertNotIn('${', json.dumps(docs))
        claims = {d['metadata']['name'] for d in docs if d['kind'] == 'PersistentVolumeClaim'}
        self.assertEqual(claims, set(kube.STACK['volumes']))
        keys = {i['key'] for i in json.loads((ROOT / 'config/config-manifest.json').read_text())}
        for doc in docs:
            if doc['kind'] not in ('Job', 'Deployment'):
                continue
            pod = doc['spec']['template']['spec']
            c = pod['containers'][0]
            self.assertNotIn('hostPort', str(pod))
            for env in c['env']:
                if 'secretKeyRef' in env.get('valueFrom', {}):
                    self.assertIn(env['valueFrom']['secretKeyRef']['key'], keys)
            if c['name'] == 'kafka':
                self.assertNotIn('HOST://', str(c['env']))
            if c['name'] == 'delta-sharing':
                self.assertNotIn('PGPASSWORD', str(c))
            self.assertTrue(all(v['name'] in claims for v in pod.get('volumes', [])))

    def test_python_healthchecks_survive_podman_compose(self):
        import shlex
        for service in ('pipeline', 'web'):
            with self.subTest(service=service):
                # Podman's Compose API splits whitespace in CMD arguments, including Python code.
                check = kube.STACK['services'][service]['healthcheck']['test']
                self.assertEqual(check[0], 'CMD-SHELL')
                executable, option, program = shlex.split(check[1])
                self.assertEqual((executable, option), ('python3', '-c'))
                compile(program, '<healthcheck>', 'exec')
                self.assertIn('/health', program)

    def test_local_exposure_and_order(self):
        stages = {name: idx for idx, stage in enumerate(kube.CONFIG['stages']) for name in stage}
        for name, service in kube.STACK['services'].items():
            for port in service.get('ports', []):
                self.assertTrue(port.startswith('${STACK_BIND_ADDRESS:-127.0.0.1}:'),
                                f'{name} must publish through STACK_BIND_ADDRESS')
            for dep in service.get('depends_on', {}):
                self.assertLessEqual(stages[dep], stages[name])
