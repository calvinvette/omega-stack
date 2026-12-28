"""Opt-in HostUI trial inbox. Only a broker round trip can record delivery."""
from contextlib import ExitStack, closing
import json
import re
import sqlite3
import time
from uuid import uuid4


TOPIC = 'omega.notifications.v1'
INBOX = '/v1/workspaces/demo/notifications'


class IssueInbox:
    def __init__(self, path, authorized):
        self.path = path
        self.authorized = authorized
        with closing(sqlite3.connect(path)) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS subscriptions (
                    recipient TEXT PRIMARY KEY, enabled INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS alerts (
                    incident TEXT, attempt INTEGER, recipient TEXT, channel TEXT,
                    envelope BLOB UNIQUE NOT NULL, sent REAL, recorded REAL,
                    PRIMARY KEY(incident, attempt, recipient, channel));
            ''')

    def preference(self, actor, enabled):
        if not self.authorized(actor) or type(enabled) is not bool:
            return False
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR REPLACE INTO subscriptions VALUES (?,?)', (actor, enabled))
            if not enabled:
                db.execute('DELETE FROM alerts WHERE recipient=? AND recorded IS NULL', (actor,))
        return True

    def status(self, actor):
        if not self.authorized(actor):
            return 403, {}
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT enabled FROM subscriptions WHERE recipient=?', (actor,)).fetchone()
            if not row or not row[0]:
                return 200, {'enabled': False, 'pending': 0, 'entries': []}
            rows = db.execute('SELECT incident,attempt,recorded FROM alerts WHERE recipient=? '
                              'ORDER BY recorded DESC', (actor,)).fetchall()
        return 200, {'enabled': True, 'pending': sum(item[2] is None for item in rows),
                     'entries': [{'eventId': event, 'attempt': attempt, 'recorded': recorded}
                                 for event, attempt, recorded in rows if recorded is not None]}

    def observe(self, issues, replay_for=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for (actor,) in db.execute('SELECT recipient FROM subscriptions WHERE enabled=1'):
                if not self.authorized(actor) or (replay_for is not None and replay_for != actor):
                    continue
                for issue in issues:
                    if issue.get('resolved') is not False and replay_for is None:
                        continue
                    incident, attempt = issue.get('eventId'), issue.get('attempt')
                    if (issue.get('run') != 'R1' or not isinstance(incident, str)
                            or not re.fullmatch('[a-zA-Z0-9_-]{1,64}', incident)
                            or type(attempt) is not int or not 0 < attempt < 2**31):
                        continue
                    # Neither the issue contents nor the subscriber identity travel on Kafka.
                    payload = json.dumps({'schemaVersion': 1, 'eventId': uuid4().hex, 'type': 'pipeline.issue',
                                          'workspaceId': 'demo', 'incidentId': incident, 'attempt': attempt}).encode()
                    db.execute('INSERT OR IGNORE INTO alerts(incident,attempt,recipient,channel,envelope) '
                               'VALUES (?,?,?,?,?)', (incident, attempt, actor, 'inbox', payload))

    def publish(self, send):
        with closing(sqlite3.connect(self.path)) as db, db:
            candidates = db.execute('''SELECT recipient,envelope FROM alerts JOIN subscriptions USING(recipient)
                                WHERE enabled=1 AND recorded IS NULL AND (sent IS NULL OR sent<?)
                                ORDER BY sent''', (time.time() - 30,))
            row = next((item for item in candidates if self.authorized(item[0])), None)
            if not row:
                return False
            send(row[1])
            db.execute('UPDATE alerts SET sent=? WHERE envelope=?', (time.time(), row[1]))
            return True

    def record(self, envelope):
        # Compare against the exact outstanding envelope before accepting any broker message.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('''SELECT recipient FROM alerts JOIN subscriptions USING(recipient)
                               WHERE enabled=1 AND envelope=? AND recorded IS NULL''', (envelope,)).fetchone()
            if not row or not self.authorized(row[0]):
                return False
            db.execute('UPDATE alerts SET recorded=? WHERE envelope=?', (time.time(), envelope))
            return True

    def relay(self, brokers, stop, load_run):
        from kafka import KafkaConsumer, KafkaProducer
        while not stop.is_set():
            try:
                with ExitStack() as clients:
                    producer = KafkaProducer(bootstrap_servers=brokers, acks='all', max_block_ms=5000,
                                             request_timeout_ms=3000, delivery_timeout_ms=4000)
                    clients.callback(producer.close, timeout=2)
                    consumer = KafkaConsumer(TOPIC, bootstrap_servers=brokers, group_id='omega-hostui-trial',
                                             request_timeout_ms=15000, metadata_max_age_ms=15000,
                                             auto_offset_reset='earliest', enable_auto_commit=False)
                    clients.callback(consumer.close, autocommit=False)
                    refresh = 0
                    while not stop.is_set():
                        if time.monotonic() >= refresh:
                            self.observe(load_run()['errors'])
                            refresh = time.monotonic() + 10
                        self.publish(lambda body: producer.send(TOPIC, key=b'demo', value=body).get(timeout=5))
                        batch = consumer.poll(timeout_ms=750, max_records=100)
                        for records in batch.values():
                            for event in records:
                                self.record(event.value)
                        if batch:
                            consumer.commit()
            except Exception as error:
                print('Notification delivery pending', type(error).__name__, flush=True)
                stop.wait(5)
