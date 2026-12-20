"""Rootless Podman services for one private Neon tenant on Omega Stack."""
import json
import os
from pathlib import Path
import secrets
import subprocess as sp
import time

STATE = Path(os.getenv('OMEGA_NEON_HOME', '~/data/omega-stack/neon')).expanduser().resolve()
NEON = 'ghcr.io/neondatabase/neon@sha256:7a4f124917bb929964b2d696d710f19584f80bb9bd51b2af4a6e2425434c761f'
COMPUTE = 'ghcr.io/neondatabase/compute-node-v17@sha256:13ab146d3e7bbabb25a8532f315ac443e7512351d1ede0bab586def5c70e26c3'
NET = 'omega-neon'
PAGES = 'omega-neon-pages'
BROKER = 'omega-neon-broker'
KEEPERS = ['omega-neon-sk' + str(i) for i in range(1, 4)]
RUSTFS = 'omega-stack-rustfs-1'


def pod(*args, data=None, timeout=180):
    return sp.run(['podman', *map(str, args)], input=data, stdout=sp.PIPE,
                  check=True, timeout=timeout).stdout.decode().strip()


def exists(name, kind='container'):
    result = sp.run(['podman', kind, 'exists', name])
    if result.returncode not in (0, 1):
        raise RuntimeError('Cannot check ' + name)
    return result.returncode == 0


