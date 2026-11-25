"""FastAPI app: the brain endpoint + a session API + the front desk console.

Run:  uv run uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.brain.clinic import DOCTORS
from app.brain.hinglish import to_hinglish
from app.brain.llm import FallbackModel, build_model
from app.brain.prompts import GREETING
from app.brain.router import build_router
from app.brain.store import Store
from app.brain.tools import Tools
from app.calls import CallLog
from app.config import settings
from app.core.specs import RunningAgent
from app.providers import registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("app")

WEB = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="AI Receptionist POC")

store = Store(settings.db_path)
calls = CallLog(settings.db_path)
model = build_model(settings)
if isinstance(model, FallbackModel):
    log.info("LLM: %s, backup %s", settings.llm_model, settings.fallback_llm_model)
else:
    log.info("LLM: %s (no backup set)", settings.llm_model)
app.include_router(build_router(model, Tools(store), settings.brain_api_key, calls))

_running: dict[str, RunningAgent] = {}


@app.middleware("http")
async def console_is_local_only(request: Request, call_next):
    """The console and /api show patient names, phone numbers and transcripts.
    ngrok exposes this whole server so the voice platform can reach /llm, so
    block everything except /llm for requests that came in through a proxy.
    Open the console at http://localhost:8000, not the ngrok URL."""
    via_proxy = "x-forwarded-for" in request.headers or "x-forwarded-host" in request.headers
    if via_proxy and not request.url.path.startswith("/llm/"):
        return JSONResponse({"detail": "console is only available on localhost"}, status_code=403)
    return await call_next(request)


@app.post("/api/call/start")
async def start_call():
    """Create a session for the browser, then put the agent into it."""
    try:
        platform = registry.build_platform(settings)
        session = platform.create_client_session()
        spec = registry.build_agent_spec(settings, call_id=session.session_id)
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    try:
        agent = await platform.start_agent(session, spec)
    except RuntimeError as e:
        log.error("%s", e)
        raise HTTPException(502, str(e))
    _running[session.session_id] = agent
    log.info("call started: %s agent=%s (stt=%s tts=%s)", session.session_id, agent.agent_id,
             spec.stt.provider, spec.tts.provider)
    calls.start(session.session_id, platform=session.platform,
                stt=spec.stt.provider, tts=spec.tts.provider)
    # The platform speaks the greeting itself (the brain never sees it), so record it here.
    calls.emit(session.session_id, "agent", text=GREETING, display=to_hinglish(GREETING), greeting=True)
    return {"platform": session.platform, "sessionId": session.session_id,
            "stt": spec.stt.provider, "tts": spec.tts.provider, **session.data}


@app.post("/api/call/{session_id}/stop")
async def stop_call(session_id: str):
    agent = _running.pop(session_id, None)
    if agent:
        try:
            await registry.build_platform(settings).stop_agent(agent)
        finally:
            calls.end(session_id)
    return {"stopped": bool(agent)}


@app.get("/api/calls/{call_id}/events")
async def call_events(call_id: str):
    """Server-Sent Events: the call's history, then each new event live."""
    async def stream():
        async for ev in calls.follow(call_id):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.get("/api/bookings")
def bookings():
    rows = store.db.execute("SELECT * FROM bookings ORDER BY slot_start").fetchall()
    out = []
    for r in rows:
        doc = DOCTORS.get(r["doctor_id"], {})
        out.append({**dict(r), "doctor_name": doc.get("name", r["doctor_id"]),
                    # Names spoken in Hindi are stored as STT wrote them (Devanagari);
                    # the console shows them in Latin letters too.
                    "patient_name_display": to_hinglish(r["patient_name"]).title(),
                    "speciality": doc.get("speciality"), "fee_inr": doc.get("fee_inr")})
    return out


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/web", StaticFiles(directory=WEB), name="web")
