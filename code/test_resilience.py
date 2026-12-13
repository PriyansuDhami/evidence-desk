"""Adversarial tests use isolated in-memory records and temporary files."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from unittest.mock import patch

from evidence import Evidence, read_csv
from main import Planner, compact, publish, run


class FailureModes(unittest.TestCase):
    def setUp(self):
        self.api = Planner(Path("dataset"))
        self.q = read_csv(Path("dataset/sample_marketing_requests.csv"))[0]
        self.db = self.api.store

    def test_empty_history_and_missing_records(self):
        for change in ({"as_of":"1999-01-01"}, {"case_id":"unknown"}):
            p,_ = self.api.plan(self.q | change)
            self.assertEqual(p["allocations_json"], [])
            self.assertEqual(p["unallocated_budget_usd"],180)

    def test_missing_reports(self):
        for name in ("outcomes","secondaries"):
            with patch.dict(self.db.reports[name], clear=True):
                p,_ = self.api.plan(self.q)
                self.assertFalse(p["allocations_json"])

    def test_delivery_boundary(self):
        for group in self.db.deliveries.values():
            for row in group:
                row["delivery_date"] = self.q["as_of"]
                row["clicks"] = 0
        self.assertEqual(len(self.db.retrieve(self.q)[1]),4)
        for group in self.db.deliveries.values():
            for row in group:
                row["delivery_date"] = "2099-01-01"
        self.assertFalse(self.db.retrieve(self.q)[1])

    def test_unknown_publication(self):
        for reports in self.db.reports.values():
            for group in reports.values():
                for row in group:
                    row["reported_on"] = None
        self.assertFalse(self.api.plan(self.q)[0]["allocations_json"])

    def test_unusable_delivery(self):
        for key,value in (("impressions",0),("spend_usd",None)):
            with self.subTest(key=key):
                for group in self.db.deliveries.values():
                    for row in group:
                        row[key] = value
                self.assertFalse(self.api.plan(self.q)[0]["allocations_json"])
                self.db = self.api.store = Evidence("dataset")

    def test_budgets(self):
        for budget in (0,0.01,1000000):
            plan,_ = self.api.plan(dict(self.q,budget_usd=str(budget)))
            allocated = sum(a["allocation_usd"] for a in plan["allocations_json"])
            self.assertAlmostEqual(allocated+plan["unallocated_budget_usd"],budget)
            self.assertLessEqual(allocated,min(165,budget))
        for budget in ("NaN","-1","0.001"):
            with self.assertRaises(ValueError):
                self.api.plan(dict(self.q,budget_usd=budget))

    def test_interrupted_publication(self):
        with TemporaryDirectory(dir=".") as tmp:
            target = Path(tmp)/"prior.csv"
            target.write_bytes(b"original")
            with patch.object(Path,"replace",side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    publish(target,"replacement")
            self.assertEqual(target.read_bytes(),b"original")
            self.assertEqual(list(Path(tmp).iterdir()),[target])

    def test_unavailable_database(self):
        with TemporaryDirectory(dir=".") as tmp:
            with self.assertRaises(sqlite3.OperationalError):
                Evidence(tmp)
            self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_duplicate_record_ids(self):
        with TemporaryDirectory(dir=".") as tmp:
            database = sqlite3.connect(Path(tmp)/"ads.sqlite")
            try:
                database.executescript("CREATE TABLE ads(ad_id TEXT); INSERT INTO ads VALUES ('a'),('a');")
            finally:
                database.close()
            with self.assertRaisesRegex(ValueError, "primary key"):
                Evidence(tmp)

    def test_batch_interruption(self):
        with patch("main.Planner.plan", side_effect=[self.api.plan(self.q), KeyboardInterrupt]), \
             patch("main.publish") as writer:
            with self.assertRaises(KeyboardInterrupt):
                run(Path("dataset"))
            writer.assert_not_called()

    def test_serialization(self):
        self.assertEqual(compact([None,0]), "[null,0]")
        with self.assertRaises(ValueError):
            compact([float("inf")])

