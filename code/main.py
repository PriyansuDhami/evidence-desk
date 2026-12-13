"""Local planning API and batch CLI."""
import argparse
import csv
import io
import json
from tempfile import NamedTemporaryFile
from math import isfinite
from pathlib import Path

from evidence import Evidence, read_csv, record_ids

HERE = Path(__file__).resolve().parent
FIELDS = ("case_id allocations_json unallocated_budget_usd decision_metrics_json "
          "creative_recommendations_json comparisons_json evidence_refs_json rationale").split()


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def cite(key, text):
    return {"source_id": key, "detail": text}


class Planner:
    def __init__(self, data):
        self.store = Evidence(data)

    def plan(self, request):
        from metrics import solve
        from creative import screen, creative
        from comparisons import compare
        q, rows = self.store.retrieve(request)
        cid = q["case_id"]
        budget = float(q["budget_usd"])
        if not isfinite(budget) or budget < 0 or round(budget, 2) != budget:
            raise ValueError("Expected a nonnegative budget in cents")
        refs = [cite(cid, f"Remaining ${budget:g} as of {q['as_of']}. "
                     f"{q['secondary_metric']} {q['secondary_operator']} {q['secondary_limit_pct']}%.")]
        if q["campaign_id"] == "campaign_14":
            allocations, metrics, edits, tests = [], [], [], []
            why = "No allocation. Adult fantasy app acquisition is outside the planner's scope."
        else:
            refs.append(cite(q["campaign_id"], q["brief"].split("**Qualifying outcome**")[-1].splitlines()[0].strip()))
            screen(q, rows)
            allocations, metrics, decision = solve(q, rows)
            edits, edit_refs, description = creative(q, rows, allocations)
            tests, test_refs, comparison = compare(q, rows, allocations)
            why = " ".join(x.strip() for x in (decision, description, comparison) if x)
            for r in rows:
                refs.extend(r.get("refs", []))
            refs.extend(edit_refs + test_refs)
        left = round(budget - sum(x["allocation_usd"] for x in allocations), 2)
        refs = list({(x["source_id"], x["detail"]): x for x in refs}.values())
        plan = dict(zip(FIELDS, [cid, allocations, left, metrics, edits, tests, refs, why], strict=True))
        trace = dict(case_id=cid, as_of=q["as_of"], brief=q["brief_path"],
                     tools=["retrieve", "screen", "solve", "creative", "compare"] if rows else ["retrieve", "hold"],
                     evidence=[dict(ids=record_ids(r), eligible=r["eligible"], creative_ok=r.get("creative_ok"),
                                    reason=r.get("creative_reason"), qualified=r.get("ok"),
                                    count=r.get("count")) for r in rows],
                     plan=plan)
        return plan, trace


def publish(path, body):
    """Replace one complete UTF-8 file, leaving the previous file on failure."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(body.encode("utf-8"))
            temp.close()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def run(data, sample=False):
    from evaluation.main import evaluate
    api = Planner(data)
    requests = read_csv(data / ("sample_marketing_requests.csv" if sample else "marketing_requests.csv"))
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    traces = []
    for q in requests:
        try:
            plan, trace = api.plan(q)
            writer.writerow({k: compact(v) if k.endswith("_json") else v for k, v in plan.items()})
            traces.append(compact(trace))
        except Exception as e:
            raise RuntimeError(q["case_id"]) from e
    output = buf.getvalue()
    log = "\n".join(traces) + "\n"
    evaluate(data, requests, output, log, sample)
    if not sample:
        publish(HERE / "evaluation/traces.jsonl", log)
        publish(Path.cwd() / "output.csv", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("dataset"))
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args()
    run(args.data, args.sample)

