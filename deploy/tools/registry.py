"""Single-installation lifecycle bridge for the Stack trial."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
import time
from urllib.request import Request, urlopen
from uuid import uuid4


class Registry:
    def __init__(self, path, generation=1, lease=30):
        if type(generation) is not int or not 0 < generation < 2**63 or type(lease) is not int or lease < 1:
            raise ValueError('Invalid installation generation or lease duration')
        self.path = path
        self.generation = generation
        self.lease = lease
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS events (
                  revision INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT UNIQUE,
                  payload TEXT, notification TEXT, delivered INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS leases (
                  generation INTEGER, instance TEXT, sequence INTEGER, expires REAL,
                  PRIMARY KEY(generation, instance));
                CREATE TABLE IF NOT EXISTS activation (id INTEGER PRIMARY KEY, generation INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS pending_events ON events(revision) WHERE delivered=0;
            ''')
            # A previous gateway process cannot reactivate an obsolete installation.
            db.execute('''INSERT INTO activation VALUES(1, MAX(?, COALESCE((SELECT MAX(generation) FROM leases), 0)))
                          ON CONFLICT(id) DO UPDATE SET generation=MAX(generation,excluded.generation)''', (generation,))

    def accept(self, data, now):
        if not isinstance(data, dict) or set(data) != {'operation', 'installationId', 'generation',
                'instanceId', 'sequence', 'eventId', 'manifestDigest'}:
            return 400, {}
        operation = data['operation']
        instance = data['instanceId']
        event = data['eventId']
        sequence = data['sequence']
        if (operation not in ('load', 'renew', 'unload') or data['installationId'] != 'omega-stack'
                or type(data['generation']) is not int or data['generation'] != self.generation
                or type(sequence) is not int or not 0 < sequence < 2**63
                or not all(isinstance(key, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', key)
                           for key in (instance, event))):
            return 400, {}
        payload = json.dumps(data, sort_keys=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT generation FROM activation WHERE id=1').fetchone()[0] != self.generation:
                return 409, {}
            prior = db.execute('SELECT revision, payload FROM events WHERE event=?', (event,)).fetchone()
            if prior:
                return (202, {'revision': prior[0]}) if prior[1] == payload else (409, {})
            row = db.execute('SELECT sequence, expires FROM leases WHERE generation=? AND instance=?',
                             (self.generation, instance)).fetchone()
            if row and (sequence <= row[0] or row[1] <= now or operation == 'load'):
                return 409, {}
            if not row and operation != 'load':
                return 409, {}
            expires = 0 if operation == 'unload' else now + self.lease
            db.execute('INSERT OR REPLACE INTO leases VALUES (?,?,?,?)',
                       (self.generation, instance, sequence, expires))
            notification = dict(data, schemaVersion=1, solutionId='omega-stack', correlationId=event,
                                occurredAt=datetime.fromtimestamp(now, timezone.utc).isoformat(),
                                type='solution.' + {'load': 'loaded', 'renew': 'renewed', 'unload': 'unloaded'}[operation])
            if expires:
                notification['expiresAt'] = datetime.fromtimestamp(expires, timezone.utc).isoformat()
            cursor = db.execute('INSERT INTO events(event,payload,notification) VALUES (?,?,?)',
                                (event, payload, json.dumps(notification)))
            return 202, {'revision': cursor.lastrowid}

    def snapshot(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT COALESCE(MAX(revision),0), EXISTS(SELECT 1 FROM leases '
                              'WHERE generation=? AND generation=(SELECT generation FROM activation WHERE id=1) '
                              'AND expires>?) FROM events', (self.generation, time.time())).fetchone()

    def publish(self, send):
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute('SELECT revision,notification FROM events WHERE delivered=0 ORDER BY revision LIMIT 1').fetchone()
            if not row:
                return False
            send(row[1].encode())
            db.execute('UPDATE events SET delivered=1 WHERE revision=?', (row[0],))
            return True

    def relay(self, brokers, stop):
        from kafka import KafkaProducer
        producer = None
        while not stop.is_set():
            try:
                if producer is None:
                    # Finish delivery before the worker's five-second acknowledgment wait.
                    producer = KafkaProducer(bootstrap_servers=brokers, acks='all', max_block_ms=5000,
                                             request_timeout_ms=3000, delivery_timeout_ms=4000)
                if not self.publish(lambda body: producer.send('omega.lifecycle.v1', key=b'omega-stack', value=body).get(timeout=5)):
                    stop.wait(1)
            except Exception as error:
                print('Lifecycle delivery pending', type(error).__name__, flush=True)
                # A restarted broker can have a new address. Drop the old producer
                # and resolve the bootstrap host again before retrying the same row.
                if producer is not None:
                    try:
                        producer.close(timeout=2)
                    except Exception as close_error:
                        print('Lifecycle producer close failed', type(close_error).__name__, flush=True)
                    producer = None
                stop.wait(5)
        if producer is not None:
            producer.close(timeout=2)


def registration_settings(env):
    try:
        generation = int(env.get('HOSTUI_GENERATION') or 1)
        interval = int(env.get('HOSTUI_RENEW_SECONDS') or 5)
        lease = int(env.get('HOSTUI_LEASE_SECONDS') or 30)
    except ValueError:
        raise ValueError('Registration settings must be integers') from None
    if not 0 < generation < 2**63:
        raise ValueError('Invalid installation generation')
    if not 0 < interval < lease <= 2**31 - 1:
        raise ValueError('Heartbeat interval must be positive and shorter than the lease (max 2147483647s)')
    return generation, interval


def register(url, token, digest, stop):
    generation, interval = registration_settings(os.environ)
    instance, event = uuid4().hex, uuid4().hex
    sequence = 1
    operation = 'load'
    while True:
        data = {'operation': operation, 'installationId': 'omega-stack', 'instanceId': instance,
                'generation': generation, 'sequence': sequence,
                'manifestDigest': digest, 'eventId': event}
        request = Request(url, json.dumps(data).encode(), {'Content-Type': 'application/json'})
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
        try:
            with urlopen(request, timeout=3) as response:
                if response.status == 202:
                    sequence += 1
                    operation, event = 'renew', uuid4().hex
        except OSError as error:
            # A lost response must retry exactly the same idempotency key and body.
            # A conflict means the old instance cannot renew, e.g. after expiry.
            if getattr(error, 'code', None) == 409:
                instance, event = uuid4().hex, uuid4().hex
                sequence, operation = 1, 'load'
        if data['operation'] == 'unload':
            return
        if stop.wait(interval):
            sequence = data['sequence'] + 1
            operation, event = 'unload', uuid4().hex
