"""
check_step8.py — test Steps 6, 7 and 8 on your computer, for free.

    python check_step8.py                     fake OpenAI, fake voice/photo models, temporary database
    python check_step8.py --voice note.ogg    also turns ONE real voice note into text (free;
                                              downloads the Whisper model the first time)
    python check_step8.py --photo photo.jpg   the same for one real photo

Your real database (data/agent.db) is never touched.
"""

import argparse
import base64
import shutil
import sys
import tempfile
import time
import warnings
from pathlib import Path

from check_step5 import FAIL, FakeOpenAI, check, claims, draft, results

NAME, FRIEND = "Test Friend", "8801700000001"


def analysis(intent="question", urgency="normal", needs_reply=True, sensitive=False, summary="Asks something"):
    return {"intent": intent, "urgency": urgency, "needs_reply": needs_reply,
            "sensitive": sensitive, "summary": summary}


def offline() -> None:
    warnings.filterwarnings("ignore")
    import db
    tmp = Path(tempfile.mkdtemp(prefix="wa_agent_step8_"))
    real_path = db.DB_PATH
    db.DB_PATH = tmp / "check.db"
    import llm
    import media
    real_transcribe, real_describe = media.transcribe, media.describe_image
    try:
        import db_v5
        import db_v8
        import graph_v8
        import main_v8
        from fastapi.testclient import TestClient

        # An existing Step 5 database with one waiting draft, to test the upgrade
        db_v5.init_db_v5()
        db.upsert_contact(FRIEND, f"{FRIEND}@c.us", NAME)
        db.save_message("old-in", f"{FRIEND}@c.us", FRIEND, "in", "contact", "chat", "ki obostha?", 1)
        db.save_message("old-out", f"{FRIEND}@c.us", FRIEND, "out", "owner_phone", "chat", "valo, tor?", 2)
        db.add_pending(f"{FRIEND}@c.us", FRIEND, "old-in", "old draft", "old reason")

        fake = FakeOpenAI()
        fake.next["message_intent"] = None
        fake.calls["message_intent"] = 0
        llm._client = fake
        count = {"n": 0}

        def answers(d, a=None, g=None):
            fake.next.update(whatsapp_draft=d, message_intent=a or analysis(), grounding_check=g or claims())

        def send(text, type_="chat", data=None):
            count["n"] += 1
            return client.post("/incoming", json={
                "message_id": f"s8-{count['n']}", "chat_id": f"{FRIEND}@c.us", "sender_name": NAME,
                "sender_number": FRIEND, "type": type_, "text": text, "timestamp": int(time.time()),
                "media_base64": base64.b64encode(data).decode() if data else None}).json()

        def outgoing(text, source):
            count["n"] += 1
            return client.post("/outgoing", json={
                "message_id": f"o8-{count['n']}", "chat_id": f"{FRIEND}@c.us", "number": FRIEND,
                "text": text, "timestamp": int(time.time()), "source": source}).json()

        with TestClient(main_v8.app, base_url="http://127.0.0.1:8000") as client:
            print("\n--- Upgrade ---")
            waiting = client.get("/pending").json()
            check(len(waiting) == 1 and waiting[0]["draft_text"] == "old draft",
                  "your Step 5 database is upgraded and nothing is lost", f"got {waiting}")
            db_v8.init_db_v8()  # a second start must not crash
            client.post(f"/pending/{waiting[0]['id']}/reject")
            client.patch(f"/contacts/{FRIEND}", json={"auto_reply": 1, "relationship": "friend"})

            print("\n--- Step 6: intent and urgency ---")
            answers(draft("alhamdulillah valo"), analysis("greeting", "low"))
            r = send("ki obostha?")
            box = client.get("/outbox").json()
            check(r["action"] == "queued" and len(box) == 1 and box[0]["final_text"] == "alhamdulillah valo",
                  "safe greeting -> put in the outbox to be sent", f"got {r}, outbox {box}")
            src = outgoing("alhamdulillah valo", "bot")["source"]
            client.post(f"/outbox/{box[0]['id']}/sent")
            check(src == "bot" and client.get("/outbox").json() == [],
                  "sent once, and the bot does not learn style from itself", f"source {src}")

            answers(draft("achha"), analysis("question", "normal"))
            client.patch(f"/contacts/{FRIEND}", json={"auto_reply": 0})
            send("normal question")
            client.patch(f"/contacts/{FRIEND}", json={"auto_reply": 1})
            answers(draft("ashchi"), analysis("emergency", "high", summary="Needs help now"))
            r = send("accident hoise, taratari ay")
            waiting = client.get("/pending").json()
            check(r["action"] == "hold" and r["urgency"] == "high" and waiting[0]["summary"] == "Needs help now",
                  "urgent message -> HELD and first in the list", f"got {r}, {waiting}")

            answers(draft("ok"), analysis("request", sensitive=True))
            r = send("OTP ta de")
            check(r["action"] == "hold" and "sensitive" in r["reason"], "sensitive topic -> HELD", f"got {r}")

            before = dict(fake.calls)
            answers(draft("??"), analysis("acknowledgement", "low", needs_reply=False))
            r = send("ok 👍")
            check(r["action"] == "ignore" and fake.calls["whatsapp_draft"] == before["whatsapp_draft"],
                  "'ok 👍' -> no reply, and no draft is paid for", f"got {r}")
            answers(draft("hmm"), analysis("question", "low", needs_reply=False))
            r = send("hmm?")
            check(r["action"] != "ignore", "signals disagree -> it does not stay silent", f"got {r}")

            answers(draft("valo"))
            fake.next["message_intent"] = None
            r = send("kemon acho")
            check(r["action"] == "hold" and "intent check" in r["reason"], "intent check fails -> HELD", f"got {r}")

            answers(draft("hae free"), g=claims(("Stanley is free", False)))
            r = send("friday free?")
            check(r["action"] == "hold" and "unsupported claim" in r["reason"],
                  "the Step 5 fact check still protects you", f"got {r}")

            print("\n--- Step 7: voice notes and photos ---")
            media.transcribe = lambda data: "kal ashbi?"
            media.describe_image = lambda data: "a red football shirt"
            answers(draft("dekhi"))
            r = send("", "ptt", b"fake audio")
            last = client.get("/pending").json()
            item = [p for p in last if p["incoming_text"] == "(voice note) kal ashbi?"]
            history = client.get(f"/messages/{FRIEND}").json()
            check(r["action"] == "hold" and len(item) == 1 and item[0]["draft_text"] == "dekhi"
                  and history[-1]["text"] == "(voice note) kal ashbi?",
                  "voice note -> text -> draft waits for you, and the text is in the chat history", f"got {r}, {last}")
            graph_v8.VOICE_AUTO_SEND = True
            r = send("", "ptt", b"fake audio")
            graph_v8.VOICE_AUTO_SEND = False
            check(r["action"] == "queued", "VOICE_AUTO_SEND=1 -> voice notes are treated like text", f"got {r}")
            r = send("kemon?", "image", b"fake photo")
            text = client.get("/decisions?limit=1").json()[0]["incoming_text"]
            check(r["action"] == "hold" and "a red football shirt" in text and text.endswith("kemon?"),
                  "photo -> description + caption -> always waits for you", f"got {r}, {text}")

            def broken(data):
                raise ValueError("not an audio file")

            before = dict(fake.calls)
            r1 = send("", "ptt")
            r2 = send("", "sticker")
            media.transcribe = lambda data: ""
            r3 = send("", "ptt", b"silence")
            media.transcribe = broken
            r4 = send("", "ptt", b"this is not audio")
            check(all(r["action"] == "hold" for r in (r1, r2, r3, r4)) and fake.calls == before,
                  "no file, sticker, silence, broken audio -> HELD without any AI call",
                  f"got {r1}, {r2}, {r3}, {r4}")

            print("\n--- Nothing is lost, doubled or outdated ---")
            r = outgoing("ami bolchi", "owner_phone")
            check(r["closed"] > 0 and client.get("/pending").json() == [] and client.get("/outbox").json() == [],
                  "you answer on your phone -> waiting drafts for that person are closed", f"got {r}")

            real_run = graph_v8.run

            def slow_run(*args, **kwargs):
                outgoing("nijei bollam", "owner_phone")
                return real_run(*args, **kwargs)
            graph_v8.run = slow_run
            answers(draft("valo"))
            r = send("ki khobor?")
            graph_v8.run = real_run
            check(r["action"] == "ignore" and "already replied" in r["reason"],
                  "you answer while the bot is still thinking -> it stays silent", f"got {r}")

            answers(draft("valo"))
            send("ki khobor 2?")
            with db.connect() as conn:
                conn.execute("UPDATE pending_replies SET created_at = created_at - 3600 WHERE status = 'approved'")
            box, waiting = client.get("/outbox").json(), client.get("/pending").json()
            check(box == [] and len(waiting) == 1, "bridge was offline for an hour -> old auto reply waits for you",
                  f"outbox {box}, waiting {waiting}")

            pid = waiting[0]["id"]
            client.post(f"/pending/{pid}/approve", json={"text": "ami valo asi"})
            client.post(f"/outbox/{pid}/failed")
            waiting = client.get("/pending").json()
            check(len(waiting) == 1 and waiting[0]["draft_text"] == "ami valo asi",
                  "WhatsApp refuses to send -> your text is back in the dashboard", f"got {waiting}")

            print("\n--- Step 8: dashboard ---")
            page = client.get("/")
            check(page.status_code == 200 and "Waiting for you" in page.text, "the dashboard opens", "no dashboard")
            url = f"/pending/{pid}/reject"
            evil = client.post(url, headers={"Origin": "https://evil.example"}).status_code
            rebind = client.get("/pending", headers={"Host": "evil.example"}).status_code
            own = client.post(url, headers={"Origin": "http://127.0.0.1:8000"}).status_code
            check((evil, rebind, own) == (403, 400, 200), "other websites are blocked, the dashboard is not",
                  f"got {evil}, {rebind}, {own}")

            answers(draft("same"))
            client.patch(f"/contacts/{FRIEND}", json={"auto_reply": 0})
            s0 = client.get("/stats").json()
            for text in ("same", "changed"):
                send("stats?")
                client.post(f"/pending/{client.get('/pending').json()[-1]['id']}/approve", json={"text": text})
            s1 = client.get("/stats").json()
            check(s1["approved_unchanged"] - s0["approved_unchanged"] == 1
                  and s1["approved_edited"] - s0["approved_edited"] == 1,
                  "statistics count unchanged and edited drafts", f"{s0} -> {s1}")

            n = len(client.get("/decisions?limit=500").json())
            t = client.post("/test-draft", json={"number": FRIEND, "text": "kemon acho"}).json()
            steps = [line.split(":")[0] for line in t["trace"]]
            check(steps == ["understand", "identify", "analyse", "draft", "ground", "decide"]
                  and len(client.get("/decisions?limit=500").json()) == n,
                  "/test-draft walks all 6 boxes and saves nothing", f"got {t}")
    except Exception as err:
        import traceback
        traceback.print_exc()
        check(False, "", f"test crashed: {type(err).__name__}: {err}")
    finally:
        llm._client = None
        media.transcribe, media.describe_image = real_transcribe, real_describe
        db.DB_PATH = real_path
        shutil.rmtree(tmp, ignore_errors=True)


def real_file(kind: str, path: Path) -> None:
    import media
    print(f"\n--- Real {kind}: {path.name} (the first time downloads the model) ---")
    started = time.time()
    try:
        text = media.to_text("ptt" if kind == "voice note" else "image", base64.b64encode(path.read_bytes()).decode())
        check(True, f"{time.time() - started:.0f} s -> {text}", "")
    except (media.MediaError, OSError) as err:
        check(False, "", str(err))


def main() -> None:
    ap = argparse.ArgumentParser(description="Test Steps 6, 7 and 8.")
    ap.add_argument("--voice", type=Path, help="a real voice note (.ogg, .mp3, .m4a)")
    ap.add_argument("--photo", type=Path, help="a real photo (.jpg, .png)")
    args = ap.parse_args()
    print("=== Step 8 offline test (fake OpenAI, temporary database) ===")
    offline()
    if args.voice:
        real_file("voice note", args.voice)
    if args.photo:
        real_file("photo", args.photo)
    fails = results.count(FAIL)
    print("\n" + "=" * 60)
    print(f"{len(results) - fails}/{len(results)} checks passed." if not fails
          else f"{fails} check(s) failed. Copy the output and send it to Claude.")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
