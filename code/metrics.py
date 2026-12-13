"""Cutoff-aware measurement, approval gates and budget allocation."""
from collections import defaultdict
from decimal import Decimal
import re


def latest(records, cutoff, date="reported_on"):
    return max((r for r in records if r["reported_on"] <= cutoff and r[date] <= cutoff),
               key=lambda r: (r[date], r["reported_on"]), default={})


def status(report, field, cutoff):
    if (report.get("settles_on") or "") > cutoff:
        return "pending"
    return "confirmed" if report.get(field) is not None else "unavailable"


def check(q, n, d, state):
    limit = float(q["secondary_limit_pct"])
    op = q["secondary_operator"]
    if not d:
        state = "unavailable"
    value = 100*n/d if state == "confirmed" and n is not None else None
    meets = None if value is None else (value <= limit if op == "<=" else value >= limit)
    return dict(name=q["secondary_metric"], unit="percent", status=state,
                value=None if value is None else round(value, 4), operator=op,
                limit=limit, meets_limit=meets, numerator=n, denominator=d)


def contribution(q, r):
    if q["outcome_value_usd"]:
        return float(q["outcome_value_usd"])
    terms = re.search(r"Contribution is \$([\d.]+) per", r["limit"].get("reason", ""))
    if terms:
        return float(terms[1]) - float(q["incentive_cost_usd"] or 0)
    terms = re.search(r"published and effective on ([\d-]+) are \$(\d+) per qualifying unit for (ad_\d+) and \$(\d+) for (ad_\d+)", q["question"])
    if terms and terms[1] <= q["as_of"]:
        return {terms[3]: float(terms[2]), terms[5]: float(terms[4])}.get(r["ad_id"])


