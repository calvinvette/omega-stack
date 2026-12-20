import runpy
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
catalog = runpy.run_path(str(ROOT / 'deploy/opensharing/start.py'))['catalog']


class OpenSharingTests(unittest.TestCase):
    def test_no_implicit_data_access(self):
        env = {'OPENSHARING_ADMIN_TOKEN': 'a' * 48}
        self.assertEqual(catalog(env)['assets'], [])
        with self.assertRaises(ValueError):
            catalog(dict(env, AWS_ACCESS_KEY_ID='reader'))
        with self.assertRaises(ValueError):
            catalog({'OPENSHARING_ADMIN_TOKEN': 'changeme'})
        service = yaml.safe_load((ROOT / 'compose.yml').read_text())['services']['opensharing']
        self.assertNotIn('RUSTFS_SECRET_KEY', str(service))
        self.assertNotIn('LAKEFS_SECRET_KEY', str(service))
        self.assertNotIn('SHARING_TOKEN:', str(service))

    def test_catalog_scope(self):
        env = dict(OPENSHARING_ADMIN_TOKEN='a' * 48, AWS_ACCESS_KEY_ID='reader',
                   AWS_SECRET_ACCESS_KEY='reader-value', OPENSHARING_TABLE_URI='s3://bucket/delta/foo')
        result = catalog(env)
        self.assertEqual(len(result['assets']), 1)
        self.assertEqual(result['assets'][0]['storageLocation'], 's3://bucket/delta/foo/')
        self.assertNotIn('reader-value', str(result))
        with self.assertRaises(ValueError):
            catalog(dict(env, OPENSHARING_TABLE_URI='s3://bucket/'))
