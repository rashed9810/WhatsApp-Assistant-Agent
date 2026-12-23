# WhatsApp Assistant Agent

Reads your WhatsApp messages, drafts replies in your own style, and asks you before sending.
It replies by itself only for contacts you allow, and only when every check passes.

```
WhatsApp <-> bridge (Node.js) <-> brain (Python) <-> OpenAI
                                   |
                                   +-- dashboard: http://127.0.0.1:8000
```

## Set up (once)

You need Python 3.10+, Node.js 18+ and an OpenAI API key.

1. Run `setup_windows.bat` (Windows) or `bash setup_mac_linux.sh` (Mac/Linux).
2. Open `brain/.env` and paste your OpenAI key.
3. Open `bridge/config.js` and put your test number in `ALLOWED_NUMBERS`.

## Run

In VS Code: Run and Debug > **RUN STEP 8: Brain (dashboard) + Bridge**.

Or use two terminals, with the brain first:

| Terminal | Windows | Mac / Linux |
|---|---|---|
| 1, in `brain` | `.venv\Scripts\python run_step8.py` | `.venv/bin/python run_step8.py` |
| 2, in `bridge` | `npm start` | `npm start` |

Scan the QR code (WhatsApp > Linked devices), then open http://127.0.0.1:8000.

## What happens to a message

| Box | What it does |
|---|---|
| understand | Turns voice notes and photos into text, on your computer |
| identify | Who is writing? Have you replied to them before? |
| analyse | What do they need, is it urgent, is it sensitive? |
| draft | AI writes a reply in your style |
| ground | Checks that every claim and number is backed by something known |
| decide | Send it, hold it for you, or stay silent after a simple "ok" |

It always waits for you when the message is urgent or sensitive, when a check fails, for photos,
and for voice notes (unless you set `VOICE_AUTO_SEND=1`).

## Test

`python check_step8.py` in `brain` tests everything offline, for free. Your real data is not touched.

## Roadmap

- [x] Steps 1-2: read messages, connect bridge and brain
- [x] Step 3: approval queue
- [x] Step 4: drafts in your style
- [x] Step 5: LangGraph and fact check
- [x] Step 6: intent and urgency
- [x] Step 7: voice notes (faster-whisper) and photos (BLIP)
- [x] Step 8: dashboard

## Good to know

- `whatsapp-web.js` is not an official WhatsApp tool. WhatsApp can block numbers that use it, so test with a spare number.
- The text of every private message goes to OpenAI, also from people not in `ALLOWED_NUMBERS`. Audio and photos stay on your computer.
- Never upload `brain/.env`, `brain/data/` or `bridge/.wwebjs_auth/`. `.gitignore` already excludes them.
