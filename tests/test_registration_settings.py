"""A configured pipeline must be able to renew before it starts serving health."""
import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'deploy' / 'tools'


class StartupTests(unittest.TestCase):
    def test_bad_registration_settings_fail_before_binding_the_port(self):
        for key, value in (('GENERATION', '0'), ('GENERATION', str(2**63)), ('RENEW_SECONDS', '30'),
                           ('RENEW_SECONDS', '0'), ('LEASE_SECONDS', '4'), ('LEASE_SECONDS', 'bad')):
            env = {'HOSTUI_RUNTIME_TOKEN': 'synthetic', 'HOSTUI_' + key: value}
            with self.subTest(key=key, value=value), patch.dict(os.environ, env, clear=True), \
                    patch.object(sys, 'path', [str(TOOLS), *sys.path]), \
                    patch('http.server.ThreadingHTTPServer', side_effect=AssertionError('attempted to serve')):
                with self.assertRaises(ValueError):
                    runpy.run_path(str(TOOLS / 'status.py'), run_name='__main__')
