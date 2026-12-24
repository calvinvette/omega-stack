import json
import unittest
from unittest.mock import call, patch

from deploy.local.build import build


class LocalBuildTests(unittest.TestCase):
    def setUp(self):
        self.config = json.dumps({'services': {
            'web': {'image': 'trial:web', 'build': {'context': '/stack',
                    'dockerfile': 'deploy/Web.Containerfile', 'additional_contexts': {'hostui': '/path with spaces/ui'}}},
            'database': {'image': 'external'},
            'pipeline': {'build': {'context': '/stack'}},
        }})

    @patch('deploy.local.build.subprocess.run')
    @patch('deploy.local.build.subprocess.check_output')
    @patch('deploy.local.build.Path.is_file', return_value=True)
    def test_podman_builds_only_web_natively(self, exists, config, run):
        config.return_value = self.config
        build('podman', [])
        config.assert_called_once_with(['podman', 'compose', 'config', '--format', 'json'])
        self.assertEqual(run.call_args_list, [
            call(['podman', 'build', '--build-context', 'hostui=/path with spaces/ui', '--file',
                  '/stack/deploy/Web.Containerfile', '--tag', 'trial:web', '/stack'], check=True),
            call(['podman', 'compose', 'build', 'pipeline'], check=True),
        ])
        run.reset_mock()
        build('podman', ['web'])
        self.assertEqual(run.call_count, 1)

    @patch('deploy.local.build.subprocess.run')
    def test_docker_and_unrelated_services_keep_the_compose_build(self, run):
        build('docker', [])
        build('podman', ['pipeline'])
        self.assertEqual(run.call_args_list, [call(['docker', 'compose', 'build'], check=True),
                                             call(['podman', 'compose', 'build', 'pipeline'], check=True)])
