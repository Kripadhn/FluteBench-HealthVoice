"""The review service. It accepts only the synthetic cases that come with the project."""

import hmac
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .store import QueueFull, Store
from .work import NotAllowed, Workers, cases, close, final_action, open_slots, provenance, settle

PAGE = Path(__file__).parent / "page.html"


class NewJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(pattern=r"^[a-z]{2}-\d{3}$")
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[\w-]+$")


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: str = Field(max_length=40)
    value: str | None = Field(default=None, min_length=1, max_length=120)
    why: str = Field(max_length=300)


class Closing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["accepted", "sent back"]


def create(store: Store, workers: int = 2, tokens: dict[str, tuple[str, str]] | None = None):
    """`tokens` maps an access token to a name and a role: "reviewer" or "viewer"."""
    tokens = tokens or {secrets.token_urlsafe(24): ("reviewer", "reviewer")}
    crew = Workers(store, workers)

    @asynccontextmanager
    async def life(_):
        crew.start()
        yield
        crew.stop()

    app = FastAPI(title="FluteBench review", lifespan=life, docs_url=None, redoc_url=None)
    app.state.tokens = tokens

    def person(authorization: Annotated[str, Header()] = "") -> tuple[str, str]:
        given = authorization.removeprefix("Bearer ").encode()
        for token, who in tokens.items():
            if hmac.compare_digest(given, token.encode()):
                return who
        raise HTTPException(401, "Open the address that the program printed.")

    def reviewer(who: Annotated[tuple, Depends(person)]) -> str:
        if who[1] != "reviewer":
            raise HTTPException(403, "Your access lets you read, not decide.")
        return who[0]

    Person, Reviewer = Annotated[tuple, Depends(person)], Annotated[str, Depends(reviewer)]

    @app.middleware("http")
    async def safe_headers(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > 10_000:
            return JSONResponse({"detail": "Too large."}, 413)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src 'self' blob:; media-src 'self' blob:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def view(job: dict) -> dict:
        if job["result"]:
            job["open"] = open_slots(job["result"])
            job["action"] = final_action(job["result"])
        return job

    def find(job_id: str) -> dict:
        job = store.job(job_id) if re.fullmatch(r"[0-9a-f]{32}", job_id) else None
        if not job:
            raise HTTPException(404, "No such document.")
        return job

    @app.get("/", response_class=HTMLResponse)
    def page():
        return PAGE.read_text(encoding="utf-8")

    @app.get("/healthz")
    def health():
        return {"ok": True}

    @app.get("/readyz")
    def ready():
        """Ready means the store answers and work is allowed."""
        stopped = os.environ.get("FLUTE_STOP") == "1"
        body = {"ready": not stopped, "stopped": stopped, "jobs": store.counts()}
        return JSONResponse(body, 503 if stopped else 200)

    @app.get("/api/cases")
    def case_list(_: Person):
        return [{"id": c.id, "title": c.title, "workflow": c.workflow} for c in cases().values()]

    @app.post("/api/jobs", status_code=202)
    def add(new: NewJob, _: Reviewer):
        if new.case_id not in cases():
            raise HTTPException(404, "Only the built-in synthetic cases are accepted.")
        if os.environ.get("FLUTE_STOP") == "1":
            raise HTTPException(503, "Work is stopped by the kill switch.")
        try:
            return {"id": store.add(new.case_id, new.request_key)}
        except QueueFull:
            raise HTTPException(429, "The queue is full.", {"Retry-After": "30"}) from None

    @app.get("/api/jobs")
    def jobs(_: Person):
        return store.jobs()

    @app.get("/api/jobs/{job_id}")
    def one(job_id: str, _: Person):
        return view(find(job_id)) | {"history": store.history(job_id)}

    @app.get("/api/jobs/{job_id}/ledger")
    def ledger(job_id: str, _: Person):
        job = find(job_id)
        if not job["result"]:
            raise HTTPException(409, "This document is not drafted yet.")
        return provenance(job["result"])

    def change(job_id: str, who: str, action: str, detail: dict, make) -> dict:
        if find(job_id)["state"] != "done":
            raise HTTPException(409, "This document is not drafted yet.")
        try:
            store.decide(job_id, who, action, detail, make)
        except NotAllowed as e:
            raise HTTPException(409, str(e)) from None
        return one(job_id, (who, "reviewer"))

    @app.post("/api/jobs/{job_id}/facts")
    def fact(job_id: str, d: Decision, who: Reviewer):
        action = "confirmed" if d.value is None else "corrected"
        return change(job_id, who, action, d.model_dump(exclude_none=True),
                      lambda r: settle(r, d.slot, d.value, d.why, who))  # fmt: skip

    @app.post("/api/jobs/{job_id}/close")
    def finish(job_id: str, c: Closing, who: Reviewer):
        return change(job_id, who, c.outcome, {}, lambda r: close(r, c.outcome, who))

    @app.get("/api/cases/{case_id}/{kind}")
    def media(case_id: str, kind: Literal["audio", "scan"], _: Person):
        case = cases().get(case_id)  # looked up, never used as a path
        path = getattr(case, kind) if case else None
        if not path or not path.exists():
            raise HTTPException(404, "Nothing here.")
        return FileResponse(path, media_type="audio/ogg" if kind == "audio" else "image/png")

    return app
