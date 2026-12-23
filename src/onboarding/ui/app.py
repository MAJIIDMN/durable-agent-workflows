"""A local page for reviewers: runs, their history and the decisions that are waiting."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from onboarding.agents.store import NoSuchRun, Run, RunStore, waiting_for

LOCAL = ["127.0.0.1", "localhost"]
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def same_origin(request: Request) -> None:
    """There is no login, so another site open in the browser must not be able to approve."""
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site", "same-origin")
    foreign = origin is not None and urlsplit(origin).netloc != request.headers.get("host")
    if foreign or site not in ("same-origin", "none"):
        raise HTTPException(403, "decisions are accepted from this page only")


def create_ui(store: RunStore) -> FastAPI:
    app = FastAPI(title="vendor onboarding", docs_url=None, redoc_url=None, openapi_url=None)
    # Without this a hostile domain that resolves to 127.0.0.1 could read the page.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL)
    templates = Jinja2Templates(Path(__file__).parent / "templates")
    templates.env.filters["clock"] = _clock

    @app.middleware("http")
    async def protect(request: Request, call_next):  # noqa: ANN202
        response: Response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    def find(run_id: str) -> Run:
        try:
            return store.run(run_id)
        except NoSuchRun as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/", response_class=HTMLResponse)
    def runs(request: Request) -> Response:
        found = store.runs(100)
        waiting = [
            (run, question)
            for run in found
            if run.status == "PENDING" and (question := waiting_for(run, store.steps(run.id)))
        ]
        return templates.TemplateResponse(request, "runs.html", {"runs": found, "waiting": waiting})

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run(request: Request, run_id: str) -> Response:
        found, steps = find(run_id), store.steps(run_id)
        return templates.TemplateResponse(
            request,
            "run.html",
            {"run": found, "steps": steps, "question": waiting_for(found, steps)},
        )

    @app.post("/runs/{run_id}/decision", dependencies=[Depends(same_origin)])
    def decide(run_id: str, answer: Annotated[Literal["approve", "reject"], Form()]) -> Response:
        run = find(run_id)
        if waiting_for(run, store.steps(run_id)) is None:
            raise HTTPException(409, f"{run_id} is not waiting for a decision")
        store.decide(run_id, answer == "approve", "web page")
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    return app


def _clock(seconds: float | None) -> str:
    return datetime.fromtimestamp(seconds).strftime("%b %d, %H:%M:%S") if seconds else ""
