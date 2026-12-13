"""Audit the released comparisons and proposals against the assignment ledger."""
import csv
import re
import sqlite3
import unittest
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from math import ceil
from pathlib import Path

from main import Planner
from comparisons import _readout


class ComparisonAudit(unittest.TestCase):
    def test_full_ledger(self):
        data = Path("dataset")
        api = Planner(data)
        counts = Counter()
        with closing(sqlite3.connect(':memory:', uri=True)) as db:
            for name in ('case_scopes', 'delivery_report', 'ab_tests'):
                uri = (data / (name+'.sqlite')).resolve().as_uri()+'?mode=ro'
                db.execute(f'ATTACH ? AS {name}', (uri,))
            with (data/'marketing_requests.csv').open(encoding='utf8') as f:
                requests = list(csv.DictReader(f))
            for q in requests:
                if q['campaign_id']=='campaign_14':
                    continue
                with self.subTest(case=q['case_id']):
                    plan, _ = api.plan(q)
                    tests = plan['comparisons_json']
                    assignments = db.execute("""
                        SELECT comparison_id, arm_id, delivery_id, ad_id
                        FROM case_scopes JOIN delivery_report USING(scope_id)
                        JOIN ab_tests USING(delivery_id)
                        WHERE case_id=? AND reported_on<=? AND delivery_date<=?
                    """, (q['case_id'], q['as_of'], q['as_of'])).fetchall()
                    self.assertEqual({x[0] for x in assignments},
                                     {t['comparison_id'] for t in tests if t['status']=='analyzed'})
                    self.assertLessEqual(sum(t.get('recommended', False) for t in tests), 1)
                    for t in tests:
                        self.assertEqual(len(t['arms']), 2)
                        if t['status']=='analyzed':
                            counts['completed'] += 1
                            finding = t['finding']
                            self.assertNotIn('None', finding)
                            for cid,arm,did,ad in assignments:
                                if cid == t['comparison_id']:
                                    self.assertIn(arm, t['arms'])
                                    self.assertIn(did, finding)
                                    self.assertIn(ad, finding)
                            if 'Limit unresolved' in finding:
                                self.assertIn('Defer', finding)
                            if 'Do not pool' in finding:
                                self.assertFalse(any(s.startswith('audience ') for s in t['held_fixed']))
                            continue
                        counts['proposed'] += 1
                        rule = t['decision_rule']
                        self.assertIn(q['secondary_metric'],rule)
                        self.assertIn(q['secondary_operator'],rule)
                        if 'estimated_cost_usd' not in t:
                            self.assertIn('unquoted',rule)
                            continue
                        counts['priced'] += 1
                        self.assertEqual(t['available_for_test_usd'],plan['unallocated_budget_usd'])
                        self.assertEqual(t['fits_budget'], t['estimated_cost_usd'] <= plan['unallocated_budget_usd'])
                        if 'fits_deadline' not in t:
                            self.assertIn('unquoted',rule)
                            amounts = list(map(int,re.findall(r'\$(\d+)', q['question'])))
                            self.assertEqual(2*amounts[0]+sum(amounts[1:]), t['estimated_cost_usd'])
                            continue
                        counts['timed'] += 1
                        end = date.fromisoformat(t['start_date']) + timedelta(
                            days=ceil(t['sample_size_per_arm']/t['daily_per_arm'])+2)
                        self.assertEqual(end.isoformat(), t['result_date'])
                        self.assertEqual(t['fits_deadline'], end.isoformat() <= t['result_deadline'])
                        if t['recommended']:
                            self.assertTrue(t['fits_budget'] and t['fits_deadline'] and t['fits_inventory'])
        self.assertEqual(counts, dict(completed=94, proposed=137, priced=22, timed=8))

    def test_floor_and_pending(self):
        q = dict(objective='cost_per_outcome', secondary_metric='share',
                 secondary_operator='>=', secondary_limit_pct='90')
        row = dict(delivery_id='d', ad_id='a', spend_usd=10, count=2, audit={},
                   primary=dict(status='confirmed'),
                   secondary=dict(status='confirmed',numerator=8,denominator=10))
        self.assertFalse(_readout(q,'A',[row])[2])
        row['secondary']['numerator'] = 9
        self.assertTrue(_readout(q,'A',[row])[2])
        pending = dict(row, secondary=dict(status='pending', numerator=None, denominator=10))
        self.assertIsNone(_readout(q,'A',[row,pending])[2])


if __name__ == '__main__':
    unittest.main()
