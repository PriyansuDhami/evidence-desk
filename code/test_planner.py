import copy
from pathlib import Path
import unittest

from evidence import read_csv
from main import Planner
from evaluation.main import check


class PlanningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Path("dataset")
        cls.api = Planner(data)
        cls.samples = read_csv(data/"sample_marketing_requests.csv")
        cls.scored = read_csv(data/"marketing_requests.csv")

    def test_revision(self):
        def reviews(day):
            _,rows = self.api.store.retrieve(dict(self.samples[0], as_of=day))
            return next(x["secondaries"] for x in rows if x["delivery_id"] == "delivery_04")
        self.assertIsNone(reviews("2026-06-05")[-1]["numerator"])
        self.assertEqual(reviews("2026-06-08")[-1]["numerator"], 0)
        self.assertEqual(len(reviews("2026-06-05")), 1)

    def test_star_budgets(self):
        p,_ = self.api.plan(self.samples[0])
        self.assertEqual(sorted(a["allocation_usd"] for a in p["allocations_json"]), [55,110])
        self.assertEqual(p["unallocated_budget_usd"], 15)

    def test_unlinked_peer(self):
        q = next(x for x in self.scored if x["case_id"] == "case_68")
        _,rows = self.api.store.retrieve(q)
        peer = next(x for x in rows if x["delivery_id"] == "delivery_1977")
        self.assertEqual(peer["ad_source"], "peer")
        p,_ = self.api.plan(q)
        self.assertNotIn(peer["ad_id"], [a["ad_variant_id"] for a in p["allocations_json"]])

    def test_mutations(self):
        q,rows = self.api.store.retrieve(self.samples[0])
        plan,t = self.api.plan(self.samples[0])
        self.assertEqual(check(q,rows,plan,t), [])
        for change,expected in [
            (lambda p: p.update(unallocated_budget_usd=-1), "budget mismatch"),
            (lambda p: p["allocations_json"][0].update(allocation_usd=10000), "scope cap exceeded"),
            (lambda p: p["decision_metrics_json"][0]["primary"].update(value=888), "cost arithmetic"),
            (lambda p: p["evidence_refs_json"].append(dict(source_id="secondary-report_05",detail="later revision")), "unknown or out-of-window"),
            (lambda p: p.update(comparisons_json=[]), "omitted completed comparison"),
        ]:
            p = copy.deepcopy(plan)
            change(p)
            self.assertIn(expected, str(check(q,rows,p,t)))


if __name__ == "__main__":
    unittest.main()

