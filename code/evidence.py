"""Read-only kickoff data, indexed once for the lifespan of a planning run."""
from collections import defaultdict
from pathlib import Path
import csv
import re
import sqlite3
from datetime import date
from math import isfinite


def available(day, cutoff):
    if not day:
        return False
    return date.fromisoformat(day) <= cutoff


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def index(records, *keys):
    result = defaultdict(list)
    for row in records:
        result[tuple(row[k] for k in keys)].append(row)
    return result


class Evidence:
    def __init__(self, data):
        self.data = Path(data)
        self.briefs = {}
        for path in sorted(self.data.glob("campaign_briefs/*.md")):
            body = path.read_text(encoding="utf-8")
            campaign = re.search(r"campaign_\d+", body)[0]
            self.briefs[campaign] = dict(
                brief=body, brief_path=path.relative_to(self.data).as_posix(),
                allowance=float(re.search(r"Testing allowance.*?USD (\d+)", body)[1]))
        self.ads = {a["ad_id"]: a for a in self.table("ads")}
        self.scopes = index(self.table("case_scopes"), "case_id")
        self.deliveries = index(self.table("delivery_report"), "scope_id")
        self.limits = index(self.table("ad_limits"), "scope_id", "ad_id")
        self.reports = {key: index(self.table(table), "delivery_id") for key, table in
                        dict(outcomes="outcome_reports", secondaries="secondary_reports",
                             tests="ab_tests", segments="video_segment_metrics").items()}

    def table(self, name):
        db = sqlite3.connect((self.data / (name + ".sqlite")).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            db.row_factory = sqlite3.Row
            keys = [r["name"] for r in db.execute(f"PRAGMA table_info({name})") if r["pk"]]
            rows = list(map(dict, db.execute(f"SELECT * FROM {name} ORDER BY rowid")))
            if not keys or len({tuple(r[k] for k in keys) for r in rows}) != len(rows):
                raise ValueError(f"Missing or duplicate primary key in {name}")
            return rows
        finally:
            db.close()

    def retrieve(self, request):
        campaign = request.get("campaign_id")
        if not campaign:
            raise ValueError("Missing campaign ID")
        if campaign not in self.briefs:
            raise ValueError(f"Missing campaign brief for {campaign}")
        cutoff = date.fromisoformat(request["as_of"])
        q = dict(request, **self.briefs[campaign])
        q["peers"] = [a.copy() for a in self.ads.values()
                      if a["ad_source"] == "peer" and a["campaign_id"] == campaign]
        rows = []
        if campaign == "campaign_14":
            return q, rows
        references = set(re.findall(r"delivery_\d+", request["question"]))
        scopes = self.scopes[request["case_id"],] + (self.scopes[None,] if references else [])
        for scope in scopes:
            sid = scope["scope_id"]
            for d in self.deliveries[sid,]:
                if not available(d["delivery_date"], cutoff):
                    continue
                if any(d[k] is None or not isfinite(d[k]) or d[k] <= 0
                       for k in ("impressions", "spend_usd")):
                    continue
                ad = self.ads[d["ad_id"]]
                if scope["case_id"] is None and not (
                    d["delivery_id"] in references and ad["ad_source"] == "peer"
                    and ad["campaign_id"] == campaign
                ):
                    continue
                row = scope | d | ad
                row["limits"] = [x.copy() for x in self.limits[sid, d["ad_id"]]
                                 if available(x["effective_on"], cutoff) and available(x["reported_on"], cutoff)]
                for key, table in self.reports.items():
                    row[key] = [x.copy() for x in table[d["delivery_id"],] if available(x["reported_on"], cutoff)]
                rows.append(row)
        return q, rows


def record_ids(row):
    return [row["scope_id"], row["delivery_id"], row["ad_id"],
            *(r["report_id"] for k in ("outcomes", "secondaries") for r in row[k]),
            *(r["limit_id"] for r in row["limits"]),
            *(r["segment_report_id"] for r in row["segments"]),
            *(r["comparison_id"] for r in row["tests"])]

