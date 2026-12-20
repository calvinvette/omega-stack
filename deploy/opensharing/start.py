"""Configure the standalone OpenSharing reference server without embedding credentials."""
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET


def catalog(env):
    token = env['OPENSHARING_ADMIN_TOKEN']
    if len(token) < 32 or token.startswith('changeme'):
        raise ValueError('A generated OPENSHARING_ADMIN_TOKEN is required')
    principal = {'userId': 'operator', 'userName': 'operator', 'bearerToken': token,
                 'privileges': ['CREATE_SHARE', 'CREATE_RECIPIENT', 'USE_SHARE', 'USE_RECIPIENT']}
    assets = []
    key, secret = env.get('AWS_ACCESS_KEY_ID'), env.get('AWS_SECRET_ACCESS_KEY')
    if bool(key) != bool(secret):
        raise ValueError('Set both dedicated OpenSharing reader credentials or neither')
    if key:
        uri = env['OPENSHARING_TABLE_URI']
        if not re.fullmatch(r's3://[a-z0-9][a-z0-9.-]+/[A-Za-z0-9_./-]+', uri) or '..' in uri:
            raise ValueError('Set OPENSHARING_TABLE_URI to a specific Delta table')
        assets.append({'identifier': 'omega.default.pipeline_smoke', 'type': 'TABLE',
                       'format': 'delta', 'storageLocation': uri.rstrip('/') + '/',
                       'shareableBy': ['operator']})
    return {'credentials': {'provider': 'AWS', 'mode': 'ENV', 'ttlSeconds': 300},
            'adminUserIds': ['operator'], 'principals': [principal], 'assets': assets}


def main():
    os.umask(0o077)
    runtime = Path(tempfile.mkdtemp(prefix='opensharing-'))
    config = runtime / 'catalog.json'
    config.write_text(json.dumps(catalog(os.environ)))
    os.environ['CATALOG_LOCAL_FILE'] = str(config)
    os.environ.pop('OPENSHARING_ADMIN_TOKEN')
    # Hadoop reads through the cluster network. The SDK signs for the recipient-facing origin.
    internal = os.environ['OPENSHARING_S3_ENDPOINT']
    settings = {'fs.s3a.endpoint': internal, 'fs.s3a.path.style.access': 'true',
                'fs.s3a.connection.ssl.enabled': str(urlsplit(internal).scheme == 'https').lower()}
    root = ET.Element('configuration')
    for key, value in settings.items():
        prop = ET.SubElement(root, 'property')
        ET.SubElement(prop, 'name').text = key
        ET.SubElement(prop, 'value').text = value
    ET.ElementTree(root).write(runtime / 'core-site.xml')
    os.execvp('java', ['java', '-Xms64m', '-Xmx384m', '-XX:ActiveProcessorCount=2',
               '-Dhibernate.connection.url=jdbc:h2:file:/var/lib/opensharing/catalog',
               '-cp', f'{runtime}:/opt/opensharing/lib/*', 'io.opensharing.OpenSharingServer'])


if __name__ == '__main__':
    main()
