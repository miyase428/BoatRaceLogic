import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import copy
import unittest
from dashboard_diff_engine import plan
from dashboard_sync_calendar import plan_dates
from datetime import date

DAY='2026-11-28'
def fixture():
    return {'race_master':[{'race_code':'20261128KRY01','race_date':DAY}], 'race_result_detail':[{'race_code':'20261128KRY01','lane_number':1,'rank':'1'}], 'race_payouts':[{'race_code':'20261128KRY01','trifecta_payout':None}]}

class PlanTests(unittest.TestCase):
    def test_same(self):
        a=fixture(); p=plan(DAY,a,copy.deepcopy(a)); self.assertFalse(p['requires_review']); self.assertEqual(p['tables']['race_master']['same'],1)
    def test_insert_and_partial(self):
        a=fixture(); b={k:[] for k in a}; p=plan(DAY,a,b); self.assertFalse(p['requires_review']); self.assertEqual(len(p['tables']['race_result_detail']['insert']),1)
    def test_update(self):
        a=fixture(); b=copy.deepcopy(a); b['race_result_detail'][0]['rank']='2'; self.assertTrue(plan(DAY,a,b)['requires_review'])
    def test_delete(self):
        a=fixture(); b=copy.deepcopy(a); a['race_payouts']=[]; self.assertTrue(plan(DAY,a,b)['requires_review'])
    def test_orphan(self):
        a=fixture(); a['race_master']=[]
        with self.assertRaises(ValueError): plan(DAY,a,fixture())
    def test_mismatch(self):
        a=fixture(); a['race_master'][0]['race_date']='2026-11-27'
        with self.assertRaises(ValueError): plan(DAY,a,fixture())
    def test_wrong_day(self):
        with self.assertRaises(ValueError): plan('2026-11-27',fixture(),fixture())
    def test_duplicate(self):
        a=fixture(); a['race_master'].append(a['race_master'][0])
        with self.assertRaises(ValueError): plan(DAY,a,fixture())
    def test_bounded_multiple_days(self):
        p=plan_dates(date(2026,12,1),['2026-11-01'],lookback=2,max_backfill_days=4)
        self.assertEqual([x['date'] for x in p],['2026-11-27','2026-11-28','2026-11-29','2026-11-30'])
        self.assertEqual([x['reason'] for x in p],['missing','missing','recent_recheck','recent_recheck'])

if __name__=='__main__': unittest.main()
