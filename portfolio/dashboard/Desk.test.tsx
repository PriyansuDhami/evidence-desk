// @vitest-environment jsdom
import {test,expect,vi,afterEach} from 'vitest'
import {cleanup,render,screen,fireEvent} from '@testing-library/react'
import {Desk} from './Desk'

afterEach(()=>{cleanup();vi.unstubAllGlobals()})
test('catalog and search empty state',async()=>{
 const requests=[{client:'Demo',case_id:'case_1',budget_usd:10,objective:'example',as_of:'2026-01-01'}]
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>Response.json(path.endsWith('cases')?requests:{runs:0,evaluated_cases:0,verdicts:{},recent:[]})))
 render(<Desk/>)
 await screen.findByRole('heading',{name:'Demo'})
 fireEvent.change(screen.getByRole('textbox'),{target:{value:'unmatched'}})
 expect(screen.getByText('No matching requests.')).toBeTruthy()
})
test('explains unavailable API',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(null,{status:503})))
 render(<Desk/>)
 expect((await screen.findByRole('alert')).textContent).toContain('503')
})

// Synthetic transport fixtures, never written to the API or the challenge artifacts.
const catalog=['Apple','Coffee'].map((client,i)=>({client,case_id:'case_'+(i+1),budget_usd:25,objective:'cost_per_order',as_of:'2026-03-01'}))
const saved={case_id:'case_2',run_id:'demo-id',created_at:'2026-03-02T00:00:00Z'}
const result={...saved,verdict:'PASS',request:{question:'Which placement qualifies?'},
 analytics:{allocated_usd:20,retained_usd:5,sources:1},
 plan:{rationale:'Keep the remaining budget.',allocations_json:[{ad_variant_id:'v',scope:{scope_id:'s'},allocation_usd:20}],
 decision_metrics_json:[{ad_variant_id:'v',scope:{scope_id:'s'},primary:{name:'unit_cost',unit:'USD',value:2,status:'confirmed'},
 secondary:{name:'return_rate',unit:'percent',value:null,status:'pending',operator:'<=',limit:5,meets_limit:null}}],
 creative_recommendations_json:[{element:'Headline',proposed_change:'Shorten the headline.',reference:'Current copy'}],
 comparisons_json:[{status:'proposed',arms:['Original','Short'],decision_rule:'Switch if cost falls.'}],
 evidence_refs_json:[{source_id:'source',detail:'Ten qualifying orders.'}]},
 evidence:[{delivery_id:'d',region:'North',channel:'test',ad_id:'v',delivery_date:'2026-02-28',reports:[{source_id:'source',reported_on:'2026-03-01'}]}],
 tools:['retrieve','solve'],plan_sha256:'demo-digest'}

async function start(failSummary=false){
 let posts=0
 const fetchMock=vi.fn(async(path:string,init?:RequestInit)=>{
  if(path==='/api/cases')return Response.json(catalog)
  if(path==='/api/evaluations'){
   if(posts&&failSummary){failSummary=false;return new Response(null,{status:503})}
   return Response.json({runs:posts,evaluated_cases:posts,verdicts:{PASS:posts},recent:posts?[saved]:[]})
  }
  if(path==='/api/runs'&&init?.method==='POST'){posts++;return Response.json(result,{status:201})}
  if(path==='/api/runs/demo-id')return Response.json(result)
  throw Error(path)
 })
 vi.stubGlobal('fetch',fetchMock)
 render(<Desk/>)
 expect(screen.getByRole('status')).toBeTruthy()
 await screen.findByRole('heading',{name:'Apple'})
 return fetchMock
}
function click(name:string|RegExp){fireEvent.click(screen.getByRole('button',{name}))}

test('filtering cannot silently submit the hidden selection',async()=>{
 await start()
 const field=screen.getByRole('textbox')
 fireEvent.change(field,{target:{value:'unknown'}})
 expect(screen.queryByRole('button',{name:'Analyze request'})).toBeNull()
 fireEvent.change(field,{target:{value:'COFFEE'}})
 expect(screen.getByRole('heading',{name:'Coffee'})).toBeTruthy()
})

test('submit, navigate the four sections, reopen saved result and reset on selection',async()=>{
 const mock=await start()
 click(/Coffee/)
 click('Analyze request')
 expect(await screen.findByText('Keep the remaining budget.')).toBeTruthy()
 expect(mock).toHaveBeenCalledWith('/api/runs',expect.objectContaining({method:'POST',body:JSON.stringify({case_id:'case_2'})}))
 fireEvent.click(screen.getByText('Client request'))
 expect(screen.getByText('Which placement qualifies?')).toBeTruthy()
 click('Metrics')
 expect(screen.getByText(/return rate/).textContent).toContain('unresolved')
 click('Creative & tests')
 expect(screen.getByText('Shorten the headline.')).toBeTruthy()
 expect(screen.getByText('Switch if cost falls.')).toBeTruthy()
 click('Evidence')
 fireEvent.click(screen.getByText(/North/))
 expect(screen.getByText('source · published 2026-03-01')).toBeTruthy()
 expect(screen.getByText('Ten qualifying orders.')).toBeTruthy()
 click('Allocation')
 click('View run history')
 click(/^case_2/)
 await screen.findByText('Decision rationale')
 expect(mock).toHaveBeenCalledWith('/api/runs/demo-id',undefined)
 click(/Apple/)
 expect(screen.queryByText('Decision rationale')).toBeNull()
})

test('failed history refresh preserves saved results and can retry without another submission',async()=>{
 const mock=await start(true)
 click(/Coffee/)
 click('Analyze request')
 await screen.findByRole('alert')
 click('Reload')
 await screen.findByRole('button',{name:'Run again'})
 expect(screen.getByText('Decision rationale')).toBeTruthy()
 expect(mock.mock.calls.filter(([url])=>url==='/api/runs')).toHaveLength(1)
})
