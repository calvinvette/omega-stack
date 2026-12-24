"""Build the Compose images, including HostUI on a Podman socket."""
import json
import os
from pathlib import Path
import subprocess
import sys


def build(engine, targets):
    compose = [engine, 'compose']
    if Path(engine).name != 'podman' or (targets and 'web' not in targets):
        subprocess.run([*compose, 'build', *targets], check=True)
        return

    # The classic Compose builder rejects additional_contexts. Read the resolved paths
    # and tag from the same configuration, without logging the interpolated environment.
    config = subprocess.check_output([*compose, 'config', '--format', 'json'])
    services = json.loads(config)['services']
    web = services['web']
    spec = web['build']
    context = Path(spec['context'])
    hostui = Path(spec['additional_contexts']['hostui'])
    if not (hostui / 'package-lock.json').is_file():
        raise SystemExit('Initialize the omega-hostui submodule or set HOSTUI_SOURCE to its checkout.')
    subprocess.run([engine, 'build', '--build-context', f'hostui={hostui}',
                    '--file', str(context / spec['dockerfile']), '--tag', web['image'], str(context)], check=True)
    selected = targets or [name for name, service in services.items() if 'build' in service]
    remaining = [name for name in selected if name != 'web']
    if remaining:
        subprocess.run([*compose, 'build', *remaining], check=True)


if __name__ == '__main__':
    build(os.getenv('CONTAINER_ENGINE', 'podman'), sys.argv[1:])
