import contextlib
import unittest
from unittest.mock import Mock
import can_watchdog as w


class WatchdogTests(unittest.TestCase):
    def test_classification(self):
        link = {'flags': [], 'linkinfo': {'info_kind': 'can', 'info_data': {}}}
        self.assertEqual(w.classify(None, None, 's'), 'missing')
        self.assertEqual(w.classify(link, 'x', 's'), 'identity_mismatch')
        self.assertEqual(w.classify(link, 's', 's'), 'down')
        link['flags'] = ['UP']
        link['linkinfo']['info_data'] = {'state': 'BUS-OFF', 'bittiming': {'bitrate': 1000000}}
        self.assertEqual(w.classify(link, 's', 's'), 'fault')
        link['linkinfo']['info_data']['state'] = 'ERROR-ACTIVE'
        self.assertEqual(w.classify(link, 's', 's'), 'online')
        link['linkinfo']['info_data']['bittiming']['bitrate'] = 500000
        self.assertEqual(w.classify(link, 's', 's'), 'bitrate_mismatch')

    def setup_case(self):
        system = Mock()
        system.ipc.return_value = dict(ok=True, state_synced=True,
                                      **{key: False for key in w.BUSY_FLAGS})
        system.active.return_value = False
        system.blockers.return_value = []
        cfg = lambda: {'arms': {'left': {'channel': 'can_yam_l'},
                               'right': {'channel': 'can_yam_r'}}, 'eval_units': []}
        recover = Mock(return_value={'ok': True})
        inspect = Mock(side_effect=lambda c: {'state': 'down' if c == 'can_yam_r' else 'online'})
        return system, cfg, recover, inspect

    def test_only_down_recovered(self):
        s, cfg, recover, inspect = self.setup_case()
        report = w.tick(s, cfg, contextlib.nullcontext, inspect, recover)
        recover.assert_called_once_with('can_yam_r')
        self.assertEqual(report['recovery'], 'attempted')

    def test_busy_or_unknown_never_recovers(self):
        for field in w.BUSY_FLAGS:
            for missing in (True, False):
                s, cfg, recover, inspect = self.setup_case()
                if missing:
                    del s.ipc.return_value[field]
                else:
                    s.ipc.return_value[field] = True
                w.tick(s, cfg, contextlib.nullcontext, inspect, recover)
                recover.assert_not_called()

    def test_control_process_blocks(self):
        s, cfg, recover, inspect = self.setup_case()
        s.blockers.return_value = [123]
        w.tick(s, cfg, contextlib.nullcontext, inspect, recover)
        recover.assert_not_called()

    def test_replug_identity_changed_blocks(self):
        s, cfg, recover, inspect = self.setup_case()
        inspect.side_effect = [{'state': 'online'}, {'state': 'down'}, {'state': 'identity_mismatch'}]
        w.tick(s, cfg, contextlib.nullcontext, inspect, recover)
        recover.assert_not_called()

    def test_missing_and_busoff_no_recovery(self):
        s, cfg, recover, inspect = self.setup_case()
        inspect.side_effect = [{'state': 'missing'}, {'state': 'fault'}]
        report = w.tick(s, cfg, contextlib.nullcontext, inspect, recover)
        recover.assert_not_called()
        s.ipc.assert_not_called()
        self.assertEqual(report['channels']['can_yam_l']['state'], 'missing')

    def test_recovery_failure_reported(self):
        s, cfg, recover, inspect = self.setup_case()
        recover.side_effect = RuntimeError('sudo denied')
        report = w.tick(s, cfg, contextlib.nullcontext, inspect, recover)
        self.assertEqual(report['recovery'], 'blocked')
        self.assertIn('sudo denied', report['reason'])


if __name__ == '__main__':
    unittest.main()