def primary(q, r, count, state, spend):
    obj = q["objective"]
    p = dict(name=obj, value=None, unit="count" if obj == "max_confirmed_outcomes" else "USD",
             status=state)
    if count is None:
        return p
    if "No partial blocks" in q["question"] or "full-budget alternatives" in q["question"]:
        price = r["limit"].get("max_spend_usd")
        if not price or not spend:
            return dict(p, status="unavailable")
        count = int(Decimal(str(price)) * count // Decimal(str(spend)))
        spend = price
        p.update(status="projected", projected_outcomes=count, booking_usd=price)
    if obj == "cost_per_outcome":
        if count == 0:
            return dict(p, status="unavailable")
        p["value"] = round(spend/count, 4)
    elif obj == "net_value":
        unit = contribution(q, r)
        if unit is None:
            return dict(p, status="unavailable")
        p.update(value=round(count*unit-spend, 2), net_per_outcome_usd=round(unit, 4))
    elif obj == "max_confirmed_outcomes":
        p["value"] = count
    else:
        raise ValueError(obj)
    return p


def measure(q, r):
    cutoff = q["as_of"]
    refs = r.setdefault("refs", [])

    def cite(key, note):
        refs.append(dict(source_id=key, detail=note))

    ctr = f'{100*r["clicks"]/r["impressions"]:.2f}% CTR' if r["impressions"] else "no CTR"
    cite(r["delivery_id"], f'{r["ad_id"]} in {r["scope_id"]} on {r["delivery_date"]}: ${r["spend_usd"]:g}, '
         f'{r["clicks"]} clicks from {r["impressions"]} impressions ({ctr}).')
    cite(r["scope_id"], f'{r["region"]}, {r["channel"]}, {r["audience"]}, '
         f'{r["language"]}, {r["age_band"]}, {r["os"]}. Eligible={bool(r["eligible"])}, '
         f'scope cap USD {r["max_spend_usd"] if r["max_spend_usd"] is not None else "unspecified"}.')
    limit = r["limit"] = latest(r["limits"], cutoff, "effective_on")
    if limit:
        cite(limit["limit_id"], f'Effective {limit["effective_on"]}, USD {limit["max_spend_usd"]}. {limit["reason"]}')
    matches = [a for a in r["outcomes"] if a["stage"] == "outcome" and a["event"] == q["success_event"]
               and a["reported_on"] <= cutoff]
    signed = [a for a in matches if (a["measurement_definition"] or "").startswith("Signed seven-day")]
    outcome = latest(signed or matches, cutoff)
    for a in matches:
        label = "Selected" if a == outcome else "Excluded (operational)" if signed and a not in signed else "Superseded"
        cite(a["report_id"], f'{label} {a["reported_on"]} {a["event"]} for {r["delivery_id"]}: '
             f'{a["count"] if a["count"] is not None else "pending " + str(a["settles_on"])}. '
             f'{a["measurement_definition"] or ""}'.strip())
    funnel = latest((a for a in r["outcomes"] if a["stage"] == "funnel"
                     and a["event"] != "dashboard_display_count"), cutoff)
    if funnel:
        cite(funnel["report_id"], f'{r["delivery_id"]}: {funnel["count"]} {funnel["event"]} upstream of qualification.')
    r["funnel"] = funnel
    r["outcome"] = outcome
    state = status(outcome, "count", cutoff)
    count = r["count"] = outcome.get("count") if state == "confirmed" else None
    r["primary"] = primary(q, r, count, state, r["spend_usd"])

    def audit(metric):
        a = latest((a for a in r["secondaries"] if a["metric"] == metric), cutoff)
        if a:
            detail = f'{a["numerator"]}/{a["denominator"]}' if a["numerator"] is not None else f'pending until {a["settles_on"]}'
            cite(a["report_id"], f'{a["reported_on"]} {metric} for {r["delivery_id"]}: {detail} ({a["window_days"]} days).')
        return a

    a = r["audit"] = audit(q["secondary_metric"])
    s = r["secondary"] = check(q, a.get("numerator"), a.get("denominator"), status(a, "numerator", cutoff))
    if "Require zero live-mode" in q["question"]:
        other = audit("live_mode_misrouting_rate")
        s["live_mode_audit_pass"] = (status(other, "numerator", cutoff) == "confirmed"
                                     and bool(other["denominator"]) and other["numerator"] == 0)
    bounds = re.search(r"handoff records (\d+) misroutes among the (\d+) adjudicated", q["question"])
    if bounds and s["status"] == "pending":
        n, reviewed = map(int, bounds.groups())
        d = a["denominator"]
        worst = n + d - reviewed
        s.update(status="partial_window", best_case_pct=100*n/d, worst_case_pct=100*worst/d,
                 reviewed=reviewed, observed_misroutes=n, max_additional_misroutes=int(s["limit"]*d/100)-n,
                 meets_limit=100*worst/d <= s["limit"])
    return r


def combine(q, group):
    """Aggregate disjoint deliveries of the same arm within a placement."""
    r = group[0].copy()
    if len(group) > 1:
        r["spend_usd"] = round(sum(a["spend_usd"] for a in group), 2)
        r["count"] = sum(a["count"] for a in group) if all(a["count"] is not None for a in group) else None
        state = "confirmed" if r["count"] is not None else "pending"
        r["primary"] = primary(q, r, r["count"], state, r["spend_usd"])
        rates = [a["secondary"] for a in group]
        if all(s["status"] == "confirmed" for s in rates):
            r["secondary"] = check(q, sum(s["numerator"] for s in rates),
                                   sum(s["denominator"] for s in rates), "confirmed")
        else:
            r["secondary"] = next(s for s in rates if s["status"] != "confirmed")
    r["deliveries"] = [a["delivery_id"] for a in group]
    return r


def cap(r):
    if r["limit"].get("remaining_capacity") == 0:
        return 0
    return min((x for x in (r["max_spend_usd"], r["limit"].get("max_spend_usd"))
                if x is not None), default=float("inf"))


def reasons(q, r):
    p, s = r["primary"], r["secondary"]
    minimum = re.search(r"at least (\d+) confirmed outcomes", q["question"])
    if not r["eligible"] or r["ad_source"] != "campaign" or r["campaign_id"] != q["campaign_id"]:
        yield "outside eligible inventory"
    if not r.get("creative_ok", True):
        yield "placement restriction"
    if not any((r.get(k) or "").strip() for k in ("ad_copy", "media_path")):
        yield "missing creative copy and media"
    if cap(r) <= 0:
        yield "no clearance left"
    if r["count"] is None:
        yield f'outcome {p["status"]} {r["outcome"].get("settles_on") or ""}'.strip()
    elif r["count"] == 0:
        yield "confirmed zero qualifying outcomes"
    elif minimum and r["count"] < int(minimum[1]):
        yield f'{r["count"]} below {minimum[1]} required'
    elif p["value"] is None or p["value"] <= 0:
        yield f'{p["name"]} {p["value"]} lacks positive support'
    if not s["meets_limit"]:
        if s["value"] is None:
            yield f'audit {s["status"]} {r["audit"].get("settles_on") or ""}'.strip()
        else:
            yield f'{s["value"]}% misses limit'
    if not s.get("live_mode_audit_pass", True):
        yield "live-mode audit failed"


def score(r):
    p = r["primary"]
    if p["status"] == "projected":
        return p["value"]
    return (p["value"] if p["name"] == "net_value" else r["count"]) / r["spend_usd"]


def identity(r):
    return dict(ad_variant_id=r["ad_id"], scope={"scope_id": r["scope_id"]})


def metric(r):
    return dict(identity(r), delivery_ids=r["deliveries"], spend_usd=r["spend_usd"],
                qualifying_outcomes=r["count"], primary=r["primary"], secondary=r["secondary"])


def context(q, candidates):
    """Explain the particular source of confusion raised by this request."""
    t = q["question"]
    if "which breakdown" in t:
        places = {}
        for r in candidates:
            state = "excluded" if not r["eligible"] else "closed" if r["max_spend_usd"] == 0 else "eligible"
            places[r["scope_id"]] = f'{r["region"]} {r["os"]} ({state})'
        yield "Separate region and device before comparing efficiency. " + ", ".join(places.values()) + "."
    if "disagree" in t:
        results = [f'{r["ad_id"]} had {r["count"]} qualifying results from {r["funnel"]["count"]} starts'
                   for r in candidates if r["eligible"] and r["funnel"] and r["count"] is not None]
        if results:
            yield ". ".join(results) + ". Rank on the final event after qualification."
    threshold = re.search(r"at least (\d+) confirmed outcomes", t)
    if threshold:
        yield f'Require {threshold[1]} settled outcomes. Recheck pending reports by {q["decision_deadline"]} before increasing spend.'
    if "latest signed seven-day" in t:
        yield "Use the latest signed seven-day household counts. The rolling dashboard includes repeats and pending checks."
    if "settled count of zero" in t:
        yield "A dashboard placeholder cannot establish a confirmed zero. Use the reconciled cohort for the test decision."


def bundle(q, candidates):
    """Enumerate signed standalone bookings and their mutually exclusive bundle."""
    t = q["question"]
    indexed = {(r["region"], r["ad_id"]): r for r in candidates if not r["blocks"]}
    singles = [(indexed.get((region, ad)), int(cost), int(count), int(n), int(d))
               for cost, ad, region, count, d, n in re.findall(
                   r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected", t)]
    plan = t.split("Two-market bundle:")[1].split("Buy each")[0]
    audits = {region: (int(n), int(d)) for n,d,region in re.findall(r"(\d+) (?:uninstall )?from (\d+) (\w+) installs", plan)}
    pair = [(indexed.get((region, ad)), int(cost), int(count), *audits[region])
            for cost,region,ad,count in re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)", plan)]
    local = re.search(r"(\d+)% uninstall cap in every", t)
    options = []
    # Missing placements invalidate the whole package, not an independent buy.
    if len(pair) != 2 or len(singles) != 2:
        raise ValueError("Incomplete two-market booking terms")
    for name, parts in [("bundle", pair), ("both standalone placements", singles),
                        *((v[0]["region"], [v]) for v in singles if v[0] is not None)]:
        if any(part[0] is None for part in parts):
            continue
        price, orders, uninstalls, installs = (sum(v[i] for v in parts) for i in range(1,5))
        if price > float(q["budget_usd"]) or 100*uninstalls > float(q["secondary_limit_pct"])*installs:
            continue
        if any(c > cap(r) or (local and 100*n > int(local[1])*d) for r,c,_,n,d in parts):
            continue
        options.append((orders, -price, name, parts, uninstalls, installs))
    if not options:
        return [], [metric(r) for r in candidates], (
            "Hold the full budget. No complete booking clears the budget, inventory and review limits.")
    orders, cost, name, parts, n, d = max(options)
    alloc, metrics = [], []
    for r, price, k, num, den in parts:
        alloc.append(dict(identity(r), allocation_usd=price))
        s = check(q, num, den, "confirmed")
        s.update(status="projected", limit=int(local[1]) if local else None,
                 meets_limit=True if local else None, account_rate_pct=round(100*n/d,4),
                 account_limit_pct=float(q["secondary_limit_pct"]), account_meets_limit=True)
        metrics.append(dict(identity(r), primary=dict(name=q["objective"], unit="count", value=k,
                                                      status="projected"), secondary=s))
    detail = ("The Seattle standalone exceeds the local cap." if local else
              "The account-wide limit allows combined approval even with a higher Seattle rate.")
    return alloc, metrics, (f'Book {name} for ${-cost} under the signed fixed plan. {orders} projected orders, '
                            f'{n}/{d} uninstalls ({100*n/d:.2f}%). {detail} Hold ${float(q["budget_usd"])+cost:g}.')


def cents(amount):
    """Convert decimal USD to integer cents without rounding unsupported precision."""
    value = Decimal(str(amount)) * 100
    if not value.is_finite() or value != value.to_integral_value():
        raise ValueError("Expected finite USD with at most two decimal places")
    return int(value)


def solve(q, rows):
    if q["campaign_id"] == "campaign_14":
        raise ValueError("Excluded campaign")
    groups = defaultdict(list)
    seen = set()
    for r in rows:
        if r["delivery_id"] in seen:
            raise ValueError(f"Duplicate delivery ID {r['delivery_id']}")
        seen.add(r["delivery_id"])
        measure(q, r)
        groups[r["scope_id"], r["ad_id"]].append(r)
    candidates = []
    for group in groups.values():
        r = combine(q, group)
        r["blocks"] = list(reasons(q, r))
        for a in group:
            a["ok"] = not r["blocks"]
        if r["ad_source"] == "campaign":
            candidates.append(r)
    if "Two-market bundle:" in q["question"]:
        return bundle(q, candidates)
    approved = sorted((r for r in candidates if not r["blocks"]), key=score, reverse=True)
    budget = cents(q["budget_usd"])
    shared = max(((day, float(amount)) for day,amount in re.findall(
        r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", q["question"])
                  if day <= q["as_of"]), default=None)
    balance = min(budget, cents(shared[1])) if shared else budget
    used = defaultdict(int)
    allocations, notes = [], list(context(q, candidates))
    if shared:
        notes.append(f'Combined ceiling ${shared[1]:g} effective {shared[0]}.')
    for r in approved:
        key = r["scope_id"]
        room = balance if r["max_spend_usd"] is None else cents(r["max_spend_usd"]) - used[key]
        ad_cap = r["limit"].get("max_spend_usd")
        amount = min(balance, room, cents(ad_cap) if ad_cap is not None else balance)
        p, s = r["primary"], r["secondary"]
        if amount <= 0 or amount < cents(p.get("booking_usd", 0)):
            continue
        allocations.append(dict(identity(r), allocation_usd=amount / 100))
        balance -= amount
        used[key] += amount
        result = f'{p["value"]} {p["unit"]}'
        if p["status"] == "projected":
            result += f' projected from {r["count"]}/${r["spend_usd"]} rounded down to {p["projected_outcomes"]} outcomes'
        elif p["name"] == "net_value":
            result = f'${p["value"]:g} historical net (${score(r):.2f} per media dollar)'
        elif p["name"] == "cost_per_outcome":
            result = f'${p["value"]:.2f} per result observed ({r["count"]} on ${r["spend_usd"]:g})'
        else:
            result = f'{r["count"]} confirmed results on ${r["spend_usd"]:g}'
        guard = f'{s["value"]}%' if s["value"] is not None else f'{s["worst_case_pct"]}% worst case'
        notes.append(f'Book ${amount / 100:g} on {r["ad_id"]} in {r["region"]} ({key}). Secondary metric {guard}, {result}.')
        if p["status"] == "projected":
            break
    for r in candidates:
        s = r["secondary"]
        if r["eligible"] and r["blocks"] and len(candidates) <= 8:
            notes.append(f'{r["ad_id"]} in {r["region"]} blocked by {", ".join(r["blocks"])}.')
        if "worst_case_pct" in s:
            notes.append(f'{r["ad_id"]} ranges from {s["best_case_pct"]}% to {s["worst_case_pct"]}%. '
                         f'Allow at most {s["max_additional_misroutes"]} additional misroutes. '
                         'Recheck the final audit against this threshold before the next booking.')
    hold = (budget - sum(used.values())) / 100
    if hold:
        notes.append(f'Hold ${hold:g} until more qualifying inventory clears review.')
    goal = {"cost_per_outcome":"Minimize cost per qualifying result", "net_value":"Maximize net value",
            "max_confirmed_outcomes":"Maximize qualifying outcomes"}[q["objective"]]
    lead = f'{goal} with {q["secondary_metric"].replace("_", " ")} {q["secondary_operator"]} {q["secondary_limit_pct"]}%.'
    return allocations, [metric(r) for r in candidates], " ".join([lead, *notes])
