"""Donation details (from the environment) and abuse reports."""
import json
import logging
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter()
log = logging.getLogger("uvicorn.error")
DATA = Path(os.getenv("FONTWEY_DATA", Path(__file__).parent / "data"))
MAX_REPORT_FILE = 5 * 1024 * 1024
hits: dict = defaultdict(deque)


@router.get("/api/donate")
def donate():
    """Empty unless FONTWEY_DONATE_CONFIG is set, so forks don't show your details."""
    try:
        config = json.loads(os.getenv("FONTWEY_DONATE_CONFIG", "") or "{}")
    except json.JSONDecodeError:
        log.warning("FONTWEY_DONATE_CONFIG is not valid JSON")
        return {}
    return config if isinstance(config, dict) else {}


class Report(BaseModel):
    url: str = Field(default="", max_length=2000)
    reason: str = Field(min_length=2, max_length=60)
    details: str = Field(min_length=5, max_length=2000)
    email: str = Field(default="", max_length=200)


@router.post("/api/reports", status_code=201)
def report(body: Report, request: Request):
    now, q = time.time(), hits[request.client.host]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= 5:
        raise HTTPException(429, "Too many reports. Try again later.")
    q.append(now)
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "reports.jsonl"
    if path.exists() and path.stat().st_size > MAX_REPORT_FILE:
        raise HTTPException(503, "Reporting is unavailable. Please message @0xAfterSnow on X.")
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": int(now), **body.model_dump()}) + "\n")
    log.warning("New report: %s %r", body.reason, body.url)
    return {"ok": True}