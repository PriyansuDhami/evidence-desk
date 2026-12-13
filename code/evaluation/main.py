"""Independently re-read source rows and audit the actual serialized plans."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from datetime import date, timedelta
from math import ceil, isfinite
import csv
import io
import json
import sys
import re
from decimal import Decimal

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))
from evidence import Evidence, record_ids, read_csv


def key(item):
    return item["scope"]["scope_id"], item["ad_variant_id"]


def latest(records):
    return max(records, key=lambda x: (x.get("effective_on", ""), x["reported_on"]), default={})


def verify_rendering(q, rows, p, trace, require):
    """Detect synchronized edits by replaying the release's deterministic renderers.

    This verifies provenance, not the truth of the renderer itself. The independent
    source, arithmetic and feasibility checks in check() remain necessary.
    """
    from comparisons import compare
    from creative import creative, screen
    from metrics import solve

    fresh = deepcopy(rows)
    screen(q, fresh)
    allocations, metrics, decision = solve(q, fresh)
    edits, edit_refs, description = creative(q, fresh, allocations)
    tests, test_refs, comparison = compare(q, fresh, allocations)
    expected = " ".join(x.strip() for x in (decision, description, comparison) if x)
    require(p["rationale"] == expected, "rationale drift")
    require(p["allocations_json"] == allocations, "allocation drift")
    require(p["decision_metrics_json"] == metrics, "measurement drift")
    require(p["creative_recommendations_json"] == edits, "creative drift")
    require(p["comparisons_json"] == tests, "comparison drift")
    facts = {
        (q["case_id"], f"Remaining ${float(q['budget_usd']):g} as of {q['as_of']}. "
         f"{q['secondary_metric']} {q['secondary_operator']} {q['secondary_limit_pct']}%."),
        (q["campaign_id"], q["brief"].split("**Qualifying outcome**")[-1].splitlines()[0].strip()),
    }
    facts.update((ref["source_id"], ref["detail"]) for r in fresh for ref in r["refs"])
    facts.update((ref["source_id"], ref["detail"]) for ref in edit_refs + test_refs)
    observed = [(ref["source_id"], ref["detail"]) for ref in p["evidence_refs_json"]]
    require(len(observed) == len(facts) and set(observed) == facts, "citation detail drift")
    for r, item in zip(fresh, trace["evidence"]):
        require(item == dict(ids=record_ids(r), eligible=r["eligible"], creative_ok=r.get("creative_ok"),
                             reason=r.get("creative_reason"), qualified=r.get("ok"), count=r.get("count")),
                "trace decisions")


def check(q, rows, p, trace):
    errors = []
    def require(condition, note):
        if not condition and note not in errors:
            errors.append(note)

    allocations = p["allocations_json"]
    metrics = p["decision_metrics_json"]
    comparisons = p["comparisons_json"]
    refs = p["evidence_refs_json"]
    cites = {r["source_id"] for r in refs}
    remaining = p["unallocated_budget_usd"]
    amounts = [remaining] + [a["allocation_usd"] for a in allocations]
    require(all(type(v) in (int, float) and isfinite(v) and round(v,2)==v for v in amounts),
            "invalid dollar precision")
    require(sum(Decimal(str(v)) for v in amounts) == Decimal(q["budget_usd"]), "budget mismatch")
    require(trace["case_id"] == q["case_id"] == p["case_id"], "wrong case")
    require(len({key(m) for m in metrics}) == len(metrics), "duplicate metric")
    total = sum(a["allocation_usd"] for a in allocations)
    require(abs(total + remaining - float(q["budget_usd"])) < .001 and remaining >= 0, "budget mismatch")
    require(trace["plan"] == p and trace["as_of"] == q["as_of"] and trace["brief"] == q["brief_path"], "trace mismatch")
    require([x["ids"] for x in trace["evidence"]] == [record_ids(r) for r in rows], "retrieval mismatch")
    require(p["rationale"].strip() and refs and all(r["detail"] for r in refs), "missing rationale or citations")
    held = q["campaign_id"] == "campaign_14"
    tools = ["retrieve", "hold"] if held else ["retrieve", "screen", "solve", "creative", "compare"]
    require(trace.get("tools") == tools, "tool sequence")
    if held:
        require(not (allocations or metrics or comparisons or p["creative_recommendations_json"]
                     or rows or trace["evidence"]) and cites == {q["case_id"]}, "unsupported case shape")
    else:
        require(rows and metrics and any(r["delivery_id"] in cites for r in rows),
                "missing analytical coverage")
        for row in rows:
            require(row["campaign_id"] == q["campaign_id"], "campaign mapping")
            require(row["case_id"] == q["case_id"] or
                    (row["case_id"] is None and row["ad_source"] == "peer" and
                     row["delivery_id"] in q["question"].split()), "scope mapping")
            cutoff = date.fromisoformat(q["as_of"])
            days = [row["delivery_date"]] + [l["effective_on"] for l in row["limits"]]
            days.extend(item["reported_on"] for name in ("limits","tests","segments","outcomes","secondaries")
                        for item in row[name])
            require(all(day and date.fromisoformat(day) <= cutoff for day in days), "source after cutoff")
        if rows and not errors:
            verify_rendering(q, rows, p, trace, require)
    allowed = {q["case_id"], q["campaign_id"], *(a["ad_id"] for a in q["peers"])}
    for row in rows:
        allowed.update(record_ids(row))
        if row["delivery_id"] in q["question"].split():
            for item in row["outcomes"]:
                if item["measurement_definition"]:
                    require(item["report_id"] in cites, "uncited benchmark source")
    require(cites <= allowed, f"unknown or out-of-window citation {sorted(cites-allowed)}")
    by_pair = {}
    for row in rows:
        by_pair.setdefault((row["scope_id"], row["ad_id"]), []).append(row)
    shared = re.findall(r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", q["question"])
    valid = [(day,int(value)) for day,value in shared if day <= q["as_of"]]
    if valid:
        require(total <= max(valid)[1], "shared cap exceeded")
    seen = set()
    spent = Counter()
    for a in allocations:
        pair = key(a)
        amount = a["allocation_usd"]
        require(pair in by_pair and pair not in seen and amount > 0, "invalid placement or amount")
        seen.add(pair)
        if pair not in by_pair:
            continue
        row = by_pair[pair][0]
        require(row["eligible"] and row["ad_source"] == "campaign" and row["campaign_id"] == q["campaign_id"], "ineligible placement")
        spent[pair[0]] += amount
        cap = row["max_spend_usd"]
        require(cap is None or spent[pair[0]] <= cap + .001, "scope cap exceeded")
        limit = latest(row["limits"])
        cap = limit.get("max_spend_usd")
        require(cap is None or amount <= cap + .001, "ad cap exceeded")
        require(limit.get("remaining_capacity") != 0, "no capacity")
        require(any(key(m) == pair and (m["secondary"]["meets_limit"] is True or m["secondary"].get("account_meets_limit")) and
                    m["primary"]["value"] is not None for m in metrics), "missing passing metric")
        require(any(t["creative_ok"] is not False and t["qualified"] for t in trace["evidence"]
                    if t["ids"][0] == pair[0] and t["ids"][2] == pair[1]), "screen rejected allocation")
    statuses = {"confirmed", "projected", "pending", "unavailable", "partial_window"}
    for m in metrics:
        pair = key(m)
        require(pair in by_pair, "metric scope")
        primary, sec = m["primary"], m["secondary"]
        require(primary["name"] == q["objective"], "wrong objective")
        require(sec["meets_limit"] is None or type(sec["meets_limit"]) is bool, "limit type")
        for val in (primary, sec):
            v = val["value"]
            require(v is None if val["status"] in ("pending","unavailable") else
                    (v is None and val["status"] == "partial_window") or
                    (type(v) in (int,float) and isfinite(v)), "invalid metric value")
            require(val["status"] in statuses and val["unit"] and val["name"] and "value" in val, "metric format")
        bound = float(q["secondary_limit_pct"])
        require(sec["name"] == q["secondary_metric"] and sec["operator"] == q["secondary_operator"] and
                sec.get("account_limit_pct", sec["limit"]) == bound, "secondary definition")
        if pair in by_pair and len(by_pair[pair]) > 1:
            group = by_pair[pair]
            counts = [latest([x for x in r["outcomes"] if x["event"] == q["success_event"] and x["stage"]=="outcome"]).get("count") for r in group]
            rates = [latest([x for x in r["secondaries"] if x["metric"] == sec["name"]]) for r in group]
            if None not in counts and sum(counts) and primary["name"] == "cost_per_outcome":
                require(abs(primary["value"] - sum(r["spend_usd"] for r in group)/sum(counts)) < .001, "pooled primary")
            if sec["status"] == "confirmed":
                rate = 100*sum(x["numerator"] for x in rates)/sum(x["denominator"] for x in rates)
                require(abs(sec["value"] - rate) < .001, "pooled rate")
        if pair not in by_pair or len(by_pair[pair]) != 1:
            continue
        row = by_pair[pair][0]
        matches = [x for x in row["outcomes"] if x["stage"] == "outcome" and x["event"] == q["success_event"]]
        outcome = latest([x for x in matches if (x["measurement_definition"] or "").startswith("Signed seven-day")] or matches)
        if "account_limit_pct" in sec:
            reviews = [a["secondary"] for a in metrics]
            rate = 100 * sum(a["numerator"] for a in reviews) / sum(a["denominator"] for a in reviews)
            require(rate <= bound and abs(rate - sec["account_rate_pct"]) < .001 and
                    (sec["limit"] is None or sec["value"] <= sec["limit"]), "bundle guardrail")
            continue
        review = latest([x for x in row["secondaries"] if x["metric"] == sec["name"]])
        if pair in seen:
            require(outcome.get("report_id") in cites and review.get("report_id") in cites, "missing funded evidence")
        if primary["status"] == "confirmed" and primary["name"] == "cost_per_outcome":
            n = outcome.get("count")
            require(n and primary["value"] is not None and abs(primary["value"] - row["spend_usd"]/n) < .011, "cost arithmetic")
        if primary["status"] in ("confirmed","projected") and outcome.get("count") is not None:
            count, spend = outcome["count"], row["spend_usd"]
            if "booking_usd" in primary:
                price = latest(row["limits"])["max_spend_usd"]
                count = int(Decimal(str(price))*count // Decimal(str(spend)))
                require(price == primary["booking_usd"] and count == primary["projected_outcomes"], "block forecast")
                spend = price
            if primary["name"] == "net_value":
                unit = primary["net_per_outcome_usd"]
                if q["outcome_value_usd"]:
                    require(unit == float(q["outcome_value_usd"]), "unit contribution")
                require(abs(primary["value"] - (unit*count-spend)) < .01, "net arithmetic")
            if primary["name"] == "max_confirmed_outcomes":
                require(primary["value"] == count, "outcome count")
        if sec["status"] == "confirmed":
            if review.get("numerator") is None or not review.get("denominator"):
                require(False, "unconfirmed denominator or numerator")
                continue
            value = 100 * review["numerator"] / review["denominator"]
            require(sec["value"] is not None and abs(sec["value"] - value) < .011, "secondary arithmetic")
            require(sec["meets_limit"] == (value <= bound if sec["operator"] == "<=" else value >= bound), "limit classification")
    for edit in p["creative_recommendations_json"]:
        require(edit["ad_variant_id"] in allowed | {None} and edit["element"] and edit["proposed_change"] and
                edit.get("reference"), "creative grounding")
        if edit.get("source_id"):
            require(edit["source_id"] in cites, "creative source missing")
    arms = {}
    for r in rows:
        for t in r["tests"]:
            arms.setdefault(t["comparison_id"], set()).add(t["arm_id"])
    analyzed = set()
    for test in comparisons:
        for k in ("arms", "varied", "held_fixed"):
            require(isinstance(test[k], list) and test[k] and all(isinstance(x, str) for x in test[k]), "comparison design")
        if test["status"] == "analyzed":
            cid = test["comparison_id"]
            analyzed.add(cid)
            require(arms.get(cid) == set(test["arms"]) and test["finding"] and cid in cites, "comparison evidence")
        else:
            require(test["status"] == "proposed" and test["comparison_id"] is None and test["decision_rule"], "test rule")
            if "estimated_cost_usd" in test:
                cost = test["estimated_cost_usd"]
                if "media_per_arm_usd" in test:
                    require(cost == 2*test["media_per_arm_usd"] + test["setup_fee_usd"], "arm pricing")
                if "fits_deadline" in test:
                    days = ceil(test["sample_size_per_arm"]/test["daily_per_arm"])
                    end = date.fromisoformat(test["start_date"]) + timedelta(days=days+test["reporting_days"])
                    require(end.isoformat() == test["result_date"] and test["fits_deadline"] ==
                            (end.isoformat() <= test["result_deadline"]), "test settlement")
                    require(test["fits_inventory"] == (test["sample_size_per_arm"] <= test["available_per_arm"]),
                            "test inventory")
                require(cost >= 0 and test["available_for_test_usd"] == remaining and
                        test["fits_budget"] == (cost <= min(remaining, q["allowance"])), "test cost")
    require(all(k in analyzed for k,v in arms.items() if len(v)>=2), "omitted completed comparison")
    return errors


def evaluate(data, requests, output, log, sample=False, *, publish=True):
    db = Evidence(data)
    source = "sample_marketing_requests.csv" if sample else "marketing_requests.csv"
    canonical = {r["case_id"]: r for r in read_csv(data / source)}
    if not requests:
        raise ValueError("Expected nonempty input")
    if any(canonical.get(q["case_id"]) != q for q in requests):
        raise ValueError("Request differs from release inputs")
    reader = csv.DictReader(io.StringIO(output))
    header = (data/"output.csv").read_text(encoding="utf-8-sig").strip().split(",")
    records = list(reader)
    if reader.fieldnames != header or "\r" in output or [r["case_id"] for r in records] != [q["case_id"] for q in requests] or len(set(r["case_id"] for r in records)) != len(requests):
        raise ValueError("CSV contract or coverage")
    traces = list(map(json.loads, log.splitlines()))
    worked = {p["case_id"]: p for p in read_csv(data/"sample_output.csv")} if sample else {}
    counts = Counter()
    report = ["# Campaign plan audit", "", "PASS covers automated evidence, metric and constraint checks. "
              "It does not certify causal claims, creative interpretation or global optimality.", ""]
    for request,p,t in zip(requests,records,traces,strict=True):
        q, rows = db.retrieve(request)
        if None in p or any(v is None for v in p.values()):
            raise ValueError("Malformed CSV row")
        for field in header:
            if field.endswith("_json"):
                items = json.loads(p[field])
                if (not isinstance(items,list) or any(not isinstance(x,dict) for x in items)
                        or json.dumps(items,ensure_ascii=False,allow_nan=False,separators=(",",":")) != p[field]):
                    raise ValueError(field)
                p[field] = items
        p["unallocated_budget_usd"] = float(p["unallocated_budget_usd"])
        issues = check(q,rows,p,t)
        cid = q["case_id"]
        held = q["campaign_id"] == "campaign_14"
        verdict = "REVIEW" if issues else "HOLD" if held else "PASS"
        counts[verdict] += 1
        if sample and not held:
            def amounts(items):
                return {key(x): x["allocation_usd"] for x in items}
            expected = amounts(json.loads(worked[cid]["allocations_json"]))
            actual = amounts(p["allocations_json"])
            if actual != expected:
                counts["different"] += 1
                print(cid, "expected",expected,"got",actual)
        if issues:
            print(cid, issues)
        reason = " / ".join(issues) if issues else p["rationale"].replace("\n"," ")
        report.append(f"- **{cid} {verdict}** — {q['as_of']}, {len(rows)} deliveries, "
                      f"{len(p['decision_metrics_json'])} metric pairs, {len(p['comparisons_json'])} comparisons, "
                      f"USD {p['unallocated_budget_usd']:g} left of {q['budget_usd']}. {reason}")
    if publish and list(canonical) != [r["case_id"] for r in requests]:
        raise ValueError("Publishing requires the complete release in order")
    print(len(records),dict(counts))
    if counts["REVIEW"]:
        raise ValueError("Review flagged plans")
    if not sample and publish:
        (HERE/"evaluation.md").write_text("\n".join(report)+"\n", encoding="utf8", newline="\n")
        (HERE/"usage_report.md").write_text(f"""# Runtime usage

The {len(records)}-request CSV run uses local SQLite data, fixed creative annotations and Python rules.
No model provider or model was invoked. Development assistant usage is outside this run.

| Model | Calls | Input tokens | Output tokens | Total tokens | Tokens/request | Estimated USD | USD/request |
|---|---:|---:|---:|---:|---:|---:|---:|
| All (none) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
""",encoding="utf8",newline="\n")


if __name__ == "__main__":
    data = Path("dataset")
    evaluate(data, read_csv(data/"marketing_requests.csv"), Path("output.csv").read_bytes().decode(),
             (HERE/"traces.jsonl").read_text(encoding="utf8"))

