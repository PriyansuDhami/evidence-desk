"""Read-only challenge probes. Writes only a case ledger when --ledger is requested."""
import ast
import collections
import copy
import csv
import datetime
import hashlib
import io
import json
import random
import re
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "dataset"
E = ROOT / "code/evaluation"
sys.path.insert(0, str(ROOT / "code"))
from main import Planner, compact
import evaluation.main as auditor
from test_independent import Independent

def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f,strict=True))

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def plan(p):
    return {k:json.loads(v) if k.endswith("_json") else float(v)
            if k=="unallocated_budget_usd" else v for k,v in p.items()}

def ledger():
    cases=read(D/"marketing_requests.csv")
    actual=read(ROOT/"output.csv")
    traces=[json.loads(t) for t in (E/"traces.jsonl").read_bytes().splitlines()]
    verdicts=re.findall(r"^- \*\*(case_\d+) (\w+)",(E/"evaluation.md").read_text(encoding="utf8"),re.M)
    ids=[q["case_id"] for q in cases]
    assert len(ids)==len(set(ids))==500 and ids==[p["case_id"] for p in actual]==[x["case_id"] for x in traces]==[x for x,v in verdicts]
    assert list(actual[0])==(D/"output.csv").read_text(encoding="utf8").strip().split(",")
    assert b"\r" not in (ROOT/"output.csv").read_bytes()
    briefs={re.search(r"campaign_\d+",p.read_text(encoding="utf8"))[0]:p.name for p in (D/"campaign_briefs").glob("*.md")}
    db=sqlite3.connect(":memory:",uri=True)
    db.row_factory=sqlite3.Row
    tables={}
    for i,p in enumerate(sorted(D.glob("*.sqlite"))):
        db.execute(f"attach ? as raw{i}",(p.as_uri()+"?mode=ro",))
        assert db.execute(f"pragma raw{i}.integrity_check").fetchone()[0]=="ok"
        assert not db.execute(f"pragma raw{i}.foreign_key_check").fetchall()
        tables[p.stem]=[dict(r) for r in db.execute(f"select * from raw{i}.{p.stem}")]
    db.close()
    ads={r["ad_id"]:r for r in tables["ads"]}
    scopes={r["scope_id"]:r for r in tables["case_scopes"]}
    deliveries={r["delivery_id"]:r for r in tables["delivery_report"]}
    assert all(d["ad_id"] in ads and d["scope_id"] in scopes for d in deliveries.values())
    details=collections.defaultdict(list)
    for name,col in (("secondary_reports","report_id"),("outcome_reports","report_id"),("ab_tests","comparison_id"),("video_segment_metrics","segment_report_id")):
        for r in tables[name]:
            assert r["delivery_id"] in deliveries
            details[r["delivery_id"]].append((r[col],r["reported_on"],name))
    limits=collections.defaultdict(list)
    for r in tables["ad_limits"]:
        assert r["scope_id"] in scopes and r["ad_id"] in ads
        limits[r["scope_id"],r["ad_id"]].append((r["limit_id"],max(r["reported_on"],r["effective_on"])))
    records=[]
    dates=collections.Counter()
    Independent.setUpClass()
    validator=Independent()
    for q,p,t,(cid,v) in zip(cases,actual,traces,verdicts,strict=True):
        camp=q["campaign_id"]
        at=q["as_of"]
        assert datetime.date.fromisoformat(at)<=datetime.date.fromisoformat(q["decision_deadline"])
        assert Path(t["brief"]).name==briefs[camp] and t["as_of"]==at
        result=plan(p)
        assert t["plan"]==result and p["rationale"].strip()
        for k,val in result.items():
            if k.endswith("_json"):
                assert isinstance(val,list) and all(isinstance(x,dict) for x in val)
                assert json.dumps(val,separators=(",",":"),ensure_ascii=False,allow_nan=False)==p[k]
        a=result["allocations_json"]
        used=sum((Decimal(str(x["allocation_usd"])) for x in a),Decimal(0))
        assert used+Decimal(p["unallocated_budget_usd"])==Decimal(q["budget_usd"])
        refs=[r["source_id"] for r in result["evidence_refs_json"]]
        owned={s for s,r in scopes.items() if r["case_id"]==cid}
        direct=[d for d in deliveries.values() if d["scope_id"] in owned]
        categories={name for d in direct for _,_,name in details[d["delivery_id"]]}
        row=dict(case_id=cid,campaign=camp,brief=briefs[camp],saved_verdict=v,
                 structural="PASS",budget="PASS",scope_present=bool(owned),delivery_present=bool(direct),
                 outcome_table_links="outcome_reports" in categories,secondary_table_links="secondary_reports" in categories,
                 evidence="NOT VERIFIED",metrics="NOT VERIFIED",as_of="NOT VERIFIED",allocation_checks="NOT VERIFIED",
                 rationale="NOT VERIFIED",independent="PARTIAL",reason="")
        if camp=="campaign_14":
            assert v=="HOLD" and t["tools"]==["retrieve","hold"] and not t["evidence"] and refs==[cid]
            assert not any(result[k] for k in ("allocations_json","decision_metrics_json","creative_recommendations_json","comparisons_json"))
            row["reason"]="Implementation exclusion before retrieval. Only structural checks and source presence. Sufficiency unknown."
        else:
            validator.audit(q,result)
            allowed={cid,camp}|{k for k,r in ads.items() if r["campaign_id"]==camp and r["ad_source"]=="peer"}
            linked=set()
            dated={}
            seen={}
            for did,d in deliveries.items():
                sid,aid=d["scope_id"],d["ad_id"]
                if sid not in owned and not (did in q["question"].split() and scopes[sid]["case_id"] is None and ads[aid]["ad_source"]=="peer"):
                    continue
                if d["delivery_date"]>at:continue
                assert ads[aid]["campaign_id"]==camp
                linked.add(did)
                allowed.update([aid,sid])
                dated[did]=d["delivery_date"]
                for ident,day in [(i,j) for i,j,_ in details[did]]+limits[sid,aid]:
                    if day<=at:dated[ident]=day
                seen[did]=(sid,aid)
            assert set(refs)<=allowed|dated.keys()
            assert {x["ids"][1] for x in t["evidence"]}==linked
            assert all(set(x["ids"])<=allowed|dated.keys() for x in t["evidence"])
            for ident in refs:
                if ident in dated:
                    dates["dated"]+=1
                    dates["exact"]+=dated[ident]==at
            assert all(d in refs for d in linked)
            assert all(x["ad_variant_id"] in allowed and x["scope"]["scope_id"] in allowed for x in a)
            assert all(r["detail"].strip() for r in result["evidence_refs_json"])
            missing=[x["ad_variant_id"] for x in a if x["ad_variant_id"] not in p["rationale"]]
            row.update(evidence="PASS",metrics="PASS",as_of="PASS",allocation_checks="PASS",
                       rationale="PARTIAL",reason="Structured checks passed. Free-text accuracy and optimality require review."+
                       (" Allocated IDs absent from rationale: "+",".join(missing) if missing else ""))
        supported=camp!="campaign_14"
        assert v==("PASS" if supported else "HOLD")
        row.update(STRUCTURALLY_VALID=True,EVIDENCE_VERIFIED="IDs, scope and dates" if supported else "NOT_TESTED",
                   RECOMMENDATION_VERIFIED="structured checks only" if supported else "NOT_TESTED",
                   HOLD=not supported,UNSUPPORTED=not supported,
                   FAILED=False,NOT_TESTED="semantic review" if supported else "all analytical checks")
        row["independent"]="STRUCTURED_CHECKS_ONLY" if supported else "UNSUPPORTED"
        records.append(row)
    Independent.doClassCleanups()
    print("ledger",len(records),collections.Counter(x["saved_verdict"] for x in records),dates)
    print("presence",collections.Counter((r["scope_present"],r["delivery_present"],r["outcome_table_links"],r["secondary_table_links"]) for r in records if r["saved_verdict"]=="HOLD"))
    print("rationale exceptions",[x["case_id"] for x in records if "absent" in x["reason"]])
    if "--ledger" in sys.argv:
        dest=E/"case_level_verification.csv"
        if dest.exists():
            baseline=json.loads((ROOT/"portfolio/state/team-baseline/hashes.json").read_text())
            assert sha(dest)==baseline["code/evaluation/case_level_verification.csv"]
        with dest.open("w",encoding="utf8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=records[0],lineterminator="\n")
            w.writeheader()
            w.writerows(records)

def original_member(name, data):
    snapshot=ROOT/"portfolio/state/team-baseline/hashes.json"
    if snapshot.exists():
        baseline=json.loads(snapshot.read_text())
        assert sha(ROOT/"code.zip")==baseline["code.zip"]
        assert hashlib.sha256(data).hexdigest()==baseline["code/"+name]
    else:
        assert data==(ROOT/"code"/name).read_bytes()


def archive():
    with zipfile.ZipFile(ROOT/"code.zip") as z:
        assert z.testzip() is None and len(z.namelist())==len(set(z.namelist()))
        for name in z.namelist():
            assert ".." not in name and not name.startswith("/") and "\\" not in name
            original_member(name,z.read(name))
            print(name)
    for p in (ROOT/"code").rglob("*.py"):ast.parse(p.read_text(encoding="utf8"))
    for p in [ROOT/"code.zip",ROOT/"output.csv",ROOT/"log.txt",E/"traces.jsonl",E/"evaluation.md",E/"usage_report.md"]:print(p.name,sha(p))

if __name__=="__main__":
    if "archive" in sys.argv:archive()
    else:ledger()
