"""One PostgreSQL compute per Neon timeline. Only SQL is forwarded to the host."""
import json
import re
import secrets
import subprocess as sp
import time
import uuid

from .storage import COMPUTE, KEEPERS, PAGES, STATE, exists, pod, start, wait_for


def access_rules(role):
    if not re.fullmatch('omega_[a-z0-9]+', role):
        raise ValueError('invalid role')
    return f'''local all cloud_admin trust
host all cloud_admin 127.0.0.1/32 trust
host all cloud_admin ::1/128 trust
host legal_cases {role} 0.0.0.0/0 scram-sha-256
host all all 0.0.0.0/0 reject
host all all ::/0 reject
'''


def config(tenant, timeline):
    settings = {
        'wal_level': 'logical', 'wal_log_hints': 'on', 'port': '55433',
        'shared_buffers': '32MB', 'max_connections': '50', 'listen_addresses': '0.0.0.0',
        'max_wal_senders': '10', 'max_replication_slots': '10', 'wal_sender_timeout': '5s',
        'wal_keep_size': '0', 'password_encryption': 'scram-sha-256',
        'restart_after_crash': 'off', 'synchronous_standby_names': 'walproposer',
        'shared_preload_libraries': 'neon,pg_stat_statements',
        'neon.safekeepers': ','.join(k + ':5454' for k in KEEPERS),
        'neon.timeline_id': timeline, 'neon.tenant_id': tenant,
        'neon.pageserver_connstring': 'host=' + PAGES + ' port=6400',
        'hba_file': '/etc/omega/pg_hba.conf',
    }
    cluster = {'cluster_id': timeline, 'name': timeline, 'state': 'restarted',
               'roles': [], 'databases': [], 'settings': [
                   {'name': k, 'value': v, 'vartype': 'string'} for k, v in settings.items()]}
    return {'spec': {'format_version': 1.0, 'operation_uuid': str(uuid.uuid4()),
                     'suspend_timeout_seconds': -1, 'cluster': cluster, 'delta_operations': []},
            'compute_ctl_config': {'jwks': {'keys': []}}}


def name(item):
    return 'omega-neon-db-' + item['timeline']


def sql(item, statement, db='legal_cases'):
    return pod('exec', '-i', name(item), 'psql', '-XqAt', '-v', 'ON_ERROR_STOP=1',
               '-h', '127.0.0.1', '-p', '55433', '-U', 'cloud_admin', '-d', db,
               data=statement.encode())


def ready(item):
    try:
        return sql(item, 'SELECT 1', 'postgres') == '1'
    except sp.CalledProcessError:
        return False


def launch(item):
    tid = item['timeline']
    folder = STATE / tid
    if not exists(name(item)):
        folder.mkdir(exist_ok=True)
        # Bind only these two non-secret files into the user namespace.
        for filename, text in [('pg_hba.conf', access_rules(item['role'])),
                               ('spec.json', json.dumps(config(item['tenant'], tid)))]:
            dest = folder / filename
            tmp = folder / (filename + '.tmp')
            tmp.write_text(text)
            tmp.chmod(0o444)
            tmp.replace(dest)
        folder.chmod(0o755)
    # Socket locks from an interrupted compute must never survive its next boot.
    start(name(item), tid, '--tmpfs', '/tmp:rw,mode=1777', '--publish', f"127.0.0.1:{item['port']}:55433",
          '-v', f'{folder}:/etc/omega:ro', COMPUTE, '--pgdata', '/var/db/postgres/compute',
          '-C', 'postgresql://cloud_admin@127.0.0.1:55433/postgres', '-b', '/usr/local/bin/postgres',
          '--compute-id', tid, '--config', '/etc/omega/spec.json', '--dev')
    time.sleep(2)
    wait_for(lambda: ready(item), 75)
    if sql(item, 'SHOW hba_file', 'postgres') != '/etc/omega/pg_hba.conf':
        pod('stop', name(item))
        raise RuntimeError('Unexpected authentication policy')


def restore(item, archive):
    if sql(item, "SELECT 1 FROM pg_database WHERE datname='legal_cases'", 'postgres'):
        raise RuntimeError('Refusing to restore over an existing database')
    sql(item, 'CREATE DATABASE legal_cases', 'postgres')
    with archive.open('rb') as f:
        sp.run(['podman', 'exec', '-i', name(item), 'pg_restore', '--no-owner',
                '--no-privileges', '--single-transaction', '--exit-on-error',
                '-h', '127.0.0.1', '-p', '55433', '-U', 'cloud_admin', '-d', 'legal_cases'],
               stdin=f, check=True)
    sql(item, 'SELECT postgis_version(), vector_dims(ARRAY[1,2,3]::vector)')


def grant(item):
    role = item['role']
    password = secrets.token_hex(24)
    # A non-inheriting login cannot use the privileged Neon maintenance role.
    sql(item, f"""BEGIN;
    SET LOCAL password_encryption = 'scram-sha-256';
    CREATE ROLE {role} LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB
      NOREPLICATION NOBYPASSRLS PASSWORD '{password}';
    GRANT CONNECT ON DATABASE legal_cases TO {role};
    GRANT USAGE, CREATE ON SCHEMA public TO {role};
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role};
    GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {role};
    COMMIT;""")
    with (STATE / (item['timeline'] + '.pgpass')).open('x') as f:
        f.write(f"127.0.0.1:{item['port']}:legal_cases:{role}:{password}\n")