def save(path, obj):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w') as f:
        json.dump(obj, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def start(name, owner, *args):
    if exists(name):
        actual = pod('inspect', '-f', '{{index .Config.Labels "omega.identity"}}', name)
        if actual != owner:
            raise RuntimeError('Container belongs to a different installation: ' + name)
        if pod('inspect', '-f', '{{.State.Running}}', name) != 'true':
            pod('start', name)
        return
    pod('run', '-d', '--name', name, '--label', 'omega.identity=' + owner,
        '--network', NET, '--restart=unless-stopped', *args, timeout=600)


def configure_storage():
    """Create a unique bucket and scoped IAM user. Never give computes S3 keys."""
    cfg = STATE / 'storage.json'
    if cfg.exists():
        return json.loads(cfg.read_text())
    suffix = secrets.token_hex(8)
    bucket = 'omega-neon-' + suffix
    key, secret = 'neo' + suffix, secrets.token_hex(20)
    policy = {'Version': '2012-10-17', 'Statement': [
        {'Effect': 'Allow', 'Action': ['s3:ListBucket', 's3:GetBucketLocation',
         's3:ListBucketMultipartUploads'], 'Resource': ['arn:aws:s3:::' + bucket]},
        {'Effect': 'Allow', 'Action': ['s3:GetObject', 's3:PutObject', 's3:DeleteObject',
         's3:ListMultipartUploadParts', 's3:AbortMultipartUpload'],
         'Resource': ['arn:aws:s3:::' + bucket + '/*']}]}
    script = '''
    umask 077
    export HOME=$(mktemp -d)
    trap 'rm -rf "$HOME"' EXIT
    read -r bucket
    read -r key
    read -r secret
    cat > "$HOME/policy.json"
    rc alias set store http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" >/dev/null
    rc bucket create "store/$bucket"
    rc admin policy create store "$bucket" "$HOME/policy.json"
    rc admin user add store "$key" "$secret" >/dev/null
    rc admin policy attach store "$bucket" --user "$key"
    '''
    body = '\n'.join([bucket, key, secret, json.dumps(policy)])
    pod('exec', '-i', RUSTFS, 'sh', '-ec', script, data=body.encode())
    conf = {'tenant': secrets.token_hex(16), 'bucket': bucket}
    (STATE / 's3.env').write_text(f'AWS_ACCESS_KEY_ID={key}\nAWS_SECRET_ACCESS_KEY={secret}\nAWS_REGION=us-east-1\n')
    save(cfg, conf)
    return conf


def api(path, body=None, method=None, service=PAGES, port=9898, missing=False):
    verb = method or ('POST' if body is not None else 'GET')
    args = ['exec', '-i', service, 'curl', '-sS', '--max-time', '100', '-X', verb,
            '-H', 'Content-Type: application/json', '-w', '\n%{http_code}']
    if body is not None:
        args += ['--data-binary', '@-']
    raw = pod(*args, f'http://127.0.0.1:{port}/v1/{path}', data=json.dumps(body).encode())
    payload, _, status = raw.rpartition('\n')
    if missing and status == '404':
        return None
    if not status.startswith('2'):
        raise RuntimeError(f'{service} {verb} {path}: {status} {payload[:400]}')
    return json.loads(payload) if payload else {}


def wait_for(check, seconds=100):
    deadline = time.monotonic() + seconds
    while True:
        try:
            value = check()
            if value:
                return value
        except (sp.CalledProcessError, RuntimeError) as err:
            if time.monotonic() >= deadline:
                raise TimeoutError('Service unavailable') from err
        if time.monotonic() >= deadline:
            raise TimeoutError('Service did not become ready')
        time.sleep(1)


def storage_up():
    cfg = configure_storage()
    tenant, bucket = cfg['tenant'], cfg['bucket']
    if not exists(NET, 'network'):
        pod('network', 'create', '--label', 'omega.identity=' + tenant, NET)
    network = json.loads(pod('network', 'inspect', NET))[0]
    if network.get('labels', {}).get('omega.identity') != tenant:
        raise RuntimeError('Unrecognized Neon network')
    if NET not in json.loads(pod('inspect', RUSTFS))[0]['NetworkSettings']['Networks']:
        pod('network', 'connect', '--alias', 'omega-objects', NET, RUSTFS)
    authority = Path(__file__).resolve().with_name('authority.py')
    start('omega-neon-authority', tenant, '--read-only', '--cap-drop=all', '-e', 'TENANT=' + tenant,
          '-v', f'{authority}:/authority.py:ro', 'docker.io/library/python:3.11-slim-bookworm',
          'python3', '-B', '/authority.py')
    start(BROKER, tenant, '--entrypoint', 'storage_broker', NEON, '--listen-addr=0.0.0.0:50051')
    endpoint = 'http://' + BROKER + ':50051'
    s3 = "{endpoint='http://omega-objects:9000',bucket_name='" + bucket + "',bucket_region='us-east-1',prefix_in_bucket='/%s'}"
    for i, service in enumerate([PAGES, *KEEPERS]):
        disk = STATE / service
        if not disk.exists():
            disk.mkdir()
            if service == PAGES:
                (disk / 'identity.toml').write_text('id=1\n')
                (disk / 'pageserver.toml').write_text(f"""broker_endpoint='{endpoint}'
pg_distrib_dir='/usr/local/'
listen_pg_addr='0.0.0.0:6400'
listen_http_addr='0.0.0.0:9898'
remote_storage={s3 % 'pageserver'}
control_plane_api='http://omega-neon-authority:6666'
control_plane_emergency_mode=false
virtual_file_io_mode='buffered'
""")
            pod('unshare', 'chown', '-R', '1000:1000', disk)
        shared = ['--env-file', STATE / 's3.env', '-v', str(disk) + ':/data/.neon']
        if service == PAGES:
            start(service, tenant, *shared, NEON)
        else:
            start(service, tenant, *shared, '--entrypoint', 'safekeeper', NEON,
                  '--listen-pg=0.0.0.0:5454', '--advertise-pg=' + service + ':5454',
                  '--listen-http=0.0.0.0:7676', f'--id={i}', '--broker-endpoint=' + endpoint,
                  '-D', '/data/.neon', '--remote-storage=' + s3 % 'safekeeper/')
    wait_for(lambda: api('status'))
    path = 'tenant/' + tenant
    if api(path, missing=True) is None:
        api(path + '/location_config', {'mode': 'AttachedSingle', 'generation': 1,
                                       'tenant_conf': {}}, 'PUT')
    wait_for(lambda: api(path)['state']['slug'] == 'Active')
    return tenant
