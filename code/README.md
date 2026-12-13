# Campaign planning agent

Use Python 3.12 and the original December dataset. No network, model credentials, external dependencies or installation are needed. Extract this archive into code/ beside dataset/. Run from their parent folder.

```sh
python code/main.py
```

The CLI calls Planner.plan once per request and writes output.csv to the working directory, with evaluation/evaluation.md, evaluation/traces.jsonl and evaluation/usage_report.md under code/. Each trace holds the cutoff, retrieved source IDs, per-delivery screen, tool sequence and final response. Model usage is zero at runtime. No prompts or private configuration are required.

## Checks

```sh
python code/main.py --sample
python code/main.py
python -m unittest discover -s code
python code/evaluation/main.py
```

The sample run stays in memory and compares allocations with the worked plans. Generate the CSV before test discovery so the independent SQL audit can read it. The last command audits the existing full run. The evaluator reloads the source data, compares serialized plans to retrieval traces, checks citation membership, eligibility, caps, metric arithmetic, secondary limits, comparison arms and proposed test feasibility. PASS covers programmed checks only. A flagged run raises before publishing. The CSV and trace file are each replaced atomically, but a crash between file replacements requires a rerun. HOLD indicates an excluded adult fantasy acquisition request, with no recommendations and its full budget retained.

## Method and limitations

Evidence indexes read-only SQLite tables once. A request joins scopes to deliveries, ads and dated reports, adding explicitly referenced peer extracts. Dated limits must be effective and published. The planner keeps missing counts distinct from confirmed zero and excludes unqualified or unsupported options. It pools repeated deliveries by placement using sums of counts. It ranks divisible buys by observed qualifying results or net value per dollar, enforces local and shared ceilings and handles fixed bookings separately. Forecasts for fixed blocks assume historical yield and round down to whole results.

Creative review uses fixed observations from the supplied assets and catalog copy. The comparison tool groups arms by recorded test ID, checks changed dimensions and reports settlement and guardrail outcomes. Proposed tests are separate from rollout spending. The planner uses the current delivery evidence for funding. New variants and edits need their own outcomes.

This is a deterministic system tailored to the supplied English request patterns and the released media. New briefs, price formats and media require review. It cannot establish the cause of a difference between confounded arms or guarantee future performance. The automated evaluator cannot certify subjective creative judgments or every natural-language claim.
