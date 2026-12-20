"""Manage native Neon timelines paired with committed Omega Delta data."""
import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess as sp
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import compute
from .compute import access_rules as access_rules
from .storage import KEEPERS, STATE, api, exists, pod, save, storage_up, wait_for


def child_name(ref):
    if (ref == 'main' or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_./-]{0,199}', ref)
            or '..' in ref or '//' in ref or ref.endswith('/')):
        raise ValueError('Invalid branch name or protected main')
    slug = re.sub('[^a-z0-9]+', '-', ref.lower()).strip('-')[:28]
    return 'neon-' + slug + '-' + hashlib.sha256(ref.encode()).hexdigest()[:12]


def lifetime(value):
    match = re.fullmatch(r'([1-9][0-9]{0,4})([mhd])', value)
    if not match:
        raise ValueError('TTL must be a positive integer in minutes, hours or days')
    seconds = int(match[1]) * {'m': 60, 'h': 3600, 'd': 86400}[match[2]]
    if seconds > 31 * 86400:
        raise ValueError('Maximum TTL is 31 days')
    return seconds


def fork_request(child, parent, lsn):
    if child == parent or not re.fullmatch('[0-9A-F]+/[0-9A-F]+', lsn):
        raise ValueError('Invalid timeline or PostgreSQL LSN')
    return {'new_timeline_id': child, 'ancestor_timeline_id': parent,
            'ancestor_start_lsn': lsn, 'pg_version': 17}


def lake(path, data=None, method=None, missing=False):
    raw = json.loads(pod('inspect', 'omega-stack-lakefs-1'))[0]
    env = dict(s.split('=', 1) for s in raw['Config']['Env'] if '=' in s)
    port = raw['NetworkSettings']['Ports']['8000/tcp'][0]['HostPort']
    pair = env['LAKEFS_INSTALLATION_ACCESS_KEY_ID'] + ':' + env['LAKEFS_INSTALLATION_SECRET_ACCESS_KEY']
    req = Request(f'http://127.0.0.1:{port}/api/v1/repositories/omega/' + path,
                  data=json.dumps(data).encode() if data is not None else None,
                  method=method, headers={'Content-Type': 'application/json',
                   'Authorization': 'Basic ' + base64.b64encode(pair.encode()).decode()})
    try:
        with urlopen(req, timeout=30) as response:
            value = response.read()
            if path == 'branches' and data is not None:
                return value.decode().strip()
            return json.loads(value) if value else {}
    except HTTPError as err:
        if missing and err.code == 404:
            return None
        raise


def manifest(ref):
    return STATE / (('main' if ref == 'main' else child_name(ref)) + '.json')


def read(ref):
    item = json.loads(manifest(ref).read_text())
    if item['ref'] != ref or item['lake'] != manifest(ref).stem:
        raise ValueError('Branch record mismatch')
    return item


def records():
    for path in sorted(STATE.glob('*.json')):
        if path.name == 'main.json' or path.name.startswith('neon-'):
            yield read(json.loads(path.read_text())['ref'])


def check_ready(item):
    if item['phase'] != 'ready' or (item['expires'] and time.time() >= item['expires']):
        raise ValueError('Branch unavailable or expired')


def path_for(item):
    return 'tenant/' + item['tenant'] + '/timeline/'


def timeline(item):
    return api(path_for(item) + item['timeline'])


def describe(item):
    return {**item, 'host': '127.0.0.1', 'database': 'legal_cases',
            'pgpass': str(STATE / (item['timeline'] + '.pgpass')),
            'delta': 's3a://omega/' + item['lake'] + '/tables/'}


def allocate(ref, tenant, ttl):
    if manifest(ref).exists():
        raise ValueError('Branch already exists. Refusing to overwrite it.')
    tid = secrets.token_hex(16)
    port = 55433
    if ref != 'main':
        used = {r['port'] for r in records()} | {port}
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        if port in used:
            raise RuntimeError('Port reserved by another branch, retry')
    return dict(tenant=tenant, timeline=tid, role='omega_' + tid[:16], port=port,
                ref=ref, lake=manifest(ref).stem, phase='provisioning',
                expires=int(time.time()) + lifetime(ttl) if ttl else None)


def archive_source():
    path = STATE / ('legal_cases.' + secrets.token_hex(8) + '.dump')
    with path.open('xb') as dest:
        sp.run(['podman', 'exec', 'omega-stack-postgres-1', 'sh', '-ec',
                'exec pg_dump -U "$POSTGRES_USER" -d legal_cases -Fc --no-owner --no-privileges'],
               check=True, stdout=dest)
    return path


def seed(ref, ttl):
    item = allocate(ref, storage_up(), ttl if ref != 'main' else None)
    archive = archive_source()
    digest = hashlib.sha256()
    with archive.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    item.update(archive=archive.name, sha256=digest.hexdigest(),
                commit=lake('branches/main')['commit_id'])
    return provision(item, {'pg_version': 17, 'new_timeline_id': item['timeline']}, archive)


def fork(ref, source, ttl):
    child_name(ref)
    parent = read(source)
    check_ready(parent)
    item = allocate(ref, parent['tenant'], ttl)
    head = lake('branches/' + parent['lake'])['commit_id']
    lsn = compute.sql(parent, 'SELECT pg_current_wal_flush_lsn()')
    item.update(parent=source, ancestor=parent['timeline'], lsn=lsn, commit=head)
    return provision(item, fork_request(item['timeline'], parent['timeline'], lsn))


