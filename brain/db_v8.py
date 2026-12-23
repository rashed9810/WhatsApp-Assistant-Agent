"""
db_v8.py — STEPS 6-8: a few NEW columns, added to the same agent.db file.
(db.py and db_v5.py are unchanged. Your existing data is kept.)

    pending_replies.auto           1 = the bot approved this itself, 0 = it needs / needed you
    pending_replies.intent         what they want: question, request, invitation...   (Step 6)
    pending_replies.urgency        low / normal / high                                (Step 6)
    pending_replies.summary        one line: what they need                           (Step 6)
    pending_replies.incoming_text  what they wrote, said, or the photo description    (Step 7)
    pending_replies.closed_reason  set when a draft became pointless (you replied yourself)
    decision_log.analysis_json     the full Step 6 answer
"""

import json

import db
import db_v5

NEW_COLUMNS = {
    "pending_replies": {
        "auto": "INTEGER NOT NULL DEFAULT 0",
        "intent": "TEXT",
        "urgency": "TEXT NOT NULL DEFAULT 'normal'",
        "summary": "TEXT",
        "incoming_text": "TEXT",
        "closed_reason": "TEXT",
    },
    "decision_log": {"analysis_json": "TEXT"},
}

# An automatic reply that could not be sent for this long is out of date: ask Stanley instead.
AUTO_REPLY_MAX_AGE_SECONDS = 10 * 60


def init_db_v8() -> None:
    db_v5.init_db_v5()  # Step 3 + Step 5 tables (no-op if they exist)
    with db.connect() as conn:
        for table, columns in NEW_COLUMNS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def set_message_text(wa_message_id: str, text: str) -> None:
    """Store a voice note's transcript (or a photo's description) as the message text,
    so it shows up in the chat history like any other message."""
    with db.connect() as conn:
        conn.execute("UPDATE messages SET text = ? WHERE wa_message_id = ?", (text, wa_message_id))


def owner_replied_since(number: str, wa_message_id: str) -> bool:
    """Did YOU answer on your phone after this message arrived (while the bot was thinking)?"""
    with db.connect() as conn:
        row = conn.execute(
            """SELECT 1 FROM messages
               WHERE number = ? AND source = 'owner_phone'
                 AND id > (SELECT id FROM messages WHERE wa_message_id = ?)""",
            (number, wa_message_id),
        ).fetchone()
    return row is not None


def add_reply(chat_id: str, state: dict, auto: bool) -> int:
    """Put a reply in the queue. auto=True: already approved, the bridge sends it.
    auto=False: it waits for your decision."""
    analysis = state.get("analysis") or {}
    text = state.get("reply_text")
    t = db.now()
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO pending_replies
               (chat_id, number, in_reply_to, draft_text, final_text, reason, status, created_at,
                decided_at, auto, intent, urgency, summary, incoming_text)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (chat_id, state["number"], state.get("message_id"), text, text if auto else None,
             state["reason"], "approved" if auto else "pending", t, t if auto else None, int(auto),
             analysis.get("intent"), analysis.get("urgency", "normal"), analysis.get("summary"),
             state.get("understood_text") or state.get("text") or ""),
        )
        return cur.lastrowid


def close_open_replies(number: str, reason: str) -> int:
    """You answered on your phone: waiting drafts and unsent automatic replies are pointless now.
    Replies YOU approved are left alone."""
    with db.connect() as conn:
        cur = conn.execute(
            """UPDATE pending_replies SET status = 'rejected', decided_at = ?, closed_reason = ?
               WHERE number = ? AND (status = 'pending' OR (status = 'approved' AND auto = 1))""",
            (db.now(), reason, number),
        )
        return cur.rowcount


def hold_again(pending_id: int, why: str) -> bool:
    """Sending failed: put the reply back in front of you, with its text as the draft."""
    with db.connect() as conn:
        cur = conn.execute(
            """UPDATE pending_replies
               SET status = 'pending', auto = 0, draft_text = final_text, final_text = NULL,
                   decided_at = NULL, reason = ? || '; ' || reason
               WHERE id = ? AND status = 'approved'""",
            (why, pending_id),
        )
        return cur.rowcount == 1


def hold_stale_auto_replies() -> None:
    """If the bridge was offline, don't send an old automatic reply hours later: hold it."""
    with db.connect() as conn:
        conn.execute(
            """UPDATE pending_replies
               SET status = 'pending', auto = 0, final_text = NULL, decided_at = NULL,
                   reason = 'could not be sent in time, please check it is still right; ' || reason
               WHERE status = 'approved' AND auto = 1 AND created_at < ?""",
            (db.now() - AUTO_REPLY_MAX_AGE_SECONDS,),
        )


def list_waiting() -> list[dict]:
    """Drafts waiting for you: urgent first, then oldest first."""
    items = db.list_pending("pending")
    order = {"high": 0, "normal": 1, "low": 2}
    return sorted(items, key=lambda p: (order.get(p["urgency"], 1), p["created_at"], p["id"]))


def log_decision(state: dict) -> int:
    log_id = db_v5.log_decision(state)
    if state.get("analysis"):
        with db.connect() as conn:
            conn.execute("UPDATE decision_log SET analysis_json = ? WHERE id = ?",
                         (json.dumps(state["analysis"], ensure_ascii=False), log_id))
    return log_id


def recent_decisions(limit: int = 20, number: str | None = None) -> list[dict]:
    items = db_v5.recent_decisions(limit, number)
    for item in items:
        raw = item.pop("analysis_json", None)
        item["analysis"] = json.loads(raw) if raw else None
        contact = db.get_contact(item["number"])
        item["display_name"] = contact["display_name"] if contact else item["number"]
    return items


def stats() -> dict:
    """How often is the bot right? Counts what you did with the drafts you reviewed."""
    with db.connect() as conn:
        row = conn.execute(
            """SELECT
                 COALESCE(SUM(status = 'sent' AND auto = 1), 0) AS sent_automatically,
                 COALESCE(SUM(status IN ('approved', 'sent') AND auto = 0
                              AND final_text = TRIM(draft_text)), 0) AS approved_unchanged,
                 COALESCE(SUM(status IN ('approved', 'sent') AND auto = 0 AND TRIM(draft_text) != ''
                              AND final_text != TRIM(draft_text)), 0) AS approved_edited,
                 COALESCE(SUM(status = 'rejected' AND closed_reason IS NULL
                              AND draft_text IS NOT NULL), 0) AS rejected
               FROM pending_replies"""
        ).fetchone()
    result = dict(row)
    reviewed = result["approved_unchanged"] + result["approved_edited"] + result["rejected"]
    result["reviewed"] = reviewed
    result["percent_right"] = round(100 * result["approved_unchanged"] / reviewed) if reviewed else None
    return result
