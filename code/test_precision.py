"""Regression cases using isolated records. No challenge artifacts are written."""
from decimal import Decimal
from pathlib import Path
import random
import unittest

from evidence import read_csv
from evaluation.main import check
from main import Planner
from metrics import solve


class AccountingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = Planner(Path("dataset"))
        cls.sample = read_csv(Path("dataset/sample_marketing_requests.csv"))[0]
        cls.fixed = next(q for q in read_csv(Path("dataset/marketing_requests.csv"))
                         if q["campaign_id"] != "campaign_14" and "Two-market bundle:" in q["question"])

    def test_fractional_budget(self):
        rng = random.Random(11)
        for _ in range(200):
            budget = Decimal(rng.randint(0, 30000))/100
            p, _ = self.api.plan(dict(self.sample, budget_usd=str(budget)))
            amounts = [Decimal(str(x["allocation_usd"])) for x in p["allocations_json"]]
            self.assertEqual(sum(amounts) + Decimal(str(p["unallocated_budget_usd"])), budget)
            self.assertTrue(all(x == x.quantize(Decimal("0.01")) for x in amounts))

    def test_duplicate_delivery_rejected_before_aggregation(self):
        q, rows = self.api.store.retrieve(self.sample)
        with self.assertRaisesRegex(ValueError, "Duplicate delivery"):
            solve(q, rows + [rows[0].copy()])

    def test_campaign_diagnostic(self):
        for value in (None, "unlisted"):
            with self.assertRaisesRegex(ValueError, "campaign"):
                self.api.plan(dict(self.sample, campaign_id=value))

    def test_empty_creatives_cannot_authorize_funding(self):
        q, rows = self.api.store.retrieve(self.sample)
        for row in rows:
            row.update(ad_copy=None, media_path="", cta=None)
        self.assertEqual(solve(q,rows)[0], [])

    def test_no_feasible_fixed_buy(self):
        for change in (dict(budget_usd="0"), dict(as_of="1999-01-01")):
            q, rows = self.api.store.retrieve(self.fixed | change)
            self.assertEqual(solve(q,rows)[0], [])

    def test_one_market_available(self):
        q, rows = self.api.store.retrieve(self.fixed)
        remaining = [r for r in rows if r["region"] == "Boston"]
        bookings = solve(q,remaining)[0]
        self.assertEqual([b["allocation_usd"] for b in bookings], [60])

    def test_fixed_hold_preserves_historical_metrics(self):
        api = Planner(Path("dataset"))
        for budget in ("0", "0.01", self.fixed["budget_usd"]):
            with self.subTest(budget=budget):
                if budget == self.fixed["budget_usd"]:
                    for scope in api.store.scopes[self.fixed["case_id"],]:
                        scope["eligible"] = 0
                req = dict(self.fixed, budget_usd=budget)
                p, trace = api.plan(req)
                q, rows = api.store.retrieve(req)
                self.assertEqual(p["allocations_json"], [])
                self.assertEqual(check(q, rows, p, trace), [])
                self.assertEqual({r["delivery_id"] for r in rows},
                                 {d for m in p["decision_metrics_json"] for d in m["delivery_ids"]})


if __name__ == "__main__":
    unittest.main()
