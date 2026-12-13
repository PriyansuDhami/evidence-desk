"""Adversarial checks change the output and mirrored trace together."""
from copy import deepcopy
import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evidence import read_csv
from main import Planner, compact
from evaluation import main as review


class ValidationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path("dataset")
        cls.request = read_csv(cls.data / "marketing_requests.csv")[0]
        cls.api = Planner(cls.data)

    def setUp(self):
        self.q, self.rows = self.api.store.retrieve(self.request)
        self.plan, self.trace = self.api.plan(self.request)

    def issues(self):
        self.trace["plan"] = deepcopy(self.plan)
        return review.check(self.q, self.rows, self.plan, self.trace)

    def test_unsupported_rationale(self):
        self.plan["rationale"] = "Unrelated statement."
        self.assertIn("rationale drift", self.issues())

    def test_invented_detail(self):
        self.plan["evidence_refs_json"][1]["detail"] = "Invented statement."
        self.assertIn("citation detail drift", self.issues())

    def test_tool_order(self):
        self.trace["tools"] = []
        self.assertIn("tool sequence", self.issues())

    def test_empty_plan(self):
        self.plan.update(allocations_json=[], unallocated_budget_usd=float(self.q["budget_usd"]),
                         decision_metrics_json=[], creative_recommendations_json=[],
                         comparisons_json=[], rationale="No analysis.",
                         evidence_refs_json=[dict(source_id=self.q["case_id"], detail="Request")])
        self.assertIn("missing analytical coverage", self.issues())

    def test_misassigned_delivery(self):
        self.rows[0]["campaign_id"] = "unknown"
        self.assertIn("campaign mapping", self.issues())

    def test_future_delivery(self):
        self.rows[0]["delivery_date"] = "2099-12-31"
        self.assertIn("source after cutoff", self.issues())

    def test_trace_count(self):
        self.trace["evidence"][0]["count"] = 999999
        self.assertIn("trace decisions", self.issues())

    def test_valid_zero_spend(self):
        request = dict(self.request, budget_usd="0")
        q, rows = self.api.store.retrieve(request)
        p, trace = self.api.plan(request)
        self.assertFalse(p["allocations_json"])
        self.assertEqual(review.check(q, rows, p, trace), [])

    def test_partial_release_cannot_publish(self):
        row = {k:compact(v) if k.endswith("_json") else v for k,v in self.plan.items()}
        buf = io.StringIO()
        writer = csv.DictWriter(buf,fieldnames=row,lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
        with TemporaryDirectory(dir=".") as tmp, patch.object(review,"HERE",Path(tmp)):
            with self.assertRaisesRegex(ValueError,"nonempty"):
                review.evaluate(self.data,[],",".join(row)+"\n","")
            with self.assertRaisesRegex(ValueError,"complete release"):
                review.evaluate(self.data,[self.request],buf.getvalue(),compact(self.trace))
            review.evaluate(self.data,[self.request],buf.getvalue(),compact(self.trace),publish=False)
            self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_submission_contract(self):
        row = {k:compact(v) if k.endswith("_json") else v for k,v in self.plan.items()}
        for error in ("missing budget", "wrong campaign", "negative budget"):
            with self.subTest(error=error), TemporaryDirectory(dir=".") as tmp, patch.object(review,"HERE",Path(tmp)):
                variant, request = row.copy(), self.request.copy()
                if error == "missing budget":
                    variant["unallocated_budget_usd"] = ""
                elif error == "wrong campaign":
                    request["campaign_id"] = "campaign_03"
                else:
                    variant["unallocated_budget_usd"] = "-1"
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=variant, lineterminator="\n")
                w.writeheader()
                w.writerow(variant)
                with self.assertRaises(ValueError):
                    review.evaluate(self.data,[request],buf.getvalue(),compact(self.trace),publish=False)
                self.assertEqual(list(Path(tmp).iterdir()), [])
