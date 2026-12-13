# Evidence Desk

A local marketing intelligence workbench for exploring how a budget decision follows from a client request, dated delivery records and outcome constraints.

Choose a client, analyze one of 484 supported requests, then inspect allocation, metrics, creative comparisons and dated evidence. Reopen recent runs to compare decisions. The dashboard reports local checks on saved runs only. No LLM, provider account or model billing is involved.

## Run on Windows

Use Python 3.12 and Node 24. Start PowerShell in the repository root. Keep the original code/ and dataset/ alongside portfolio/. The challenge ZIP, output CSV and development history are unnecessary for serving the application.

~~~powershell
py -3.12 -m venv portfolio/.venv
portfolio\.venv\Scripts\python.exe -m pip install -r portfolio/requirements.txt
npm.cmd --prefix portfolio/dashboard ci --legacy-peer-deps --no-audit
npm.cmd --prefix portfolio/dashboard run build
portfolio\.venv\Scripts\python.exe -B -m uvicorn portfolio.app.api:app --host 127.0.0.1 --port 8000 --no-access-log
~~~

On the current machine dependencies and the dashboard are already built. Only the last command is needed. Open [the dashboard](http://127.0.0.1:8000/) or [interactive API docs](http://127.0.0.1:8000/docs). Stop with Ctrl+C. For Linux use python3.12, portfolio/.venv/bin/python and npm. For UI development start the API, then run npm --prefix portfolio/dashboard run dev in another terminal. The development server proxies /api to port 8000. Use port 8000 for API docs.

## Check the installation

~~~powershell
portfolio\.venv\Scripts\python.exe -B -m unittest discover -s portfolio/tests -v
npm.cmd --prefix portfolio/dashboard test
docker compose -f portfolio/compose.yaml config --quiet
~~~

The golden comparison needs the original output.csv and skips when that private file is absent. The static-asset test requires the dashboard build. Tests use temporary databases. The workflow in .github/workflows/portfolio.yml runs the suite on pushes and pull requests once installed in a GitHub repository. No remote run has been performed.

## Optional container

With Docker Engine running, use docker compose -f portfolio/compose.yaml up --build and visit port 8000. Stop with docker compose -f portfolio/compose.yaml down. The dataset is mounted read-only. A named volume retains run history across restarts. Compose syntax was verified locally. Image build and runtime were not verified because the daemon was unavailable.

## Boundaries

This is a local single-user application. There is no authentication, tenancy, rate limiting, automatic retention policy or external observability service. Keep the server on loopback. Run storage contains client requests and source details. Never publish the state directory, dataset or challenge artifacts without permission. The application does not accept user-authored campaigns or change eligibility or prices. The 16 unsupported requests are excluded before planning.

Structured checks cannot certify free-text reasoning or optimal spend. See [architecture](ARCHITECTURE.md), [API examples](API.md) and the [independent challenge audit](../code/evaluation/independent_audit_report.md).

## Source inventory

- app/__init__.py, app/api.py, app/engine.py and app/store.py implement the runtime.
- tests/test_api.py and tests/test_engine.py exercise API, persistence and parity.
- dashboard/ contains Desk.tsx, Desk.test.tsx, src.tsx, style.css, index.html, tsconfig.json, vite.config.ts, package.json and package-lock.json.
- requirements.txt, Dockerfile, Dockerfile.dockerignore, compose.yaml and .gitignore cover setup and isolation.
- audit.py and probes.py are offline challenge audit tools. They are excluded from the application image.
- API.md, ARCHITECTURE.md and this README document the project. The only CI file is ../.github/workflows/portfolio.yml.
- Generated local directories .venv, .npm, state, dashboard/dist and dashboard/node_modules are ignored.
