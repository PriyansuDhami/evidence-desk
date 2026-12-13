import {useEffect, useState} from 'react'
import {Activity, ArrowRight, CheckCircle2, ChevronRight, Clock3, Search, Layers3, BookOpen, RotateCcw} from 'lucide-react'

type Case = {client:string; case_id:string; objective:string; budget_usd:number; as_of:string}
type History = {run_id:string; case_id:string; created_at:string}
type Summary = {runs:number; evaluated_cases:number; recent:History[]; verdicts:Record<string,number>}
type Placement = {ad_variant_id:string; scope:{scope_id:string}}
type Metric = {name:string; value:number|null; status:string; unit:string; meets_limit?:boolean|null; operator?:string; limit?:number}
type Run = History & {verdict:string; request:{question:string}; analytics:{allocated_usd:number;retained_usd:number;sources:number}
 plan:{rationale:string; allocations_json:(Placement & {allocation_usd:number})[]
 decision_metrics_json:(Placement & {primary:Metric; secondary:Metric})[]
 creative_recommendations_json:{element:string;proposed_change:string;reference:string}[]
 comparisons_json:{arms:string[];status:string;finding?:string;decision_rule?:string}[]
 evidence_refs_json:{source_id:string;detail:string}[]}
 evidence:{delivery_id:string;region:string;channel:string;ad_id:string;delivery_date:string;reports:{source_id:string;reported_on:string}[]}[]
 plan_sha256:string; tools:string[]}
