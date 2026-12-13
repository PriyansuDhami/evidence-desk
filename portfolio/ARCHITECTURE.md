# Architecture and design decisions

The original CLI in code/main.py combines the per-request Planner API with CSV publication. Only Planner.plan is used by the portfolio service. The CLI writer and evaluator report writer are never called by HTTP routes. The legacy modules use top-level imports, so app/engine.py puts the checkout's code directory on the process import path. Run this adapter in its own process.

~~~mermaid
flowchart LR
  UI[React client] --> HTTP[FastAPI]
  HTTP --> Adapter[Engine adapter]
  Adapter --> Planner[Planner.plan]
  Planner --> Sources[Read-only Evidence index]
  Planner --> Analysis[Creative screen and metrics.solve]
  Analysis --> Compare[Creative and comparisons]
  Adapter --> Check[Independent retrieval and check]
  Check --> Save[(Portfolio SQLite)]
  HTTP --> Save
~~~

1. Application lifespan opens the catalog and builds a read-only source index once per worker. User input is an ID from the supported catalog. Missing and excluded IDs share a 404 response.
2. The adapter copies the canonical request and lets the existing planner perform retrieval, settlement, constraint and comparison logic. Evidence retrieval creates fresh delivery dictionaries for each run.
3. The adapter retrieves the source set again, invokes the nonwriting check function, verifies tool order, metric presence and outcome citation presence, and joins the execution evidence back to delivery, placement and publication dates.
4. The analytics projection reports spend, remaining funds, placements and distinct citation IDs. Request and plan hashes omit timestamps and run IDs. Identical inputs can produce distinct run IDs with equal plan digests.
5. Each successful request writes one complete JSON snapshot inside a SQLite transaction. Short-lived connections and WAL support concurrent local readers. A failed verification is never written. The summary uses a read transaction. Results live in portfolio/state/runs.sqlite or the container volume.
6. Middleware sends JSON events to the Uvicorn logger including the matched route, correlation ID, status, duration and run ID. Request text and source payloads are omitted. The run stores stage order, evidence IDs, date provenance and planning/audit durations.

## Operational limits

SQLite is sized for local exploration. There is no cross-host coordination, background queue, authentication, backups or automated deletion. The HTTP tests cover parallel submissions and reopening the database. A schema migration strategy, reviewed data access policy, browser accessibility checks and a tested container deployment are required before external use. The implementation supports release-specific wording and curated observations only. Passing checks do not independently establish each claim's meaning.
