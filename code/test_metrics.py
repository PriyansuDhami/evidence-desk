"""Regression tests for the numerical planner independent of creative review."""
import json
from pathlib import Path
import unittest

from evidence import Evidence, read_csv
from metrics import check, latest, solve


class MetricsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path("dataset")
        cls.store = Evidence(cls.data)

    def test_published_allocations(self):
        def placements(allocations):
            return sorted((a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"])
                          for a in allocations)

        expected = {x["case_id"]: placements(json.loads(x["allocations_json"]))
                    for x in read_csv(self.data / "sample_output.csv")}
        for req in read_csv(self.data / "sample_marketing_requests.csv"):
            if req["campaign_id"] == "campaign_14":
                continue
            with self.subTest(case_id=req["case_id"]):
                plan, _, _ = solve(*self.store.retrieve(req))
                self.assertEqual(placements(plan), expected[req["case_id"]])

    def test_secondary_precision_and_missing_values(self):
        for op in ("<=", ">="):
            q = dict(secondary_operator=op, secondary_metric="review", secondary_limit_pct=10)
            self.assertTrue(check(q, 1, 10, "confirmed")["meets_limit"])
            self.assertIsNone(check(q, 0, 0, "confirmed")["meets_limit"])
            self.assertIsNone(check(q, 0, 10, "pending")["meets_limit"])
            self.assertEqual(check(q, 0, 10, "confirmed")["meets_limit"], op == "<=")
            self.assertEqual(check(q, 1000001, 10000000, "confirmed")["meets_limit"], op == ">=")

    def test_both_cap_dates_must_clear(self):
        signed = dict(reported_on="2026-01-01", effective_on="2026-01-02")
        future = dict(reported_on="2026-01-02", effective_on="2026-01-04")
        late = dict(reported_on="2026-01-05", effective_on="2026-01-03")
        self.assertEqual(latest([future, signed, late], "2026-01-03", "effective_on"), signed)


if __name__ == "__main__":
    unittest.main()
