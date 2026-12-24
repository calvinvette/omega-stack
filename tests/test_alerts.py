import json
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from deploy.tools.alerts import IssueInbox


class InboxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = temp.name + '/trial.db'
        self.members = {'analyst'}
        self.inbox = IssueInbox(self.path, self.members.__contains__)
        self.issue = dict(eventId='ev-45', run='R1', attempt=1, title='private document', resolved=False)

    def test_failed_consumer_cleanup_cannot_prevent_delivery_after_reconnect(self):
        self.inbox.preference('analyst', True)
        kafka, first, second = MagicMock(), MagicMock(), MagicMock()
        stale, current, stop = MagicMock(), MagicMock(), MagicMock()
        kafka.KafkaProducer.side_effect = [first, second]
        kafka.KafkaConsumer.side_effect = [stale, current]
        first.send.return_value.get.side_effect = TimeoutError()
        stale.close.side_effect = OSError('broker replaced')
        stop.is_set.side_effect = [False, False, False, False, True, True]
        current.poll.side_effect = lambda **_: {0: [MagicMock(value=second.send.call_args.kwargs['value'])]}
        with patch.dict('sys.modules', kafka=kafka), patch('builtins.print'):
            self.inbox.relay('broker:29092', stop, lambda: {'errors': [self.issue]})
        self.assertEqual(first.send.call_args, second.send.call_args)
        first.close.assert_called_once_with(timeout=2)
        stale.commit.assert_not_called()
        current.commit.assert_called_once_with()
        self.assertEqual(self.inbox.status('analyst')[1]['pending'], 0)
        self.assertEqual(len(self.inbox.status('analyst')[1]['entries']), 1)

    def test_opt_in_and_retry_do_not_duplicate_or_disclose(self):
        inbox = self.inbox
        self.assertFalse(inbox.preference('viewer', True))
        self.assertEqual(inbox.status('viewer'), (403, {}))
        inbox.observe([self.issue])
        self.assertFalse(inbox.publish(self.fail))
        self.assertTrue(inbox.preference('analyst', True))
        inbox.observe([self.issue, self.issue])
        inbox.observe([dict(self.issue, attempt=2, resolved=True)])
        with self.assertRaises(OSError):
            inbox.publish(lambda _: self.offline())
        self.assertEqual(inbox.status('analyst')[1]['pending'], 1)
        messages = []
        self.assertTrue(inbox.publish(messages.append))
        self.assertEqual(set(json.loads(messages[0])),
                         {'schemaVersion', 'eventId', 'type', 'workspaceId', 'incidentId', 'attempt'})
        self.assertNotIn(b'private', messages[0])
        self.assertNotIn(b'analyst', messages[0])
        reopened = IssueInbox(self.path, self.members.__contains__)
        self.assertFalse(reopened.record(b'unknown'))
        self.assertTrue(reopened.record(messages[0]))
        self.assertFalse(reopened.record(messages[0]))
        reopened.observe([self.issue])
        self.assertFalse(reopened.publish(self.fail))
        self.assertEqual(len(reopened.status('analyst')[1]['entries']), 1)
        reopened.observe([dict(self.issue, attempt=2)])
        self.assertEqual(reopened.status('analyst')[1]['pending'], 1)

    def test_recheck_membership_and_preference_before_delivery(self):
        inbox = self.inbox
        inbox.preference('analyst', True)
        inbox.observe([self.issue])
        messages = []
        inbox.publish(messages.append)
        self.members.clear()
        self.assertFalse(inbox.record(messages[0]))
        self.assertEqual(inbox.status('analyst'), (403, {}))
        self.members.add('analyst')
        inbox.preference('analyst', False)
        inbox.preference('analyst', True)
        self.assertFalse(inbox.record(messages[0]))
        self.assertEqual(inbox.status('analyst')[1]['pending'], 0)

    def offline(self):
        raise OSError('offline')
