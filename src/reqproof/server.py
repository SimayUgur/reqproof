"""Local web UI and REST API (``reqproof serve``).

Security posture for v0.1 (see SECURITY.md):

* binds to 127.0.0.1 by default and has **no authentication** — it is a local workbench;
* never executes commands: verification through the API only accepts JUnit XML content;
* request sizes are capped, all rendering in the UI uses ``textContent`` (no HTML injection),
  and a strict Content-Security-Policy forbids inline scripts.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import __version__
from .config import load_config
from .pipeline import IntakeError, run_analysis, source_from_bytes
from .quality import RULES
from .store import Store
from .verify import VerificationError, verify

MAX_SOURCES = 10
MAX_BODY = 12 * 1024 * 1024


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=2 * 1024 * 1024)


class AnalyzeIn(BaseModel):
    sources: list[SourceIn] = Field(min_length=1, max_length=MAX_SOURCES)
    save: bool = False


class VerifyIn(BaseModel):
    junit_xml: str = Field(min_length=1, max_length=20 * 1024 * 1024)


def create_app(root: Path) -> FastAPI:
    app = FastAPI(title="reqproof", version=__version__, docs_url="/api/docs", redoc_url=None)
    store = Store(root)
    static = resources.files("reqproof") / "web"

    @app.middleware("http")
    async def security(request: Request, call_next: Any) -> Response:
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "request too large"}, status_code=413)
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.url.path.startswith("/api/docs"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            )
        return response

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "workspace": root.name}

    @app.get("/api/spec")
    def get_spec() -> Any:
        spec = store.load_spec()
        if spec is None:
            raise HTTPException(404, "No specification yet. Analyze some sources first.")
        return spec.model_dump(mode="json")

    @app.get("/api/evidence")
    def get_evidence() -> Any:
        ev = store.load_evidence()
        if ev is None:
            raise HTTPException(404, "No verification evidence yet.")
        return ev.model_dump(mode="json")

    @app.get("/api/runs")
    def runs() -> list[dict[str, str]]:
        return store.runs()

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> Any:
        try:
            return store.load_run(run_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "run not found") from exc

    @app.get("/api/rules")
    def rules() -> list[dict[str, str]]:
        return [
            {
                "id": r.id,
                "name": r.name,
                "severity": r.severity.value,
                "characteristic": r.characteristic,
                "description": r.description,
            }
            for r in RULES.values()
        ]

    @app.post("/api/analyze")
    def analyze(body: AnalyzeIn) -> Any:
        cfg = load_config(root)
        try:
            sources = [source_from_bytes(s.name, s.text.encode("utf-8")) for s in body.sources]
        except IntakeError as exc:
            raise HTTPException(422, str(exc)) from exc
        result = run_analysis(sources, cfg, previous=store.load_spec())
        if body.save:
            store.save_spec(result.spec)
        return {"spec": result.spec.model_dump(mode="json"), "warnings": result.warnings, "saved": body.save}

    @app.post("/api/verify")
    def verify_results(body: VerifyIn) -> Any:
        spec = store.load_spec()
        if spec is None:
            raise HTTPException(409, "Analyze and save a specification before verifying.")
        try:
            ev = verify(spec, load_config(root), root, junit_bytes=body.junit_xml.encode("utf-8"))
        except VerificationError as exc:
            raise HTTPException(422, str(exc)) from exc
        store.save_evidence(ev)
        return ev.model_dump(mode="json")

    def _static(name: str, media: str) -> FileResponse:
        with resources.as_file(static / name) as path:
            return FileResponse(path, media_type=media)

    @app.get("/")
    def index() -> FileResponse:
        return _static("index.html", "text/html")

    @app.get("/app.js")
    def js() -> FileResponse:
        return _static("app.js", "text/javascript")

    @app.get("/styles.css")
    def css() -> FileResponse:
        return _static("styles.css", "text/css")

    return app
