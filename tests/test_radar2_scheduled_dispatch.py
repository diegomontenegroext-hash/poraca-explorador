import sys, unittest
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'radar2'))
from fallback_guard import operational_slot, check_slot, ZONE
from scheduled_dispatch import resolve_vercel_slot
from fallback_guard import SLOTS

def stamp(h,m=27,day=30): return datetime(2026,11,day,h,m,tzinfo=ZONE)
def inputs(slot='05',mode='full',day='2026-11-30',origin='vercel_primary'):
    return dict(origin=origin,slot_date=day,slot_label=slot,mode=mode)

class ScheduledDispatch(unittest.TestCase):
    def test_all_slots(self):
        for label,mode,h in [('05','full',5),('13','incremental',13),('21','incremental',20)]:
            r=operational_slot('workflow_dispatch',now=stamp(h,42),dispatched_at=stamp(h,42),dispatch_inputs=inputs(label,mode))
            self.assertEqual((r['slot'],r['mode'],r['origin']),('2026-11-30/'+label,mode,'vercel_primary'))
    def test_window(self):
        for minutes in [0,15,90]:
            at=stamp(5)+timedelta(minutes=minutes)
            self.assertEqual(operational_slot('workflow_dispatch',now=at,dispatched_at=at,dispatch_inputs=inputs())['slot'],'2026-11-30/05')
        for minutes in [-1,91]:
            at=stamp(5)+timedelta(minutes=minutes)
            with self.assertRaisesRegex(ValueError,'WINDOW'):
                operational_slot('workflow_dispatch',now=at,dispatched_at=at,dispatch_inputs=inputs())
    def test_reject_invalid(self):
        for bad in [inputs('05','incremental'),inputs('99'),inputs(day='2026-11-3'),inputs(day='2026-02-30')]:
            with self.assertRaises(ValueError):
                operational_slot('workflow_dispatch',now=stamp(5),dispatched_at=stamp(5),dispatch_inputs=bad)
        for bad in [None,inputs(origin=''),inputs(origin='manual')]:
            with self.assertRaises(RuntimeError):
                operational_slot('workflow_dispatch',now=stamp(5),dispatched_at=stamp(5),dispatch_inputs=bad)
        with self.assertRaises(ValueError):
            operational_slot('workflow_dispatch',now=stamp(5),dispatch_inputs=inputs())
    def test_future_and_stale_worker(self):
        for now,dispatch in [(stamp(5),stamp(5,31)),(stamp(5)+timedelta(hours=18),stamp(5))]:
            with self.assertRaisesRegex(ValueError,'WINDOW'):
                operational_slot('workflow_dispatch',now=now,dispatched_at=dispatch,dispatch_inputs=inputs())
    def test_existing_backup_and_primary(self):
        self.assertEqual(operational_slot('schedule','57 9 * * *',now=stamp(7),dispatched_at=stamp(7))['origin'],'github_backup')
        trigger='trigger_date=2026-11-30\ntrigger_slot=05\ntrigger_mode=full\ntrigger_scope=chatgpt_primary\ncertification_batches=1\ncertification_modes=full'
        self.assertEqual(operational_slot('push',fallback_text=trigger,now=stamp(6,15),dispatched_at=stamp(6,15))['origin'],'chatgpt_primary')
    def test_shared_guard(self):
        for status,action in [('completed','SKIP_COMPLETED'),('running','BLOCK_UNRESOLVED'),('unverified_completed','BLOCK_UNRESOLVED')]:
            with patch('fallback_guard.execute',return_value={'rows':[{'run_id':'existing','status':status}]}) as db:
                self.assertEqual(check_slot('fake','2026-11-30/05')['action'],action)
                self.assertIn("'vercel_primary'",db.call_args.args[1])
        with patch('fallback_guard.execute',return_value={'rows':[]}):
            self.assertEqual(check_slot('fake','2026-11-30/05')['action'],'RUN')
if __name__=='__main__': unittest.main()
