"""Local, single-user HTTP interface."""
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import json
import logging
import sqlite3

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .engine import Engine, InvalidPlan
from .store import Runs

HOME = Path(__file__).resolve().parents[1]
logger = logging.getLogger("uvicorn.error")


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(pattern=r"^case_[0-9]{1,8}$", examples=["case_36"])


def create_app(database=HOME/"state"/"runs.sqlite"):
    @asynccontextmanager
    async def lifespan(app):
        app.state.agent = Engine()
        app.state.runs = Runs(database)
        yield

    app = FastAPI(title="Evidence Desk", version="1.0.0", lifespan=lifespan,
                  description="Analyze supported catalog requests. Evaluation totals refer only to saved local runs.")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost","127.0.0.1","testserver"])

    @app.exception_handler(sqlite3.Error)
    async def storage_unavailable(request: Request, exc: sqlite3.Error):
        return JSONResponse(status_code=503, content={"detail":"Run storage unavailable"})

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        rid = uuid4().hex
        start = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            route = request.scope.get("route")
            logger.info(json.dumps(dict(event="http", request_id=rid, method=request.method,
                route=getattr(route,"path","unmatched"), status=status,
                run_id=getattr(request.state,"run_id",None),
                duration_ms=round((perf_counter()-start)*1000,2))))

    @app.get("/api/health")
    def health():
        return {"status":"ok"}

    @app.get("/api/cases")
    def catalog():
        return app.state.agent.catalog

    @app.post("/api/runs",status_code=201)
    def submit(body: Submission, request: Request):
        """Run the frozen request and persist only a validated result."""
        if body.case_id not in app.state.agent.requests:
            raise HTTPException(404,"Case unavailable")
        try:
            result = app.state.agent.execute(body.case_id)
            request.state.run_id = result["run_id"]
            app.state.runs.save(result)
            return result
        except InvalidPlan:
            raise HTTPException(500,"Plan did not pass verification") from None

    @app.get("/api/runs/{run_id}")
    def result(run_id: str):
        saved = app.state.runs.get(run_id)
        if not saved:
            raise HTTPException(404,"Run unavailable")
        return saved

    @app.get("/api/evaluations")
    def summary():
        return {"supported_cases":len(app.state.agent.catalog), **app.state.runs.summary()}

    dist = HOME/"dashboard"/"dist"
    if (dist/"index.html").exists():
        app.mount("/",StaticFiles(directory=dist,html=True),name="dashboard")
    return app


app = create_app()
