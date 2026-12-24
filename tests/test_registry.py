import json
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
from deploy.tools.registry import Registry, register


class RegistryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = temp.name + '/registry.db'
        self.registry = Registry(self.path)
        self.data = dict(installationId='omega-stack', instanceId='one', eventId='first',
                         operation='load', sequence=1, manifestDigest='fixture', generation=1)

    def test_replay_and_unload(self):
        accept = self.registry.accept
        now = time.time()
        result = accept(self.data, now)
        self.assertEqual(result, (202, {'revision': 1}))
        self.assertEqual(accept(self.data, now), result)
        self.assertEqual(accept(dict(self.data, sequence=2), now)[0], 409)
        self.assertEqual(accept(dict(self.data, eventId='second', operation='unload', sequence=3), now)[0], 202)
        reopened = Registry(self.path)
        self.assertEqual(reopened.accept(dict(self.data, eventId='late', operation='renew', sequence=2), now)[0], 409)
        self.assertEqual(reopened.snapshot(), (2, 0))
        self.assertEqual(reopened.accept(dict(self.data, generation=0), now)[0], 400)

    def test_broker_replacement_reconnects_and_retries_the_same_event(self):
        kafka, stale, replacement = MagicMock(), MagicMock(), MagicMock()
        kafka.KafkaProducer.side_effect = [stale, replacement]
        stale.send.return_value.get.side_effect = TimeoutError()
        stale.close.side_effect = OSError('disconnected')
        stop = MagicMock()
        stop.is_set.side_effect = [False, False, True]
        self.registry.publish = lambda send: send(b'pending') or True
        with patch.dict('sys.modules', kafka=kafka), patch('builtins.print'):
            self.registry.relay('broker:29092', stop)
        stale.close.assert_called_once_with(timeout=2)
        self.assertLess(kafka.KafkaProducer.call_args.kwargs['delivery_timeout_ms'], 5000)
        stop.wait.assert_called_once_with(5)
        self.assertEqual(kafka.KafkaProducer.call_count, 2)
        self.assertEqual(stale.send.call_args, replacement.send.call_args)
        replacement.send.assert_called_once_with('omega.lifecycle.v1', key=b'omega-stack', value=b'pending')
        replacement.send.return_value.get.assert_called_once_with(timeout=5)
        replacement.close.assert_called_once_with(timeout=2)

    def test_crash_and_delivery_retry(self):
        self.registry.accept(self.data, time.time() - 31)
        self.assertFalse(self.registry.snapshot()[1])
        self.registry.accept(dict(self.data, instanceId='two', eventId='second'), time.time())
        self.assertTrue(self.registry.snapshot()[1])
        with self.assertRaises(OSError):
            self.registry.publish(lambda _: self.offline())
        messages = []
        reopened = Registry(self.path)
        while reopened.publish(messages.append):
            pass
        self.assertEqual([json.loads(item)['eventId'] for item in messages], ['first', 'second'])

    def test_expired_lease_cannot_resume_even_with_new_sequence(self):
        now = time.time()
        first = dict(self.data, eventId='ev-1', instanceId='first_instance')
        self.assertEqual(self.registry.accept(first, now - 30)[0], 202)
        renew = dict(first, eventId='ev-2', operation='renew', sequence=2)
        self.assertEqual(self.registry.accept(renew, now)[0], 409)
        self.assertEqual(self.registry.accept(first, now)[0], 202)  # replayed receipt only
        self.assertFalse(self.registry.snapshot()[1])

    def test_last_replica_and_monotonic_generation_survive_restart(self):
        now = time.time()
        accept = self.registry.accept
        self.assertEqual(accept(self.data, now)[0], 202)
        self.assertEqual(accept(dict(self.data, instanceId='two', eventId='replica'), now)[0], 202)
        unload = dict(self.data, eventId='bye', operation='unload', sequence=2)
        self.assertEqual(accept(unload, now)[0], 202)
        self.assertTrue(Registry(self.path).snapshot()[1])
        with patch('deploy.tools.registry.time.time', return_value=now + 30):
            self.assertFalse(self.registry.snapshot()[1])
        for generation in (2, 3):  # rollback also gets a fresh generation
            current = Registry(self.path, generation)
            self.assertFalse(current.snapshot()[1])
            self.assertEqual(current.accept(dict(self.data, eventId=f'load-{generation}', generation=generation), now)[0], 202)
            self.assertTrue(current.snapshot()[1])
            stale = Registry(self.path, generation - 1)
            self.assertFalse(stale.snapshot()[1])
            self.assertEqual(stale.accept(dict(self.data, instanceId='three', eventId='late', generation=generation-1), now)[0], 409)

    def test_retry_reuses_receipt_then_unloads(self):
        response = MagicMock()
        response.__enter__.return_value.status = 202
        stop = MagicMock()
        stop.wait.side_effect = [False, False, True]
        with patch('deploy.tools.registry.urlopen', side_effect=[OSError(), response, response, response]) as post:
            register('http://fixture/v1/registrations', 'fixture', 'digest', stop)
        attempts = [json.loads(call.args[0].data) for call in post.call_args_list]
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual([(item['operation'], item['sequence']) for item in attempts[1:]],
                         [('load', 1), ('renew', 2), ('unload', 3)])

    def offline(self):
        raise OSError('broker unavailable')
