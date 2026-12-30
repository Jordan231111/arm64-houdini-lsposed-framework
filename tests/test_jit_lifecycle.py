"""Transport loss and observer lifetime must never leave a valid mapping token."""
import unittest
from unittest.mock import Mock
from jit_lifecycle import LiveRegistry

class LifecycleChecks(unittest.TestCase):
    def registry(self):
        value=LiveRegistry.__new__(LiveRegistry)
        value.events=[];value.coverage_error=None;value.detached=None;value.closed=False
        value.observer_id='a'*32;value.sequence=0
        value.script=Mock();value.session=Mock();value.port='12345';value.adb=Mock(return_value=Mock(returncode=0))
        return value

    def event(self,sequence=1,identity='a'*32,kind='published'):
        return {'type':'send','payload':{'sequence':sequence,'observerId':identity,'kind':kind}}

    def test_event_gaps_and_foreign_lifetimes_invalidate_all_queries(self):
        for event in [self.event(sequence=2),self.event(identity='b'*32)]:
            with self.subTest(event=event):
                value=self.registry();value._message(event,None)
                self.assertFalse(value.lookup('0x10')['valid'])
                self.assertFalse(value.token('a'*32+':1')['valid'])
                self.assertTrue(value.snapshot()['broken'])
                value.script.exports_sync.lookup.assert_not_called()

    def test_duplicate_event_rejects_coverage(self):
        value=self.registry();value._message(self.event(),None);value._message(self.event(),None)
        self.assertIsNotNone(value.coverage_error)

    def test_agent_error_rejects_coverage(self):
        for event in [self.event(kind='error'),{'type':'error','description':'agent exception'}]:
            value=self.registry();value._message(event,None)
            self.assertFalse(value.token('any')['valid'])

    def test_event_storage_is_bounded_and_invalidated(self):
        value=self.registry();value.events=[None]*100000;value._message(self.event(),None)
        self.assertEqual(len(value.events),100000)
        self.assertFalse(value.lookup('0x10')['valid'])

    def test_detachment_never_calls_dead_agent(self):
        value=self.registry();value._detached('process-terminated')
        self.assertEqual(value.token('any')['reason'],'process-detached')
        self.assertFalse(value.snapshot()['valid'])
        with self.assertRaises(RuntimeError):value.scan()
        value.script.exports_sync.token.assert_not_called()

    def test_close_unloads_even_when_stop_fails(self):
        value=self.registry();script=value.script;session=value.session
        script.exports_sync.stop.side_effect=RuntimeError('lost agent')
        result=value.close()
        self.assertIn('error',result);script.unload.assert_called_once();session.detach.assert_called_once()
        value.adb.assert_called_once_with('forward','--remove','tcp:12345',check=False)
        self.assertEqual(value.token('any')['reason'],'observer-closed')
        self.assertFalse(value.lookup('0x10')['valid'])
        value.close();self.assertEqual(session.detach.call_count,1)

    def test_forward_failure_can_be_retried_without_reusing_tokens(self):
        value=self.registry();value.script.exports_sync.stop.return_value={'stopped':True}
        value.adb.return_value.returncode=1
        self.assertIn('forwardError',value.close())
        self.assertEqual(value.port,'12345');self.assertFalse(value.token('any')['valid'])
        value.adb.return_value.returncode=0
        self.assertTrue(value.close()['stopped']);self.assertIsNone(value.port)

    def test_forward_exception_is_recorded_after_detaching(self):
        value=self.registry();value.script.exports_sync.stop.return_value={'stopped':True}
        session=value.session;value.adb.side_effect=TimeoutError('ADB timed out')
        self.assertIn('forwardError',value.close())
        session.detach.assert_called_once();self.assertTrue(value.closed)

if __name__=='__main__':unittest.main()
