"""
main_v8.py — STEPS 6, 7, 8 brain: intent + voice/photos + dashboard.

    Dashboard:  http://127.0.0.1:8000        API page:  http://127.0.0.1:8000/docs

Use it with bridge/04_bridge_with_media.js. (The Step 3 bridge does not work with this brain.)

What changed for the bridge: /incoming never returns a reply to send. EVERY reply, automatic or
approved by you, goes through the outbox. So a slow answer (a long voice note) is not lost.

Run:  python run_step8.py
"""

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

import db
import db_v5
import db_v8
import graph
import graph_v8
import intent
import llm
import llm_v5
import main_v5 as v5
import media
import style

DASHBOARD = Path(__file__).parent / "dashboard.html"
LOCAL_HOSTS = ["127.0.0.1", "localhost"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_v8.init_db_v8()
    print(f"Database ready at {db.DB_PATH}")
    print(f"Models: draft {llm.MODEL} | fact check {llm_v5.GROUNDING_MODEL} | intent {intent.INTENT_MODEL} "
          f"| voice whisper-{media.WHISPER_MODEL}")
    print(f"Auto-send needs confidence >= {graph.AUTO_SEND_MIN_CONFIDENCE} and every check passed")
    print("Dashboard: http://127.0.0.1:8000")
    yield


app = FastAPI(title="WhatsApp Agent Brain (Step 8)", lifespan=lifespan)

# There is no password, so only this computer may talk to the brain. These two checks also stop
# a website you happen to visit from pressing "approve" behind your back.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)


@app.middleware("http")
async def only_own_pages(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Requests from other websites are blocked."}, status_code=403)
    return await call_next(request)


class IncomingMessage(v5.IncomingMessage):
    media_base64: Optional[str] = None


class IncomingResult(v5.BaseModel):
    action: Literal["queued", "hold", "ignore"]
    reason: str = ""
    urgency: str = "normal"


# ---------- endpoints used by the bridge ----------

@app.get("/health")
def health():
    return {"status": "ok", "step": 8, "model": llm.MODEL, "owner": style.OWNER_NAME,
            "pending": len(db.list_pending("pending")), "facts": len(db_v5.list_facts())}


@app.post("/incoming", response_model=IncomingResult)
def incoming(msg: IncomingMessage) -> IncomingResult:
    when = datetime.fromtimestamp(msg.timestamp).strftime("%H:%M:%S")
    print(f"[{when}] IN  {msg.sender_name} ({msg.sender_number}) [{msg.type}]: {msg.text}")

    db.upsert_contact(msg.sender_number, msg.chat_id, msg.sender_name)
    if not db.save_message(msg.message_id, msg.chat_id, msg.sender_number, "in", "contact",
                           msg.type, msg.text, msg.timestamp):
        return IncomingResult(action="ignore", reason="duplicate message, already handled")

    try:
        state = graph_v8.run(msg.sender_number, msg.sender_name, msg.text, msg.type,
                             msg.message_id, msg.media_base64)
    except Exception as err:  # a bug anywhere in the graph -> hold, never guess
        state = {"message_id": msg.message_id, "number": msg.sender_number, "text": msg.text,
                 "action": "hold", "reply_text": None,
                 "reason": f"brain error: {type(err).__name__}: {err}"[:300],
                 "trace": [f"graph crashed: {type(err).__name__}"]}

    if msg.type != "chat" and state.get("understood_text"):
        db_v8.set_message_text(msg.message_id, state["understood_text"])
        state["text"] = state["understood_text"]  # so the log shows what was said

    if state["action"] != "ignore" and db_v8.owner_replied_since(msg.sender_number, msg.message_id):
        state.update(action="ignore", reason="you already replied yourself")

    for line in state.get("trace", []):
        print(f"           {line}")
    db_v8.log_decision(state)

    urgency = (state.get("analysis") or {}).get("urgency", "normal")
    if state["action"] == "ignore":
        return IncomingResult(action="ignore", reason=state["reason"], urgency=urgency)
    auto = state["action"] == "reply"
    pid = db_v8.add_reply(msg.chat_id, state, auto=auto)
    print(f"           -> {'queued to send' if auto else 'HELD'} as #{pid}")
    return IncomingResult(action="queued" if auto else "hold", reason=state["reason"], urgency=urgency)


@app.post("/outgoing")
def outgoing(msg: v5.OutgoingMessage):
    result = v5.outgoing(msg)
    if msg.source == "owner_phone":
        result["closed"] = db_v8.close_open_replies(msg.number, "you replied yourself")
    return result


@app.get("/outbox")
def outbox():
    db_v8.hold_stale_auto_replies()
    return db.list_pending("approved")


@app.post("/outbox/{pending_id}/failed")
def outbox_failed(pending_id: int):
    if not db_v8.hold_again(pending_id, "WhatsApp could not send this; check the chat on your phone first"):
        raise HTTPException(404, "No such item")
    return {"held": pending_id}


# ---------- endpoints for YOU ----------

@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(DASHBOARD, media_type="text/html")


@app.get("/pending")
def pending(status: Literal["pending", "approved", "rejected", "sent"] = "pending"):
    return db_v8.list_waiting() if status == "pending" else db.list_pending(status)


@app.post("/test-draft")
def test_draft(body: v5.TestDraft):
    """Run the whole graph WITHOUT WhatsApp. Nothing is saved or sent."""
    contact = db.get_contact(body.number)
    if not contact:
        raise HTTPException(404, "Unknown contact. They must message you first, or import a chat export.")
    state = graph_v8.run(body.number, contact["display_name"], body.text)
    result = {
        "would": {"reply": "SEND", "hold": "HOLD", "ignore": "NO REPLY"}[state["action"]],
        "reply": state.get("reply_text"), "reason": state["reason"], "trace": state["trace"],
        "analysis": state.get("analysis"), "draft": state.get("draft"),
        "grounding": state.get("grounding"), "seconds": state.get("seconds"),
    }
    if body.show_prompt:
        result["prompt"] = state.get("prompt")
    return result


@app.get("/decisions")
def decisions(limit: int = 20, number: Optional[str] = None):
    return db_v8.recent_decisions(limit, number)


@app.get("/stats")
def stats():
    return db_v8.stats()


@app.get("/graph", response_class=PlainTextResponse)
def show_graph():
    return graph_v8.mermaid()


# These did not change since Step 5, so they are reused as they are.
app.post("/outbox/{pending_id}/sent")(v5.outbox_sent)
app.post("/pending/{pending_id}/approve")(v5.approve)
app.post("/pending/{pending_id}/reject")(v5.reject)
app.get("/facts")(v5.facts)
app.post("/facts")(v5.add_fact)
app.delete("/facts/{fact_id}")(v5.remove_fact)
app.get("/contacts")(v5.contacts)
app.patch("/contacts/{number}")(v5.edit_contact)
app.get("/messages/{number}")(v5.messages)
