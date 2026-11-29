"""Local web UI and REST API (``reqproof serve``).

Security posture for v0.1 (see SECURITY.md):

* binds to 127.0.0.1 by default and has **no authentication** — it is a local workbench;
* rejects requests whose Host header is not an allowed local name (blocks DNS rebinding) and
  cross-origin POSTs (Origin check);
* caps request bodies while streaming, so chunked uploads cannot bypass the limit;
* never executes commands: verification through the API only accepts JUnit XML content;
* request sizes are capped, all rendering in the UI uses ``textContent`` (no HTML injection),
  and a strict Content-Security-Policy forbids inline scripts.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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


LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class GuardMiddleware:
    """Pure ASGI guard: Host allow-list, same-origin POSTs, streaming body-size limit."""

    def __init__(self, app: Any, allowed_hosts: tuple[str, ...], max_body: int) -> None:
        self.app = app
        self.allowed = {h.lower() for h in allowed_hosts}
        self.max_body = max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = _hostname(headers.get("host", ""))
        if host not in self.allowed:
            await _reject(send, 400, "invalid host header")
            return
        origin = headers.get("origin")
        if scope.get("method") not in ("GET", "HEAD", "OPTIONS") and origin and _hostname(origin) not in self.allowed:
            await _reject(send, 403, "cross-origin request refused")
            return
        if scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        # Buffer the body (bounded) before the app sees it: chunked uploads cannot bypass the limit.
        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body:
                await _reject(send, 413, "request too large")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def _hostname(value: str) -> str:
    value = value.strip()
    if "://" not in value:
        value = "//" + value
    return (urlsplit(value).hostname or "").lower()


async def _reject(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


def create_app(root: Path, extra_hosts: tuple[str, ...] = ()) -> Any:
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

    return GuardMiddleware(app, LOCAL_HOSTS + tuple(extra_hosts), MAX_BODY)
