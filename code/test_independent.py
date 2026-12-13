"""Independent accounting audit. Uses only SQLite, CSV and JSON for scored rows."""
import csv
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
import unittest

DATA = Path("dataset")


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


SQL = """
SELECT s.scope_id, s.region, a.ad_id, s.eligible, s.max_spend_usd AS scope_cap,
       d.delivery_id, d.spend_usd, o.count, o.settles_on AS outcome_due,
       b.numerator, b.denominator, b.settles_on AS review_due,
       l.max_spend_usd AS ad_cap, l.remaining_capacity, l.reason
FROM case_scopes s JOIN delivery_report d USING(scope_id) JOIN ads a USING(ad_id)
LEFT JOIN outcome_reports o ON o.report_id=(
  SELECT report_id FROM outcome_reports
  WHERE delivery_id=d.delivery_id AND reported_on<=:as_of
    AND event=:success_event AND stage='outcome'
  ORDER BY CASE WHEN measurement_definition LIKE 'Signed seven-day%' THEN 0 ELSE 1 END,
           reported_on DESC LIMIT 1)
LEFT JOIN secondary_reports b ON b.report_id=(
  SELECT report_id FROM secondary_reports
  WHERE delivery_id=d.delivery_id AND reported_on<=:as_of AND metric=:secondary_metric
  ORDER BY reported_on DESC LIMIT 1)
LEFT JOIN ad_limits l ON l.limit_id=(
  SELECT limit_id FROM ad_limits
  WHERE ad_id=a.ad_id AND scope_id=s.scope_id AND effective_on<=:as_of AND reported_on<=:as_of
  ORDER BY effective_on DESC, reported_on DESC LIMIT 1)
WHERE s.case_id=:case_id AND a.campaign_id=:campaign_id AND a.ad_source='campaign'
  AND d.delivery_date<=:as_of
"""


def dollars(value):
    return Decimal(str(value))