def provision(item, request, archive=None):
    record = manifest(item['ref'])
    target = item['lake']
    if target != 'main' and lake('branches/' + target, missing=True) is not None:
        raise ValueError('Delta branch already exists')
    # Keep the record on any failure. Never compensate by deleting ambiguous resources.
    save(record, item)
    result = api(path_for(item), request)
    if result['timeline_id'] != item['timeline'] or result.get('ancestor_timeline_id') != item.get('ancestor'):
        raise RuntimeError('Unexpected Neon ancestry')
    if target != 'main':
        lake('branches', {'name': target, 'source': item['commit']})
        item['lake_created'] = True
        save(record, item)
    compute.launch(item)
    if archive:
        compute.restore(item, archive)
    compute.grant(item)
    item['phase'] = 'ready'
    save(record, item)
    return describe(item)


def stop(item):
    child_name(item['ref'])
    name = compute.name(item)
    if exists(name):
        label = pod('inspect', '-f', '{{index .Config.Labels "omega.identity"}}', name)
        if label != item['timeline']:
            raise RuntimeError('Unrecognized compute')
        pod('stop', '-t', '30', name)
        pod('rm', name)
    item['phase'] = 'expired' if item['phase'] in ('ready', 'expired') else 'incomplete'
    save(manifest(item['ref']), item)


def expire():
    stopped = []
    for item in records():
        if item['expires'] and time.time() >= item['expires'] and item['phase'] in ('ready', 'provisioning'):
            stop(item)
            stopped.append(item['ref'])
    return {'stopped': stopped}


def resume(ref, ttl):
    child_name(ref)
    item = read(ref)
    if item['phase'] != 'expired':
        raise ValueError('Only an expired branch can be resumed')
    until = int(time.time()) + lifetime(ttl)
    if not (STATE / (item['timeline'] + '.pgpass')).is_file():
        raise ValueError('Branch credentials are missing')
    if timeline(item)['state'] != 'Active' or not lake('branches/' + item['lake']):
        raise ValueError('Branch storage unavailable')
    compute.launch(item)
    item.update(phase='ready', expires=until)
    save(manifest(ref), item)
    return describe(item)


def discard(ref):
    child_name(ref)
    item = read(ref)
    tid = item['timeline']
    if any(other.get('ancestor') == tid for other in records()):
        raise ValueError('Remove dependent branches first')
    if tid == read('main')['timeline']:
        raise ValueError('Protected parent')
    stop(item)
    path = path_for(item) + tid
    for keeper in KEEPERS:
        api(path, method='DELETE', service=keeper, port=7676, missing=True)
    api(path, method='DELETE', missing=True)
    wait_for(lambda: api(path, missing=True) is None)
    if item.get('lake_created'):
        lake('branches/' + item['lake'], method='DELETE', missing=True)
    (STATE / (tid + '.pgpass')).unlink(missing_ok=True)
    manifest(ref).rename(STATE / (tid + '.discarded'))
    return {'deleted': ref}


def run(args):
    if args.action == 'seed':
        return seed(args.ref, args.ttl)
    if args.action == 'resume':
        return resume(args.ref, args.ttl)
    if args.action == 'create':
        return fork(args.ref, args.source, args.ttl)
    if args.action == 'list':
        return [describe(i) for i in records()]
    if args.action == 'expire':
        return expire()
    if args.action == 'delete':
        return discard(args.ref)
    if args.action == 'up':
        tenant = storage_up()
        expire()
        for item in records():
            if item['tenant'] != tenant:
                raise RuntimeError('Unexpected tenant')
            if item['phase'] == 'ready':
                compute.launch(item)
        return {'tenant': tenant}
    item = read(args.ref)
    if args.action == 'info':
        return describe(item)
    if args.action == 'status':
        t = timeline(item)
        return {k: t[k] for k in ('timeline_id', 'ancestor_timeline_id', 'ancestor_lsn',
                'last_record_lsn', 'disk_consistent_lsn', 'remote_consistent_lsn',
                'remote_consistent_lsn_visible', 'current_physical_size', 'state')}
    check_ready(item)
    os.environ['PGPASSFILE'] = describe(item)['pgpass']
    os.execvp('psql', ['psql', '-X', '-w', '-h', '127.0.0.1', '-p', str(item['port']),
                      '-U', item['role'], '-d', 'legal_cases'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest='action', required=True)
    for cmd in ('list', 'up', 'expire'):
        commands.add_parser(cmd)
    for cmd in ('create', 'seed', 'resume', 'info', 'status', 'connect', 'delete'):
        sub = commands.add_parser(cmd)
        sub.add_argument('ref')
        if cmd in ('create', 'seed', 'resume'):
            sub.add_argument('--ttl', default='24h')
        if cmd == 'create':
            sub.add_argument('--from', dest='source', default='main')
        if cmd == 'delete':
            sub.add_argument('--discard', action='store_true', required=True)
    args = p.parse_args()
    os.umask(0o077)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if STATE.stat().st_mode & 0o077 or STATE.stat().st_uid != os.getuid():
        p.error('Neon state must be private to the operator')
    with (STATE / 'operator.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print(json.dumps(run(args), indent=2))


if __name__ == '__main__':
    main()
