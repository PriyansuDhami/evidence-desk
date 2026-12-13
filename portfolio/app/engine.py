"""Boundary to the unchanged, read-only release engine."""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
CODE = ROOT / "code"
sys.path.insert(0, str(CODE))
from main import Planner
from evidence import read_csv
from evaluation.main import check


class InvalidPlan(Exception):
    """Validation failed. Never publish this plan."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def analytics(plan):
    placements = plan["allocations_json"]
    return {"allocated_usd": round(sum(a["allocation_usd"] for a in placements), 2),
            "retained_usd": plan["unallocated_budget_usd"],
            "placements": len(placements),
            "sources": len({r["source_id"] for r in plan["evidence_refs_json"]})}


class Engine:
    def __init__(self):
        data = ROOT / "dataset"
        self.planner = Planner(data)
        requests = read_csv(data / "marketing_requests.csv")
        self.requests = {q["case_id"]: q for q in requests if q["campaign_id"] != "campaign_14"}
        self.catalog = []
        for cid, q in self.requests.items():
            brief = self.planner.store.briefs[q["campaign_id"]]
            self.catalog.append(dict(case_id=cid, client=Path(brief["brief_path"]).stem.replace("-", " ").title(),
                                     objective=q["objective"], as_of=q["as_of"], budget_usd=float(q["budget_usd"])))

    def execute(self, cid):
        request = self.requests[cid].copy()
        start = perf_counter()
        plan, trace = self.planner.plan(request)
        planned = perf_counter()
        q, rows = self.planner.store.retrieve(request)
        issues = check(q, rows, plan, trace)
        if trace["tools"] != ["retrieve", "screen", "solve", "creative", "compare"]:
            issues.append("Incomplete execution trace")
        if not rows or not plan["decision_metrics_json"]:
            issues.append("Missing decision evidence")
        if not any(ref["source_id"].startswith("outcome-report_") for ref in plan["evidence_refs_json"]):
            issues.append("No cited outcome report")
        if issues:
            raise InvalidPlan(issues)
        lineage = []
        for row, step in zip(rows, trace["evidence"], strict=True):
            lineage.append({**step, **{k: row[k] for k in (
                "delivery_id", "ad_id", "scope_id", "region", "channel", "delivery_date")},
                "reports": [{"source_id": r.get("report_id") or r.get("segment_report_id")
                             or r.get("limit_id") or r.get("comparison_id"),
                             "reported_on": r["reported_on"], "type": key}
                            for key in ("outcomes","secondaries","limits","segments","tests") for r in row[key]]})
        return dict(run_id=uuid4().hex, created_at=datetime.now(timezone.utc).isoformat(),
                    case_id=cid, request=request, brief=trace["brief"], plan=plan,
                    evidence=lineage, analytics=analytics(plan), verdict="PASS",
                    request_sha256=digest(request), plan_sha256=digest(plan),
                    tools=trace["tools"] + ["validate"],
                    timings_ms={"plan": round(1000*(planned-start), 3),
                                "audit": round(1000*(perf_counter()-planned), 3)})
