"""Creative audit on released media, placements and per-delivery evidence."""
from pathlib import Path
import re
import unittest

from main import Planner, read_csv
from creative import screen


class MediaAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = Planner(Path("dataset"))
        cls.questions = {q["case_id"]: q for q in read_csv(Path("dataset/marketing_requests.csv"))
                         if q["campaign_id"] != "campaign_14"}

    def test_catalog_paths(self):
        root = self.api.store.data
        for ad in self.api.store.ads.values():
            if ad["campaign_id"] == "campaign_14":
                continue
            for path in (ad["media_path"] or "").splitlines():
                self.assertTrue((root / path).resolve().is_relative_to((root / "media").resolve()))
                self.assertGreater((root / path).stat().st_size, 0)

    def test_served_windows_and_creative_citations(self):
        for cid, request in self.questions.items():
            with self.subTest(case=cid):
                q, rows = self.api.store.retrieve(request)
                screen(q, rows)
                plan, _ = self.api.plan(request)
                funded = {(a["scope"]["scope_id"], a["ad_variant_id"]) for a in plan["allocations_json"]}
                eligible = {(r["scope_id"], r["ad_id"]) for r in rows if r["eligible"] and
                            r["creative_ok"] and r["ad_source"] == "campaign"}
                self.assertTrue(funded <= eligible)
                for r in rows:
                    if r["detail"].startswith("Served "):
                        for point in re.findall(r"(?:, )([0-9.]+)s ", r["detail"]):
                            self.assertTrue(any(s["segment_start_ms"] <= float(point)*1000 <
                                                s["segment_end_ms"] and s["reported_on"] <= q["as_of"]
                                                for s in r["segments"]))
                refs = {x["source_id"] for x in plan["evidence_refs_json"]}
                for edit in plan["creative_recommendations_json"]:
                    ident = edit["ad_variant_id"]
                    self.assertIn(ident, refs)
                    self.assertIn(edit["source_id"], refs)
                    self.assertTrue(edit["reference"] and edit["proposed_change"])
                    self.assertEqual(self.api.store.ads[ident]["campaign_id"], q["campaign_id"])
                    if funded:
                        self.assertIn(ident, {ad for _, ad in funded})
                    src = edit["source_id"]
                    if src in self.api.store.ads:
                        self.assertEqual(self.api.store.ads[src]["campaign_id"], q["campaign_id"])
                        if src != ident:
                            self.assertEqual(self.api.store.ads[src]["ad_source"], "peer")
                    else:
                        self.assertTrue(any(s["segment_report_id"] == src for r in rows
                                            if r["ad_id"] == ident for s in r["segments"]))

    def test_mismatched_storefront_requires_explicit_crop(self):
        for cid, allowed in [("case_595", False), ("case_638", True), ("case_639", False)]:
            p, _ = self.api.plan(self.questions[cid])
            self.assertEqual(bool(p["allocations_json"]), allowed)
            self.assertIn("76%" if allowed else "Sambhajinagar",
                          p["rationale"] + str(p["evidence_refs_json"]))

    def test_selector_must_be_inside_served_interval(self):
        q, rows = self.api.store.retrieve(self.questions["case_236"])
        video = next(r for r in rows if r["ad_id"] == "ad_13")
        screen(q, rows)
        self.assertTrue(video["creative_ok"])
        video["segments"] = [s for s in video["segments"] if s["segment_end_ms"] <= 4000]
        screen(q, rows)
        self.assertFalse(video["creative_ok"])
        video["segments"] = []
        screen(q, rows)
        self.assertFalse(video["creative_ok"])


if __name__ == "__main__":
    unittest.main()
