import ast
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
import unittest
from install import patch_sources

SOURCE = Path(__file__).resolve().parent/'fixtures'
AGENT_FRAGMENT = '''class Agent:
    def handle(self, cmd):
        if cmd == "recover_devices":
            return self._device_recovery.accept({}, local=True)
'''


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        agent, recovery = patch_sources(AGENT_FRAGMENT,
                                        (SOURCE/'device_recovery_before.py').read_text(encoding='utf-8'))
        ast.parse(agent)
        ns={}
        exec(compile(recovery,'device_recovery.py','exec'),ns)
        self.ns=ns
        self.jobs=[]
        self.agent=SimpleNamespace(_lock=RLock(),dry_run=False,_teleop_session_id=None,
            _home_running=False,_arm_stack_running=False,_scene_setup_active=False,
            _flow_busy=lambda:False,enqueue_teleop=self.jobs.append,_emit=lambda *a:None,
            _agent_instance_id='test',_connection_epoch=1)
        self.recovery=ns['DeviceRecovery'](self.agent)
        self.agent._device_recovery=self.recovery

    def test_local_can_request_reserves_start_admission(self):
        self.assertTrue(self.recovery.accept({'can_only':True},local=True)['ok'])
        self.assertTrue(self.jobs[0]['can_only'])
        called=[]
        @self.ns['control_entry']('rejected')
        def start(agent):
            called.append(True)
        start(self.agent)
        self.assertEqual(called,[])

    def test_start_admission_blocks_watchdog(self):
        self.recovery.control_admissions=1
        self.assertFalse(self.recovery.accept({'can_only':True},local=True)['ok'])
        self.assertEqual(self.jobs,[])

    def test_existing_device_recovery_keeps_full_scope(self):
        self.recovery.accept({},local=True)
        self.assertFalse(self.jobs[0]['can_only'])

    def test_active_session_blocks_recovery(self):
        self.agent._teleop_session_id='active'
        self.assertFalse(self.recovery.accept({'can_only':True},local=True)['ok'])

    def test_patching_twice_fails_without_writes(self):
        a,r=patch_sources(AGENT_FRAGMENT,
                          (SOURCE/'device_recovery_before.py').read_text(encoding='utf-8'))
        with self.assertRaises(RuntimeError):
            patch_sources(a,r)


if __name__=='__main__':
    unittest.main()
