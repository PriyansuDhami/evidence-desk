"""Challenge mutation probes. Only temporary reports and in-memory copies are modified."""
from audit import (ROOT,D,E,Planner,read,plan,compact,auditor,redirect_stdout,io,csv,
                   tempfile,Path,json,copy,random,Decimal,hashlib,zipfile,sys)
import subprocess
from unittest.mock import patch

def negative():
    q=read(D/"marketing_requests.csv")[0]
    p=plan(read(ROOT/"output.csv")[0])
    t=json.loads((E/"traces.jsonl").read_bytes().splitlines()[0])
    def empty(row):
        row.update(allocations_json=[],unallocated_budget_usd=float(q["budget_usd"]),
                   decision_metrics_json=[],creative_recommendations_json=[],comparisons_json=[],
                   rationale="No analysis.",evidence_refs_json=[dict(source_id=q["case_id"],detail="Request")])
    def mutate(name):
        item=copy.deepcopy(p)
        trace=copy.deepcopy(t)
        if name=="empty plan":empty(item)
        if name=="nonsense":item["rationale"]="Unrelated statement."
        if name=="budget":item["unallocated_budget_usd"]+=1
        if name=="citation":item["evidence_refs_json"].append(dict(source_id="missing",detail="bad"))
        if name=="fake detail":item["evidence_refs_json"][1]["detail"]="Invented unrelated statement."
        if name=="missing evidence":trace["evidence"]=[]
        if name=="wrong scope":item["allocations_json"][0]["scope"]["scope_id"]="bad"
        if name=="duplicate allocation":item["allocations_json"]*=2
        if name=="metric":item["decision_metrics_json"][0]["primary"]["value"]=99999
        if name=="wrong tools":trace["tools"]=[]
        trace["plan"]=item
        row={k:compact(v) if k.endswith("_json") else v for k,v in item.items()}
        if name=="malformed JSON":row["allocations_json"]="["
        if name=="wrong JSON type":row["allocations_json"]="{}"
        out=io.StringIO()
        w=csv.DictWriter(out,fieldnames=row,lineterminator="\n")
        w.writeheader()
        if name!="missing row":w.writerow(row)
        if name=="duplicate ID":w.writerow(row)
        text=out.getvalue()
        if name=="header":text=text.replace("case_id","other",1)
        try:
            with redirect_stdout(io.StringIO()):
                auditor.evaluate(D,[q],text,compact(trace),publish=False)
        except ValueError:
            return "rejected"
        return "accepted"
    with tempfile.TemporaryDirectory(dir=ROOT/"portfolio") as folder,patch.object(auditor,"HERE",Path(folder)):
        for name in ("control","header","missing row","duplicate ID","malformed JSON","wrong JSON type","budget","citation","missing evidence","wrong scope","duplicate allocation","metric","empty plan","wrong tools","nonsense","fake detail"):
            print(name,mutate(name))

def leakage():
    cases=[q for q in read(D/"marketing_requests.csv") if q["campaign_id"]!="campaign_14"]
    api=Planner(D)
    baseline=[api.plan(q) for q in cases]
    db=api.store
    for table in [db.deliveries,db.limits,*db.reports.values()]:
        for group in table.values():
            if not group:continue
            future=group[0].copy()
            for key in ("reported_on","delivery_date","effective_on"):
                if key in future:future[key]="2099-12-31"
            for key in ("spend_usd","count","denominator","numerator","max_spend_usd","cta_clicks"):
                if key in future:future[key]=9999999
            group.append(future)
    changes=[q["case_id"] for q,b in zip(cases,baseline) if api.plan(q)!=b]
    print("future mutations changed plans or traces",changes)
    assert not changes

def edges():
    q=read(D/"sample_marketing_requests.csv")[0]
    api=Planner(D)
    rng=random.Random(11)
    mismatches=[]
    for _ in range(200):
        budget=Decimal(rng.randint(0,30000))/100
        p,_=api.plan(dict(q,budget_usd=str(budget)))
        amounts=[Decimal(str(a["allocation_usd"])) for a in p["allocations_json"]]
        if sum(amounts)+Decimal(str(p["unallocated_budget_usd"]))!=budget:
            mismatches.append((str(budget),[str(x) for x in amounts]))
    print("200 random budgets, exact failures",len(mismatches),mismatches)
    for label in ("brief","missing campaign","unknown campaign","unknown scope","invalid date","timestamp","no eligible scope","mixed campaigns","missing metadata","duplicate delivery"):
        api=Planner(D)
        data=api.store
        req=q.copy()
        if label=="brief":del data.briefs[req["campaign_id"]]
        if label=="missing campaign":del req["campaign_id"]
        if label=="unknown campaign":req["campaign_id"]="missing"
        if label=="unknown scope":req["case_id"]="missing"
        if label=="invalid date":req["as_of"]="2026-02-30"
        if label=="timestamp":req["as_of"]+="T00:00:00+05:30"
        if label=="no eligible scope":
            for r in data.scopes[req["case_id"],]:r["eligible"]=0
        if label=="mixed campaigns":data.ads["ad_13"]["campaign_id"]="campaign_02"
        if label=="missing metadata":
            for ad in ("ad_12","ad_13"):
                data.ads[ad].update(ad_copy=None,cta=None,media_path="")
        if label=="duplicate delivery":
            g=data.deliveries["scope_29",]
            g.append(g[0].copy())
        try:
            p,_=api.plan(req)
            print(label,[(a["ad_variant_id"],a["allocation_usd"]) for a in p["allocations_json"]],[(m.get("delivery_ids"),m.get("spend_usd")) for m in p["decision_metrics_json"]][:2])
        except (KeyError,ValueError,TypeError,IndexError) as err:print(label,type(err).__name__)

def reproduce():
    with tempfile.TemporaryDirectory(dir=ROOT/"portfolio") as folder:
        work=Path(folder)
        with zipfile.ZipFile(ROOT/"code.zip") as z:
            for f in z.namelist():
                assert (work/f).resolve().is_relative_to(work)
                from audit import original_member
                original_member(f,z.read(f))
            z.extractall(work/"code")
        for _ in range(2):
            subprocess.run([sys.executable,"-B","code/main.py","--data",str(D)],cwd=work,check=True)
            for f in ("output.csv","code/evaluation/evaluation.md","code/evaluation/usage_report.md","code/evaluation/traces.jsonl"):
                assert (ROOT/f).read_bytes()==(work/f).read_bytes()
        print("two exact reproductions")

if __name__=="__main__":
    for fn in [negative,leakage,edges,reproduce]:
        if fn.__name__ in sys.argv:fn()
