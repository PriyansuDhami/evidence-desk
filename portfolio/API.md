# HTTP API

Base URL http://127.0.0.1:8000. JSON responses include an X-Request-ID header for log correlation. Open /openapi.json for the runtime schema. The server accepts local hostnames only.

| Method | Path | Result |
|---|---|---|
| GET | /api/health | Startup completed |
| GET | /api/cases | Supported case IDs, client, objective, cutoff and budget |
| POST | /api/runs | 201 with a newly validated run. Each call creates a new identifier |
| GET | /api/runs/{run_id} | The saved immutable snapshot |
| GET | /api/evaluations | Local run counts, unique evaluated cases, verdict counts and ten most recent runs |

## PowerShell walkthrough

~~~powershell
$base = "http://127.0.0.1:8000/api"
$cases = Invoke-RestMethod "$base/cases"
$body = @{case_id = $cases[0].case_id} | ConvertTo-Json
$run = Invoke-RestMethod "$base/runs" -Method Post -ContentType "application/json" -Body $body
$run.analytics
$run.plan.rationale
$run.evidence | ConvertTo-Json -Depth 8
Invoke-RestMethod "$base/runs/$($run.run_id)"
Invoke-RestMethod "$base/evaluations"
~~~

The submission accepts only a case_id matching case_ followed by one to eight digits. An omitted or extra field returns 422. Unknown or unavailable cases and missing run IDs return 404. Validation failures on a generated plan return 500. A failed database write returns 503. Failed plans do not increment saved run counts.

A result includes a UTC created_at, run_id, case_id, original request, brief path, plan, analytics, evidence, tool order, validation verdict, elapsed milliseconds and SHA-256 digests of the request and plan. Within plan the original JSON columns are decoded into arrays. Match source_id in evidence_refs_json with dated reports in evidence. The brief, catalog items and request are not timestamped performance reports. A local PASS means the programmed checks accepted the result.