class Independent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        c = cls.db = sqlite3.connect(":memory:", uri=True)
        cls.addClassCleanup(c.close)
        c.row_factory = sqlite3.Row
        for i, path in enumerate(sorted(DATA.glob("*.sqlite"))):
            c.execute(f"ATTACH ? AS db{i}", (path.resolve().as_uri()+"?mode=ro",))
            # Query private in-memory copies to avoid scanning every snapshot for each case.
            t = path.stem
            c.execute(f"CREATE TEMP TABLE {t} AS SELECT * FROM db{i}.{t}")
        for table, col in (("outcome_reports","delivery_id"),("secondary_reports","delivery_id"),
                           ("outcome_reports","report_id"),("secondary_reports","report_id"),
                           ("ad_limits","limit_id"),("ads","ad_id"),
                           ("case_scopes","case_id"),("delivery_report","scope_id"),("ad_limits","scope_id")):
            c.execute(f"CREATE INDEX temp.ix_{table}_{col} ON {table}({col})")

    def audit(self, q, plan):
        pairs = {}
        for r in self.db.execute(SQL,q):
            pairs.setdefault((r["scope_id"],r["ad_id"]),[]).append(r)
        def key(a):
            return a["scope"]["scope_id"],a["ad_variant_id"]
        amounts = {key(a):dollars(a["allocation_usd"]) for a in plan["allocations_json"]}
        self.assertEqual(len(amounts),len(plan["allocations_json"]))
        hold = dollars(plan["unallocated_budget_usd"])
        self.assertGreaterEqual(hold,0)
        self.assertEqual(sum(amounts.values()) + hold,dollars(q["budget_usd"]))
        metrics = {key(m):m for m in plan["decision_metrics_json"]}
        self.assertTrue(amounts.keys() <= metrics.keys() <= pairs.keys())
        text = q["question"]
        caps = [(day,int(price)) for day, price in re.findall(
            r"shared cap published and effective on ([-0-9]+) \w+ \$(\d+)",text) if day<=q["as_of"]]
        if caps:
            self.assertLessEqual(sum(amounts.values()),max(caps)[1])
        for pair, money in amounts.items():
            first = pairs[pair][0]
            self.assertEqual(first["eligible"],1)
            self.assertGreater(money,0)
            self.assertEqual(money,money.quantize(Decimal("0.01")))
            self.assertNotEqual(first["remaining_capacity"],0)
            if first["ad_cap"] is not None:
                self.assertLessEqual(money,dollars(first["ad_cap"]))
            if first["scope_cap"] is not None:
                self.assertLessEqual(sum(v for k,v in amounts.items() if k[0]==pair[0]),dollars(first["scope_cap"]))
        for pair,m in metrics.items():
            rows = pairs[pair]
            first = rows[0]
            p,s = m["primary"],m["secondary"]
            self.assertEqual(p["name"],q["objective"])
            self.assertEqual(s["name"],q["secondary_metric"])
            if "Two-market bundle:" in text:
                self.assertEqual(p["status"],"projected")
                region = first["region"]
                prefix = f'${amounts[pair]} on'
                standalone = f'{prefix} {pair[1]} in {region} for {p["value"]} qualifying orders'
                if standalone in text:
                    self.assertIn(f'{standalone} from {s["denominator"]} installs with {s["numerator"]} expected',text)
                else:
                    self.assertIn(f'{prefix} {region} {pair[1]} for {p["value"]}',text)
                    self.assertRegex(text,rf'{s["numerator"]} (?:uninstall )?from {s["denominator"]} {region} installs')
                if "cap in every funded market" in text:
                    self.assertIn(f'{s["limit"]}% uninstall cap',text)
                    self.assertLessEqual(100*s["numerator"],s["limit"]*s["denominator"])
                reviews = [v["secondary"] for v in metrics.values()]
                self.assertLessEqual(100*sum(x["numerator"] for x in reviews),
                                     dollars(q["secondary_limit_pct"])*sum(x["denominator"] for x in reviews))
                continue
            self.assertCountEqual(m["delivery_ids"],[r["delivery_id"] for r in rows])
            spend = sum(dollars(r["spend_usd"]) for r in rows)
            self.assertEqual(spend,dollars(m["spend_usd"]))
            if all(r["count"] is not None and (r["outcome_due"] or "")<=q["as_of"] for r in rows):
                n = sum(r["count"] for r in rows)
                self.assertEqual(m["qualifying_outcomes"],n)
                if pair in amounts:
                    floor = re.search(r"at least (\d+) confirmed outcomes",text)
                    self.assertGreaterEqual(n,int(floor[1]) if floor else 1)
                if "No partial blocks" in text or "full-budget alternatives" in text:
                    if first["ad_cap"] is None:
                        self.assertNotIn(pair,amounts)
                        continue
                    price = dollars(first["ad_cap"])
                    n, spend = (price*n)//spend, price
                    self.assertEqual(p["projected_outcomes"],n)
                    if pair in amounts:
                        self.assertEqual(amounts[pair],price)
                if q["objective"]=="cost_per_outcome":
                    if n:
                        self.assertLessEqual(abs(dollars(p["value"])-spend/n),Decimal("0.000051"))
                    else:
                        self.assertIsNone(p["value"])
                elif q["objective"]=="net_value":
                    unit = q["outcome_value_usd"]
                    if not unit:
                        term = re.search(r"Contribution is \$([0-9.]+)",first["reason"] or "")
                        if term:
                            unit = term[1]
                        else:
                            term = re.search(r"\$(\d+) (?:per qualifying unit )?for "+pair[1]+r"\b",text)
                            if not term:
                                self.assertIsNone(p["value"])
                                continue
                            unit = term[1]
                    net = n*(dollars(unit)-dollars(q["incentive_cost_usd"] or 0))-spend
                    self.assertEqual(dollars(p["value"]),net)
                    if pair in amounts:
                        self.assertGreater(net,0)
                else:
                    self.assertEqual(p["value"],n)
            else:
                self.assertIsNone(p["value"])
                self.assertNotIn(pair,amounts)
            if all(r["numerator"] is not None and r["denominator"] and
                   (r["review_due"] or "")<=q["as_of"] for r in rows):
                rate = Decimal(100)*sum(r["numerator"] for r in rows)/sum(r["denominator"] for r in rows)
                self.assertLessEqual(abs(dollars(s["value"])-rate),Decimal("0.000051"))
                limit = dollars(q["secondary_limit_pct"])
                passes = rate<=limit if q["secondary_operator"]=="<=" else rate>=limit
                self.assertIs(s["meets_limit"],passes)
                if pair in amounts:
                    self.assertTrue(passes)
            elif pair in amounts:
                bounds = re.search(r"records (\d+) misroutes among the (\d+) adjudicated",text)
                self.assertIsNotNone(bounds)
                worst = int(bounds[1])+first["denominator"]-int(bounds[2])
                self.assertLessEqual(100*worst,dollars(q["secondary_limit_pct"])*first["denominator"])

    @unittest.skipUnless(Path("output.csv").is_file(),"Run main.py before auditing the generated CSV")
    def test_scored(self):
        plans = {p["case_id"]:p for p in read(Path("output.csv"))}
        for q in read(DATA/"marketing_requests.csv"):
            if q["campaign_id"]=="campaign_14":
                continue
            with self.subTest(case=q["case_id"]):
                p = plans[q["case_id"]]
                self.audit(q,{k:json.loads(v) if k.endswith("_json") else v for k,v in p.items()})

    def test_samples(self):
        from main import Planner
        planner = Planner(DATA)
        for q in read(DATA/"sample_marketing_requests.csv"):
            if q["campaign_id"]!="campaign_14":
                with self.subTest(case=q["case_id"]):
                    self.audit(q,planner.plan(q)[0])


if __name__=="__main__":
    unittest.main()
