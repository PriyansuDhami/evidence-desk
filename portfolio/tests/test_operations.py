import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from portfolio.app.api import create_app


class Operations(TestCase):
    def setUp(self):
        tmp=self.enterContext(TemporaryDirectory(dir="portfolio"))
        self.app=create_app(Path(tmp)/"test.sqlite")
        self.client=self.enterContext(TestClient(self.app))

    def test_log_fields(self):
        marker="private-test-payload"
        with self.assertLogs("uvicorn.error",level="INFO") as captured:
            response=self.client.post("/api/runs",json={"case_id":"case_36"})
            invalid=self.client.post("/api/runs",json={"case_id":marker})
        self.assertEqual(invalid.status_code,422)
        self.assertEqual(response.status_code,201)
        self.assertNotIn(marker,str(captured.output))
        self.assertNotIn(response.json()["request"]["question"],str(captured.output))
        events=[json.loads(r.getMessage()) for r in captured.records]
        self.assertEqual(len(events),2)
        self.assertEqual(events[0]["run_id"],response.json()["run_id"])
        self.assertNotEqual(events[0]["request_id"],events[1]["request_id"])
        for event,res in zip(events,[response,invalid]):
            self.assertEqual(event["request_id"],res.headers["x-request-id"])
            self.assertEqual(event["status"],res.status_code)
            self.assertGreaterEqual(event["duration_ms"],0)

    def test_storage_failures(self):
        for method,path in (("get","/api/runs/a"),("summary","/api/evaluations"),("save","/api/runs")):
            with self.subTest(method=method),patch.object(self.app.state.runs,method,side_effect=sqlite3.OperationalError("private")):
                res=self.client.post(path,json={"case_id":"case_36"}) if method=="save" else self.client.get(path)
                self.assertEqual(res.status_code,503)
                self.assertNotIn("private",res.text)
        self.assertEqual(self.client.get("/api/evaluations").json()["runs"],0)

    def test_different_cases(self):
        ids=["case_36","case_236","case_595","case_642"]*3
        def submit(cid):
            return self.client.post("/api/runs",json={"case_id":cid}).json()
        with ThreadPoolExecutor(4) as pool:
            results=list(pool.map(submit,ids))
        for cid,result in zip(ids,results):
            self.assertEqual(result["request"]["case_id"],cid)
            self.assertEqual(self.client.get("/api/runs/"+result["run_id"]).json(),result)
        summary=self.client.get("/api/evaluations").json()
        self.assertEqual((summary["runs"],summary["evaluated_cases"],len(summary["recent"])),(12,4,10))
