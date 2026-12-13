from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
from portfolio.app.api import create_app
from portfolio.app.engine import InvalidPlan


class ApiTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(dir="portfolio")
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name)/"runs.sqlite"
        self.app = create_app(self.db)
        self.client = self.enterContext(TestClient(self.app))

    def post(self,cid="case_36"):
        return self.client.post("/api/runs",json={"case_id":cid})

    def test_catalog(self):
        r = self.client.get("/api/cases")
        self.assertEqual(len(r.json()),484)
        self.assertEqual(r.headers["cache-control"],"no-store")
        self.assertIn("x-request-id",r.headers)
        self.assertEqual(self.client.get("/api/health").json(),{"status":"ok"})
        self.assertEqual(self.client.get("/openapi.json").status_code,200)

    def test_contract(self):
        self.assertEqual(self.post("case_61").status_code,404)
        self.assertEqual(self.post("case_99999").status_code,404)
        self.assertEqual(self.post("bad").status_code,422)
        self.assertEqual(self.client.post("/api/runs",json={"case_id":"case_36","budget":55}).status_code,422)
        self.assertEqual(self.client.get("/api/runs/unknown").status_code,404)
        self.assertEqual(self.client.get("/api/evaluations").json()["runs"],0)

    def test_built_dashboard(self):
        if not Path("portfolio/dashboard/dist/index.html").exists():
            self.skipTest("Build dashboard before testing static assets")
        import re
        html = self.client.get("/")
        self.assertEqual(html.status_code,200)
        assets = re.findall(r'"/assets/[^"]+"',html.text)
        self.assertGreaterEqual(len(assets),2)
        for path in assets:
            self.assertEqual(self.client.get(path.strip('"')).status_code,200)

    def test_missing_steps(self):
        engine = self.app.state.agent
        plan,trace = engine.planner.plan(engine.requests["case_36"])
        trace["tools"] = []
        with patch.object(engine.planner,"plan",return_value=(plan,trace)):
            self.assertEqual(self.post().status_code,500)
        self.assertEqual(self.client.get("/api/evaluations").json()["runs"],0)

    def test_reopen(self):
        r = self.post()
        self.assertEqual(r.status_code,201)
        with TestClient(create_app(self.db)) as other:
            self.assertEqual(other.get("/api/runs/"+r.json()["run_id"]).json(),r.json())

    def test_failure(self):
        with patch.object(self.app.state.agent,"execute",side_effect=InvalidPlan("private")):
            response = self.post()
            self.assertEqual(response.status_code,500)
            self.assertNotIn("private",response.text)
        self.assertEqual(self.client.get("/api/evaluations").json()["runs"],0)

    def test_concurrency(self):
        with ThreadPoolExecutor(4) as pool:
            runs = [r.json() for r in pool.map(self.post,["case_36"]*8)]
        self.assertEqual(len({r["run_id"] for r in runs}),8)
        self.assertEqual(len({r["plan_sha256"] for r in runs}),1)
        summary = self.client.get("/api/evaluations").json()
        self.assertEqual(summary["evaluated_cases"],1)
        self.assertEqual(summary["verdicts"],{"PASS":8})
