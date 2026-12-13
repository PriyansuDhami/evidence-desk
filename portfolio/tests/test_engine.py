import csv
import json
import unittest
from unittest.mock import patch
from portfolio.app.engine import Engine, InvalidPlan, ROOT, digest


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = Engine()

    def test_boundary(self):
        self.assertEqual(len(self.agent.requests), 484)
        with self.assertRaises(KeyError):
            self.agent.execute("case_61")

    def test_rejection(self):
        with patch("portfolio.app.engine.check", return_value=["test rejection"]):
            with self.assertRaises(InvalidPlan):
                self.agent.execute("case_36")

    def test_lineage(self):
        for cid in self.agent.requests:
            run = self.agent.execute(cid)
            self.assertEqual(digest(run["plan"]), run["plan_sha256"])
            self.assertAlmostEqual(sum(run["analytics"][k] for k in ("allocated_usd","retained_usd")),
                                   float(run["request"]["budget_usd"]))
            for step in run["evidence"]:
                self.assertLessEqual(step["delivery_date"],run["request"]["as_of"])
                for report in step["reports"]:
                    self.assertLessEqual(report["reported_on"],run["request"]["as_of"])

    @unittest.skipUnless((ROOT/"output.csv").exists(), "Private baseline absent")
    def test_golden(self):
        with (ROOT/"output.csv").open(encoding="utf8",newline="") as f:
            baseline = {r["case_id"]:r for r in csv.DictReader(f)}
        for cid in self.agent.requests:
            result = self.agent.execute(cid)
            expected = {k:json.loads(v) if k.endswith("_json") else float(v)
                        if k=="unallocated_budget_usd" else v for k,v in baseline[cid].items()}
            self.assertEqual(result["plan"],expected)