const money=(v:number)=>v.toLocaleString('en-US',{style:'currency',currency:'USD',minimumFractionDigits:0})
const clean=(s:string)=>s.replaceAll('_',' ')
const matches=(c:Case,query:string)=>(c.client+' '+c.case_id+' '+clean(c.objective)).toLowerCase().includes(query.trim().toLowerCase())
async function api<T,>(path:string,init?:RequestInit):Promise<T>{
 const res=await fetch('/api/'+path,init)
 if(!res.ok) throw Error('Unable to complete request (HTTP '+res.status+'). Please retry.')
 return res.json()
}
const value=(m:Metric)=>m.value==null?clean(m.status):m.unit==='USD'?money(m.value):m.value+(m.unit==='percent'?'%':'')
const sections=['Allocation','Metrics','Creative & tests','Evidence']
function Findings({run,budget}:{run:Run;budget:number}){
 const [tab,select]=useState(0)
 const p=run.plan
 const a=run.analytics
 return <>
 <div className="stats">{[['Allocated',money(a.allocated_usd)],['Retained',money(a.retained_usd)],['Sources',a.sources]].map(([label,n])=><div key={label}><small>{label}</small><strong>{n}</strong></div>)}</div>
 <nav aria-label="Analysis sections">{sections.map((s,i)=><button key={s} aria-pressed={tab===i} onClick={()=>select(i)}>{s}</button>)}</nav>
 <article>
 {tab===0&&<><h2>Budget split</h2>{[...p.allocations_json.map(x=>({label:x.ad_variant_id+' · '+x.scope.scope_id,n:x.allocation_usd})),{label:'Unallocated',n:a.retained_usd}].map(({label,n})=><div key={label} className="bar"><span>{label}</span><div><i style={{width:(budget?n/budget*100:0)+'%'}}/></div><b>{money(n)}</b></div>)}
 <h2>Decision rationale</h2><p>{p.rationale}</p></>}
 {tab===1&&p.decision_metrics_json.map(m=><section key={m.ad_variant_id+m.scope.scope_id}><b>{m.ad_variant_id} · {m.scope.scope_id}</b>{[m.primary,m.secondary].map(x=><p key={x.name}>{clean(x.name)} <b>{value(x)}</b> · {clean(x.status)} {x.limit!=null&&<> · target {x.operator} {x.limit}% · {x.meets_limit==null?'unresolved':x.meets_limit?'met':'missed'}</>}</p>)}</section>)}
 {tab===2&&<>{!p.creative_recommendations_json.length&&!p.comparisons_json.length&&<p>No creative changes or tests proposed.</p>}
 {p.creative_recommendations_json.map((e,i)=><section key={i}><b>{e.element}</b><p>{e.proposed_change}</p>{e.reference}</section>)}
 {p.comparisons_json.map((t,i)=><section key={i}><small>{t.status}</small><h3>{t.arms.join(' vs ')}</h3>{t.finding||t.decision_rule}</section>)}</>}
 {tab===3&&<><h2>Delivery records</h2>{run.evidence.map(e=><details key={e.delivery_id}><summary>{e.delivery_id} · {e.ad_id} · {e.region} · {e.delivery_date}</summary>{e.reports.map((r,i)=><p key={i}>{r.source_id} · published {r.reported_on}</p>)}</details>)}
 <h2>Source notes</h2>{p.evidence_refs_json.map((r,i)=><section key={i}><b>{r.source_id}</b><p>{r.detail}</p></section>)}
 <small>Plan SHA-256</small><code>{run.plan_sha256}</code><p>{run.tools.join(' → ')}</p></>}
 </article>
 <footer><CheckCircle2 size={16}/> Local validation · {run.verdict} · {new Date(run.created_at).toLocaleString()}</footer>
 </>
}
export function Desk(){
 const [cases,setCases]=useState<Case[]>([])
 const [summary,setSummary]=useState<Summary>()
 const [id,setId]=useState('')
 const [query,search]=useState('')
 const [run,setRun]=useState<Run>()
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 async function task(fn:()=>Promise<void>){
  setBusy(true);setError('')
  try{await fn()}catch(e){setError(e instanceof Error?e.message:'Request failed')}finally{setBusy(false)}
 }
 function load(){return task(async()=>{
  const [c,s]=await Promise.all([api<Case[]>('cases'),api<Summary>('evaluations')])
  setCases(c);setSummary(s)
  if(!c.some(item=>item.case_id===id)){
   search('');setId(c[0]?.case_id||'');setRun(undefined)
  }
 })}
 useEffect(()=>{void load()},[])
 const active=cases.find(c=>c.case_id===id)
 const filtered=cases.filter(c=>matches(c,query))
 function filter(text:string){
  search(text)
  if(!active||!matches(active,text)){
   setId(cases.find(c=>matches(c,text))?.case_id||'')
   setRun(undefined)
  }
 }
 function execute(history?:string){void task(async()=>{
  const result=history?await api<Run>('runs/'+history):await api<Run>('runs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({case_id:id})})
  if(history)search('')
  setRun(result);setId(result.case_id)
  try{setSummary(await api<Summary>('evaluations'))}
  catch{throw Error('Run saved. Unable to refresh run history.')}
 })}
 return <><header><Layers3 size={26}/>Evidence Desk<span>Marketing intelligence</span><a href="/docs"><BookOpen size={16}/> API docs</a></header>
 <main><aside><h2>Requests <em>{filtered.length}</em></h2>
 <label><Search size={17}/><input aria-label="Search cases" placeholder="Client or case ID" value={query} disabled={busy} onChange={e=>filter(e.target.value)}/></label>
 <div className="list">{filtered.map(c=><button key={c.case_id} disabled={busy} aria-pressed={id===c.case_id} onClick={()=>{setId(c.case_id);setRun(undefined);setError('')}}><span>{c.client}<small>{c.case_id} · {money(c.budget_usd)}</small></span><ChevronRight size={16}/></button>)}
 {!filtered.length&&!busy&&<p>No matching requests.</p>}</div></aside>
 <div className="work">
 {error&&<p role="alert">{error} <button onClick={load}><RotateCcw size={14}/> Reload</button></p>}
 {busy&&<div role="status">Loading analysis…</div>}
 {active&&<><div className="heading"><div><small>{id} · Evidence through {active.as_of}</small><h1>{active.client}</h1></div><button className="action" disabled={busy} onClick={()=>execute()}>{run?'Run again':'Analyze request'}<ArrowRight size={18}/></button></div>
 <div className="brief"><Activity size={20}/><b>{clean(active.objective)}</b><span>{money(active.budget_usd)} budget</span></div>
 {run?<><details><summary>Client request</summary><p>{run.request.question}</p></details><Findings key={run.run_id} run={run} budget={active.budget_usd}/></>:<article><h2>Review the evidence</h2><p>Analyze this request to see the recommended spend, check the client’s limits and inspect the dated records behind each decision.</p>
 <h2><Clock3 size={18}/> Recent runs</h2><p>{summary?.runs} saved · {summary?.evaluated_cases} distinct cases · {summary?.verdicts.PASS||0} local passes</p>
 {summary?.recent.map(r=><button className="recent" disabled={busy} key={r.run_id} onClick={()=>execute(r.run_id)}>{r.case_id}<span>{new Date(r.created_at).toLocaleString()}</span><ChevronRight size={15}/></button>)}</article>}
 {run&&<button className="back" disabled={busy} onClick={()=>setRun(undefined)}>View run history</button>}</>}
 </div></main></>
}
