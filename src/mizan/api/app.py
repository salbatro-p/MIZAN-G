from __future__ import annotations

import csv
import io
import os
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from mizan import __version__
from mizan.core import RunConfig
from mizan.inference import build_provider
from mizan.inference.execution import invoke_real
from mizan.service import PROJECT_ROOT, RunService, fixtures
from mizan.tools.sandbox import docker_preflight


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str = Field(min_length=1, max_length=4096)
    issue: str = Field(min_length=1, max_length=16000)
    config: RunConfig = Field(default_factory=RunConfig)
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=128)


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=1, max_length=128)


def export_rows(runs: list[dict]) -> list[dict]:
    rows = [{"id": r["id"], "mode": r["mode"], "policy": r["config"]["policy"],
             "status": r["status"], "model": r["config"]["model"],
             "duration_seconds": (r["summary"] or {}).get("duration_seconds"),
             "tool_calls": (r["summary"] or {}).get("tool_calls"),
             "selected_candidate": (r["summary"] or {}).get("selected_candidate"),
             "budget_seconds": r["config"]["total_seconds"]} for r in runs]
    return [{key: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value
             for key, value in row.items()} for row in rows]


def create_app(data_dir: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = RunService(data_dir or Path(os.getenv("MIZAN_DATA_DIR", ".mizan")))
        app.state.probe = {"available": False, "model": os.getenv("MIZAN_MODEL", ""), "endpoint": "",
                           "message": "Real model connection has not been verified. Simulation is explicit."}
        app.state.sandbox = docker_preflight()
        try:
            yield
        finally:
            app.state.service.close()

    app = FastAPI(title="MIZAN Lab", version=__version__, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-origin requests are disabled for this local application"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": "Run not found"}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/api/health")
    def health(request: Request):
        return {"status": "ok", "version": __version__, "simulation_available": True,
                "real_provider": request.app.state.probe,
                "sandbox": request.app.state.sandbox}

    @app.get("/api/config")
    def config():
        return RunConfig().model_dump()

    @app.post("/api/provider/probe")
    def probe(config: RunConfig, request: Request):
        try:
            result = (invoke_real(config, "probe", 5, threading.Event()) if config.provider == "real"
                      else build_provider(config).probe())
            result["available"] = result.get("status") == "ready"
            result["endpoint"] = config.endpoint
            if config.provider == "real":
                request.app.state.probe = result
            return result
        except Exception as exc:
            result = {"available": False, "model": config.model, "endpoint": config.endpoint, "message": str(exc)}
            if config.provider == "real":
                request.app.state.probe = result
            return result

    @app.post("/api/sandbox/probe")
    def sandbox_probe(config: RunConfig, request: Request):
        result = docker_preflight(config.docker_image)
        request.app.state.sandbox = result
        return result

    @app.get("/api/fixtures")
    def list_fixtures():
        return fixtures()

    @app.get("/api/runs")
    def list_runs(request: Request):
        return request.app.state.service.store.list()

    @app.post("/api/runs", status_code=202)
    def start(body: StartRequest, request: Request):
        return request.app.state.service.start(body.repo, body.issue, body.config, body.request_id)

    @app.get("/api/runs/{run_id}")
    def detail(run_id: str, request: Request):
        return request.app.state.service.store.get(run_id)

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str, request: Request):
        return request.app.state.service.cancel(run_id)

    @app.post("/api/runs/{run_id}/retry", status_code=202)
    def retry(run_id: str, request: Request, body: RetryRequest | None = None):
        return request.app.state.service.retry(run_id, body.request_id if body else None)

    @app.get("/api/runs/{run_id}/events")
    def events(run_id: str, request: Request, after: int = Query(default=0, ge=0)):
        return request.app.state.service.store.events(run_id, after)

    @app.get("/api/runs/{run_id}/patch", response_class=PlainTextResponse)
    def patch(run_id: str, request: Request):
        path = request.app.state.service.store.artifact_dir(run_id) / "patch.diff"
        return PlainTextResponse(path.read_text(encoding="utf-8") if path.exists() else "",
                                 headers={"Content-Disposition": f'attachment; filename="{run_id}.diff"'})

    @app.get("/api/runs/{run_id}/export")
    def export(run_id: str, request: Request):
        store = request.app.state.service.store
        return JSONResponse({"run": store.get(run_id), "events": store.events(run_id)},
                            headers={"Content-Disposition": f'attachment; filename="mizan-{run_id}.json"'})

    @app.get("/api/compare")
    def compare(left: str, right: str, request: Request):
        store = request.app.state.service.store
        return {"left": store.get(left), "right": store.get(right)}

    @app.get("/api/experiments")
    def experiments(request: Request):
        return {"runs": request.app.state.service.store.list(),
                "notice": "Operational run evidence only. SIMULATION results are not a model benchmark or competition score."}

    @app.get("/api/experiments/export")
    def export_experiments(request: Request, format: str = Query(default="json", pattern="^(json|csv)$")):
        runs = request.app.state.service.store.list()
        if format == "json":
            return JSONResponse({"runs": runs, "mode_warning": "SIMULATION is not a benchmark"},
                                headers={"Content-Disposition": 'attachment; filename="mizan-experiments.json"'})
        rows = export_rows(runs)
        stream = io.StringIO(newline="")
        fields = list(rows[0]) if rows else ["id", "mode", "policy", "status"]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        return Response(stream.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="mizan-experiments.csv"'})

    static = PROJECT_ROOT / "web" / "dist"
    if static.exists():
        app.mount("/", StaticFiles(directory=static, html=True), name="lab")
    else:
        @app.get("/", response_class=PlainTextResponse)
        def build_instructions():
            return "MIZAN API is running. Build Lab: cd web && npm ci && npm run build. API docs: /docs"
    return app
